"""第 5–6 周联合页面：本地 AI 合成（接入真实媒体库照片组、持久化上传批次与统一结果入库）。"""

from __future__ import annotations

import base64
import html
import io
import os
from pathlib import Path
import tempfile
import uuid

import cv2
from PIL import Image, ImageOps
import requests
import streamlit as st

from config import APP_NAME, DATA_DIR
from modules.ai_analyzer import analyze_group, suggest_roles
from modules.command_parser import need_llm, parse_command
from modules.composition_manager import save_composition_result
from modules.generative_edit import (
    ENGINE_NAME as GEN_ENGINE_NAME,
    describe_vision as gen_describe_vision,
    expand_mask as gen_expand_mask,
    is_available as generative_available,
    redraw as generative_redraw,
    redraw_variants as gen_redraw_variants,
)
from modules.group_composition import ENGINE_NAME, compose_group
from modules.llm_client import (
    API_URL as LLM_API_URL,
    DEFAULT_MODEL as LLM_DEFAULT_MODEL,
    LLMError,
    get_config as get_llm_config,
    is_configured,
    key_problem,
    parse_with_llm,
    rank_candidates,
)
from modules.local_blend import load_image
from modules.media_library import list_detected_groups, list_manual_groups
from modules.region_transfer import (
    TONE_PRESETS,
    apply_all as apply_region_edits,
    is_available as segment_model_available,
    recolor_from_sources,
    segment_masks,
)
from modules.week5_adapter import (
    compute_upload_batch_signature,
    ensure_manual_group_from_detected,
    get_capabilities_status,
    register_uploaded_batch,
    validate_group_media_items,
)
from ui.components import (
    CARD_BG,
    CARD_BORDER,
    GLASS_BLUR,
    HIGHLIGHT_BG,
    PRIMARY,
    RADIUS_CARD,
    SHADOW_CARD,
    SURFACE_PANEL,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    apply_workbench_chrome,
    empty_state_card,
    encode_card_thumb_uri,
    inject_key_css,
    panel_card_css,
    page_header,
    render_media_thumb_card,
    render_workflow_stepper,
    section_label,
    semantic_badge_html,
    soft_expander_css,
    soft_secondary_buttons_css,
)

# ==========================
# 页面底座与顶部 5 步流程条
# ==========================

apply_workbench_chrome("本地 AI 合成", ":material/auto_awesome:", active_page="ai")
page_header(
    "",
    "本地 AI 合成",
    "选择 2–8 张同一场景的照片，调整表情、光线或局部造型。满意后保存预览为作品。",
)
render_workflow_stepper(4)

_P4_CARD_KEYS = [
    "p4_status_card",
    "p4_source_card",
    "p4_analysis_card",
    "p4_quick_input_card",
    "p4_quick_preview_card",
    "p4_fusion_input_card",
    "p4_fusion_preview_card",
    "p4_region_input_card",
    "p4_region_preview_card",
    "p4_gen_card",
]

inject_key_css(
    panel_card_css(_P4_CARD_KEYS)
    + f"""
    .st-key-p4_source_card button,
    .st-key-p4_quick_input_card button,
    .st-key-p4_quick_preview_card button,
    .st-key-p4_fusion_input_card button,
    .st-key-p4_fusion_preview_card button,
    .st-key-p4_region_input_card button,
    .st-key-p4_region_preview_card button,
    .st-key-p4_gen_card button {{
        white-space: nowrap;
    }}
    .st-key-p4_deepseek_card {{
        background: rgba(248, 253, 250, 0.92) !important;
        border: 1px solid rgba(22, 163, 74, 0.20) !important;
        border-radius: 10px !important;
        box-shadow: 0 4px 14px -6px rgba(82, 62, 46, 0.08) !important;
        margin: 4px 0 8px !important;
    }}
    .st-key-p4_quick_builder_box {{
        background: rgba(244, 251, 247, 0.82) !important;
        border: 1px solid rgba(22, 163, 74, 0.14) !important;
        border-radius: 8px !important;
        padding: 10px 12px 8px !important;
        margin: 2px 0 4px !important;
    }}
    .st-key-p4_quick_builder_box button {{
        min-height: 34px !important;
        padding: 0 10px !important;
        font-size: 12.5px !important;
        border-radius: 8px !important;
    }}
    .st-key-p4_inspiration_box button {{
        min-height: 34px !important;
        padding: 0 12px !important;
        font-size: 12.5px !important;
        font-weight: 500 !important;
        border-radius: 8px !important;
        background: rgba(255, 255, 255, 0.94) !important;
        border: 1px solid rgba(22, 163, 74, 0.22) !important;
        color: {TEXT_PRIMARY} !important;
        box-shadow: 0 2px 6px -4px rgba(82, 62, 46, 0.12) !important;
        transition: all 0.16s ease !important;
    }}
    .st-key-p4_inspiration_box button:hover {{
        background: rgba(22, 163, 74, 0.10) !important;
        border-color: rgba(22, 163, 74, 0.48) !important;
        color: #41624A !important;
    }}
    """
    + soft_secondary_buttons_css(_P4_CARD_KEYS + ["p4_deepseek_card", "p4_quick_builder_box"])
    + soft_expander_css(["p4_status_card", "p4_source_card", "p4_deepseek_card"])
)


def _mask_api_key(key: str) -> str:
    """将 API Key 脱敏为 sk-xxxx••••••••xxxx 形式，避免明文暴露。"""
    clean = (key or "").strip()
    if not clean:
        return ""
    if len(clean) >= 12:
        return f"{clean[:6]}{'•' * 14}{clean[-4:]}"
    if len(clean) > 4:
        return f"{clean[:2]}{'•' * 8}{clean[-2:]}"
    return "•" * len(clean)


def _update_local_dotenv(updates: dict[str, str | None]) -> None:
    """在用户数据目录 .env 中同步写入或移除指定键值，不触碰后端逻辑。"""
    env_path = DATA_DIR / ".env"
    existing_lines: list[str] = []
    if env_path.exists():
        try:
            existing_lines = env_path.read_text(encoding="utf-8").splitlines()
        except OSError:
            existing_lines = []

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k in remaining:
                val = remaining.pop(k)
                if val:
                    new_lines.append(f"{k}={val}")
                continue
        new_lines.append(line)

    for k, val in remaining.items():
        if val:
            new_lines.append(f"{k}={val}")

    try:
        env_path.parent.mkdir(parents=True, exist_ok=True)
        content = "\n".join(new_lines).rstrip() + ("\n" if new_lines else "")
        env_path.write_text(content, encoding="utf-8")
    except OSError:
        pass


_PREFERRED_DS_MODEL = "deepseek-flash"
_FALLBACK_DS_MODELS = ["deepseek-flash", "deepseek-v4-pro"]


def _fetch_deepseek_models(api_key: str) -> tuple[list[str], str]:
    """调用 DeepSeek /models 接口自动拉取可用模型列表，失败时优雅回退默认列表。"""
    fallback = list(_FALLBACK_DS_MODELS)
    key = (api_key or "").strip()
    if not key:
        return fallback, ""
    models_url = LLM_API_URL.split("/chat/completions")[0].rstrip("/") + "/models"
    try:
        resp = requests.get(
            models_url,
            headers={"Authorization": f"Bearer {key}"},
            timeout=8,
        )
        if resp.status_code != 200:
            return fallback, f"自动获取模型列表失败（HTTP {resp.status_code}），已回退默认模型列表。"
        data = resp.json().get("data") or []
        ids: list[str] = []
        for item in data:
            mid = str(item.get("id", "")).strip() if isinstance(item, dict) else ""
            if mid and mid not in ids:
                ids.append(mid)
        if not ids:
            return fallback, "接口未返回模型列表，已回退默认模型列表。"
        if _PREFERRED_DS_MODEL in ids:
            ids.remove(_PREFERRED_DS_MODEL)
            ids.insert(0, _PREFERRED_DS_MODEL)
        return ids, f"已自动获取 {len(ids)} 个可用模型。"
    except requests.RequestException:
        return fallback, "网络暂时不可达，未能拉取模型列表，已回退默认模型列表。"
    except Exception:
        return fallback, "模型列表解析异常，已回退默认模型列表。"


def _set_deepseek_model(model_name: str) -> None:
    """即时切换 DeepSeek 模型并同步写入环境变量与本地 .env。"""
    clean = (model_name or "").strip() or _PREFERRED_DS_MODEL
    os.environ["DEEPSEEK_MODEL"] = clean
    _update_local_dotenv({"DEEPSEEK_MODEL": clean})


def _save_deepseek_key(raw_key: str, raw_model: str = "") -> tuple[bool, str]:
    """校验并保存 DeepSeek API Key，并自动拉取可用模型列表。"""
    key = (raw_key or "").strip()
    if not key:
        return False, "请输入有效的 DeepSeek API 密钥。"
    if any("\u4e00" <= ch <= "\u9fff" for ch in key) or "your" in key.lower():
        return False, "密钥格式无效，请粘贴真实的 DeepSeek API Key（例如 sk-...）。"

    fetched_models, fetch_note = _fetch_deepseek_models(key)
    st.session_state["p4_ds_models"] = fetched_models
    st.session_state["p4_ds_models_for_key"] = _mask_api_key(key)

    preferred = (raw_model or "").strip()
    model = preferred if preferred else (fetched_models[0] if fetched_models else _PREFERRED_DS_MODEL)
    os.environ["DEEPSEEK_API_KEY"] = key
    os.environ["DEEPSEEK_MODEL"] = model
    _update_local_dotenv({"DEEPSEEK_API_KEY": key, "DEEPSEEK_MODEL": model})
    suffix = f"（{fetch_note}）" if fetch_note else ""
    return True, f"DeepSeek 密钥已保存并立即生效{suffix}"


def _clear_deepseek_key() -> None:
    """清除当前会话及用户数据目录 .env 中保存的 DeepSeek 密钥。"""
    os.environ.pop("DEEPSEEK_API_KEY", None)
    os.environ.pop("DEEPSEEK_MODEL", None)
    st.session_state.pop("p4_ds_models", None)
    st.session_state.pop("p4_ds_models_for_key", None)
    _update_local_dotenv({"DEEPSEEK_API_KEY": None, "DEEPSEEK_MODEL": None})
    # 若项目根目录仍有旧 .env，当前会话用占位值临时屏蔽，确保清除立即生效
    if is_configured():
        os.environ["DEEPSEEK_API_KEY"] = "your-cleared-key"


