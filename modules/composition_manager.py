"""第 6 周 F13 + F14：AI 合成结果保存、线性版本链、结构化参数快照与来源追踪。

设计要点：
1. 统一结果登记生命周期：第 4 页首次保存与第 5 页重新生成共用 ``save_composition_result``
   与 ``regenerate_composition``，保证每次保存落盘独立文件并在同一事务内完成
   ``ai_compositions``、``composition_sources`` 与 ``media``（``is_generated=1``）写入。
2. 兼容第 5 周已建任务（传入 ``composition_id``）及重复点击幂等保护；若数据库提交失败，
   自动清理本次新建的输出文件，绝不触碰原图或旧版本文件。
3. 线性版本链：``version_no`` 严格递增，``parent_composition_id`` 指向上一版本，
   通过 ``BEGIN IMMEDIATE`` + 数据库部分唯一索引阻止同一父版本的并发分支写入；
   已持久化完成的任务不会因迟到异常被回退为失败。
4. 完整参数与来源快照：记录 ``operation_type``、``user_instruction``、``params_json``
   （含请求参数与实际执行/质检修正信息）、``prompt``、``model_name`` 与
   ``composition_sources``，纯本地算法绝不冒充大模型调用。
5. 默认重生成直接接入第 5 周真实引擎适配层 ``modules.week5_adapter``；不依赖旧暂定接口猜名。
"""

from contextlib import closing
import copy
import io
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import uuid

from PIL import Image, UnidentifiedImageError

import config
from database import get_connection, init_database
from modules.week5_adapter import (
    AdapterNotReadyError,
    SourceUnavailableError,
    execute_week5_task,
    get_capabilities_status,
    normalize_execution_params,
)

# 测试可覆盖此目录以隔离生成文件；默认跟随 config.GENERATED_DIR
GENERATED_DIR = None

TRACE_DISCLAIMER = "来源关联仅表示本次合成记录了哪些输入照片与特征参考，不代表像素级溯源。"

OPERATION_LABELS = {
    "fusion": "精细融合",
    "quick_compose": "快速合成（一句话）",
    "recolor": "局部改色（一句话）",
    "region_edit": "区域编辑（改色/背景/色调）",
    "generative_redraw": "生成式重绘",
    "generative_variant": "生成式候选定稿",
}

FEATURE_LABELS = {
    "base": "基准图",
    "expression": "表情参考",
    "lighting": "光线参考",
    "face": "人脸特征",
    "mouth": "嘴部特征",
    "eyes": "眼部特征",
    "pose": "姿态特征",
    "hair_color": "发色来源",
    "clothes_color": "衣色来源",
    "background": "背景来源",
    "edit_target": "编辑底图",
    "gen_target": "重绘底图",
    "style_ref": "样式参考",
    "reference": "综合参考",
}

STATUS_LABELS = {
    "pending": "等待中",
    "processing": "处理中",
    "completed": "已完成",
    "failed": "已失败",
}


class CompositionError(Exception):
    """合成结果管理基础异常。"""


class VersionConflictError(ValueError):
    """线性版本链冲突（重复点击或基于非最新版本重生成）。"""


class EngineNotReadyError(RuntimeError):
    """当前请求所依赖的真实第 5 周能力尚未就绪。"""


def _resolve_generated_dir(output_dir=None):
    base = Path(output_dir or GENERATED_DIR or config.GENERATED_DIR)
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_engine_status():
    """返回第 5 周真实能力的分层就绪状态。"""
    caps = get_capabilities_status()
    basic = caps["basic_fusion"]
    return {
        "ready": bool(basic["available"]),
        "engine": basic["engine"],
        "reason": basic["detail"],
        "capabilities": caps,
    }


def _parse_params_json(raw_text):
    if not raw_text:
        return {}
    if isinstance(raw_text, dict):
        return dict(raw_text)
    try:
        parsed = json.loads(raw_text)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def _dump_params_json(params):
    if params is None:
        return "{}"
    if isinstance(params, str):
        return params
    return json.dumps(params, ensure_ascii=False, default=str)


def _normalize_sources(conn, sources):
    """规范化并校验来源列表，返回 [(media_id, feature_type, is_selected, file_path), ...]。"""
    if not sources:
        return []
    normalized = []
    seen = set()
    for entry in sources:
        if isinstance(entry, dict):
            media_id = int(entry["media_id"])
            feature_type = str(entry.get("feature_type") or "reference").strip()
            is_selected = bool(entry.get("is_selected", True))
        elif isinstance(entry, (tuple, list)) and len(entry) >= 2:
            media_id = int(entry[0])
            feature_type = str(entry[1] or "reference").strip()
            is_selected = bool(entry[2]) if len(entry) >= 3 else True
        else:
            raise ValueError("sources 项格式无效，需包含 media_id 与 feature_type")

        if not feature_type:
            raise ValueError("feature_type 不能为空")

        key = (media_id, feature_type)
        if key in seen:
            continue
        seen.add(key)

        exists = conn.execute("SELECT id, file_path FROM media WHERE id = ?", (media_id,)).fetchone()
        if exists is None:
            raise ValueError(f"来源照片记录不存在（media_id={media_id}）")
        normalized.append((media_id, feature_type, is_selected, exists["file_path"]))
    return normalized


