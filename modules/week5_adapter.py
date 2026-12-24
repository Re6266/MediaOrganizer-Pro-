"""第 5 周真实合成能力适配层（连接第 4 页、第 5 页与媒体库/数据库）。

职责边界：
- 直接适配第 5 周真实模块（``group_composition.compose_group``、``region_transfer``、
  ``generative_edit``、``face_mesh``、``llm_client``），不复制重写第 5 周图像算法，
  也不靠猜测函数名探测模块；
- 提供分层就绪状态检查（基础本地融合 / 关键点增强 / 区域分割 / 生成式重绘 / 外部大模型）；
- 提供媒体库照片组校验、检测候选组显式转换、上传批次持久化入库；
- 统一按 ``media_id + feature_type`` 解析输入路径并执行真实第 5 周任务。
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime
import hashlib
import io
from pathlib import Path
import tempfile
import uuid

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

import config
from database import add_photo_to_group, create_photo_group, get_connection, init_database, insert_media
from modules.face_mesh import is_available as face_landmarks_available
from modules.generative_edit import (
    ENGINE_NAME as GENERATIVE_ENGINE_NAME,
    expand_mask as gen_expand_mask,
    is_available as generative_available,
    redraw as generative_redraw,
)
from modules.group_composition import ENGINE_NAME as FUSION_ENGINE_NAME, compose_group
from modules.llm_client import is_configured as llm_is_configured, key_problem as llm_key_problem
from modules.local_blend import load_image
from modules.region_transfer import (
    apply_all as apply_region_edits,
    is_available as segment_model_available,
    recolor_from_sources,
    segment_masks,
)


class AdapterNotReadyError(RuntimeError):
    """所需第 5 周能力（如分割模型或生成式环境）当前不可用。"""


class SourceUnavailableError(ValueError):
    """指定的输入来源照片不存在或无法解码，禁止静默替换。"""


def get_capabilities_status() -> dict:
    """分层检查第 5 周各项能力的真实可用性，不因可选组件缺失把基础融合标为不可用。"""
    lm_ok = face_landmarks_available()
    seg_ok = segment_model_available()
    gen_ok, gen_msg = generative_available()
    llm_ok = llm_is_configured()
    llm_msg = "已配置 DeepSeek API Key（仅在用户主动触发或勾选联网功能时请求）" if llm_ok else llm_key_problem()

    return {
        "basic_fusion": {
            "available": True,
            "engine": FUSION_ENGINE_NAME,
            "detail": f"基础本地照片融合已就绪（{FUSION_ENGINE_NAME}，纯本地运行，不上传原图）。",
        },
        "face_landmarks": {
            "available": bool(lm_ok),
            "level": "MediaPipe 478 关键点精确定位" if lm_ok else "肤色启发式降级定位",
            "detail": (
                "MediaPipe FaceLandmarker 关键点模型就绪。"
                if lm_ok
                else "未启用 MediaPipe 关键点模型，本地融合会自动降级为肤色启发式定位（仍可运行）。"
            ),
        },
        "region_segmentation": {
            "available": bool(seg_ok),
            "detail": (
                "人像六分类分割模型就绪，支持头发/衣服改色与背景替换。"
                if seg_ok
                else "缺少 models/selfie_multiclass_256x256.tflite，区域改色与背景替换不可用。"
            ),
        },
        "generative_redraw": {
            "available": bool(gen_ok),
            "engine": GENERATIVE_ENGINE_NAME,
            "detail": (
                f"本地生成式重绘环境就绪（{GENERATIVE_ENGINE_NAME}）。"
                if gen_ok
                else f"可选生成式重绘当前不可用：{gen_msg}"
            ),
        },
        "external_llm": {
            "available": bool(llm_ok),
            "detail": llm_msg,
        },
    }


def is_valid_decodable_image(path) -> tuple[bool, tuple[int, int] | None, str | None]:
    """校验文件存在、属于支持图片扩展名且可被 PIL 解码。"""
    if not path:
        return False, None, "文件路径为空"
    target = Path(path)
    if not target.is_file():
        return False, None, f"文件不存在：{target.name}"
    if target.suffix.lower() not in config.IMAGE_EXTENSIONS:
        return False, None, f"不支持的图片格式（{target.suffix or '无扩展名'}）"
    try:
        with Image.open(target) as img:
            img = ImageOps.exif_transpose(img)
            img.load()
            width, height = img.size
        if width <= 0 or height <= 0:
            return False, None, "图片尺寸无效"
        return True, (int(width), int(height)), None
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        return False, None, f"图片损坏或无法解码：{exc}"


def validate_group_media_items(items: list[dict]) -> tuple[list[dict], list[dict]]:
    """筛出可用于第 5 周合成的有效原始图片，同时记录不可用条目原因。"""
    valid = []
    invalid = []
    for item in items:
        mid = item.get("id")
        name = item.get("file_name") or Path(str(item.get("file_path") or "")).name or f"#{mid}"
        if item.get("file_type") != "image":
            invalid.append({"media_id": mid, "file_name": name, "reason": "非图片文件（视频不参与照片合成）"})
            continue
        if item.get("is_generated"):
            invalid.append({"media_id": mid, "file_name": name, "reason": "AI 生成结果图不作为原始照片组输入"})
            continue
        ok, size, err = is_valid_decodable_image(item.get("file_path"))
        if not ok:
            invalid.append({"media_id": mid, "file_name": name, "reason": err})
            continue
        entry = dict(item)
        if size is not None:
            entry["width"] = entry.get("width") or size[0]
            entry["height"] = entry.get("height") or size[1]
        valid.append(entry)
    return valid, invalid


def _find_review_group_by_members(media_ids: list[int]) -> int | None:
    """按成员集合查找已存在的未解散 review 人工组；有多个时返回最早创建的组。"""
    target = {int(item) for item in media_ids}
    if len(target) < 2:
        return None
    init_database()
    with closing(get_connection()) as conn:
        rows = conn.execute(
            "SELECT i.group_id, i.media_id FROM photo_group_items i "
            "JOIN photo_groups g ON g.group_id = i.group_id "
            "WHERE g.group_type = 'review' ORDER BY i.group_id ASC"
        ).fetchall()
    buckets: dict[int, set[int]] = {}
    for row in rows:
        buckets.setdefault(int(row["group_id"]), set()).add(int(row["media_id"]))
    for group_id in sorted(buckets):
        if buckets[group_id] == target:
            return group_id
    return None


def find_existing_manual_group(detected_group: dict) -> int | None:
    """查找候选组此前已转换出的人工组；仅按可用于合成的有效成员集合匹配。"""
    valid, _ = validate_group_media_items(detected_group.get("members", []))
    media_ids = sorted({int(item["id"]) for item in valid if item.get("id") is not None})
    return _find_review_group_by_members(media_ids)


def ensure_manual_group_from_detected(detected_group: dict, *, group_name: str | None = None) -> int:
    """把第 3/4 周检测候选组显式转换为一条可参与合成的 photo_groups 记录。

    同一候选组（有效成员集合一致）此前已转换且对应人工组未解散时，直接复用已有组 ID，
    避免重复点击转换按钮不断累积同名人工组；成员集合变化或原组已解散时才新建。
    """
    valid, _ = validate_group_media_items(detected_group.get("members", []))
    media_ids = sorted({int(item["id"]) for item in valid if item.get("id") is not None})
    if len(media_ids) < 2:
        raise ValueError("该候选组内有效的可用原始图片不足 2 张，无法转为合成照片组")

    existing_id = _find_review_group_by_members(media_ids)
    if existing_id is not None:
        return existing_id

    target_name = (
        (group_name or "").strip()
        or f"{detected_group.get('kind', '候选')}候选组 #{detected_group.get('group_id')}（AI合成）"
    )
    init_database()
    group_id = create_photo_group(target_name, group_type="review")
    for mid in media_ids:
        add_photo_to_group(group_id, mid, relation_type="similar")
    return int(group_id)


def compute_upload_batch_signature(uploaded_files) -> str:
    """为一批上传文件计算稳定指纹，避免 Streamlit rerun 重复入库。"""
    hasher = hashlib.sha256()
    for f in uploaded_files:
        if hasattr(f, "getvalue"):
            raw = f.getvalue()
            name = str(getattr(f, "name", "upload.jpg"))
        else:
            name, raw = f
        hasher.update(name.encode("utf-8", errors="replace"))
        hasher.update(b"\0")
        hasher.update(hashlib.sha256(raw).digest())
        hasher.update(b"\0")
    return hasher.hexdigest()


def _num_param(params: dict, key: str, default, caster=float):
    """读取数值参数：仅当键缺失或值为 None 时回退默认值，严格保留合法的 0。"""
    val = params.get(key)
    if val is None:
        return caster(default)
    return caster(val)


def normalize_execution_params(operation_type: str, params: dict | None) -> dict:
    """在写库/执行前规范化第 5 周执行参数，消除 None 导致的类型错误并保留合法 0 值。"""
    raw = dict(params or {})
    if operation_type in ("fusion", "quick_compose"):
        raw["expression_strength"] = _num_param(raw, "expression_strength", 0.6, float)
        raw["lighting_strength"] = _num_param(raw, "lighting_strength", 0.6, float)
        raw["feather"] = _num_param(raw, "feather", 9, int)
        raw["color_strength"] = _num_param(raw, "color_strength", 1.0, float)
        raw["eye_strength"] = None if raw.get("eye_strength") is None else float(raw["eye_strength"])
        raw["mouth_strength"] = None if raw.get("mouth_strength") is None else float(raw["mouth_strength"])
        raw["blend_mode"] = str(raw["blend_mode"] if raw.get("blend_mode") is not None else "auto")
        raw["warp_strength"] = _num_param(raw, "warp_strength", 0.0, float)
        raw["auto_fix"] = bool(True if raw.get("auto_fix") is None else raw["auto_fix"])
        if "hair_strength" in raw:
            raw.setdefault("requested_hair_strength", raw.get("hair_strength"))
            raw["hair_strength"] = _num_param(raw, "hair_strength", 0.75, float)
        if "clothes_strength" in raw:
            raw.setdefault("requested_clothes_strength", raw.get("clothes_strength"))
            raw["clothes_strength"] = _num_param(raw, "clothes_strength", 0.75, float)
    elif operation_type in ("recolor", "region_edit"):
        if "hair_strength" in raw or raw.get("hair_strength") is None:
            raw.setdefault("requested_hair_strength", raw.get("hair_strength"))
        if "clothes_strength" in raw or raw.get("clothes_strength") is None:
            raw.setdefault("requested_clothes_strength", raw.get("clothes_strength"))
        raw["hair_strength"] = _num_param(raw, "hair_strength", 0.75, float)
        raw["clothes_strength"] = _num_param(raw, "clothes_strength", 0.75, float)
        if operation_type == "region_edit":
            raw["background_mode"] = str(raw["background_mode"] if raw.get("background_mode") is not None else "none")
            bg_col = raw.get("background_color")
            if bg_col is None:
                raw["background_color"] = [235, 235, 235]
            else:
                raw["background_color"] = [int(c) for c in bg_col]
            raw["blur_strength"] = _num_param(raw, "blur_strength", 41, int)
            raw["tone"] = str(raw["tone"] if raw.get("tone") is not None else "")
            raw["tone_strength"] = _num_param(raw, "tone_strength", 0.6, float)
    elif operation_type in ("generative_redraw", "generative_variant"):
        raw["region"] = str(raw["region"] if raw.get("region") is not None else "hair")
        raw["steps"] = _num_param(raw, "steps", 28, int)
        raw["guidance"] = _num_param(raw, "guidance", 6.5, float)
        raw["ip_scale"] = _num_param(raw, "ip_scale", 0.6, float)
        raw["grow"] = _num_param(raw, "grow", 0.12, float)
        raw["strength"] = _num_param(raw, "strength", 0.9, float)
        raw["seed"] = _num_param(raw, "seed", 1234, int)
    return raw


def register_uploaded_batch(
    uploaded_files,
    *,
    group_name: str | None = None,
    upload_dir: Path | None = None,
    min_files: int = 2,
) -> dict:
    """将一次上传的一组照片校验后持久化到独立批次目录，并在单个事务内登记至 media 与 photo_groups。

    先完整校验内存中的所有图片，再落盘，最后在同一数据库事务写入全部表；
    任何步骤失败均完整回滚数据库并清理本次新建文件，绝不留下孤立数据库记录。
    """
    init_database()
    files = list(uploaded_files or [])
    if len(files) < min_files:
        raise ValueError(f"至少需要上传 {min_files} 张有效图片")

    # 1. 先在内存中完整校验全部文件，任一张不合格直接报错，不写磁盘也不写库
    prepared = []
    for idx, file_obj in enumerate(files, start=1):
        if hasattr(file_obj, "getvalue"):
            orig_name = Path(str(getattr(file_obj, "name", f"photo_{idx}.jpg"))).name
            raw = bytes(file_obj.getvalue())
        else:
            orig_name = Path(str(file_obj[0])).name
            raw = bytes(file_obj[1])

        suffix = Path(orig_name).suffix.lower()
        if suffix not in config.IMAGE_EXTENSIONS:
            raise ValueError(f"不支持的上传图片格式：{orig_name}")

        try:
            with Image.open(io.BytesIO(raw)) as img:
                img = ImageOps.exif_transpose(img)
                img.load()
                width, height = img.size
            if width <= 0 or height <= 0:
                raise ValueError("图片尺寸无效")
        except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
            raise ValueError(f"上传图片损坏或无法解码（{orig_name}）：{exc}") from exc

        safe_stem = "".join(
            ch if ch not in '\\/:*?"<>|' else "_" for ch in Path(orig_name).stem
        ).strip() or f"photo_{idx}"
        prepared.append(
            {
                "idx": idx,
                "orig_name": orig_name,
                "raw": raw,
                "width": int(width),
                "height": int(height),
                "file_hash": hashlib.sha256(raw).hexdigest(),
                "disk_name": f"{idx:02d}_{safe_stem}{suffix}",
            }
        )

    base_upload_dir = Path(upload_dir or (config.DATA_DIR / "uploads"))
    base_upload_dir.mkdir(parents=True, exist_ok=True)
    batch_tag = f"batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
    batch_dir = (base_upload_dir / batch_tag).resolve()
    batch_dir.mkdir(parents=True, exist_ok=True)

    signature = compute_upload_batch_signature(files)
    effective_name = (
        (group_name or "").strip()
        or f"AI合成上传组 {datetime.now().strftime('%m-%d %H:%M:%S')}"
    )
    items = []
    written_paths: list[Path] = []

    def _cleanup_batch_files():
        cleanup_errors = []
        for p in written_paths:
            try:
                p.unlink(missing_ok=True)
            except OSError as exc:
                cleanup_errors.append(f"{p.name}: {exc}")
        try:
            if batch_dir.exists() and not any(batch_dir.iterdir()):
                batch_dir.rmdir()
        except OSError as exc:
            cleanup_errors.append(f"{batch_dir.name}: {exc}")
        return cleanup_errors

    try:
        # 2. 写入独立批次磁盘文件
        for entry in prepared:
            target_path = (batch_dir / entry["disk_name"]).resolve()
            written_paths.append(target_path)
            target_path.write_bytes(entry["raw"])
            entry["target_path"] = target_path

        # 3. 单个数据库事务完成 media + photo_groups + photo_group_items 写入
        with closing(get_connection()) as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE")
            try:
                for entry in prepared:
                    cur = conn.execute(
                        """
                        INSERT INTO media (
                            file_path, file_name, file_type, file_size,
                            width, height, file_hash, is_generated
                        )
                        VALUES (?, ?, 'image', ?, ?, ?, ?, 0)
                        """,
                        (
                            str(entry["target_path"]),
                            entry["orig_name"],
                            len(entry["raw"]),
                            entry["width"],
                            entry["height"],
                            entry["file_hash"],
                        ),
                    )
                    entry["media_id"] = int(cur.lastrowid)

                group_cur = conn.execute(
                    "INSERT INTO photo_groups (group_name, group_type) VALUES (?, 'upload')",
                    (effective_name,),
                )
                group_id = int(group_cur.lastrowid)

                conn.executemany(
                    "INSERT INTO photo_group_items (group_id, media_id, relation_type) VALUES (?, ?, 'upload')",
                    [(group_id, entry["media_id"]) for entry in prepared],
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        for entry in prepared:
            items.append(
                {
                    "id": entry["media_id"],
                    "file_path": str(entry["target_path"]),
                    "file_name": entry["orig_name"],
                    "file_type": "image",
                    "file_size": len(entry["raw"]),
                    "width": entry["width"],
                    "height": entry["height"],
                    "file_hash": entry["file_hash"],
                    "is_generated": False,
                }
            )
    except Exception as exc:
        cleanup_errs = _cleanup_batch_files()
        if cleanup_errs:
            raise RuntimeError(f"{exc}（另：清理临时文件时出现异常：{'; '.join(cleanup_errs)}）") from exc
        raise

    return {
        "group_id": int(group_id),
        "group_name": effective_name,
        "items": items,
        "batch_dir": str(batch_dir),
        "signature": signature,
    }


def _pil_to_png_bytes(pil_image: Image.Image) -> bytes:
    buf = io.BytesIO()
    pil_image.save(buf, format="PNG")
    return buf.getvalue()


def _bgr_to_png_bytes(image_bgr: np.ndarray) -> bytes:
    rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    return _pil_to_png_bytes(Image.fromarray(rgb))


def resolve_and_validate_sources(sources: list[dict]) -> dict[str, list[dict]]:
    """校验传入的来源照片均存在且可解码，并按 feature_type 分组返回。"""
    if not sources:
        raise SourceUnavailableError("缺少合成来源照片，无法执行任务")

    by_role: dict[str, list[dict]] = {}
    with closing(get_connection()) as conn:
        for src in sources:
            if not src.get("is_selected", True):
                continue
            mid = int(src["media_id"])
            ftype = str(src["feature_type"])
            row = conn.execute("SELECT * FROM media WHERE id = ?", (mid,)).fetchone()
            if row is None:
                raise SourceUnavailableError(f"来源照片记录不存在（media_id={mid}），已阻止执行")
            ok, _, err = is_valid_decodable_image(row["file_path"])
            if not ok:
                raise SourceUnavailableError(
                    f"来源照片「{row['file_name']}」（#{mid}，角色 {ftype}）不可用：{err}；已阻止执行，未静默替换"
                )
            entry = {
                "media_id": mid,
                "feature_type": ftype,
                "file_path": str(Path(row["file_path"]).resolve()),
                "file_name": row["file_name"],
            }
            by_role.setdefault(ftype, []).append(entry)

    if not by_role:
        raise SourceUnavailableError("没有有效的已选来源照片，无法执行任务")
    return by_role


def execute_week5_task(request: dict) -> dict:
    """使用第 5 周真实模块执行重生成或合成任务，返回给 composition_manager 保存的结果结构。"""
    op_type = request.get("operation_type") or "fusion"
    params = normalize_execution_params(op_type, request.get("params") or {})
    sources = list(request.get("sources") or [])
    by_role = resolve_and_validate_sources(sources)

    base_list = by_role.get("base") or by_role.get("edit_target") or by_role.get("gen_target")
    if not base_list:
        raise SourceUnavailableError("缺少基准图（base）来源，无法执行合成")
    base_path = base_list[0]["file_path"]

    if op_type in ("fusion", "quick_compose"):
        expr_item = (by_role.get("expression") or by_role.get("face") or by_role.get("mouth") or [None])[0]
        light_item = (by_role.get("lighting") or [None])[0]

        recolor_pairs = []
        for region_key, role_key, strength_key in (
            ("hair", "hair_color", "hair_strength"),
            ("clothes", "clothes_color", "clothes_strength"),
        ):
            ref_list = by_role.get(role_key)
            if ref_list:
                strength_val = _num_param(params, strength_key, 0.75, float)
                recolor_pairs.append((region_key, ref_list[0]["file_path"], strength_val))

        if recolor_pairs and not segment_model_available():
            raise AdapterNotReadyError("该版本包含局部改色步骤，但缺少分割模型 models/selfie_multiclass_256x256.tflite")

        with tempfile.TemporaryDirectory(prefix="wk5_adapt_") as tmp_dir:
            eff_base_path = base_path
            recolor_reports = []
            if recolor_pairs:
                base_bgr = load_image(base_path)
                recolored_bgr, recolor_reports = recolor_from_sources(
                    base_bgr,
                    [
                        (reg, load_image(ref_path), strength_val)
                        for reg, ref_path, strength_val in recolor_pairs
                    ],
                )
                tmp_base = Path(tmp_dir) / f"{Path(base_path).stem}.png"
                ok_enc, enc_buf = cv2.imencode(".png", recolored_bgr)
                if not ok_enc:
                    raise RuntimeError("重绘改色底图编码失败")
                enc_buf.tofile(str(tmp_base))
                eff_base_path = str(tmp_base)

            result = compose_group(
                base_path=eff_base_path,
                expression_path=expr_item["file_path"] if expr_item else None,
                lighting_path=light_item["file_path"] if light_item else None,
                expression_strength=_num_param(params, "expression_strength", 0.6, float),
                lighting_strength=_num_param(params, "lighting_strength", 0.6, float),
                feather=_num_param(params, "feather", 9, int),
                color_strength=_num_param(params, "color_strength", 1.0, float),
                eye_strength=params.get("eye_strength"),
                mouth_strength=params.get("mouth_strength"),
                blend_mode=str(params["blend_mode"] if params.get("blend_mode") is not None else "auto"),
                warp_strength=_num_param(params, "warp_strength", 0.0, float),
                auto_fix=bool(True if params.get("auto_fix") is None else params["auto_fix"]),
                save=False,
            )

        pil_image = result["image"]
        expr_info = result.get("expression_info") or {}
        executed_params = dict(params)
        executed_params.update(
            {
                "engine": result["engine"],
                "local_only": bool(result.get("local_only", True)),
                "resolved_blend_mode": expr_info.get("resolved_blend_mode") or executed_params.get("blend_mode"),
                "fidelity_active": expr_info.get("fidelity_active"),
                "alignment_score": expr_info.get("alignment_score"),
                "identity_score": expr_info.get("identity_score"),
                "normalized_ref": expr_info.get("normalized_ref"),
                "mouth_warped": expr_info.get("mouth_warped"),
                "quality": result.get("quality"),
                "fix_log": result.get("fix_log") or [],
                "warnings": result.get("warnings") or [],
                "recolor_reports": recolor_reports,
            }
        )
        return {
            "status": "completed",
            "image_bytes": _pil_to_png_bytes(pil_image),
            "model_name": request.get("model_name") or "",
            "prompt": request.get("prompt") or "",
            "params": executed_params,
        }

    if op_type in ("recolor", "region_edit"):
        if not segment_model_available():
            raise AdapterNotReadyError("缺少分割模型 models/selfie_multiclass_256x256.tflite，无法执行区域编辑")

        target_bgr = load_image(base_path)
        hair_item = (by_role.get("hair_color") or [None])[0]
        clothes_item = (by_role.get("clothes_color") or [None])[0]
        bg_item = (by_role.get("background") or [None])[0]

        if op_type == "recolor":
            recolor_list = []
            if hair_item:
                recolor_list.append(
                    ("hair", load_image(hair_item["file_path"]), _num_param(params, "hair_strength", 0.75, float))
                )
            if clothes_item:
                recolor_list.append(
                    ("clothes", load_image(clothes_item["file_path"]), _num_param(params, "clothes_strength", 0.75, float))
                )
            if not recolor_list:
                raise SourceUnavailableError("局部改色缺少发色或衣色参考来源，无法执行")
            edited_bgr, reports = recolor_from_sources(target_bgr, recolor_list)
            edit_info = {"steps": reports}
        else:
            bg_color = params.get("background_color") or [235, 235, 235]
            edited_bgr, edit_info = apply_region_edits(
                target_bgr,
                hair_reference=load_image(hair_item["file_path"]) if hair_item else None,
                clothes_reference=load_image(clothes_item["file_path"]) if clothes_item else None,
                hair_strength=_num_param(params, "hair_strength", 0.75, float),
                clothes_strength=_num_param(params, "clothes_strength", 0.75, float),
                background_mode=str(params["background_mode"] if params.get("background_mode") is not None else "none"),
                background_color=tuple(int(c) for c in bg_color),
                background_reference=load_image(bg_item["file_path"]) if bg_item else None,
                blur_strength=_num_param(params, "blur_strength", 41, int),
                tone=str(params["tone"] if params.get("tone") is not None else ""),
                tone_strength=_num_param(params, "tone_strength", 0.6, float),
            )

        executed_params = dict(params)
        executed_params.update(
            {
                "engine": "region-transfer",
                "local_only": True,
                "edit_info": edit_info,
            }
        )
        return {
            "status": "completed",
            "image_bytes": _bgr_to_png_bytes(edited_bgr),
            "model_name": "",
            "prompt": "",
            "params": executed_params,
        }

    if op_type in ("generative_redraw", "generative_variant"):
        gen_ok, gen_msg = generative_available()
        if not gen_ok:
            raise AdapterNotReadyError(f"可选生成式重绘环境未就绪：{gen_msg}")
        if not segment_model_available():
            raise AdapterNotReadyError("缺少分割模型 models/selfie_multiclass_256x256.tflite，无法生成局部重绘蒙版")

        target_bgr = load_image(base_path)
        masks = segment_masks(target_bgr)
        if masks is None:
            raise RuntimeError("分割模型返回空蒙版")
        region_key = str(params["region"] if params.get("region") is not None else "hair")
        mask = gen_expand_mask(
            masks[region_key],
            region_key,
            _num_param(params, "grow", 0.12, float),
            protect=masks.get("face_skin") if region_key == "hair" else None,
        )
        ref_item = (by_role.get("style_ref") or by_role.get("reference") or [None])[0]
        ref_bgr = load_image(ref_item["file_path"]) if ref_item else None

        desc = str(request.get("user_instruction") or params.get("description") or "")
        out_bgr, extra = generative_redraw(
            target_bgr,
            mask,
            region_key,
            desc,
            ref_bgr=ref_bgr,
            steps=_num_param(params, "steps", 28, int),
            guidance=_num_param(params, "guidance", 6.5, float),
            ip_scale=_num_param(params, "ip_scale", 0.6, float),
            strength=_num_param(params, "strength", 0.9, float),
            seed=_num_param(params, "seed", 1234, int),
        )
        info = extra.get("info", {})
        executed_params = dict(params)
        executed_params.update(
            {
                "engine": info.get("engine", GENERATIVE_ENGINE_NAME),
                "local_only": True,
                "gen_size": info.get("gen_size"),
                "elapsed": info.get("elapsed"),
                "ip_adapter": info.get("ip_adapter"),
            }
        )
        return {
            "status": "completed",
            "image_bytes": _bgr_to_png_bytes(out_bgr),
            "model_name": info.get("engine", GENERATIVE_ENGINE_NAME),
            "prompt": info.get("prompt") or request.get("prompt") or "",
            "params": executed_params,
        }

    raise ValueError(f"不支持的合成操作类型：{op_type}")