def _render_deepseek_config_card(parse_mode: str) -> None:
    """在「3. 快速合成」内渲染紧凑的 DeepSeek API 密钥直配与模型选择卡片。"""
    if parse_mode == "rule":
        return

    current_key, current_model = get_llm_config()
    configured = bool(current_key)
    editing = bool(st.session_state.get("p4_ds_editing", False))

    with st.container(border=True, key="p4_deepseek_card"):
        dot_color = "#56765D" if configured else "#B47B50"
        status_text = "已配置" if configured else "未配置"
        status_bg = "rgba(22, 163, 74, 0.12)" if configured else "rgba(217, 119, 6, 0.12)"

        if configured and not editing:
            masked_key = _mask_api_key(current_key)
            if st.session_state.get("p4_ds_models_for_key") != masked_key:
                fetched, _ = _fetch_deepseek_models(current_key)
                st.session_state["p4_ds_models"] = fetched
                st.session_state["p4_ds_models_for_key"] = masked_key

            model_options = list(st.session_state.get("p4_ds_models") or [LLM_DEFAULT_MODEL])
            if current_model and current_model not in model_options:
                model_options.insert(0, current_model)

            st.html(
                f'<div style="display:flex;align-items:center;justify-content:space-between;'
                f'gap:8px;flex-wrap:nowrap;padding:2px 0 4px">'
                f'<div style="display:inline-flex;align-items:center;gap:8px;min-width:0">'
                f'<span style="font-size:14.5px;font-weight:700;color:{TEXT_PRIMARY};white-space:nowrap">DeepSeek</span>'
                f'<span style="font-size:12px;color:{TEXT_SECONDARY};white-space:nowrap">deepseek official</span>'
                f'</div>'
                f'<span style="display:inline-flex;align-items:center;gap:5px;font-size:11.5px;'
                f'font-weight:600;padding:2px 10px;border-radius:8px;background:{status_bg};'
                f'color:{dot_color};white-space:nowrap;flex-shrink:0">'
                f'<span style="width:6px;height:6px;border-radius:50%;background:{dot_color}"></span>'
                f'{status_text}</span></div>'
            )
            st.html(
                f'<div style="font-family:Consolas,monospace;font-size:13px;color:{TEXT_PRIMARY};'
                f'background:#FFFFFF;border:1px solid rgba(22,163,74,0.22);border-radius:8px;'
                f'padding:8px 12px;margin:2px 0 6px;letter-spacing:0.03em;overflow:hidden;text-overflow:ellipsis">'
                f'{html.escape(masked_key)}</div>'
            )

            def _on_model_change() -> None:
                chosen_m = str(st.session_state.get("p4_ds_model_select", _PREFERRED_DS_MODEL))
                _set_deepseek_model(chosen_m)
                st.session_state["p4_ds_feedback"] = ("success", f"已切换并保存当前模型：{chosen_m}")

            sel_col, ref_col = st.columns([2.4, 1.0], gap="small", vertical_alignment="bottom")
            with sel_col:
                st.selectbox(
                    "当前模型（已自动拉取，切换即刻生效）",
                    options=model_options,
                    index=model_options.index(current_model) if current_model in model_options else 0,
                    key="p4_ds_model_select",
                    on_change=_on_model_change,
                )
            with ref_col:
                if st.button("刷新模型", key="p4_ds_refresh_models_btn", width="stretch"):
                    fetched, note = _fetch_deepseek_models(current_key)
                    st.session_state["p4_ds_models"] = fetched
                    st.session_state["p4_ds_models_for_key"] = masked_key
                    st.session_state["p4_ds_feedback"] = ("info", note or "模型列表已更新。")
                    st.rerun()

            act_edit_col, act_clear_col = st.columns(2, gap="small")
            with act_edit_col:
                if st.button("修改密钥", key="p4_ds_edit_btn", width="stretch"):
                    st.session_state["p4_ds_editing"] = True
                    st.rerun()
            with act_clear_col:
                if st.button("清除密钥", key="p4_ds_clear_btn", width="stretch"):
                    _clear_deepseek_key()
                    st.session_state["p4_ds_editing"] = False
                    st.session_state["p4_ds_feedback"] = ("info", "已清除保存的 DeepSeek 密钥。")
                    st.rerun()
        else:
            st.html(
                f'<div style="display:flex;align-items:center;justify-content:space-between;'
                f'gap:8px;flex-wrap:nowrap;margin-bottom:2px">'
                f'<div style="display:inline-flex;align-items:center;gap:8px;min-width:0">'
                f'<span style="font-size:14.5px;font-weight:700;color:{TEXT_PRIMARY};white-space:nowrap">DeepSeek</span>'
                f'<span style="font-size:12px;color:{TEXT_SECONDARY};white-space:nowrap">deepseek official</span>'
                f'</div>'
                f'<span style="display:inline-flex;align-items:center;gap:5px;font-size:11.5px;'
                f'font-weight:600;padding:2px 10px;border-radius:8px;background:{status_bg};'
                f'color:{dot_color};white-space:nowrap;flex-shrink:0">'
                f'<span style="width:6px;height:6px;border-radius:50%;background:{dot_color}"></span>'
                f'{status_text}</span></div>'
                f'<div style="font-size:12px;color:{TEXT_SECONDARY};margin-bottom:4px">'
                f'填入 API 密钥保存后将自动拉取可用模型供切换，仅保存在本机用户目录，无需重启。</div>'
            )
            key_val = st.text_input(
                "API 密钥",
                type="password",
                key="p4_ds_key_input",
                placeholder="输入 DeepSeek API Key（例如 sk-...）",
            )
            with st.expander("自定义设置（可选）", expanded=False):
                st.text_input(
                    "API 地址（官方默认）",
                    value=LLM_API_URL,
                    disabled=True,
                    key="p4_ds_url_display",
                )
                manual_model = st.text_input(
                    "手动指定模型（留空则保存后自动获取）",
                    value="",
                    key="p4_ds_model_input",
                    placeholder=f"留空自动获取，默认 {_PREFERRED_DS_MODEL}",
                )

            if configured:
                btn_save_col, btn_cancel_col = st.columns(2, gap="small")
                with btn_save_col:
                    if st.button("保存并获取模型", key="p4_ds_save_btn", width="stretch"):
                        ok, msg = _save_deepseek_key(key_val, manual_model)
                        if ok:
                            st.session_state["p4_ds_editing"] = False
                            st.session_state["p4_ds_feedback"] = ("success", msg)
                            st.rerun()
                        else:
                            st.warning(msg)
                with btn_cancel_col:
                    if st.button("取消", key="p4_ds_cancel_btn", width="stretch"):
                        st.session_state["p4_ds_editing"] = False
                        st.rerun()
            else:
                if st.button("保存并获取模型", key="p4_ds_save_btn", width="stretch"):
                    ok, msg = _save_deepseek_key(key_val, manual_model)
                    if ok:
                        st.session_state["p4_ds_editing"] = False
                        st.session_state["p4_ds_feedback"] = ("success", msg)
                        st.rerun()
                    else:
                        st.warning(msg)

        fb = st.session_state.pop("p4_ds_feedback", None)
        if fb:
            kind, msg = fb
            if kind == "success":
                st.success(msg)
            else:
                st.info(msg)

# ==========================
# 环境能力分层状态卡片
# ==========================

caps = get_capabilities_status()
with st.container(border=True, key="p4_status_card"):
    cap_badges = [
        semantic_badge_html(
            "基础本地融合可用" if caps["basic_fusion"]["available"] else "基础融合不可用",
            "green" if caps["basic_fusion"]["available"] else "amber",
        ),
        semantic_badge_html(
            "人脸精确定位" if caps["face_landmarks"]["available"] else "基础人脸识别",
            "green" if caps["face_landmarks"]["available"] else "amber",
        ),
        semantic_badge_html(
            "区域分割可用" if caps["region_segmentation"]["available"] else "区域分割未就绪",
            "green" if caps["region_segmentation"]["available"] else "neutral",
        ),
        semantic_badge_html(
            "智能理解已启用" if caps["external_llm"]["available"] else "纯本地离线模式",
            "slate" if caps["external_llm"]["available"] else "neutral",
        ),
    ]
    st.html(
        f'<div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;'
        f'gap:8px;margin-bottom:6px">'
        f'<div style="font-size:13px;font-weight:600;color:{TEXT_PRIMARY}">本地合成引擎就绪状态</div>'
        f'<div style="display:flex;flex-wrap:wrap;gap:6px">{"".join(cap_badges)}</div></div>'
        f'<div style="font-size:12px;color:{TEXT_SECONDARY};line-height:1.5">'
        f'操作流：选择/上传照片组 → 查看分析 → 快速合成 / 精细融合 / 局部编辑 → 满意后「正式保存到合成结果库」→ 前往「选片导出」管理版本。</div>'
    )
    with st.expander("查看本地引擎能力说明", expanded=False):
        st.write(
            f"- **基础本地融合：** {'已就绪（离线本地运行）' if caps['basic_fusion']['available'] else '暂不可用'}"
        )
        st.write(
            f"- **人像五官定位：** {'已就绪（高精度面部关键点）' if caps['face_landmarks']['available'] else '基础定位模式'}"
        )
        st.write(
            f"- **智能区域分割（改色 / 换背景）：** {'已就绪' if caps['region_segmentation']['available'] else '暂未配置'}"
        )
        st.write(
            f"- **进阶生成式重绘（可选）：** {'已就绪' if caps['generative_redraw']['available'] else '尚未安装扩展环境（不影响日常融合与改色）'}"
        )
        st.write(
            f"- **云端语义理解（可选）：** {'已启用' if caps['external_llm']['available'] else '未配置（默认纯本地离线解析）'}"
        )


def _pil_to_png_bytes(pil_img: Image.Image) -> bytes:
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    return buf.getvalue()


def _bgr_to_pil(bgr_img) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(bgr_img, cv2.COLOR_BGR2RGB))


def _render_adaptive_preview_image(pil_img: Image.Image, caption: str = "") -> None:
    """使用自适应圆角画框展示合成预览图，保持清晰完整比例。"""
    im = pil_img.copy()
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (238, 242, 239))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        im = bg
    elif im.mode != "RGB":
        im = im.convert("RGB")
    im.thumbnail((1100, 1100), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90, optimize=True)
    uri = f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"
    cap_html = (
        f'<div style="font-size:12px;color:{TEXT_SECONDARY};margin-top:6px;text-align:center">'
        f'{html.escape(caption)}</div>'
        if caption
        else ""
    )
    st.html(
        f'<div style="width:100%;max-height:420px;border-radius:8px;overflow:hidden;'
        f'background:{SURFACE_PANEL};border:none;display:flex;'
        f'align-items:center;justify-content:center;margin-bottom:8px">'
        f'<img src="{uri}" alt="合成预览图" style="max-width:100%;max-height:420px;'
        f'width:auto;height:auto;object-fit:contain;display:block"/></div>{cap_html}'
    )


@st.cache_data(max_entries=256, show_spinner=False)
def _encode_contain_thumb_cached(resolved_path: str, file_size: int, mtime_ns: int, max_px: int = 560) -> str:
    del file_size, mtime_ns
    with Image.open(resolved_path) as img:
        im = ImageOps.exif_transpose(img)
        if im.mode in ("RGBA", "LA", "P"):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (244, 246, 243))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=86, optimize=True)
        return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"


def _render_source_group_thumb(item: dict, index: int) -> None:
    """保留原画幅比例展示源照片组缩略图，避免竖版人像上下裁切过紧。"""
    uri = None
    for candidate in (item.get("file_path"), item.get("thumbnail_path")):
        if candidate and Path(candidate).is_file():
            try:
                p = Path(candidate)
                st_info = p.stat()
                uri = _encode_contain_thumb_cached(
                    str(p.resolve()), st_info.st_size, st_info.st_mtime_ns, 560
                )
                break
            except Exception:
                continue
    safe_name = html.escape(f"{index + 1}. {item['file_name']}")
    safe_meta = html.escape(f"媒体 #{item['id']}")
    if uri:
        media_box = (
            f'<div style="width:100%;height:230px;border-radius:8px;overflow:hidden;'
            f'background:{SURFACE_PANEL};border:none;display:flex;align-items:center;'
            f'justify-content:center;padding:6px">'
            f'<img src="{uri}" alt="{safe_name}" '
            f'style="max-width:100%;max-height:100%;width:auto;height:auto;'
            f'object-fit:contain;border-radius:8px;display:block"/></div>'
        )
    else:
        media_box = (
            f'<div style="width:100%;height:230px;border-radius:8px;background:{SURFACE_PANEL};'
            f'display:flex;align-items:center;justify-content:center;color:{TEXT_SECONDARY};'
            f'font-size:12px">暂无预览</div>'
        )
    st.html(
        f'<div style="margin-bottom:8px">{media_box}'
        f'<div style="font-size:12.5px;font-weight:500;color:{TEXT_PRIMARY};margin-top:6px;'
        f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="{safe_name}">'
        f'{safe_name}</div>'
        f'<div style="font-size:11px;color:{TEXT_SECONDARY};margin-top:2px">{safe_meta}</div></div>'
    )