def _validate_and_write_output(
    target_dir,
    group_id,
    tag,
    version_no,
    *,
    source_image_path=None,
    image_bytes=None,
    pil_image=None,
    protected_paths=None,
):
    """校验输出图像可读性并另存到独立路径，返回 (saved_path, width, height, file_size)。"""
    provided = sum(x is not None for x in (source_image_path, image_bytes, pil_image))
    if provided != 1:
        raise ValueError("必须且只能提供 source_image_path、image_bytes 或 pil_image 之一")

    protected = {str(Path(p).resolve()) for p in (protected_paths or []) if p}
    ext = ".png"

    if pil_image is not None:
        buf = io.BytesIO()
        pil_image.save(buf, format="PNG")
        raw = buf.getvalue()
    elif source_image_path is not None:
        src = Path(source_image_path)
        if not src.is_file():
            raise ValueError(f"合成输出文件不存在：{src}")
        if src.stat().st_size == 0:
            raise ValueError(f"合成输出文件为空：{src}")
        if str(src.resolve()) in protected:
            raise ValueError("禁止直接把原始照片路径登记为 AI 合成输出，必须另存为新文件")
        raw = src.read_bytes()
        if src.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
            ext = src.suffix.lower()
    else:
        raw = bytes(image_bytes)
        if not raw:
            raise ValueError("合成输出图像字节为空")

    try:
        with Image.open(io.BytesIO(raw)) as verify_img:
            verify_img.verify()
        with Image.open(io.BytesIO(raw)) as img:
            width, height = img.size
            if width <= 0 or height <= 0:
                raise ValueError("输出图像尺寸无效")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError(f"合成输出不是有效的图片文件：{exc}") from exc

    target_dir = Path(target_dir)
    for _ in range(10):
        filename = f"comp_g{group_id}_{tag}_v{version_no}_{uuid.uuid4().hex[:8]}{ext}"
        candidate = (target_dir / filename).resolve()
        if str(candidate) not in protected and not candidate.exists():
            break
    else:
        raise RuntimeError("无法分配唯一的合成输出文件名")

    tmp_path = candidate.with_name(f".{candidate.name}.{uuid.uuid4().hex[:6]}.tmp")
    try:
        tmp_path.write_bytes(raw)
        shutil.move(str(tmp_path), str(candidate))
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    return candidate, int(width), int(height), int(candidate.stat().st_size)


def _fetch_sources(conn, composition_id):
    has_thumbs = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='media_thumbnails'"
    ).fetchone() is not None
    thumb_join = "LEFT JOIN media_thumbnails mt ON mt.media_id = m.id" if has_thumbs else ""
    thumb_col = "mt.thumbnail_path" if has_thumbs else "NULL AS thumbnail_path"

    rows = conn.execute(
        f"""
        SELECT cs.id AS source_id, cs.composition_id, cs.media_id,
               cs.feature_type, cs.is_selected,
               m.file_path, m.file_name, m.file_type, m.file_size,
               m.width, m.height, m.capture_time, m.quality_score, m.is_generated,
               {thumb_col}
        FROM composition_sources cs
        LEFT JOIN media m ON m.id = cs.media_id
        {thumb_join}
        WHERE cs.composition_id = ?
        ORDER BY cs.id ASC
        """,
        (int(composition_id),),
    ).fetchall()

    items = []
    for row in rows:
        file_path = row["file_path"]
        exists = bool(file_path and Path(file_path).is_file())
        items.append(
            {
                "source_id": row["source_id"],
                "media_id": row["media_id"],
                "feature_type": row["feature_type"],
                "feature_label": FEATURE_LABELS.get(row["feature_type"], row["feature_type"]),
                "is_selected": bool(row["is_selected"]),
                "file_path": file_path,
                "file_name": row["file_name"] or f"媒体#{row['media_id']}",
                "file_type": row["file_type"],
                "file_size": row["file_size"],
                "width": row["width"],
                "height": row["height"],
                "capture_time": row["capture_time"],
                "quality_score": row["quality_score"],
                "is_generated": bool(row["is_generated"]) if row["is_generated"] is not None else False,
                "thumbnail_path": row["thumbnail_path"],
                "file_exists": exists,
            }
        )
    return items


def _hydrate_composition_row(conn, row):
    comp_id = int(row["composition_id"])
    media_row = conn.execute(
        """
        SELECT * FROM media
        WHERE source_composition_id = ? AND is_generated = 1
        ORDER BY id DESC LIMIT 1
        """,
        (comp_id,),
    ).fetchone()
    group_row = conn.execute(
        "SELECT group_name, group_type FROM photo_groups WHERE group_id = ?",
        (row["group_id"],),
    ).fetchone()
    sources = _fetch_sources(conn, comp_id)
    output_path = row["output_path"]
    output_exists = bool(output_path and Path(output_path).is_file())

    row_keys = set(row.keys())
    operation_type = row["operation_type"] if "operation_type" in row_keys and row["operation_type"] else "fusion"
    user_instruction = row["user_instruction"] if "user_instruction" in row_keys and row["user_instruction"] else ""
    params = _parse_params_json(row["params_json"] if "params_json" in row_keys else "{}")

    return {
        "composition_id": comp_id,
        "group_id": row["group_id"],
        "group_name": group_row["group_name"] if group_row else f"照片组 #{row['group_id']}",
        "group_type": group_row["group_type"] if group_row else "",
        "mode": row["mode"],
        "operation_type": operation_type,
        "operation_label": OPERATION_LABELS.get(operation_type, operation_type),
        "user_instruction": user_instruction,
        "params": params,
        "engine": params.get("engine") or "",
        "used_llm": bool(params.get("used_llm", False)),
        "status": row["status"],
        "status_label": STATUS_LABELS.get(row["status"], row["status"]),
        "output_path": output_path,
        "output_exists": output_exists,
        "prompt": row["prompt"] or "",
        "model_name": row["model_name"] or "",
        "error_message": row["error_message"] or "",
        "version_no": int(row["version_no"] or 1),
        "parent_composition_id": row["parent_composition_id"],
        "created_at": row["created_at"],
        "media_id": media_row["id"] if media_row else None,
        "media_width": media_row["width"] if media_row else None,
        "media_height": media_row["height"] if media_row else None,
        "sources": sources,
        "source_count": len(sources),
        "missing_source_count": sum(1 for s in sources if not s["file_exists"]),
        "trace_disclaimer": TRACE_DISCLAIMER,
    }


def _next_chain_version(conn, parent_composition_id):
    """计算版本链中的下一个严格递增版本号（包含已失败记录，避免链内重复编号）。"""
    rows = conn.execute(
        "SELECT composition_id, parent_composition_id, version_no FROM ai_compositions"
    ).fetchall()
    by_id = {int(r["composition_id"]): r for r in rows}
    target_id = int(parent_composition_id)
    if target_id not in by_id:
        return 1

    root_id = target_id
    visited = set()
    while root_id not in visited:
        visited.add(root_id)
        pid = by_id[root_id]["parent_composition_id"]
        if pid is None or int(pid) not in by_id:
            break
        root_id = int(pid)

    children_map = {}
    for cid, r in by_id.items():
        pid = r["parent_composition_id"]
        if pid is not None:
            children_map.setdefault(int(pid), []).append(cid)

    max_ver = 1
    queue = [root_id]
    seen = set()
    while queue:
        cur = queue.pop(0)
        if cur in seen or cur not in by_id:
            continue
        seen.add(cur)
        max_ver = max(max_ver, int(by_id[cur]["version_no"] or 1))
        queue.extend(children_map.get(cur, []))
    return max_ver + 1