def _render_formal_save_box(
    preview: dict, *, button_key: str, save_label: str = "正式保存到合成结果库"
):
    """统一的预览确认与正式入库组件（区分预览与正式版本，重复点击幂等）。"""
    saved_map = st.session_state.setdefault("ai_saved_preview_map", {})
    preview_id = preview["preview_id"]
    existing_saved = saved_map.get(preview_id)

    if existing_saved:
        st.success(
            f"已正式保存：版本 v{existing_saved['version_no']} · 任务 #{existing_saved['composition_id']}"
            f"（媒体记录 #{existing_saved['media_id']}）。可前往左侧「选片导出」查看来源、版本对照与重新生成。"
        )
        return

    st.info("当前展示为**生成预览**（尚未写入正式合成结果库，不占用版本号）。")
    if st.button(save_label, type="primary", key=button_key, width="stretch"):
        try:
            detail = save_composition_result(
                group_id=preview["group_id"],
                mode=preview["mode"],
                operation_type=preview["operation_type"],
                user_instruction=preview.get("user_instruction", ""),
                params=preview.get("params") or {},
                prompt=preview.get("prompt"),
                model_name=preview.get("model_name"),
                sources=preview["sources"],
                image_bytes=preview["image_bytes"],
            )
            saved_map[preview_id] = {
                "composition_id": detail["composition_id"],
                "version_no": detail["version_no"],
                "media_id": detail["media_id"],
                "output_path": detail["output_path"],
            }
            st.session_state["ai_saved_preview_map"] = saved_map
            st.rerun()
        except Exception as exc:
            st.error(f"正式保存失败（未生成半成品记录）：{exc}")


# ==========================================
# 1. 提交照片组（媒体库照片组 / 持久化上传）
# ==========================================

active_group_id = None
active_group_name = ""
active_items = []

with st.container(border=True, key="p4_source_card"):
    section_label("1. 选择照片组", "从媒体库选择或上传 2–8 张照片")

    input_source = st.radio(
        "选择照片来源",
        ["从媒体库照片组选择", "上传本次照片组"],
        horizontal=True,
        key="ai_input_source_mode",
    )

    if input_source == "从媒体库照片组选择":
        manual_groups = list_manual_groups()
        detected_groups = list_detected_groups()
        library_choices = {}
        for g in manual_groups:
            library_choices[f"人工组 · {g['group_name']} 〔#{g['group_id']}〕"] = ("manual", g)
        for g in detected_groups:
            library_choices[f"候选组（需转换） · {g['kind']} #{g['group_id']}"] = ("detected", g)

        if not library_choices:
            empty_state_card(
                "媒体库中暂无照片组",
                "你可以切换到「上传本次照片组」，或先在「照片分组」创建照片组。",
            )
        else:
            selected_lib_label = st.selectbox(
                "选择照片组", list(library_choices), key="ai_library_group_select"
            )
            kind_tag, chosen_group = library_choices[selected_lib_label]

            if kind_tag == "detected":
                valid_cand, invalid_cand = validate_group_media_items(chosen_group["members"])
                st.warning(
                    f"当前选中的是第 3 周检测候选组（{chosen_group['kind']} #{chosen_group['group_id']}），"
                    "不能直接将其 ID 写入合成任务；点击下方按钮将有效照片显式转换为一条可合成人工组。"
                )
                if invalid_cand:
                    with st.expander(f"候选组中不可用于合成的文件（{len(invalid_cand)} 个）"):
                        for bad in invalid_cand:
                            st.caption(f"- {bad['file_name']}：{bad['reason']}")
                if st.button(
                    "将此候选组转为可合成人工组",
                    type="primary",
                    key=f"conv_cand_{chosen_group['kind']}_{chosen_group['group_id']}",
                ):
                    try:
                        new_gid = ensure_manual_group_from_detected(chosen_group)
                        st.success(f"已创建可合成人工组 #{new_gid}，请在上方下拉框中选择该人工组。")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
            else:
                valid_items, invalid_items = validate_group_media_items(chosen_group["members"])
                if invalid_items:
                    with st.expander(f"已自动跳过不可用于合成的成员（{len(invalid_items)} 个）"):
                        for bad in invalid_items:
                            st.caption(f"- {bad['file_name']}：{bad['reason']}")
                if len(valid_items) < 2:
                    st.warning("该人工组中有效的本地原始图片不足 2 张，请先补充有效图片或选择其他组。")
                elif len(valid_items) > 8:
                    st.info(
                        f"该组共有 {len(valid_items)} 张有效照片，单次合成最多使用 8 张，请勾选本次参与合成的照片："
                    )
                    item_by_id = {item["id"]: item for item in valid_items}
                    picked_ids = st.multiselect(
                        "选择 2–8 张照片",
                        list(item_by_id),
                        default=list(item_by_id)[:8],
                        format_func=lambda mid: f"{item_by_id[mid]['file_name']} 〔#{mid}〕",
                        max_selections=8,
                        key=f"ai_pick_members_{chosen_group['group_id']}",
                    )
                    if len(picked_ids) >= 2:
                        active_group_id = int(chosen_group["group_id"])
                        active_group_name = chosen_group["group_name"]
                        active_items = [item_by_id[mid] for mid in picked_ids]
                else:
                    active_group_id = int(chosen_group["group_id"])
                    active_group_name = chosen_group["group_name"]
                    active_items = valid_items
    else:
        uploads = st.file_uploader(
            "上传同一组照片（将存入独立批次目录并自动登记至媒体库，不覆盖历史记录）",
            type=["jpg", "jpeg", "png", "webp", "bmp"],
            accept_multiple_files=True,
            key="group_uploader",
        )
        if uploads:
            if len(uploads) > 8:
                st.info("单次最多使用前 8 张照片。")
                uploads = uploads[:8]
            if len(uploads) < 2:
                st.warning("请至少上传 2 张同一组照片。")
            else:
                sig = compute_upload_batch_signature(uploads)
                batch_cache = st.session_state.setdefault("uploaded_batch_registry", {})
                if sig not in batch_cache:
                    try:
                        batch_cache[sig] = register_uploaded_batch(uploads)
                        st.session_state["uploaded_batch_registry"] = batch_cache
                    except ValueError as exc:
                        st.error(str(exc))
                cached_batch = batch_cache.get(sig)
                if cached_batch:
                    active_group_id = int(cached_batch["group_id"])
                    active_group_name = cached_batch["group_name"]
                    active_items, invalid_up = validate_group_media_items(cached_batch["items"])
                    if invalid_up:
                        st.warning("部分已导入的上传文件当前缺失或损坏，请重新上传。")
                    if len(active_items) < 2:
                        active_group_id = None
                        active_items = []

    if active_group_id is not None and len(active_items) >= 2:
        st.html(
            f'<div style="display:flex;align-items:center;justify-content:space-between;'
            f'padding:9px 14px;border-radius:8px;background:{HIGHLIGHT_BG};border:none;'
            f'margin:6px 0 12px;font-size:13px;color:{TEXT_PRIMARY}">'
            f'<span>已就绪照片组：<b>{html.escape(str(active_group_name))}</b> 〔组 #{active_group_id}〕</span>'
            f'{semantic_badge_html(f"共 {len(active_items)} 张有效照片", "green")}</div>'
        )
        col_count = 4 if len(active_items) <= 4 else 4
        columns = st.columns(col_count, gap="medium")
        for index, item in enumerate(active_items):
            with columns[index % col_count]:
                _render_source_group_thumb(item, index)
    elif input_source == "上传本次照片组" and not st.session_state.get("group_uploader"):
        st.info("请上传至少 2 张同一组照片后开始融合，或切换到「从媒体库照片组选择」。")


if active_group_id is not None and len(active_items) >= 2:
    paths = [item["file_path"] for item in active_items]
    with st.spinner("正在本地分析照片亮度、色温与人脸区域……"):
        analyses = analyze_group(paths)
        suggestion = suggest_roles(analyses)

    with st.container(border=True, key="p4_analysis_card"):
        section_label("2. 照片分析结果", "查看照片的亮度、色温、清晰度和人脸识别情况")
        _temp_cn = {"warm": "暖色调", "cool": "冷色调", "neutral": "自然中性"}
        _face_cn = {"mediapipe": "已精准定位", "haar": "已基础识别", "none": "未检测到人脸"}
        st.dataframe(
            [
                {
                    "序号": idx + 1,
                    "文件": item_meta["file_name"],
                    "媒体ID": f"#{item_meta['id']}",
                    "亮度": analysis.get("brightness"),
                    "对比度": analysis.get("contrast"),
                    "色温": _temp_cn.get(
                        str(analysis.get("temperature") or "").lower(),
                        analysis.get("temperature") or "-",
                    ),
                    "清晰度": analysis.get("sharpness"),
                    "人脸检测": _face_cn.get(
                        str(analysis.get("face_source") or "").lower(),
                        "已检测" if analysis.get("face_source") else "未检测到人脸",
                    ),
                }
                for idx, (item_meta, analysis) in enumerate(zip(active_items, analyses))
            ],
            width="stretch",
            hide_index=True,
        )

    # 构造无歧义映射：UI 使用 media_id；指令解析在存在重名时自动带 #id 区分
    id_to_item = {int(item["id"]): item for item in active_items}
    raw_names = [item["file_name"] for item in active_items]
    has_dup_names = len(raw_names) != len(set(raw_names))
    cmd_labels = [
        f"{item['file_name']} 〔#{item['id']}〕" if has_dup_names else item["file_name"]
        for item in active_items
    ]
    cmd_label_to_item = dict(zip(cmd_labels, active_items))
    path_to_item = {str(Path(item["file_path"]).resolve()): item for item in active_items}
    photos_for_llm = [
        {
            "name": lbl,
            "brightness": analysis.get("brightness"),
            "temperature": analysis.get("temperature"),
            "sharpness": analysis.get("sharpness"),
        }
        for lbl, analysis in zip(cmd_labels, analyses)
    ]

    def _display_name(mid: int) -> str:
        it = id_to_item[int(mid)]
        return f"{it['file_name']} 〔#{it['id']}〕"

    page_tabs = st.tabs(["快速合成", "精细融合", "局部编辑"])

    # ==========================================
    # Tab 1: 3. 快速合成（一句话）
    # ==========================================
    with page_tabs[0]:
        q_left, q_right = st.columns([1.3, 1.0], gap="medium")

        with q_left:
            with st.container(border=True, key="p4_quick_input_card"):
                section_label("快速合成", "用一句话说明想要的效果")
                st.caption(
                    "说明以哪张照片为底图，并指定要参考的表情、光线或颜色。"
                    "更换发型或衣服款式，请使用「局部编辑」中的生成式重绘。"
                )

                def _set_compose_text(text: str) -> None:
                    st.session_state["compose_command_text"] = text

                def _append_compose_phrase(phrase: str) -> None:
                    cur = str(st.session_state.get("compose_command_text", "") or "").strip()
                    clean_p = (phrase or "").strip()
                    if not clean_p:
                        return
                    if not cur:
                        st.session_state["compose_command_text"] = clean_p
                    else:
                        sep = "" if cur.endswith(("，", ",", "。", "；", ";", "、")) else "，"
                        st.session_state["compose_command_text"] = f"{cur}{sep}{clean_p}"

                def _append_builder_phrase() -> None:
                    photo_idx = int(st.session_state.get("p4_builder_photo", 1))
                    role_key = str(st.session_state.get("p4_builder_role", "base"))
                    phrase_map = {
                        "base": f"用照片{photo_idx}做底图",
                        "smile": f"取照片{photo_idx}的笑容",
                        "eye": f"眼睛参考照片{photo_idx}",
                        "light": f"光线参考照片{photo_idx}",
                        "hair": f"头发参考照片{photo_idx}的发色",
                        "clothes": f"衣服参考照片{photo_idx}的颜色",
                    }
                    _append_compose_phrase(phrase_map.get(role_key, f"用照片{photo_idx}做底图"))

                # ── C位核心输入区 ──
                st.text_area(
                    "你想怎么合成",
                    key="compose_command_text",
                    height=88,
                    placeholder="例如：用照片1做底图，取照片2的笑容，光线参考照片3的暖光，强度80%",
                )

                # ── 快捷指令积木（点选拼装 + 一键强度修饰） ──
                with st.container(border=False, key="p4_quick_builder_box"):
                    st.html(
                        f'<div style="font-size:11.5px;font-weight:600;color:{TEXT_SECONDARY};'
                        f'margin-bottom:4px">快捷指令 · 选择照片与调整项后加入上方描述</div>'
                    )
                    b_col1, b_col2, b_col3 = st.columns(
                        [1.05, 1.45, 0.95], gap="small", vertical_alignment="bottom"
                    )
                    photo_indices = list(range(1, len(active_items) + 1))
                    with b_col1:
                        st.selectbox(
                            "选择照片",
                            options=photo_indices,
                            format_func=lambda idx: f"第 {idx} 张",
                            key="p4_builder_photo",
                        )
                    with b_col2:
                        st.selectbox(
                            "调整项",
                            options=["base", "smile", "eye", "light", "hair", "clothes"],
                            format_func=lambda k: {
                                "base": "作为底图",
                                "smile": "取笑容 / 表情",
                                "eye": "参考眼神",
                                "light": "参考光线 / 色调",
                                "hair": "参考发色",
                                "clothes": "参考衣色",
                            }[k],
                            key="p4_builder_role",
                        )
                    with b_col3:
                        st.button(
                            "+ 加入指令",
                            key="p4_builder_add_btn",
                            width="stretch",
                            on_click=_append_builder_phrase,
                        )

                    m_cols = st.columns(4, gap="small")
                    mod_chips = [
                        ("强度 50%", "强度50%", "p4_chip_str50"),
                        ("强度 80%", "强度80%", "p4_chip_str80"),
                        ("自然柔和", "自然一点", "p4_chip_soft"),
                        ("清空指令", "", "p4_chip_clear"),
                    ]
                    for col, (chip_label, chip_phrase, chip_key) in zip(m_cols, mod_chips):
                        with col:
                            if chip_key == "p4_chip_clear":
                                st.button(
                                    chip_label,
                                    key=chip_key,
                                    width="stretch",
                                    on_click=_set_compose_text,
                                    args=("",),
                                )
                            else:
                                st.button(
                                    chip_label,
                                    key=chip_key,
                                    width="stretch",
                                    on_click=_append_compose_phrase,
                                    args=(chip_phrase,),
                                )

                # ── 场景灵感胶囊（6 个真实场景，保留 example_0..2 键名） ──
                has_three = len(active_items) >= 3
                inspiration_capsules = [
                    (
                        "换表情 + 暖光",
                        "用照片1做底图，取照片2的笑容，光线参考照片3的暖光"
                        if has_three
                        else "用照片1做底图，取照片2的笑容和光线",
                    ),
                    (
                        "口语自然理解",
                        "笑得自然一点，光线暖一点",
                    ),
                    (
                        "表情强度 80%",
                        "底图用第1张，表情取第2张，强度80%",
                    ),
                    (
                        "参考换发色",
                        "把第1张的头发改成第2张的发色",
                    ),
                    (
                        "参考换衣色",
                        "把第1张的衣服改成第3张的颜色"
                        if has_three
                        else "把第1张的衣服改成第2张的颜色",
                    ),
                    (
                        "眼神 + 柔和光" if has_three else "眼神 + 50% 强度",
                        "照片1做底图，眼睛参考照片2，光线参考照片3，柔和一点"
                        if has_three
                        else "照片1做底图，眼睛参考照片2，强度50%",
                    ),
                ]
                with st.container(border=False, key="p4_inspiration_box"):
                    st.html(
                        f'<div style="font-size:11.5px;font-weight:600;color:{TEXT_SECONDARY};'
                        f'margin:4px 0 4px">场景灵感胶囊 · 点击一键填入</div>'
                    )
                    for row_start in (0, 3):
                        row_cols = st.columns(3, gap="small")
                        for offset, col in enumerate(row_cols):
                            ex_index = row_start + offset
                            cap_label, cap_cmd = inspiration_capsules[ex_index]
                            with col:
                                st.button(
                                    cap_label,
                                    key=f"example_{ex_index}",
                                    help=cap_cmd,
                                    width="stretch",
                                    on_click=_set_compose_text,
                                    args=(cap_cmd,),
                                )

                # ── 紧凑单行解析方式 + DeepSeek 在线配置卡 ──
                parse_mode = st.radio(
                    "解析方式",
                    ["auto", "llm", "rule"],
                    format_func=lambda value: {
                        "auto": "自动",
                        "llm": "智能理解",
                        "rule": "仅本地",
                    }[value],
                    horizontal=True,
                    key="compose_parse_mode",
                )
                st.caption({
                    "auto": "先在本机解析，难以判断时才联网。联网会发送指令、文件名和照片分析信息，原图不上传。",
                    "llm": "优先联网理解自然语言。会发送指令、文件名和照片分析信息，原图不上传。",
                    "rule": "只在本机解析指令，无需联网。建议明确写出照片编号和调整项目。",
                }[parse_mode])
                # 密钥通过运行环境或本机 .env 提供，不在业务页面展示。

                def run_parse(command_text: str, mode: str) -> None:
                    rule_command = parse_command(command_text, cmd_labels)
                    chosen = rule_command
                    route = "本地规则"
                    used_llm = False
                    llm_model = ""
                    st.session_state["parsed_llm_error"] = ""

                    if need_llm(rule_command, mode):
                        if is_configured():
                            with st.spinner("DeepSeek 正在理解你的要求……"):
                                try:
                                    chosen = parse_with_llm(command_text, cmd_labels, photos_for_llm)
                                    route = "DeepSeek 语义理解"
                                    used_llm = True
                                    llm_model = get_llm_config()[1]
                                except LLMError as exc:
                                    st.session_state["parsed_llm_error"] = str(exc)
                                    chosen = rule_command
                        else:
                            reason = key_problem()
                            st.info(
                                f"未配置 key（{reason}），本次使用本地规则解析。"
                                if reason
                                else "未配置 key，本次使用本地规则解析。"
                            )

                    if not chosen.base and suggestion.get("base"):
                        sug_item = path_to_item.get(str(Path(suggestion["base"]).resolve()))
                        if sug_item:
                            chosen.base = cmd_labels[active_items.index(sug_item)]
                            chosen.reason += "；底图未指定，已按清晰度自动推荐"

                    st.session_state["parsed_command"] = chosen.to_dict()
                    st.session_state["parsed_route"] = route
                    st.session_state["parsed_used_llm"] = used_llm
                    st.session_state["parsed_llm_model"] = llm_model
                    st.session_state["parsed_from_text"] = command_text
                    st.session_state["parsed_suspicious"] = rule_command.suspicious
                    st.session_state["parsed_suspicion_reason"] = rule_command.suspicion_reason

                if st.button("解析指令", type="primary", width="stretch"):
                    command_text = st.session_state.get("compose_command_text", "").strip()
                    if not command_text:
                        st.warning("请输入想要的合成效果，再点击「解析指令」。")
                    else:
                        run_parse(command_text, parse_mode)

                parsed = st.session_state.get("parsed_command")
                if parsed:
                    parsed_route = st.session_state.get("parsed_route", "本地规则")
                    st.divider()
                    st.markdown(f"**解析结果** · 来源：{parsed_route}")
                    llm_error = st.session_state.get("parsed_llm_error")
                    if llm_error:
                        st.warning(
                            f"智能解析的结果没有被采用：{llm_error}。下面是本地规则的理解，如果不符合你的意思，请换个说法。",
                            icon="⚠️",
                        )
                    if st.session_state.get("parsed_suspicious") and parsed_route == "本地规则":
                        st.warning(
                            f"规则层拿不准这句话：{st.session_state.get('parsed_suspicion_reason', '')}。建议用智能理解重新解析。",
                            icon="⚠️",
                        )
                    st.write(
                        f"- 底图：{parsed['base'] or '未指定'}　"
                        f"表情参考：{parsed['expression'] or '不使用'}　"
                        f"光线参考：{parsed['lighting'] or '不使用'}"
                    )
                    if parsed.get("hair_source") or parsed.get("clothes_source"):
                        def _region_strength(value):
                            return value if value is not None else "0.75（默认）"

                        st.write(
                            f"- 发色来源：{parsed.get('hair_source') or '不改'}"
                            f"（强度 {_region_strength(parsed.get('hair_strength'))}）　"
                            f"衣色来源：{parsed.get('clothes_source') or '不改'}"
                            f"（强度 {_region_strength(parsed.get('clothes_strength'))}）"
                        )
                    st.write(
                        f"- 表情强度：{parsed['expression_strength']}　"
                        f"嘴部强度：{parsed['mouth_strength'] if parsed.get('mouth_strength') is not None else '1.0（照搬默认）'}　"
                        f"光照强度：{parsed['lighting_strength']}"
                    )
                    st.write(
                        f"- 算法：{parsed['blend_mode']}　"
                        f"嘴型变形：{parsed['warp_strength']}　"
                        f"眼部强度：{parsed.get('eye_strength')}"
                    )
                    if parsed.get("reason"):
                        st.caption(parsed["reason"])

                    if parsed_route == "本地规则" and is_configured():
                        if st.button("用智能理解重新解析", key="reparse_with_llm", width="stretch"):
                            raw_text = st.session_state.get("compose_command_text", "").strip()
                            if raw_text:
                                run_parse(raw_text, "llm")
                                st.rerun()
                            else:
                                st.warning("输入框为空，无法重新解析。")

                    if st.button(
                        "按这个方案生成预览",
                        key="generate_from_command",
                        type="primary",
                        width="stretch",
                    ):
                        raw_text = st.session_state.get("compose_command_text", "").strip()
                        if raw_text and raw_text != st.session_state.get("parsed_from_text"):
                            run_parse(raw_text, parse_mode)
                            parsed = st.session_state.get("parsed_command") or parsed
                            st.caption("检测到指令文字已修改，已按新指令重新解析后再生成。")

                        base_entry = cmd_label_to_item.get(parsed.get("base"))
                        if not base_entry:
                            st.error("指令里没有匹配到有效底图，无法生成。")
                        else:
                            recolor_plan = [
                                (
                                    region,
                                    parsed.get(source_key),
                                    parsed.get(strength_key),
                                    label_cn,
                                    role_key,
                                )
                                for region, source_key, strength_key, label_cn, role_key in (
                                    ("hair", "hair_source", "hair_strength", "头发", "hair_color"),
                                    (
                                        "clothes",
                                        "clothes_source",
                                        "clothes_strength",
                                        "衣服",
                                        "clothes_color",
                                    ),
                                )
                                if parsed.get(source_key)
                                and parsed.get(source_key) in cmd_label_to_item
                            ]
                            expr_entry = cmd_label_to_item.get(parsed.get("expression"))
                            light_entry = cmd_label_to_item.get(parsed.get("lighting"))
                            has_fusion = bool(expr_entry or light_entry)
                            no_op = not recolor_plan and not has_fusion

                            if no_op:
                                st.warning(
                                    "这条指令解析后没有任何可执行的改动：没有指定表情、光线或改色来源。"
                                    "如果想换发型或衣服款式，请使用「局部编辑 → 生成式重绘」。"
                                )
                            else:
                                try:
                                    recolored = None
                                    recolor_reports = []
                                    if recolor_plan:
                                        with st.spinner("正在按指令改色……"):
                                            recolored, recolor_reports = recolor_from_sources(
                                                load_image(base_entry["file_path"]),
                                                [
                                                    (
                                                        region,
                                                        load_image(
                                                            cmd_label_to_item[src_lbl]["file_path"]
                                                        ),
                                                        0.75 if strength is None else strength,
                                                    )
                                                    for region, src_lbl, strength, _, _ in recolor_plan
                                                ],
                                            )
                                        for (_, _, _, label_cn, _), report in zip(
                                            recolor_plan, recolor_reports
                                        ):
                                            if report.get("error"):
                                                st.warning(
                                                    f"{label_cn}改色没有生效：{report['error']}"
                                                )
                                            elif report.get("note"):
                                                st.caption(f"{label_cn}：{report['note']}")

                                    quick_sources = [
                                        {
                                            "media_id": base_entry["id"],
                                            "feature_type": "base",
                                            "is_selected": True,
                                        }
                                    ]
                                    if expr_entry:
                                        quick_sources.append(
                                            {
                                                "media_id": expr_entry["id"],
                                                "feature_type": "expression",
                                                "is_selected": True,
                                            }
                                        )
                                    if light_entry:
                                        quick_sources.append(
                                            {
                                                "media_id": light_entry["id"],
                                                "feature_type": "lighting",
                                                "is_selected": True,
                                            }
                                        )
                                    for _, src_lbl, _, _, role_key in recolor_plan:
                                        quick_sources.append(
                                            {
                                                "media_id": cmd_label_to_item[src_lbl]["id"],
                                                "feature_type": role_key,
                                                "is_selected": True,
                                            }
                                        )

                                    used_llm = bool(st.session_state.get("parsed_used_llm", False))
                                    llm_model = (
                                        st.session_state.get("parsed_llm_model", "")
                                        if used_llm
                                        else ""
                                    )
                                    req_hair_str = parsed.get("hair_strength")
                                    req_clothes_str = parsed.get("clothes_strength")
                                    eff_hair_str = (
                                        (0.75 if req_hair_str is None else float(req_hair_str))
                                        if any(r == "hair" for r, *_ in recolor_plan)
                                        else None
                                    )
                                    eff_clothes_str = (
                                        (
                                            0.75
                                            if req_clothes_str is None
                                            else float(req_clothes_str)
                                        )
                                        if any(r == "clothes" for r, *_ in recolor_plan)
                                        else None
                                    )

                                    if recolor_plan and not has_fusion:
                                        preview_pil = _bgr_to_pil(recolored)
                                        quick_params = {
                                            "engine": "region-transfer",
                                            "local_only": True,
                                            "used_llm": used_llm,
                                            "llm_route": st.session_state.get(
                                                "parsed_route", "本地规则"
                                            ),
                                            "requested_hair_strength": req_hair_str,
                                            "requested_clothes_strength": req_clothes_str,
                                            "hair_strength": eff_hair_str,
                                            "clothes_strength": eff_clothes_str,
                                            "recolor_reports": recolor_reports,
                                        }
                                        st.session_state["quick_preview_result"] = {
                                            "preview_id": uuid.uuid4().hex,
                                            "group_id": active_group_id,
                                            "mode": "automatic",
                                            "operation_type": "recolor",
                                            "user_instruction": raw_text
                                            or st.session_state.get("parsed_from_text", ""),
                                            "prompt": "",
                                            "model_name": llm_model,
                                            "sources": quick_sources,
                                            "params": quick_params,
                                            "image": preview_pil,
                                            "image_bytes": _pil_to_png_bytes(preview_pil),
                                            "quality": None,
                                            "expression_info": {},
                                            "warnings": [],
                                            "base_name": base_entry["file_name"],
                                        }
                                    else:
                                        base_file = base_entry["file_path"]
                                        with tempfile.TemporaryDirectory() as recolor_tmp:
                                            if recolored is not None:
                                                base_file = str(
                                                    Path(recolor_tmp)
                                                    / f"{Path(base_entry['file_name']).stem}.png"
                                                )
                                                ok_rc, enc_rc = cv2.imencode(".png", recolored)
                                                if not ok_rc:
                                                    raise ValueError("改色底图编码失败")
                                                enc_rc.tofile(base_file)
                                            with st.spinner("正在按指令合成……"):
                                                chat_result = compose_group(
                                                    base_path=base_file,
                                                    expression_path=(
                                                        expr_entry["file_path"]
                                                        if expr_entry
                                                        else None
                                                    ),
                                                    lighting_path=(
                                                        light_entry["file_path"]
                                                        if light_entry
                                                        else None
                                                    ),
                                                    expression_strength=parsed[
                                                        "expression_strength"
                                                    ],
                                                    lighting_strength=parsed["lighting_strength"],
                                                    color_strength=parsed["color_strength"],
                                                    eye_strength=parsed.get("eye_strength"),
                                                    mouth_strength=parsed.get("mouth_strength"),
                                                    blend_mode=parsed["blend_mode"],
                                                    warp_strength=parsed["warp_strength"],
                                                    auto_fix=parsed["auto_fix"],
                                                    save=False,
                                                )
                                        info_chat = chat_result.get("expression_info") or {}
                                        quick_params = {
                                            "engine": chat_result["engine"],
                                            "local_only": bool(chat_result.get("local_only", True)),
                                            "used_llm": used_llm,
                                            "llm_route": st.session_state.get(
                                                "parsed_route", "本地规则"
                                            ),
                                            "blend_mode": parsed["blend_mode"],
                                            "resolved_blend_mode": info_chat.get(
                                                "resolved_blend_mode"
                                            )
                                            or parsed["blend_mode"],
                                            "expression_strength": parsed["expression_strength"],
                                            "lighting_strength": parsed["lighting_strength"],
                                            "color_strength": parsed["color_strength"],
                                            "eye_strength": parsed.get("eye_strength"),
                                            "mouth_strength": parsed.get("mouth_strength"),
                                            "warp_strength": parsed["warp_strength"],
                                            "feather": 9,
                                            "auto_fix": parsed["auto_fix"],
                                            "requested_hair_strength": req_hair_str,
                                            "requested_clothes_strength": req_clothes_str,
                                            "hair_strength": eff_hair_str,
                                            "clothes_strength": eff_clothes_str,
                                            "quality": chat_result.get("quality"),
                                            "fix_log": chat_result.get("fix_log") or [],
                                            "warnings": chat_result.get("warnings") or [],
                                            "recolor_reports": recolor_reports,
                                        }
                                        st.session_state["quick_preview_result"] = {
                                            "preview_id": uuid.uuid4().hex,
                                            "group_id": active_group_id,
                                            "mode": "automatic",
                                            "operation_type": "quick_compose",
                                            "user_instruction": raw_text
                                            or st.session_state.get("parsed_from_text", ""),
                                            "prompt": "",
                                            "model_name": llm_model,
                                            "sources": quick_sources,
                                            "params": quick_params,
                                            "image": chat_result["image"],
                                            "image_bytes": _pil_to_png_bytes(chat_result["image"]),
                                            "quality": chat_result.get("quality"),
                                            "expression_info": info_chat,
                                            "warnings": chat_result.get("warnings") or [],
                                            "base_name": base_entry["file_name"],
                                        }
                                except Exception as exc:
                                    st.error(f"合成失败：{exc}")

        with q_right:
            with st.container(border=True, key="p4_quick_preview_card"):
                section_label("合成效果预览", "先看效果，满意再正式入库")
                quick_prev = st.session_state.get("quick_preview_result")
                if quick_prev and quick_prev.get("group_id") == active_group_id:
                    _render_adaptive_preview_image(quick_prev["image"])
                    qp = quick_prev["params"]
                    quality = quick_prev.get("quality") or {}
                    info_chat = quick_prev.get("expression_info") or {}
                    if info_chat:
                        st.caption(
                            f"实际生效：嘴部强度 "
                            f"{qp.get('mouth_strength') if qp.get('mouth_strength') is not None else '1.0（照搬默认）'}"
                            f" · 算法 {qp.get('resolved_blend_mode') or qp.get('blend_mode')}"
                            f" · 变形 {qp.get('warp_strength')}"
                        )
                    st.caption(
                        f"引擎：{qp['engine']} · 本地处理：{'是' if qp['local_only'] else '否'} · "
                        f"质检：{quality.get('overall', '未启用')}/100"
                    )
                    st.download_button(
                        "下载这张预览图",
                        data=quick_prev["image_bytes"],
                        file_name=f"preview_{Path(quick_prev['base_name']).stem}.png",
                        mime="image/png",
                        key=f"dl_quick_{quick_prev['preview_id']}",
                        width="stretch",
                    )
                    _render_formal_save_box(
                        quick_prev, button_key=f"save_quick_{quick_prev['preview_id']}"
                    )
                else:
                    empty_state_card(
                        "尚未生成快速合成预览",
                        "在左侧输入一句话指令并点击「解析指令」→「按这个方案生成预览」。",
                    )

    # ==========================================
    # Tab 2: 4. 精细融合（手动）
    # ==========================================
    with page_tabs[1]:
        f_left, f_right = st.columns([1.25, 1.0], gap="medium")

        with f_left:
            with st.container(border=True, key="p4_fusion_input_card"):
                section_label("精细融合", "手动选择底图、表情参考图和光线参考图")
                st.caption("根据文件名选择需要参考的照片。")
                media_id_list = [int(item["id"]) for item in active_items]
                base_id = st.selectbox(
                    "底图（决定姿态与背景）",
                    media_id_list,
                    format_func=_display_name,
                    key="manual_base_id",
                )
                col_expr, col_light = st.columns(2, gap="small")
                expression_id = col_expr.selectbox(
                    "表情参考（眼睛与嘴巴）",
                    [None] + media_id_list,
                    format_func=lambda mid: "不使用" if mid is None else _display_name(mid),
                    key="manual_expr_id",
                )
                lighting_id = col_light.selectbox(
                    "光线参考（亮度与色温）",
                    [None] + media_id_list,
                    format_func=lambda mid: "不使用" if mid is None else _display_name(mid),
                    key="manual_light_id",
                )

                section_label("基础参数", "调整光线接近参考图的程度与边缘过渡")
                inject_key_css("""
                    .st-key-fusion_light_parameter [data-testid="stSliderTickBar"] > :first-child::after {
                        content: "（保留底图）";
                    }
                    .st-key-fusion_light_parameter [data-testid="stSliderTickBar"] > :last-child::after {
                        content: "（更接近参考图）";
                    }
                    .st-key-fusion_feather_parameter [data-testid="stSliderTickBar"] > :first-child::after {
                        content: "（边缘清晰）";
                    }
                    .st-key-fusion_feather_parameter [data-testid="stSliderTickBar"] > :last-child::after {
                        content: "（过渡柔和）";
                    }
                    .st-key-fusion_light_parameter [data-testid="stSliderTickBar"],
                    .st-key-fusion_feather_parameter [data-testid="stSliderTickBar"] {
                        gap: 4px;
                        flex-wrap: wrap;
                        height: auto !important;
                        min-height: 24px;
                        line-height: 1.5;
                        align-items: flex-start;
                    }
                    .st-key-fusion_light_parameter,
                    .st-key-fusion_feather_parameter {
                        padding-bottom: 20px;
                    }
                    .st-key-fusion_light_parameter [data-testid="stSliderTickBar"] > *,
                    .st-key-fusion_feather_parameter [data-testid="stSliderTickBar"] > * {
                        white-space: nowrap;
                    }
                """)
                p2, p3 = st.columns(2, gap="small")
                with p2, st.container(key="fusion_light_parameter"):
                    lighting_strength = st.slider(
                        "光线参考程度",
                        0.0,
                        1.0,
                        0.6,
                        0.05,
                        help="调高：更接近光线参考图的亮度与色温；调低：保留底图原光线；0 = 完全不改光线。",
                    )
                with p3, st.container(key="fusion_feather_parameter"):
                    feather = st.slider(
                        "边缘羽化",
                        0,
                        30,
                        9,
                        1,
                        help="调高：贴片边缘过渡更软；调低：边缘更锐利。9 左右常用。",
                    )

                section_label("高级融合参数", "需要细调时展开")
                with st.expander("展开高级参数", expanded=False):
                    a1, a2 = st.columns(2, gap="small")
                    eye_strength = a1.slider(
                        "眼部强度",
                        0.0,
                        1.0,
                        0.0,
                        0.05,
                        help="调高：更多搬用参考图的眼睛表情；0 = 完全不动眼睛（建议保持 0）。",
                    )
                    a1.caption('调低保留底图眼睛，调高更接近参考眼睛。')
                    mouth_strength = a2.slider(
                        "嘴部强度",
                        0.0,
                        1.0,
                        1.0,
                        0.05,
                        help="调高：越像参考图的嘴；1.0 = 尽量原样照搬；低于 0.2 牙齿易偏薄。",
                    )
                    a2.caption('调低保留底图嘴巴，调高更接近参考嘴巴。')
                    a3, a4 = st.columns(2, gap="small")
                    color_strength = a3.slider(
                        "颜色对齐强度",
                        0.0,
                        1.0,
                        1.0,
                        0.05,
                        help="调高：把贴过来的嘴色向底图肤色对齐；跨人时建议调高。",
                    )
                    a3.caption('调高让参考区域的颜色更接近底图肤色。')
                    warp_strength = a4.slider(
                        "嘴型变形强度",
                        0.0,
                        1.0,
                        0.0,
                        0.05,
                        help="调高：先把参考嘴拉向底图嘴型；同脸照搬保持 0。",
                    )
                    a4.caption('调低保留参考嘴型，调高更贴合底图嘴型。')

                    blend_mode = st.selectbox(
                        "融合算法",
                        ["auto", "alpha", "poisson", "multiband", "fidelity"],
                        format_func=lambda x: {
                            "auto": "自动（按照片相似度选）",
                            "alpha": "Alpha 羽化（稳定）",
                            "poisson": "泊松融合（边缘连续）",
                            "multiband": "多频段融合（保留光影）",
                            "fidelity": "照搬保真（像参考，同一张脸）",
                        }[x],
                        help="自动（推荐）：同脸走照搬保真，跨人走稳妥泊松。",
                    )
                    if blend_mode == "auto":
                        st.caption(
                            "提示：自动模式只对嘴部可能启用照搬；若判定走照搬，颜色对齐强度不参与。"
                        )
                    elif blend_mode == "fidelity":
                        st.caption(
                            "提示：照搬保真只迁移嘴部；颜色对齐强度在照搬下不参与，嘴部强度决定拷贝比例。"
                        )
                    auto_fix = st.checkbox(
                        "生成后自动质检并修正",
                        value=True,
                        help="勾选：系统按接缝、色差、位移打分，不达标时自动换算法/调色/降低变形。",
                    )
                _blend_cn = {
                    "auto": "智能匹配",
                    "alpha": "柔和羽化",
                    "poisson": "自然融合",
                    "multiband": "光影保持",
                    "fidelity": "高度保真",
                }
                st.caption(
                    f"本次将使用：嘴部强度 {mouth_strength} · 眼部强度 {eye_strength} · "
                    f"颜色对齐 {color_strength} · 融合方式 {_blend_cn.get(blend_mode, blend_mode)} · 嘴型贴合 {warp_strength}"
                )

                if st.button(
                    "生成本地融合结果预览",
                    type="primary",
                    key="btn_manual_fusion",
                    width="stretch",
                ):
                    try:
                        base_item = id_to_item[base_id]
                        expr_item = id_to_item[expression_id] if expression_id is not None else None
                        light_item = id_to_item[lighting_id] if lighting_id is not None else None
                        expr_strength_val = max(eye_strength, mouth_strength)

                        with st.spinner("正在本地融合……"):
                            result = compose_group(
                                base_path=base_item["file_path"],
                                expression_path=expr_item["file_path"] if expr_item else None,
                                lighting_path=light_item["file_path"] if light_item else None,
                                expression_strength=expr_strength_val,
                                lighting_strength=lighting_strength,
                                feather=feather,
                                color_strength=color_strength,
                                eye_strength=eye_strength,
                                mouth_strength=mouth_strength,
                                blend_mode=blend_mode,
                                warp_strength=warp_strength,
                                auto_fix=auto_fix,
                                save=False,
                            )

                        info = result.get("expression_info") or {}
                        fusion_sources = [
                            {
                                "media_id": base_item["id"],
                                "feature_type": "base",
                                "is_selected": True,
                            }
                        ]
                        if expr_item:
                            fusion_sources.append(
                                {
                                    "media_id": expr_item["id"],
                                    "feature_type": "expression",
                                    "is_selected": True,
                                }
                            )
                        if light_item:
                            fusion_sources.append(
                                {
                                    "media_id": light_item["id"],
                                    "feature_type": "lighting",
                                    "is_selected": True,
                                }
                            )

                        fusion_params = {
                            "engine": result["engine"],
                            "local_only": bool(result.get("local_only", True)),
                            "used_llm": False,
                            "blend_mode": blend_mode,
                            "resolved_blend_mode": info.get("resolved_blend_mode") or blend_mode,
                            "fidelity_active": info.get("fidelity_active"),
                            "alignment_score": info.get("alignment_score"),
                            "identity_score": info.get("identity_score"),
                            "normalized_ref": info.get("normalized_ref"),
                            "mouth_warped": info.get("mouth_warped"),
                            "expression_strength": expr_strength_val,
                            "lighting_strength": lighting_strength,
                            "feather": feather,
                            "color_strength": color_strength,
                            "eye_strength": eye_strength,
                            "mouth_strength": mouth_strength,
                            "warp_strength": warp_strength,
                            "auto_fix": auto_fix,
                            "quality": result.get("quality"),
                            "fix_log": result.get("fix_log") or [],
                            "warnings": result.get("warnings") or [],
                        }
                        st.session_state["manual_fusion_preview"] = {
                            "preview_id": uuid.uuid4().hex,
                            "group_id": active_group_id,
                            "mode": "manual",
                            "operation_type": "fusion",
                            "user_instruction": "",
                            "prompt": "",
                            "model_name": "",
                            "sources": fusion_sources,
                            "params": fusion_params,
                            "image": result["image"],
                            "image_bytes": _pil_to_png_bytes(result["image"]),
                            "expression_info": info,
                            "quality": result.get("quality"),
                            "fix_log": result.get("fix_log") or [],
                            "warnings": result.get("warnings") or [],
                            "base_label": _display_name(base_id),
                            "expr_label": (
                                _display_name(expression_id)
                                if expression_id is not None
                                else "不使用"
                            ),
                            "light_label": (
                                _display_name(lighting_id) if lighting_id is not None else "不使用"
                            ),
                            "base_name": base_item["file_name"],
                        }
                    except (OSError, ValueError) as exc:
                        st.error(f"融合失败：{exc}")

        with f_right:
            with st.container(border=True, key="p4_fusion_preview_card"):
                section_label("融合结果预览", "查看效果、来源照片和质量提示")
                fusion_prev = st.session_state.get("manual_fusion_preview")
                if fusion_prev and fusion_prev.get("group_id") == active_group_id:
                    _render_adaptive_preview_image(fusion_prev["image"])
                    fp = fusion_prev["params"]
                    info = fusion_prev.get("expression_info") or {}
                    with st.expander("来源与参数说明", expanded=True):
                        st.write(f"融合引擎：{fp['engine']} · 本地处理：{'是' if fp['local_only'] else '否'}")
                        requested = fp.get("blend_mode", "alpha")
                        resolved = fp.get("resolved_blend_mode")
                        if requested == "auto" and resolved:
                            rlabel = {"fidelity": "照搬保真", "poisson": "普通泊松"}.get(
                                resolved, resolved
                            )
                            st.write(f"融合算法：自动 → {rlabel}")
                        else:
                            st.write(f"融合算法：{requested}")
                        if "alignment_score" in info:
                            active = info.get("fidelity_active", False)
                            identity = info.get("identity_score")
                            detail_txt = (
                                f"同脸置信度 {identity}"
                                if identity is not None
                                else f"几何对齐度 {info['alignment_score']}"
                            )
                            st.write(
                                f"{'自动判断' if requested == 'auto' else '照搬保真'}："
                                f"{'走照搬保真' if active else '走稳妥泊松'}（{detail_txt}）"
                            )
                            for message in info.get("warnings") or []:
                                st.warning(message)
                        st.caption(
                            f"底图：{fusion_prev['base_label']} · 表情：{fusion_prev['expr_label']} · 光线：{fusion_prev['light_label']}"
                        )
                        st.caption(
                            f"嘴部强度：{fp['mouth_strength']} · 眼部强度：{fp['eye_strength']}"
                        )

                    quality = fusion_prev.get("quality")
                    if quality:
                        score = quality["overall"]
                        if quality["passed"]:
                            st.success(f"自动质检：{score}/100 · 通过")
                        else:
                            st.warning(f"自动质检：{score}/100 · 未通过")
                        st.caption(
                            f"接缝 {quality['seam']} · 色差 {quality['color']} · 位移 {quality['landmark']}"
                        )
                        for issue in quality["issues"]:
                            st.caption(f"· {issue}")
                        for line in fusion_prev.get("fix_log", []):
                            st.caption(f"· {line}")
                    for warning in fusion_prev.get("warnings", []):
                        st.warning(warning)

                    st.download_button(
                        "下载结果图（预览）",
                        data=fusion_prev["image_bytes"],
                        file_name=f"fusion_{Path(fusion_prev['base_name']).stem}.png",
                        mime="image/png",
                        key=f"dl_fusion_{fusion_prev['preview_id']}",
                        width="stretch",
                    )
                    _render_formal_save_box(
                        fusion_prev, button_key=f"save_fusion_{fusion_prev['preview_id']}"
                    )
                else:
                    empty_state_card(
                        "尚未生成精细融合预览",
                        "在左侧选择底图、表情或光线参考后，点击「生成本地融合结果预览」。",
                    )

    # ==========================================
    # Tab 3: 5. 局部编辑（5.1 像素编辑 / 5.2 生成式重绘）
    # ==========================================
    with page_tabs[2]:
        if not segment_model_available():
            with st.container(border=True, key="p4_region_input_card"):
                section_label("局部编辑", "调整发色、衣色、背景和造型")
                st.warning(
                    "缺少分割模型 models/selfie_multiclass_256x256.tflite，本节不可用。",
                    icon="⚠️",
                )
        else:
            media_id_list = [int(item["id"]) for item in active_items]
            reg_left, reg_right = st.columns([1.25, 1.0], gap="medium")

            with reg_left:
                with st.container(border=True, key="p4_region_input_card"):
                    section_label("改色与背景", "调整颜色，保留原图的发丝与衣褶")
                    edit_target_id = st.selectbox(
                        "要改哪张照片",
                        media_id_list,
                        format_func=_display_name,
                        key="edit_target_id",
                    )
                    t_hair, t_clothes = st.columns(2, gap="small")
                    hair_ref_id = t_hair.selectbox(
                        "头发颜色取自",
                        [None] + media_id_list,
                        format_func=lambda mid: "不染" if mid is None else _display_name(mid),
                        key="hair_ref_id",
                    )
                    clothes_ref_id = t_clothes.selectbox(
                        "衣服颜色取自",
                        [None] + media_id_list,
                        format_func=lambda mid: "不染" if mid is None else _display_name(mid),
                        key="clothes_ref_id",
                    )

                    s1, s2 = st.columns(2, gap="small")
                    hair_strength = s1.slider("头发改色强度", 0.0, 1.0, 0.75, 0.05)
                    s1.caption('调高更接近所选发色。')
                    clothes_strength = s2.slider("衣服改色强度", 0.0, 1.0, 0.75, 0.05)
                    s2.caption('调高更接近所选衣色。')

                    b1, b2 = st.columns(2, gap="small")
                    bg_choice = b1.selectbox(
                        "背景处理",
                        ["不改", "虚化", "换成纯色", "换成参考照片的背景"],
                        key="bg_choice",
                    )
                    bg_ref_id = None
                    bg_color = (235, 235, 235)
                    blur_strength = 41
                    if bg_choice == "换成参考照片的背景":
                        bg_ref_id = b2.selectbox(
                            "背景取自",
                            media_id_list,
                            format_func=_display_name,
                            key="bg_ref_id",
                        )
                    elif bg_choice == "换成纯色":
                        picked = b2.color_picker("背景颜色", "#EBEBEB", key="bg_color")
                        bg_color = tuple(
                            int(picked.lstrip("#")[i:i + 2], 16) for i in (4, 2, 0)
                        )
                    elif bg_choice == "虚化":
                        blur_strength = b2.slider("虚化程度", 11, 91, 45, 2)
                        b2.caption('调高使背景更模糊。')

                    g1, g2 = st.columns(2, gap="small")
                    tone_choice = g1.selectbox(
                        "整体色调",
                        ["不改"] + list(TONE_PRESETS.values()),
                        key="tone_choice",
                    )
                    tone_strength = g2.slider("色调强度", 0.0, 1.0, 0.6, 0.05)
                    g2.caption('调高更接近所选色调。')

                    if st.button(
                        "应用改色 / 换背景（生成预览）",
                        type="primary",
                        key="apply_region_edit",
                        width="stretch",
                    ):
                        tone_key = next(
                            (k for k, label in TONE_PRESETS.items() if label == tone_choice), ""
                        )
                        bg_mode = {
                            "不改": "none",
                            "虚化": "blur",
                            "换成纯色": "color",
                            "换成参考照片的背景": "reference",
                        }[bg_choice]
                        try:
                            target_item = id_to_item[edit_target_id]
                            with st.spinner("本地分割与改色中……"):
                                edited, edit_info = apply_region_edits(
                                    load_image(target_item["file_path"]),
                                    hair_reference=(
                                        load_image(id_to_item[hair_ref_id]["file_path"])
                                        if hair_ref_id is not None
                                        else None
                                    ),
                                    clothes_reference=(
                                        load_image(id_to_item[clothes_ref_id]["file_path"])
                                        if clothes_ref_id is not None
                                        else None
                                    ),
                                    hair_strength=hair_strength,
                                    clothes_strength=clothes_strength,
                                    background_mode=bg_mode,
                                    background_color=bg_color,
                                    background_reference=(
                                        load_image(id_to_item[bg_ref_id]["file_path"])
                                        if bg_ref_id is not None
                                        else None
                                    ),
                                    blur_strength=blur_strength,
                                    tone=tone_key,
                                    tone_strength=tone_strength,
                                )
                            region_sources = [
                                {
                                    "media_id": target_item["id"],
                                    "feature_type": "base",
                                    "is_selected": True,
                                }
                            ]
                            if hair_ref_id is not None:
                                region_sources.append(
                                    {
                                        "media_id": hair_ref_id,
                                        "feature_type": "hair_color",
                                        "is_selected": True,
                                    }
                                )
                            if clothes_ref_id is not None:
                                region_sources.append(
                                    {
                                        "media_id": clothes_ref_id,
                                        "feature_type": "clothes_color",
                                        "is_selected": True,
                                    }
                                )
                            if bg_ref_id is not None:
                                region_sources.append(
                                    {
                                        "media_id": bg_ref_id,
                                        "feature_type": "background",
                                        "is_selected": True,
                                    }
                                )

                            preview_pil = _bgr_to_pil(edited)
                            st.session_state["region_edit_preview"] = {
                                "preview_id": uuid.uuid4().hex,
                                "group_id": active_group_id,
                                "mode": "manual",
                                "operation_type": "region_edit",
                                "user_instruction": "",
                                "prompt": "",
                                "model_name": "",
                                "sources": region_sources,
                                "params": {
                                    "engine": "region-transfer",
                                    "local_only": True,
                                    "used_llm": False,
                                    "hair_strength": hair_strength,
                                    "clothes_strength": clothes_strength,
                                    "background_mode": bg_mode,
                                    "background_color": list(bg_color),
                                    "blur_strength": blur_strength,
                                    "tone": tone_key,
                                    "tone_strength": tone_strength,
                                    "edit_info": edit_info,
                                },
                                "image": preview_pil,
                                "image_bytes": _pil_to_png_bytes(preview_pil),
                                "edit_info": edit_info,
                                "target_name": target_item["file_name"],
                            }
                        except (OSError, ValueError) as exc:
                            st.error(f"改色失败：{exc}")

            with reg_right:
                with st.container(border=True, key="p4_region_preview_card"):
                    section_label("局部编辑效果预览", "支持下载或正式保存入库")
                    stored_reg = st.session_state.get("region_edit_preview")
                    if stored_reg and stored_reg.get("group_id") == active_group_id:
                        _render_adaptive_preview_image(stored_reg["image"])
                        edit_info = stored_reg["edit_info"]
                        if edit_info.get("error"):
                            st.error(edit_info["error"])
                        ratio = edit_info.get("class_ratio") or {}
                        if ratio:
                            st.caption(
                                f"分割结果：头发 {ratio.get('头发', 0) * 100:.1f}% · "
                                f"衣服 {ratio.get('衣服', 0) * 100:.1f}% · "
                                f"背景 {ratio.get('背景', 0) * 100:.1f}%"
                            )
                        for step in edit_info.get("steps", []):
                            for name, detail in step.items():
                                label = {
                                    "hair": "头发",
                                    "clothes": "衣服",
                                    "background": "背景",
                                    "tone": "色调",
                                }[name]
                                if detail.get("error"):
                                    st.warning(f"{label}：{detail['error']}")
                                    continue
                                if detail.get("note"):
                                    st.caption(f"{label}：{detail['note']}")
                        if edit_info.get("note"):
                            st.info(edit_info["note"])
                        st.download_button(
                            "下载这张预览图",
                            data=stored_reg["image_bytes"],
                            file_name=f"edit_{Path(stored_reg['target_name']).stem}.png",
                            mime="image/png",
                            key=f"dl_reg_{stored_reg['preview_id']}",
                            width="stretch",
                        )
                        _render_formal_save_box(
                            stored_reg, button_key=f"save_reg_{stored_reg['preview_id']}"
                        )
                    else:
                        empty_state_card(
                            "尚未生成局部编辑预览",
                            "在左侧选择目标照片与发色、衣色、背景或色调参数后生成预览。",
                        )

            with st.container(border=True, key="p4_gen_card"):
                with st.expander("生成式重绘（换发型或衣服款式）", expanded=False):
                    st.caption(
                        "支持对「头发」或「衣服」区域进行款式重绘，适合需要改变造型款式的场景；"
                        "如果只想调整颜色或背景，可以使用上方的「改色与背景」。"
                    )
                    gen_ok, _gen_msg = generative_available()
                    if not gen_ok:
                        st.info(
                            "本机尚未配置好重绘所需的模型及运行环境。可以先使用上方的改色与背景功能。"
                        )
                    else:
                        q1, q2, q3 = st.columns(3, gap="small")
                        gen_target_id = q1.selectbox(
                            "重绘哪张照片",
                            media_id_list,
                            format_func=_display_name,
                            key="gen_target_id",
                        )
                        gen_region_cn = q2.selectbox("改哪里", ["头发", "衣服"], key="gen_region")
                        gen_ref_id = q3.selectbox(
                            "样式参考（可选）",
                            [None] + media_id_list,
                            format_func=lambda mid: "不参考" if mid is None else _display_name(mid),
                            key="gen_ref_id",
                        )

                        st.caption(
                            "「AI 看图」开启时仅会把压缩到 1024px 的参考图片 JPEG 发往 DeepSeek 识别发型特征；"
                            "如不同意联网，请先取消勾选，系统将纯本地词表生成。"
                        )
                        gen_use_vision = st.checkbox(
                            "允许发送压缩参考图到 DeepSeek 识别发型（需明确开启联网）",
                            value=False,
                            key="gen_use_vision",
                        )
                        if gen_use_vision and not is_configured():
                            st.warning(
                                f"DeepSeek 未配置（{key_problem()}），AI 看图不可用，将退回本地词表。"
                            )

                        examples = ["长卷发", "丸子头", "齐刘海", "牛仔外套", "白衬衫", "高领毛衣"]
                        ex_cols = st.columns(len(examples), gap="small")
                        for i, word in enumerate(examples):
                            ex_cols[i].button(
                                word,
                                key=f"gen_ex{i}",
                                on_click=lambda w=word: st.session_state.update({"gen_desc": w}),
                                width="stretch",
                            )

                        gen_desc = st.text_input(
                            "想变成什么样（AI 看图时可留空）",
                            key="gen_desc",
                            placeholder="例如：长卷发 / 丸子头 / 牛仔外套",
                        )

                        with st.expander("高级参数", expanded=False):
                            a1, a2, a3 = st.columns(3, gap="small")
                            gen_steps = a1.slider("采样步数", 15, 40, 15, 1)
                            a1.caption('步数越多，计算时间越长。')
                            gen_guidance = a2.slider("文字引导强度", 3.0, 10.0, 6.5, 0.5)
                            a2.caption('调高更遵循文字描述。')
                            gen_ip = a3.slider("参考图影响", 0.0, 1.0, 0.6, 0.05)
                            a3.caption('调高更多采用参考图的特征。')
                            a4, a5, a6 = st.columns(3, gap="small")
                            gen_grow = a4.slider("外扩比例", 0.0, 0.45, 0.12, 0.01)
                            a4.caption('调高扩大选区周围的修改范围。')
                            gen_control = a5.slider("重绘力度", 0.35, 1.0, 0.9, 0.05)
                            a5.caption('调低保留原样，调高变化更大。')
                            gen_seed = a6.number_input("随机种子", 0, 999999, 1234, 1)
                            a6.caption("相同参数与种子便于复现，换数字可尝试不同结果。")

                        btn_label = (
                            "AI 看图生成 4 张候选"
                            if (
                                gen_use_vision
                                and gen_ref_id is not None
                                and gen_region_cn == "头发"
                            )
                            else "开始重绘预览"
                        )

                        if st.button(btn_label, type="primary", key="gen_run"):
                            if not gen_desc.strip() and not (
                                gen_use_vision and gen_ref_id is not None
                            ):
                                st.warning("先写一句想要的效果，或者选一张参考照片用 AI 看图。")
                            else:
                                try:
                                    target_item = id_to_item[gen_target_id]
                                    target_img = load_image(target_item["file_path"])
                                    masks = segment_masks(target_img)
                                    if masks is None:
                                        raise RuntimeError("分割模型不可用")
                                    region_key = "hair" if gen_region_cn == "头发" else "clothes"
                                    if float(masks[region_key].max()) < 0.2:
                                        raise RuntimeError(
                                            f"这张照片没检测到{gen_region_cn}区域，换一张试试"
                                        )
                                    mask = gen_expand_mask(
                                        masks[region_key],
                                        region_key,
                                        gen_grow,
                                        protect=(
                                            masks.get("face_skin") if region_key == "hair" else None
                                        ),
                                    )
                                    ref_item = (
                                        id_to_item[gen_ref_id] if gen_ref_id is not None else None
                                    )
                                    ref_img = (
                                        load_image(ref_item["file_path"]) if ref_item else None
                                    )
                                    use_batch = (
                                        gen_use_vision
                                        and ref_img is not None
                                        and region_key == "hair"
                                    )
                                    vision_meta = None
                                    vision_prompt = None
                                    if use_batch:
                                        with st.spinner("AI 正在看参考照片的发型……"):
                                            try:
                                                vision_prompt, vision_meta = gen_describe_vision(
                                                    target_img, ref_img, gen_desc
                                                )
                                            except Exception as exc:
                                                st.warning(f"AI 看图失败，已退回本地词表：{exc}")
                                                vision_prompt, vision_meta = None, None
                                        if gen_desc.strip() and vision_prompt:
                                            vision_prompt = (
                                                f"{vision_prompt}, {gen_desc.strip()[:80]}"
                                            )

                                    with st.spinner("正在生成重绘结果；CPU 运行可能需要数分钟，请保持页面打开。", show_time=True):
                                        if use_batch:
                                            images, extra = gen_redraw_variants(
                                                target_img,
                                                mask,
                                                region_key,
                                                gen_desc,
                                                ref_bgr=ref_img,
                                                vision_prompt=vision_prompt,
                                                steps=gen_steps,
                                                guidance=gen_guidance,
                                                ip_scale=gen_ip,
                                                strength=gen_control,
                                                seed=int(gen_seed),
                                                variants=4,
                                            )
                                            ranking = None
                                            if images:
                                                with st.spinner("AI 正在给候选结果打分……"):
                                                    try:
                                                        ranking = rank_candidates(
                                                            ref_img, target_img, images
                                                        )
                                                    except Exception as exc:
                                                        st.warning(
                                                            f"AI 打分失败，结果按顺序展示：{exc}"
                                                        )
                                        else:
                                            out_img, extra = generative_redraw(
                                                target_img,
                                                mask,
                                                region_key,
                                                gen_desc,
                                                ref_bgr=ref_img,
                                                steps=gen_steps,
                                                guidance=gen_guidance,
                                                ip_scale=gen_ip,
                                                strength=gen_control,
                                                seed=int(gen_seed),
                                            )
                                            images = [out_img]
                                            ranking = None

                                    info = extra.get("info", {})
                                    seeds_used = info.get("seeds") or [int(gen_seed)]
                                    gen_sources = [
                                        {
                                            "media_id": target_item["id"],
                                            "feature_type": "base",
                                            "is_selected": True,
                                        }
                                    ]
                                    if ref_item:
                                        gen_sources.append(
                                            {
                                                "media_id": ref_item["id"],
                                                "feature_type": "style_ref",
                                                "is_selected": True,
                                            }
                                        )

                                    cand_entries = []
                                    for idx_c, bgr_c in enumerate(images):
                                        pil_c = _bgr_to_pil(bgr_c)
                                        cand_entries.append(
                                            {
                                                "candidate_index": idx_c + 1,
                                                "seed": (
                                                    int(seeds_used[idx_c])
                                                    if idx_c < len(seeds_used)
                                                    else int(gen_seed)
                                                ),
                                                "image": pil_c,
                                                "image_bytes": _pil_to_png_bytes(pil_c),
                                            }
                                        )

                                    st.session_state["gen_preview_result"] = {
                                        "batch_id": uuid.uuid4().hex,
                                        "group_id": active_group_id,
                                        "candidates": cand_entries,
                                        "ranking": ranking,
                                        "vision_meta": vision_meta,
                                        "info": info,
                                        "sources": gen_sources,
                                        "base_path": target_item["file_path"],
                                        "base_name": target_item["file_name"],
                                        "region_key": region_key,
                                        "user_instruction": gen_desc,
                                        "steps": gen_steps,
                                        "guidance": gen_guidance,
                                        "ip_scale": gen_ip,
                                        "grow": gen_grow,
                                        "strength": gen_control,
                                        "used_vision_llm": bool(vision_meta is not None),
                                    }
                                except Exception as exc:
                                    st.error(f"重绘失败：{exc}")

                        stored_gen = st.session_state.get("gen_preview_result")
                        if stored_gen and stored_gen.get("group_id") == active_group_id:
                            candidates = stored_gen["candidates"]
                            ranking = stored_gen.get("ranking")
                            vision_meta = stored_gen.get("vision_meta")
                            info = stored_gen.get("info") or {}
                            if not candidates:
                                st.warning("没有生成结果，请重试。")
                            else:
                                st.image(
                                    stored_gen["base_path"],
                                    caption="原图（底图）",
                                    width="stretch",
                                )
                                if vision_meta:
                                    st.caption(
                                        f"AI 读到的参考发型：{vision_meta.get('length')} · {vision_meta.get('color')} · "
                                        f"{vision_meta.get('texture')} · {vision_meta.get('part')} · {vision_meta.get('bangs')}"
                                    )
                                score_map = {r["index"]: r for r in ranking} if ranking else {}
                                if len(candidates) == 1:
                                    c0 = candidates[0]
                                    _render_adaptive_preview_image(
                                        c0["image"], caption=f"候选 1（seed={c0['seed']}）"
                                    )
                                else:
                                    cols = st.columns(2, gap="small")
                                    for i, cand in enumerate(candidates):
                                        rinfo = score_map.get(i)
                                        cap = (
                                            f"候选 {cand['candidate_index']} · {rinfo['score']} 分（seed={cand['seed']}）"
                                            if rinfo
                                            else f"候选 {cand['candidate_index']}（seed={cand['seed']}）"
                                        )
                                        with cols[i % 2]:
                                            _render_adaptive_preview_image(
                                                cand["image"], caption=cap
                                            )
                                st.caption(
                                    f"引擎：{info.get('engine', GEN_ENGINE_NAME)} · 耗时 {info.get('elapsed')}s · "
                                    f"prompt：{info.get('prompt', '')[:160]}"
                                )
                                default_idx = ranking[0]["index"] if ranking else 0
                                chosen_cand_idx = st.selectbox(
                                    "选择要定稿保存的候选图（仅将所选候选作为 1 个正式版本保存，未选候选仅作临时预览）",
                                    list(range(len(candidates))),
                                    index=default_idx if default_idx < len(candidates) else 0,
                                    format_func=lambda idx: f"候选 {candidates[idx]['candidate_index']}（seed={candidates[idx]['seed']}）",
                                    key=f"pick_cand_{stored_gen['batch_id']}",
                                )
                                picked_cand = candidates[chosen_cand_idx]
                                st.download_button(
                                    "下载所选候选（预览）",
                                    data=picked_cand["image_bytes"],
                                    file_name=f"gen_{Path(stored_gen['base_name']).stem}_c{picked_cand['candidate_index']}.png",
                                    mime="image/png",
                                    key=f"dl_gen_{stored_gen['batch_id']}_{picked_cand['candidate_index']}",
                                    width="stretch",
                                )
                                gen_preview_record = {
                                    "preview_id": f"{stored_gen['batch_id']}_c{picked_cand['candidate_index']}",
                                    "group_id": active_group_id,
                                    "mode": "manual",
                                    "operation_type": (
                                        "generative_variant"
                                        if len(candidates) > 1
                                        else "generative_redraw"
                                    ),
                                    "user_instruction": stored_gen["user_instruction"],
                                    "prompt": info.get("prompt") or "",
                                    "model_name": info.get("engine") or GEN_ENGINE_NAME,
                                    "sources": stored_gen["sources"],
                                    "params": {
                                        "engine": info.get("engine") or GEN_ENGINE_NAME,
                                        "local_only": not stored_gen["used_vision_llm"],
                                        "used_llm": stored_gen["used_vision_llm"],
                                        "region": stored_gen["region_key"],
                                        "steps": stored_gen["steps"],
                                        "guidance": stored_gen["guidance"],
                                        "ip_scale": stored_gen["ip_scale"],
                                        "grow": stored_gen["grow"],
                                        "strength": stored_gen["strength"],
                                        "seed": picked_cand["seed"],
                                        "candidate_index": picked_cand["candidate_index"],
                                        "variants": len(candidates),
                                        "vision_meta": vision_meta,
                                    },
                                    "image_bytes": picked_cand["image_bytes"],
                                }
                                _render_formal_save_box(
                                    gen_preview_record,
                                    button_key=f"save_gen_{gen_preview_record['preview_id']}",
                                    save_label="将所选候选正式保存为结果版本",
                                )

st.caption(
    f"{APP_NAME} | 本地 AI 合成（{ENGINE_NAME}） · 支持媒体库照片组、独立批次上传与正式结果入库"
)