def save_composition_result(
    *,
    group_id=None,
    mode=None,
    operation_type=None,
    user_instruction=None,
    params=None,
    prompt=None,
    model_name=None,
    sources=None,
    source_image_path=None,
    image_bytes=None,
    pil_image=None,
    composition_id=None,
    parent_composition_id=None,
    output_dir=None,
):
    """统一保存 AI 合成结果并登记至 media（is_generated=1）。

    兼容第 5 周已创建的 ``composition_id``（幂等接管保存，不覆盖未显式传入的原任务字段）
    以及第 4/5 页直接新建保存。
    """
    init_database()
    target_dir = _resolve_generated_dir(output_dir)
    saved_path = None

    with closing(get_connection()) as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            existing_row = None
            if composition_id is not None:
                composition_id = int(composition_id)
                existing_row = conn.execute(
                    "SELECT * FROM ai_compositions WHERE composition_id = ?",
                    (composition_id,),
                ).fetchone()
                if existing_row is None:
                    raise ValueError(f"合成任务不存在（composition_id={composition_id}）")

                linked_media = conn.execute(
                    "SELECT id FROM media WHERE source_composition_id = ? AND is_generated = 1",
                    (composition_id,),
                ).fetchone()
                if existing_row["status"] == "completed" and linked_media is not None:
                    conn.execute("COMMIT")
                    detail = get_composition_detail(composition_id)
                    detail["already_saved"] = True
                    return detail

                existing_keys = set(existing_row.keys())
                eff_group_id = int(existing_row["group_id"])
                if mode is None:
                    eff_mode = existing_row["mode"]
                else:
                    if mode not in ("automatic", "manual"):
                        raise ValueError("合成模式必须是 automatic 或 manual")
                    eff_mode = mode

                stored_op = (
                    existing_row["operation_type"]
                    if "operation_type" in existing_keys and existing_row["operation_type"]
                    else "fusion"
                )
                eff_op = stored_op if operation_type is None else operation_type

                stored_instr = (
                    existing_row["user_instruction"]
                    if "user_instruction" in existing_keys and existing_row["user_instruction"] is not None
                    else ""
                )
                eff_instr = stored_instr if user_instruction is None else user_instruction

                eff_params = (
                    _parse_params_json(existing_row["params_json"] if "params_json" in existing_keys else "{}")
                    if params is None
                    else params
                )
                eff_prompt = existing_row["prompt"] if prompt is None else prompt
                eff_model = existing_row["model_name"] if model_name is None else model_name
                eff_version = int(existing_row["version_no"] or 1)
                eff_parent = existing_row["parent_composition_id"]
            else:
                if group_id is None:
                    raise ValueError("新建保存时必须提供 group_id")
                eff_group_id = int(group_id)
                if conn.execute(
                    "SELECT 1 FROM photo_groups WHERE group_id = ?", (eff_group_id,)
                ).fetchone() is None:
                    raise ValueError(f"照片组不存在（group_id={eff_group_id}）")
                eff_mode = "automatic" if mode is None else mode
                if eff_mode not in ("automatic", "manual"):
                    raise ValueError("合成模式必须是 automatic 或 manual")
                eff_op = "fusion" if operation_type is None else operation_type
                eff_instr = "" if user_instruction is None else user_instruction
                eff_params = {} if params is None else dict(params)
                eff_prompt = prompt
                eff_model = model_name
                eff_parent = int(parent_composition_id) if parent_composition_id is not None else None
                if eff_parent is not None:
                    parent_row = conn.execute(
                        "SELECT * FROM ai_compositions WHERE composition_id = ?",
                        (eff_parent,),
                    ).fetchone()
                    if parent_row is None:
                        raise ValueError(f"父版本任务不存在（composition_id={eff_parent}）")
                    conflict = conn.execute(
                        """
                        SELECT composition_id FROM ai_compositions
                        WHERE parent_composition_id = ? AND status != 'failed'
                        """,
                        (eff_parent,),
                    ).fetchone()
                    if conflict is not None:
                        raise VersionConflictError(
                            f"版本 #{eff_parent} 已有后续版本（#{conflict['composition_id']}），请基于最新版本继续"
                        )
                    eff_version = _next_chain_version(conn, eff_parent)
                    eff_group_id = int(parent_row["group_id"])
                else:
                    eff_version = 1

            normalized_sources = _normalize_sources(conn, sources) if sources is not None else []
            protected_paths = [item[3] for item in normalized_sources]
            if existing_row is not None:
                existing_sources = conn.execute(
                    """
                    SELECT m.file_path FROM composition_sources cs
                    JOIN media m ON m.id = cs.media_id
                    WHERE cs.composition_id = ?
                    """,
                    (composition_id,),
                ).fetchall()
                protected_paths.extend(row["file_path"] for row in existing_sources)

            tag = f"c{composition_id}" if composition_id is not None else "new"
            saved_path, width, height, file_size = _validate_and_write_output(
                target_dir,
                eff_group_id,
                tag,
                eff_version,
                source_image_path=source_image_path,
                image_bytes=image_bytes,
                pil_image=pil_image,
                protected_paths=protected_paths,
            )

            params_text = _dump_params_json(eff_params)
            if existing_row is None:
                cur = conn.execute(
                    """
                    INSERT INTO ai_compositions (
                        group_id, mode, status, output_path, prompt, model_name,
                        error_message, version_no, parent_composition_id,
                        operation_type, user_instruction, params_json
                    )
                    VALUES (?, ?, 'completed', ?, ?, ?, NULL, ?, ?, ?, ?, ?)
                    """,
                    (
                        eff_group_id,
                        eff_mode,
                        str(saved_path),
                        eff_prompt,
                        eff_model,
                        eff_version,
                        eff_parent,
                        eff_op,
                        eff_instr,
                        params_text,
                    ),
                )
                comp_id = int(cur.lastrowid)
            else:
                comp_id = composition_id
                conn.execute(
                    """
                    UPDATE ai_compositions
                    SET status = 'completed',
                        output_path = ?,
                        prompt = ?,
                        model_name = ?,
                        operation_type = ?,
                        user_instruction = ?,
                        params_json = ?,
                        error_message = NULL
                    WHERE composition_id = ?
                    """,
                    (str(saved_path), eff_prompt, eff_model, eff_op, eff_instr, params_text, comp_id),
                )

            if normalized_sources:
                existing_cnt = conn.execute(
                    "SELECT COUNT(*) FROM composition_sources WHERE composition_id = ?",
                    (comp_id,),
                ).fetchone()[0]
                if existing_cnt == 0 or existing_row is not None:
                    if existing_cnt > 0:
                        conn.execute(
                            "DELETE FROM composition_sources WHERE composition_id = ?",
                            (comp_id,),
                        )
                    conn.executemany(
                        """
                        INSERT INTO composition_sources (composition_id, media_id, feature_type, is_selected)
                        VALUES (?, ?, ?, ?)
                        """,
                        [(comp_id, mid, ftype, int(sel)) for mid, ftype, sel, _ in normalized_sources],
                    )

            conn.execute(
                """
                INSERT INTO media (
                    file_path, file_name, file_type, file_size,
                    width, height, is_generated, source_composition_id
                )
                VALUES (?, ?, 'image', ?, ?, ?, 1, ?)
                """,
                (str(saved_path), saved_path.name, file_size, width, height, comp_id),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            if saved_path is not None and saved_path.exists():
                saved_path.unlink(missing_ok=True)
            raise

    detail = get_composition_detail(comp_id)
    detail["already_saved"] = False
    return detail


def record_failed_composition(
    *,
    group_id=None,
    mode="automatic",
    operation_type="fusion",
    user_instruction="",
    params=None,
    prompt=None,
    model_name=None,
    sources=None,
    error_message="合成执行失败",
    composition_id=None,
    parent_composition_id=None,
    version_no=1,
):
    """安全记录失败的合成任务（保留来源快照，绝不把已完成且已登记 media 的任务回退为失败）。"""
    init_database()
    with closing(get_connection()) as conn, conn:
        normalized_sources = _normalize_sources(conn, sources) if sources else []
        if composition_id is not None:
            comp_id = int(composition_id)
            row = conn.execute(
                "SELECT composition_id, status FROM ai_compositions WHERE composition_id = ?",
                (comp_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"合成任务不存在（composition_id={comp_id}）")
            linked = conn.execute(
                "SELECT 1 FROM media WHERE source_composition_id = ? AND is_generated = 1",
                (comp_id,),
            ).fetchone()
            if row["status"] == "completed" and linked is not None:
                # 已经完成并持久化，绝不因迟到异常回退为失败
                return get_composition_detail(comp_id)

            conn.execute(
                """
                UPDATE ai_compositions
                SET status = 'failed', output_path = NULL, error_message = ?
                WHERE composition_id = ?
                """,
                (str(error_message), comp_id),
            )
        else:
            if group_id is None:
                raise ValueError("记录失败任务时必须提供 group_id")
            if mode not in ("automatic", "manual"):
                raise ValueError("合成模式必须是 automatic 或 manual")
            cur = conn.execute(
                """
                INSERT INTO ai_compositions (
                    group_id, mode, status, output_path, prompt, model_name,
                    error_message, version_no, parent_composition_id,
                    operation_type, user_instruction, params_json
                )
                VALUES (?, ?, 'failed', NULL, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(group_id),
                    mode,
                    prompt,
                    model_name,
                    str(error_message),
                    int(version_no),
                    parent_composition_id,
                    operation_type or "fusion",
                    user_instruction or "",
                    _dump_params_json(params),
                ),
            )
            comp_id = int(cur.lastrowid)

        if normalized_sources:
            existing_cnt = conn.execute(
                "SELECT COUNT(*) FROM composition_sources WHERE composition_id = ?",
                (comp_id,),
            ).fetchone()[0]
            if existing_cnt == 0:
                conn.executemany(
                    """
                    INSERT INTO composition_sources (composition_id, media_id, feature_type, is_selected)
                    VALUES (?, ?, ?, ?)
                    """,
                    [(comp_id, mid, ftype, int(sel)) for mid, ftype, sel, _ in normalized_sources],
                )
    return get_composition_detail(comp_id)


def preview_regeneration(
    parent_composition_id,
    *,
    mode=None,
    operation_type=None,
    user_instruction=None,
    params=None,
    prompt=None,
    model_name=None,
    sources=None,
    engine_fn=None,
):
    """基于已完成版本试算新参数预览图，不写入数据库也不向正式输出目录落盘。"""
    init_database()
    parent_composition_id = int(parent_composition_id)
    callable_engine = engine_fn if engine_fn is not None else execute_week5_task

    with closing(get_connection()) as conn:
        parent_row = conn.execute(
            "SELECT * FROM ai_compositions WHERE composition_id = ?",
            (parent_composition_id,),
        ).fetchone()
        if parent_row is None:
            raise ValueError(f"父版本记录不存在（composition_id={parent_composition_id}）")
        if parent_row["status"] != "completed":
            raise VersionConflictError("只能基于已完成的合成版本预览新参数")

        parent_keys = set(parent_row.keys())
        eff_mode = mode if mode is not None else parent_row["mode"]
        if eff_mode not in ("automatic", "manual"):
            raise ValueError("合成模式必须是 automatic 或 manual")
        eff_op = (
            operation_type
            if operation_type is not None
            else (parent_row["operation_type"] if "operation_type" in parent_keys and parent_row["operation_type"] else "fusion")
        )
        eff_instr = (
            user_instruction
            if user_instruction is not None
            else (parent_row["user_instruction"] if "user_instruction" in parent_keys and parent_row["user_instruction"] else "")
        )
        base_params = _parse_params_json(parent_row["params_json"] if "params_json" in parent_keys else "{}")
        eff_params = copy.deepcopy(base_params)
        if params:
            eff_params.update(params)
        eff_params = normalize_execution_params(eff_op, eff_params)

        eff_prompt = parent_row["prompt"] if prompt is None else prompt
        eff_model = parent_row["model_name"] if model_name is None else model_name

        if sources is not None:
            normalized_sources = _normalize_sources(conn, sources)
        else:
            parent_sources = conn.execute(
                """
                SELECT cs.media_id, cs.feature_type, cs.is_selected, m.file_path
                FROM composition_sources cs
                LEFT JOIN media m ON m.id = cs.media_id
                WHERE cs.composition_id = ?
                ORDER BY cs.id ASC
                """,
                (parent_composition_id,),
            ).fetchall()
            normalized_sources = [
                (r["media_id"], r["feature_type"], bool(r["is_selected"]), r["file_path"])
                for r in parent_sources
            ]

    if engine_fn is None:
        from modules.week5_adapter import resolve_and_validate_sources
        resolve_and_validate_sources(
            [
                {"media_id": mid, "feature_type": ftype, "is_selected": sel}
                for mid, ftype, sel, _ in normalized_sources
            ]
        )
        caps = get_capabilities_status()
        if eff_op in ("recolor", "region_edit") and not caps["region_segmentation"]["available"]:
            raise EngineNotReadyError(caps["region_segmentation"]["detail"])
        if eff_op in ("generative_redraw", "generative_variant") and not caps["generative_redraw"]["available"]:
            raise EngineNotReadyError(caps["generative_redraw"]["detail"])

    with tempfile.TemporaryDirectory(prefix="mo_regen_preview_") as tmp_dir:
        tmp_path = Path(tmp_dir) / f"preview_{uuid.uuid4().hex[:8]}.png"
        request_payload = {
            "composition_id": parent_composition_id,
            "group_id": int(parent_row["group_id"]),
            "mode": eff_mode,
            "operation_type": eff_op,
            "user_instruction": eff_instr,
            "params": eff_params,
            "prompt": eff_prompt,
            "model_name": eff_model,
            "sources": [
                {"media_id": mid, "feature_type": ftype, "is_selected": sel, "file_path": fpath}
                for mid, ftype, sel, fpath in normalized_sources
            ],
            "output_path": str(tmp_path),
        }

        try:
            result = callable_engine(request_payload)
            out_bytes = None
            out_pil = None
            out_path = None
            final_prompt = eff_prompt
            final_model = eff_model
            final_params = eff_params

            if isinstance(result, (str, Path)):
                out_path = str(result)
            elif isinstance(result, (bytes, bytearray)):
                out_bytes = bytes(result)
            elif isinstance(result, Image.Image):
                out_pil = result
            elif isinstance(result, dict):
                if result.get("status") == "failed":
                    raise RuntimeError(result.get("error_message") or "合成引擎返回失败状态")
                if result.get("image_bytes") is not None:
                    out_bytes = bytes(result["image_bytes"])
                elif result.get("image") is not None and isinstance(result["image"], Image.Image):
                    out_pil = result["image"]
                elif result.get("output_path"):
                    out_path = str(result["output_path"])
                if result.get("prompt") is not None:
                    final_prompt = result["prompt"]
                if result.get("model_name") is not None:
                    final_model = result["model_name"]
                if result.get("params") is not None:
                    final_params = result["params"]

            if out_bytes is None and out_pil is not None:
                buf = io.BytesIO()
                out_pil.convert("RGB").save(buf, format="PNG")
                out_bytes = buf.getvalue()
            elif out_bytes is None and out_path:
                out_bytes = Path(out_path).read_bytes()

            if not out_bytes:
                raise RuntimeError("预览生成未返回有效图像数据")

            # 验证图像可正常解码
            with Image.open(io.BytesIO(out_bytes)) as img_check:
                img_check.load()

            return {
                "ok": True,
                "parent_composition_id": parent_composition_id,
                "mode": eff_mode,
                "operation_type": eff_op,
                "user_instruction": eff_instr,
                "prompt": final_prompt,
                "model_name": final_model,
                "params": final_params,
                "image_bytes": out_bytes,
            }
        except AdapterNotReadyError as exc:
            raise EngineNotReadyError(str(exc)) from exc
        except (EngineNotReadyError, SourceUnavailableError, ValueError, VersionConflictError):
            raise
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


def regenerate_composition(
    parent_composition_id,
    *,
    mode=None,
    operation_type=None,
    user_instruction=None,
    params=None,
    prompt=None,
    model_name=None,
    sources=None,
    engine_fn=None,
    output_dir=None,
):
    """基于已完成版本在线性版本链上重新生成新版本。

    默认调用第 5 周真实引擎适配层 ``execute_week5_task``；测试可注入 ``engine_fn``。
    """
    init_database()
    parent_composition_id = int(parent_composition_id)
    callable_engine = engine_fn if engine_fn is not None else execute_week5_task
    target_dir = _resolve_generated_dir(output_dir)

    with closing(get_connection()) as conn:
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            parent_row = conn.execute(
                "SELECT * FROM ai_compositions WHERE composition_id = ?",
                (parent_composition_id,),
            ).fetchone()
            if parent_row is None:
                raise ValueError(f"父版本记录不存在（composition_id={parent_composition_id}）")
            if parent_row["status"] != "completed":
                raise VersionConflictError("只能基于已完成的合成版本重新生成")

            existing_child = conn.execute(
                """
                SELECT composition_id, status FROM ai_compositions
                WHERE parent_composition_id = ? AND status != 'failed'
                """,
                (parent_composition_id,),
            ).fetchone()
            if existing_child is not None:
                raise VersionConflictError(
                    f"版本 v{parent_row['version_no']} 已有后续版本（#{existing_child['composition_id']}），请基于最新版本继续"
                )

            parent_keys = set(parent_row.keys())
            eff_mode = mode if mode is not None else parent_row["mode"]
            if eff_mode not in ("automatic", "manual"):
                raise ValueError("合成模式必须是 automatic 或 manual")
            eff_op = (
                operation_type
                if operation_type is not None
                else (parent_row["operation_type"] if "operation_type" in parent_keys and parent_row["operation_type"] else "fusion")
            )
            eff_instr = (
                user_instruction
                if user_instruction is not None
                else (parent_row["user_instruction"] if "user_instruction" in parent_keys and parent_row["user_instruction"] else "")
            )
            base_params = _parse_params_json(parent_row["params_json"] if "params_json" in parent_keys else "{}")
            eff_params = copy.deepcopy(base_params)
            if params:
                eff_params.update(params)
            eff_params = normalize_execution_params(eff_op, eff_params)

            eff_prompt = parent_row["prompt"] if prompt is None else prompt
            eff_model = parent_row["model_name"] if model_name is None else model_name
            next_version = _next_chain_version(conn, parent_composition_id)

            if sources is not None:
                normalized_sources = _normalize_sources(conn, sources)
            else:
                parent_sources = conn.execute(
                    """
                    SELECT cs.media_id, cs.feature_type, cs.is_selected, m.file_path
                    FROM composition_sources cs
                    LEFT JOIN media m ON m.id = cs.media_id
                    WHERE cs.composition_id = ?
                    ORDER BY cs.id ASC
                    """,
                    (parent_composition_id,),
                ).fetchall()
                normalized_sources = [
                    (r["media_id"], r["feature_type"], bool(r["is_selected"]), r["file_path"])
                    for r in parent_sources
                ]

            # 若走默认真实第 5 周引擎，提前核查来源有效性与可选能力就绪状态，失败不污染任务链
            if engine_fn is None:
                from modules.week5_adapter import resolve_and_validate_sources
                resolve_and_validate_sources(
                    [
                        {"media_id": mid, "feature_type": ftype, "is_selected": sel}
                        for mid, ftype, sel, _ in normalized_sources
                    ]
                )
                caps = get_capabilities_status()
                if eff_op in ("recolor", "region_edit") and not caps["region_segmentation"]["available"]:
                    raise EngineNotReadyError(caps["region_segmentation"]["detail"])
                if eff_op in ("generative_redraw", "generative_variant") and not caps["generative_redraw"]["available"]:
                    raise EngineNotReadyError(caps["generative_redraw"]["detail"])

            cur = conn.execute(
                """
                INSERT INTO ai_compositions (
                    group_id, mode, status, output_path, prompt, model_name,
                    error_message, version_no, parent_composition_id,
                    operation_type, user_instruction, params_json
                )
                VALUES (?, ?, 'processing', NULL, ?, ?, NULL, ?, ?, ?, ?, ?)
                """,
                (
                    parent_row["group_id"],
                    eff_mode,
                    eff_prompt,
                    eff_model,
                    next_version,
                    parent_composition_id,
                    eff_op,
                    eff_instr,
                    _dump_params_json(eff_params),
                ),
            )
            new_comp_id = int(cur.lastrowid)

            if normalized_sources:
                conn.executemany(
                    """
                    INSERT INTO composition_sources (composition_id, media_id, feature_type, is_selected)
                    VALUES (?, ?, ?, ?)
                    """,
                    [(new_comp_id, mid, ftype, int(sel)) for mid, ftype, sel, _ in normalized_sources],
                )
            conn.execute("COMMIT")
        except sqlite3.IntegrityError as exc:
            conn.execute("ROLLBACK")
            raise VersionConflictError("检测到同一父版本的并发重生成请求，已阻止冲突写入") from exc
        except Exception:
            conn.execute("ROLLBACK")
            raise

    intended_path = target_dir / f"engine_tmp_c{new_comp_id}_v{next_version}_{uuid.uuid4().hex[:8]}.png"
    request_payload = {
        "composition_id": new_comp_id,
        "group_id": int(parent_row["group_id"]),
        "mode": eff_mode,
        "operation_type": eff_op,
        "user_instruction": eff_instr,
        "params": eff_params,
        "prompt": eff_prompt,
        "model_name": eff_model,
        "sources": [
            {"media_id": mid, "feature_type": ftype, "is_selected": sel, "file_path": fpath}
            for mid, ftype, sel, fpath in normalized_sources
        ],
        "output_path": str(intended_path),
    }

    persisted = False
    saved_detail = None
    try:
        result = callable_engine(request_payload)
        out_path = None
        out_bytes = None
        out_pil = None
        final_prompt = eff_prompt
        final_model = eff_model
        final_params = eff_params

        if isinstance(result, (str, Path)):
            out_path = str(result)
        elif isinstance(result, (bytes, bytearray)):
            out_bytes = bytes(result)
        elif isinstance(result, Image.Image):
            out_pil = result
        elif isinstance(result, dict):
            if result.get("status") == "failed":
                raise RuntimeError(result.get("error_message") or "合成引擎返回失败状态")
            if result.get("image_bytes") is not None:
                out_bytes = result["image_bytes"]
            elif result.get("image") is not None and isinstance(result["image"], Image.Image):
                out_pil = result["image"]
            elif result.get("output_path"):
                out_path = str(result["output_path"])
            if result.get("prompt") is not None:
                final_prompt = result["prompt"]
            if result.get("model_name") is not None:
                final_model = result["model_name"]
            if result.get("params") is not None:
                final_params = result["params"]
        else:
            raise ValueError("合成引擎返回值格式不受支持")

        saved_detail = save_composition_result(
            composition_id=new_comp_id,
            operation_type=eff_op,
            user_instruction=eff_instr,
            params=final_params,
            prompt=final_prompt,
            model_name=final_model,
            source_image_path=out_path,
            image_bytes=out_bytes,
            pil_image=out_pil,
            output_dir=target_dir,
        )
        persisted = True
        return {"ok": True, "composition": saved_detail, "error": None}
    except AdapterNotReadyError as exc:
        if not persisted:
            record_failed_composition(composition_id=new_comp_id, error_message=str(exc))
        raise EngineNotReadyError(str(exc)) from exc
    except Exception as exc:
        if persisted:
            # 已持久化完成，绝不因迟到异常回退成失败
            return {"ok": True, "composition": saved_detail, "error": None}
        failed_detail = record_failed_composition(
            composition_id=new_comp_id,
            error_message=str(exc),
        )
        return {"ok": False, "composition": failed_detail, "error": str(exc)}
    finally:
        if intended_path.exists():
            intended_path.unlink(missing_ok=True)


def list_compositions(group_id=None, status=None):
    """查询 AI 合成结果列表（按生成顺序倒序）。"""
    init_database()
    clauses, params = ["1=1"], []
    if group_id is not None:
        clauses.append("group_id = ?")
        params.append(int(group_id))
    if status:
        clauses.append("status = ?")
        params.append(status)

    with closing(get_connection()) as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM ai_compositions
            WHERE {" AND ".join(clauses)}
            ORDER BY composition_id DESC
            """,
            params,
        ).fetchall()
        return [_hydrate_composition_row(conn, row) for row in rows]


def get_composition_detail(composition_id):
    """查询单个合成结果的完整详情与来源照片列表。"""
    init_database()
    with closing(get_connection()) as conn:
        row = conn.execute(
            "SELECT * FROM ai_compositions WHERE composition_id = ?",
            (int(composition_id),),
        ).fetchone()
        if row is None:
            return None
        return _hydrate_composition_row(conn, row)


def get_version_chain(composition_id):
    """返回指定版本所在的整条版本链（按版本号升序，含失败尝试）。"""
    init_database()
    with closing(get_connection()) as conn:
        rows = conn.execute("SELECT * FROM ai_compositions ORDER BY composition_id ASC").fetchall()
        by_id = {int(r["composition_id"]): r for r in rows}
        target_id = int(composition_id)
        if target_id not in by_id:
            return []

        root_id = target_id
        visited = set()
        while root_id not in visited:
            visited.add(root_id)
            parent_id = by_id[root_id]["parent_composition_id"]
            if parent_id is None or int(parent_id) not in by_id:
                break
            root_id = int(parent_id)

        children_map = {}
        for cid, row in by_id.items():
            pid = row["parent_composition_id"]
            if pid is not None:
                children_map.setdefault(int(pid), []).append(cid)

        chain_ids = []
        queue = [root_id]
        seen = set()
        while queue:
            cur = queue.pop(0)
            if cur in seen:
                continue
            seen.add(cur)
            chain_ids.append(cur)
            queue.extend(sorted(children_map.get(cur, [])))

        chain = [_hydrate_composition_row(conn, by_id[cid]) for cid in chain_ids]
        chain.sort(key=lambda item: (item["version_no"], item["composition_id"]))
        return chain


def get_latest_completed_in_chain(composition_id):
    """获取所在版本链中最新的已完成版本。"""
    chain = get_version_chain(composition_id)
    completed = [item for item in chain if item["status"] == "completed"]
    return completed[-1] if completed else None


def compare_versions(composition_id_a, composition_id_b):
    """对照两个合成版本的参数、执行指标、输出文件及来源照片差异。"""
    comp_a = get_composition_detail(composition_id_a)
    comp_b = get_composition_detail(composition_id_b)
    if comp_a is None or comp_b is None:
        raise ValueError("待对照的合成版本不存在")

    map_a = {(s["media_id"], s["feature_type"]): s for s in comp_a["sources"]}
    map_b = {(s["media_id"], s["feature_type"]): s for s in comp_b["sources"]}

    keys_a = set(map_a)
    keys_b = set(map_b)

    params_a = comp_a.get("params") or {}
    params_b = comp_b.get("params") or {}
    compare_keys = (
        "blend_mode", "resolved_blend_mode", "mouth_strength", "eye_strength",
        "expression_strength", "lighting_strength", "feather", "color_strength",
        "warp_strength", "auto_fix",
        "hair_strength", "clothes_strength", "background_mode", "blur_strength",
        "tone", "tone_strength", "region", "guidance", "ip_scale", "strength", "grow",
        "engine", "seed", "steps", "candidate_index",
    )
    param_diffs = {}
    for key in compare_keys:
        va = params_a.get(key)
        vb = params_b.get(key)
        if va != vb:
            param_diffs[key] = (va, vb)

    return {
        "version_a": comp_a,
        "version_b": comp_b,
        "mode_changed": comp_a["mode"] != comp_b["mode"],
        "operation_changed": comp_a["operation_type"] != comp_b["operation_type"],
        "instruction_changed": comp_a["user_instruction"] != comp_b["user_instruction"],
        "prompt_changed": comp_a["prompt"] != comp_b["prompt"],
        "model_changed": comp_a["model_name"] != comp_b["model_name"],
        "param_diffs": param_diffs,
        "sources_added": [map_b[k] for k in sorted(keys_b - keys_a)],
        "sources_removed": [map_a[k] for k in sorted(keys_a - keys_b)],
        "sources_unchanged": [map_b[k] for k in sorted(keys_a & keys_b)],
        "trace_disclaimer": TRACE_DISCLAIMER,
    }
