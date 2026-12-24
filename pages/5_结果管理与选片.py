"""结果与选片：合成作品画廊与详情、照片组智能选片（图 2 左右分栏）、收藏与保留相册。"""

from __future__ import annotations

import base64
import csv
import html
from io import BytesIO, StringIO
import json
from pathlib import Path
import zipfile

from PIL import Image, ImageOps, UnidentifiedImageError
import streamlit as st

from modules.composition_manager import (
    EngineNotReadyError,
    TRACE_DISCLAIMER,
    VersionConflictError,
    compare_versions,
    get_composition_detail,
    get_engine_status,
    get_latest_completed_in_chain,
    get_version_chain,
    list_compositions,
    preview_regeneration,
    regenerate_composition,
)
from modules.media_library import list_detected_groups, list_manual_groups
from modules.quality_scorer import (
    build_selection_view,
    score_group_photos,
)
from modules.user_preferences import (
    ROLE_DISPLAY_LABELS,
    SCORE_PRIORITY_LABELS,
    SELECTION_IGNORE,
    SELECTION_KEEP,
    SELECTION_LABELS,
    SELECTION_UNSET,
    VALID_PREFERRED_ROLES,
    VALID_SCORE_PRIORITIES,
    VALID_SELECTION_STATUSES,
    clear_media_preference,
    get_global_preferences,
    get_media_preference,
    list_preferences,
    save_global_preferences,
    set_media_preference,
)
from ui.components import (
    CARD_BG,
    CARD_BORDER,
    DIVIDER_HAIRLINE,
    GLASS_BLUR,
    HIGHLIGHT_BG,
    JELLY_GRADIENT,
    JELLY_SHADOW,
    PRIMARY,
    PRIMARY_HOVER,
    RADIUS_CARD,
    SHADOW_CARD,
    SURFACE_PANEL,
    SURFACE_SUBTLE,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    apply_workbench_chrome,
    empty_state_card,
    inject_key_css,
    page_header,
    render_workflow_stepper,
    semantic_badge_html,
    soft_secondary_buttons_css,
    svg_icon_img,
)

# ==========================
# 页面底座与顶部 5 步流程条
# ==========================

apply_workbench_chrome("作品与选片", ":material/fact_check:", active_page="select")
page_header(
    "",
    "作品与选片",
    "查看合成作品与版本变化 · 对比评分并挑选值得保留的照片",
)
render_workflow_stepper(5)

# 仅通过 .st-key- 局部注入本页卡片与无框胶囊滑槽样式，不覆写 Streamlit 全局内部 DOM
inject_key_css(
    f"""
    .st-key-p5_work_detail_nav,
    .st-key-p5_work_detail_stage,
    .st-key-p5_work_detail_panel,
    .st-key-p5_work_preview_card,
    .st-key-p5_cull_toolbar_card,
    .st-key-p5_score_inspector {{
        background: {CARD_BG};
        backdrop-filter: {GLASS_BLUR};
        -webkit-backdrop-filter: {GLASS_BLUR};
        border-top: 1.5px solid rgba(255, 255, 255, 1) !important;
        border-left: 1.5px solid rgba(255, 255, 255, 0.92) !important;
        border-right: 1px solid {CARD_BORDER} !important;
        border-bottom: 1px solid rgba(162, 202, 192, 0.52) !important;
        border-radius: {RADIUS_CARD} !important;
        box-shadow: {SHADOW_CARD};
    }}
    .st-key-p5_works_gallery_card,
    .st-key-p5_cull_grid_card,
    .st-key-p5_album_card {{
        background: transparent;
        border: none !important;
        box-shadow: none !important;
        padding: 0 !important;
    }}
    .st-key-p5_cull_toolbar_card {{
        margin-bottom: 14px;
    }}
    .st-key-p5_work_detail_nav {{
        margin-bottom: 14px;
    }}
    .st-key-p5_works_filter_wrap div[role="radiogroup"],
    .st-key-p5_detail_mode_wrap div[role="radiogroup"],
    .st-key-p5_cull_filter_wrap div[role="radiogroup"],
    .st-key-p5_album_filter_wrap div[role="radiogroup"] {{
        display: inline-flex;
        flex-wrap: wrap;
        gap: 3px;
        background: {SURFACE_SUBTLE};
        padding: 3px;
        border-radius: 999px;
    }}
    .st-key-p5_works_filter_wrap div[role="radiogroup"] label,
    .st-key-p5_detail_mode_wrap div[role="radiogroup"] label,
    .st-key-p5_cull_filter_wrap div[role="radiogroup"] label,
    .st-key-p5_album_filter_wrap div[role="radiogroup"] label {{
        background: transparent;
        border: none !important;
        border-radius: 999px;
        padding: 4px 13px;
        margin: 0;
        transition: background 0.16s ease, box-shadow 0.16s ease;
    }}
    .st-key-p5_works_filter_wrap div[role="radiogroup"] label:has(input:checked),
    .st-key-p5_detail_mode_wrap div[role="radiogroup"] label:has(input:checked),
    .st-key-p5_cull_filter_wrap div[role="radiogroup"] label:has(input:checked),
    .st-key-p5_album_filter_wrap div[role="radiogroup"] label:has(input:checked) {{
        background: {JELLY_GRADIENT} !important;
        border: none !important;
        box-shadow: {JELLY_SHADOW};
    }}
    .st-key-p5_works_filter_wrap div[role="radiogroup"] label > div:first-child:not(:last-child),
    .st-key-p5_detail_mode_wrap div[role="radiogroup"] label > div:first-child:not(:last-child),
    .st-key-p5_cull_filter_wrap div[role="radiogroup"] label > div:first-child:not(:last-child),
    .st-key-p5_album_filter_wrap div[role="radiogroup"] label > div:first-child:not(:last-child) {{
        display: none !important;
    }}
    .st-key-p5_works_filter_wrap div[role="radiogroup"] label p,
    .st-key-p5_detail_mode_wrap div[role="radiogroup"] label p,
    .st-key-p5_cull_filter_wrap div[role="radiogroup"] label p,
    .st-key-p5_album_filter_wrap div[role="radiogroup"] label p {{
        white-space: nowrap !important;
        margin: 0 !important;
        color: {TEXT_SECONDARY};
        font-size: 13.5px !important;
        font-weight: 600 !important;
    }}
    .st-key-p5_works_filter_wrap div[role="radiogroup"] label:has(input:checked) p,
    .st-key-p5_detail_mode_wrap div[role="radiogroup"] label:has(input:checked) p,
    .st-key-p5_cull_filter_wrap div[role="radiogroup"] label:has(input:checked) p,
    .st-key-p5_album_filter_wrap div[role="radiogroup"] label:has(input:checked) p {{
        color: #FFFFFF !important;
        font-weight: 700 !important;
    }}
    .st-key-p5_cull_toolbar_card button,
    .st-key-p5_work_detail_nav button,
    .st-key-p5_score_inspector button {{
        white-space: nowrap;
    }}
    """
    + soft_secondary_buttons_css(
        [
            "p5_cull_toolbar_card",
            "p5_score_inspector",
            "p5_work_detail_nav",
            "p5_work_detail_stage",
            "p5_work_detail_panel",
            "p5_work_preview_card",
            "p5_works_gallery_card",
            "p5_cull_grid_card",
            "p5_album_card",
        ]
    )
)


# ==========================
# 图像解码与安全渲染辅助
# ==========================

def _load_decodable_image(image_path):
    """打开并解码图片到内存，返回 (PIL.Image, None) 或 (None, 错误原因)。"""
    if not image_path:
        return None, "路径为空"
    target = Path(image_path)
    try:
        with Image.open(target) as img:
            decoded = ImageOps.exif_transpose(img)
            decoded.load()
            if decoded.mode not in ("RGB", "RGBA", "L"):
                decoded = decoded.convert("RGB")
            return decoded.copy(), None
    except FileNotFoundError:
        return None, f"文件不存在或已被删除（{target.name}）"
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        return None, f"图片损坏或无法解码（{target.name}：{exc}）"


@st.cache_data(max_entries=512, show_spinner=False)
def _encode_thumb_uri(resolved_path: str, size: int, mtime_ns: int, max_px: int = 900) -> str:
    """按文件签名缓存轻量缩略图 Data URI，保证统一画幅比与高速渲染。"""
    del size, mtime_ns
    with Image.open(resolved_path) as img:
        im = ImageOps.exif_transpose(img)
        if im.mode in ("RGBA", "LA", "P"):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (238, 242, 239))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
        buf = BytesIO()
        im.save(buf, format="JPEG", quality=88, optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{b64}"


def _pil_to_data_uri(pil_img: Image.Image, max_px: int = 900) -> str:
    im = pil_img.copy()
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (238, 242, 239))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        im = bg
    elif im.mode != "RGB":
        im = im.convert("RGB")
    im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    buf = BytesIO()
    im.save(buf, format="JPEG", quality=88, optimize=True)
    return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"


def _corner_badge(text: str, *, tone: str = "dark", side: str = "left") -> str:
    """生成图片角落轻浮层徽章（不依赖全局 CSS）。"""
    safe_text = html.escape(str(text))
    pos = "left:8px;" if side == "left" else "right:8px;"
    palettes = {
        "green": f"background:rgba(46,111,78,0.92);color:#FFFFFF;",
        "amber": "background:rgba(166,100,18,0.92);color:#FFFFFF;",
        "dark": "background:rgba(30,42,36,0.78);color:#FFFFFF;",
        "light": f"background:rgba(255,255,255,0.92);color:{TEXT_PRIMARY};box-shadow:0 1px 4px rgba(24,48,36,0.12);",
    }
    style_color = palettes.get(tone, palettes["dark"])
    return (
        f'<span style="position:absolute;top:8px;{pos}padding:3px 9px;border-radius:999px;'
        f'font-size:11px;font-weight:600;line-height:1.3;{style_color}'
        f'backdrop-filter:blur(4px);white-space:nowrap">{safe_text}</span>'
    )


def _render_photo_frame(
    image_path,
    *,
    fallback_path=None,
    mode: str = "card",
    dimmed: bool = False,
    active_ring: bool = False,
    max_px: int = 900,
    overlay_html: str = "",
    missing_text: str = "图片缺失或损坏",
):
    """安全解码并按统一比例框体展示图片；缩略图不可用时自动回退原图。"""
    decoded, primary_err = _load_decodable_image(image_path)
    used_path = image_path
    used_fallback = False

    if decoded is None and fallback_path and str(fallback_path) != str(image_path):
        decoded, fallback_err = _load_decodable_image(fallback_path)
        if decoded is not None:
            used_path = fallback_path
            used_fallback = True
        else:
            primary_err = f"{primary_err}；原图回退亦失败：{fallback_err}"

    box_styles = {
        "card": (
            f"position:relative;width:100%;aspect-ratio:4/3;border-radius:11px;overflow:hidden;"
            f"background:{SURFACE_PANEL};border:none;margin-bottom:8px;"
        ),
        "inspector": (
            f"position:relative;width:100%;aspect-ratio:4/3;border-radius:11px;overflow:hidden;"
            f"background:{SURFACE_PANEL};border:none;margin-bottom:10px;"
        ),
        "mini": (
            f"position:relative;width:100%;aspect-ratio:1/1;border-radius:9px;overflow:hidden;"
            f"background:{SURFACE_PANEL};border:2px solid {PRIMARY if active_ring else 'transparent'};margin-bottom:4px;"
        ),
        "hero": (
            f"position:relative;width:100%;height:380px;border-radius:12px;overflow:hidden;"
            f"background:rgba(220,240,232,0.55);border:none;display:flex;"
            f"align-items:center;justify-content:center;margin-bottom:8px;"
        ),
        "compare": (
            f"position:relative;width:100%;height:320px;border-radius:12px;overflow:hidden;"
            f"background:rgba(220,240,232,0.55);border:none;display:flex;"
            f"align-items:center;justify-content:center;margin-bottom:6px;"
        ),
        "lightbox": (
            f"position:relative;width:100%;height:52vh;border-radius:12px;overflow:hidden;"
            f"background:rgba(220,240,232,0.55);border:none;display:flex;"
            f"align-items:center;justify-content:center;margin:6px 0 10px 0;"
        ),
    }
    container_style = box_styles.get(mode, box_styles["card"])

    if decoded is None:
        placeholder_icon = svg_icon_img("image", TEXT_SECONDARY, size=22, stroke_width=1.8)
        st.html(
            f'<div style="{container_style}display:flex;flex-direction:column;'
            f'align-items:center;justify-content:center;gap:6px;padding:12px;'
            f'text-align:center;color:{TEXT_SECONDARY};font-size:12px">'
            f'{placeholder_icon}<span>暂无可预览图像</span>{overlay_html}</div>'
        )
        st.warning(f"{missing_text}：{primary_err}")
        return False

    try:
        try:
            stat = Path(used_path).stat()
            uri = _encode_thumb_uri(
                str(Path(used_path).resolve()), stat.st_size, stat.st_mtime_ns, max_px=max_px
            )
        except OSError:
            uri = _pil_to_data_uri(decoded, max_px=max_px)

        if mode in ("card", "inspector", "mini"):
            img_style = (
                "width:100%;height:100%;object-fit:cover;object-position:center 20%;display:block;"
            )
        else:
            img_style = "max-width:100%;max-height:100%;width:auto;height:auto;object-fit:contain;display:block;"
        if dimmed:
            img_style += "opacity:0.42;filter:grayscale(35%);"

        st.html(
            f'<div style="{container_style}">'
            f'<img src="{uri}" alt="photo" style="{img_style}"/>{overlay_html}</div>'
        )
        if used_fallback and image_path:
            st.caption("缩略图不可用或已损坏，已回退显示原图。")
        return True
    except Exception as exc:
        st.warning(f"{missing_text}（渲染失败：{exc}）")
        return False


# ==========================
# 跨 Tab 状态同步回调（严格保持测试契约）
# ==========================

def _sync_media_widget_keys(media_id, *, status=None, role=None, note=None, clear_all=False):
    """在回调阶段同步或清理同一 media_id 在所有标签页中的控件状态。"""
    media_id = int(media_id)
    status_suffix = f"_status_{media_id}"
    role_suffix = f"_role_{media_id}"
    note_suffix = f"_note_{media_id}"

    for key in list(st.session_state.keys()):
        if key.endswith(status_suffix):
            if clear_all:
                del st.session_state[key]
            elif status is not None:
                st.session_state[key] = status
        elif key.endswith(role_suffix):
            if clear_all:
                del st.session_state[key]
            elif role is not None:
                st.session_state[key] = role
        elif key.endswith(note_suffix):
            if clear_all:
                del st.session_state[key]
            elif note is not None:
                st.session_state[key] = note


def _on_toggle_favorite(media_id):
    pref = get_media_preference(media_id)
    set_media_preference(media_id, is_favorite=not pref["is_favorite"])


def _on_status_change(media_id, radio_key):
    new_status = st.session_state.get(radio_key, SELECTION_UNSET)
    set_media_preference(media_id, selection_status=new_status)
    _sync_media_widget_keys(media_id, status=new_status)


def _on_toggle_keep_direct(media_id, next_status):
    set_media_preference(media_id, selection_status=next_status)
    _sync_media_widget_keys(media_id, status=next_status)


def _on_clear_preference(media_id):
    clear_media_preference(media_id)
    _sync_media_widget_keys(media_id, clear_all=True)


def _on_save_role_and_note(media_id, role_key, note_key, show_role):
    new_note = st.session_state.get(note_key, "")
    if show_role:
        new_role = st.session_state.get(role_key, "")
        set_media_preference(media_id, preferred_role=new_role, preference_note=new_note)
        _sync_media_widget_keys(media_id, role=new_role, note=new_note)
    else:
        set_media_preference(media_id, preference_note=new_note)
        _sync_media_widget_keys(media_id, note=new_note)


def _jump_to_composition_detail(comp_id: int):
    """在回调中直接切回「合成作品」标签并定位到对应作品详情页。"""
    st.session_state["week6_nav_tab"] = "合成作品"
    st.session_state["selected_comp_id"] = int(comp_id)
    st.session_state["work_gallery_open"] = True


def _back_to_works_gallery():
    """在回调中返回「合成作品」画廊，并锁定停留在「合成作品」标签页。"""
    st.session_state["week6_nav_tab"] = "合成作品"
    st.session_state["work_gallery_open"] = False


def _build_selection_export_csv(items: list[dict]) -> bytes:
    """将当前筛选的收藏/保留清单生成 UTF-8-BOM CSV（只读原图，Excel 打开无乱码）。"""
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["媒体ID", "文件名", "类型", "选片状态", "是否收藏", "质量评分", "偏好角色", "备注", "文件路径"]
    )
    for e in items:
        writer.writerow(
            [
                e.get("media_id", ""),
                e.get("file_name", ""),
                "合成作品" if e.get("is_generated") else "原始照片",
                SELECTION_LABELS.get(e.get("selection_status", SELECTION_UNSET), "未设置"),
                "是" if e.get("is_favorite") else "否",
                f"{e['quality_score']:.1f}" if e.get("quality_score") is not None else "",
                ROLE_DISPLAY_LABELS.get(e.get("preferred_role") or "", ""),
                e.get("preference_note") or "",
                e.get("file_path") or "",
            ]
        )
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _build_selection_export_zip(items: list[dict]) -> tuple[bytes, int]:
    """将当前筛选中本地存在的照片只读打包为 ZIP，并附带选片清单 CSV。"""
    buf = BytesIO()
    used_names: set[str] = set()
    file_count = 0
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("选片清单.csv", _build_selection_export_csv(items))
        for e in items:
            fpath = e.get("file_path")
            if not fpath:
                continue
            p = Path(fpath)
            if not p.is_file():
                continue
            sub_dir = "合成作品" if e.get("is_generated") else "原始照片"
            base_name = p.name
            arc_name = f"{sub_dir}/{base_name}"
            idx = 2
            while arc_name in used_names:
                arc_name = f"{sub_dir}/{p.stem}_{idx}{p.suffix}"
                idx += 1
            used_names.add(arc_name)
            zf.write(p, arcname=arc_name)
            file_count += 1
    return buf.getvalue(), file_count


def _short_time(ts: str | None) -> str:
    if not ts:
        return ""
    return str(ts).replace("T", " ")[:16]


def _group_compositions_by_work(all_comps: list[dict]) -> list[dict]:
    """将扁平作品列表按版本链归并，每个作品只保留一条画廊卡片摘要。"""
    visited_ids: set[int] = set()
    works = []
    for item in all_comps:
        cid = int(item["composition_id"])
        if cid in visited_ids:
            continue
        chain = get_version_chain(cid)
        if not chain:
            continue
        for c in chain:
            visited_ids.add(int(c["composition_id"]))
        root_id = int(chain[0]["composition_id"])
        completed = [c for c in chain if c["status"] == "completed"]
        cover = completed[-1] if completed else chain[-1]
        latest = chain[-1]
        works.append(
            {
                "root_id": root_id,
                "chain": chain,
                "cover": cover,
                "latest": latest,
                "has_failed": any(c["status"] == "failed" for c in chain),
                "latest_failed": latest["status"] == "failed",
                "version_count": len(chain),
            }
        )
    works.sort(key=lambda w: int(w["latest"]["composition_id"]), reverse=True)
    return works


@st.dialog("查看大图与详情", width="large")
def _open_media_dialog(entry: dict):
    """弹窗查看高清原图，支持直接跳转至合成作品详情页。"""
    title = entry.get("display_title") or entry.get("file_name") or "照片预览"
    st.markdown(f"**{title}**")
    _render_photo_frame(
        entry.get("file_path"),
        fallback_path=entry.get("thumbnail_path"),
        mode="lightbox",
        max_px=1400,
        missing_text="图片缺失或损坏",
    )

    meta_parts = [
        SELECTION_LABELS.get(entry.get("selection_status", SELECTION_UNSET), "未标记"),
        "★ 已收藏" if entry.get("is_favorite") else "未收藏",
    ]
    if entry.get("quality_score") is not None:
        meta_parts.append(f"技术分 {entry['quality_score']:.1f}")
    if entry.get("width") and entry.get("height"):
        meta_parts.append(f"{entry['width']}×{entry['height']}")
    st.caption(" · ".join(meta_parts))
    if entry.get("preference_note"):
        st.caption(f"备注：{entry['preference_note']}")

    comp_id = entry.get("source_composition_id")
    if comp_id:
        if st.button(
            "查看作品详情与版本",
            type="primary",
            key=f"dialog_goto_{comp_id}",
            on_click=_jump_to_composition_detail,
            args=(int(comp_id),),
        ):
            st.rerun()

    with st.expander("文件来源与路径", expanded=False):
        st.caption(f"文件名：{entry.get('file_name', '-')}")
        st.code(entry.get("file_path") or "", language=None)


# 三个核心视图采用有状态 Tabs（严格保留 key="week6_nav_tab" 与原标签名）
tab_results, tab_scoring, tab_prefs = st.tabs(
    ["合成作品", "照片选片", "我的收藏与保留"],
    key="week6_nav_tab",
    on_change="rerun",
)


# ==========================================
# 视图 1：合成作品（作品画廊 ↔ 作品详情分层）
# ==========================================

def _render_works_gallery(works: list[dict]):
    with st.container(border=False, key="p5_works_gallery_card"):
        bar_l, bar_r = st.columns([3.0, 1.3], vertical_alignment="center")
        with bar_l:
            with st.container(key="p5_works_filter_wrap"):
                status_filter = st.radio(
                    "作品筛选",
                    ["all", "completed", "failed"],
                    format_func=lambda s: {
                        "all": "全部作品",
                        "completed": "仅看正常完成",
                        "failed": "含失败记录",
                    }[s],
                    horizontal=True,
                    label_visibility="collapsed",
                    key="works_gallery_filter",
                )
        if status_filter == "completed":
            shown = [w for w in works if not w["latest_failed"]]
        elif status_filter == "failed":
            shown = [w for w in works if w["has_failed"]]
        else:
            shown = works

        with bar_r:
            st.html(
                f'<div style="text-align:right;font-size:13px;color:{TEXT_SECONDARY}">'
                f'共 <b style="color:{TEXT_PRIMARY}">{len(shown)}</b> 组作品</div>'
            )

        if not shown:
            empty_state_card("当前筛选条件下没有作品", "可切换上方筛选条件查看全部合成作品。")
            return

        page_size = 6
        total_pages = max(1, (len(shown) + page_size - 1) // page_size)
        page_no = int(st.session_state.get("works_gallery_page", 1))
        if page_no > total_pages:
            page_no = total_pages
        if total_pages > 1:
            p1, p2, _ = st.columns([1.2, 2.0, 3.0], vertical_alignment="center")
            page_no = int(
                p1.number_input(
                    "画廊页码",
                    min_value=1,
                    max_value=total_pages,
                    value=page_no,
                    step=1,
                    key="works_gallery_page",
                )
            )
            p2.caption(f"第 {page_no} / {total_pages} 页（每页最多 {page_size} 组）")

        start = (page_no - 1) * page_size
        page_works = shown[start:start + page_size]

        for row_start in range(0, len(page_works), 3):
            cols = st.columns(3, gap="medium")
            for col_idx, work in enumerate(page_works[row_start:row_start + 3]):
                cover = work["cover"]
                latest = work["latest"]
                cover_pref = get_media_preference(cover["media_id"]) if cover.get("media_id") else {}

                if work["latest_failed"]:
                    if cover["status"] == "completed":
                        left_badge = _corner_badge(
                            f"新版 v{latest['version_no']} 失败 · 显示 v{cover['version_no']}",
                            tone="amber",
                            side="left",
                        )
                    else:
                        left_badge = _corner_badge(
                            f"v{latest['version_no']} 生成失败",
                            tone="amber",
                            side="left",
                        )
                else:
                    left_badge = _corner_badge(
                        f"最新 v{cover['version_no']}", tone="green", side="left"
                    )

                right_parts = []
                if cover_pref.get("is_favorite"):
                    right_parts.append("★")
                if cover_pref.get("selection_status") == SELECTION_KEEP:
                    right_parts.append("✓ 保留")
                right_parts.append(f"{work['version_count']} 版")
                right_badge = _corner_badge(" · ".join(right_parts), tone="light", side="right")

                card_key = f"p5_work_card_{work['root_id']}"
                inject_key_css(
                    f".st-key-{card_key} {{ background: {CARD_BG}; border: 1px solid {CARD_BORDER} !important; "
                    f"border-radius: {RADIUS_CARD} !important; box-shadow: {SHADOW_CARD}; }}"
                )
                with cols[col_idx]:
                    with st.container(border=True, key=card_key):
                        if cover["status"] == "completed":
                            _render_photo_frame(
                                cover.get("output_path"),
                                mode="card",
                                max_px=720,
                                overlay_html=left_badge + right_badge,
                                missing_text="作品封面缺失或损坏",
                            )
                        else:
                            st.html(
                                f'<div style="position:relative;width:100%;aspect-ratio:4/3;border-radius:9px;'
                                f'background:#FEF7EB;border:1px dashed #E9CCA0;display:flex;align-items:center;'
                                f'justify-content:center;color:#94570D;font-size:13px;margin-bottom:8px">'
                                f'暂未生成可用成品{left_badge}{right_badge}</div>'
                            )

                        title_text = (
                            f"{cover['group_name']} · {cover['user_instruction']}"
                            if cover.get("user_instruction")
                            else f"{cover['group_name']} · 作品 #{work['root_id']}"
                        )
                        safe_title = html.escape(title_text)
                        safe_meta = html.escape(
                            f"{cover['operation_label']} · {_short_time(latest['created_at'])}"
                        )
                        st.html(
                            f'<div style="font-size:14px;font-weight:600;color:{TEXT_PRIMARY};'
                            f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="{safe_title}">'
                            f'{safe_title}</div>'
                            f'<div style="font-size:12px;color:{TEXT_SECONDARY};margin:2px 0 8px;'
                            f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{safe_meta}</div>'
                        )
                        btn_label = "查看作品与失败记录" if work["latest_failed"] else "查看作品"
                        if st.button(
                            btn_label,
                            key=f"open_work_{work['root_id']}",
                            width="stretch",
                        ):
                            target_id = (
                                int(latest["composition_id"])
                                if work["latest_failed"]
                                else int(cover["composition_id"])
                            )
                            st.session_state["selected_comp_id"] = target_id
                            st.session_state["work_gallery_open"] = True
                            st.rerun()


def _render_work_detail(selected_id: int):
    detail = get_composition_detail(selected_id)
    if detail is None:
        st.session_state["work_gallery_open"] = False
        st.rerun()
        return

    chain = get_version_chain(selected_id)
    chain_root_id = int(chain[0]["composition_id"]) if chain else int(selected_id)
    latest_completed = get_latest_completed_in_chain(selected_id)
    pref_media_id = detail.get("media_id") or (
        latest_completed.get("media_id") if latest_completed else None
    )
    pref = get_media_preference(pref_media_id) if pref_media_id else {}

    with st.container(border=True, key="p5_work_detail_nav"):
        nav_l, nav_m, nav_r1, nav_r2 = st.columns([1.3, 3.0, 1.0, 1.1], vertical_alignment="center")
        nav_l.button(
            "← 返回作品列表",
            key="back_to_works_gallery",
            on_click=_back_to_works_gallery,
            width="stretch",
        )
        safe_gname = html.escape(str(detail["group_name"]))
        nav_m.html(
            f'<div style="font-size:16px;font-weight:700;color:{TEXT_PRIMARY}">{safe_gname}'
            f'<span style="font-size:12.5px;font-weight:500;color:{TEXT_SECONDARY};margin-left:10px">'
            f'当前 v{detail["version_no"]} · 共 {len(chain)} 个版本</span></div>'
        )
        if pref_media_id:
            nav_r1.button(
                "★ 已收藏" if pref.get("is_favorite") else "☆ 收藏",
                key=f"detail_fav_{pref_media_id}",
                on_click=_on_toggle_favorite,
                args=(int(pref_media_id),),
                width="stretch",
            )
            is_kept = pref.get("selection_status") == SELECTION_KEEP
            next_status = SELECTION_UNSET if is_kept else SELECTION_KEEP
            nav_r2.button(
                "✓ 已保留" if is_kept else "保留作品",
                type="primary" if is_kept else "secondary",
                key=f"detail_keep_{pref_media_id}",
                on_click=_on_toggle_keep_direct,
                args=(int(pref_media_id), next_status),
                width="stretch",
            )

    left_stage, right_panel = st.columns([1.45, 1.0], gap="medium")

    with left_stage:
        with st.container(border=True, key="p5_work_detail_stage", height="stretch"):
            mode_col, info_col = st.columns([2.7, 1.0], vertical_alignment="center")
            with mode_col:
                with st.container(key="p5_detail_mode_wrap"):
                    canvas_mode = st.radio(
                        "画布视图",
                        ["当前成品", "版本对比", "来源照片"],
                        horizontal=True,
                        label_visibility="collapsed",
                        key=f"detail_canvas_mode_{chain_root_id}",
                    )
            with info_col:
                with st.popover("生成详情", width="stretch"):
                    st.caption(
                        f"操作类型：{detail['operation_label']}（{'自动' if detail['mode'] == 'automatic' else '手动'}）"
                    )
                    st.caption(f"创建时间：{_short_time(detail['created_at']) or '-'}")
                    model_display = (
                        detail["model_name"]
                        if detail["model_name"]
                        else "本地智能算法（离线运行）"
                    )
                    instr_display = detail["user_instruction"] if detail["user_instruction"] else "未填写"
                    st.caption(f"处理引擎：{model_display}")
                    st.caption(f"调整说明：{instr_display}")
                    if detail.get("sources"):
                        src_text = "、".join(
                            f"{s['file_name']}（{s['feature_label']}）" for s in detail["sources"]
                        )
                        st.caption(f"参考来源：{src_text}")
                    with st.expander("高级记录（原始参数与文件路径）", expanded=False):
                        prompt_display = detail["prompt"] if detail["prompt"] else "未使用文本提示词"
                        st.caption(f"生成提示词：{prompt_display}")
                        st.caption(f"输出路径：{detail['output_path'] or '未生成输出文件'}")
                        st.code(
                            json.dumps(detail.get("params") or {}, ensure_ascii=False, indent=2),
                            language="json",
                        )

            if canvas_mode == "当前成品":
                if detail["status"] == "failed":
                    st.error(
                        f"版本 v{detail['version_no']} 生成失败：{detail['error_message'] or '未知错误'}。"
                        "旧版本文件与参数均保持完好，可在右侧调整后重试。"
                    )
                    if latest_completed:
                        st.caption(
                            f"以下为你保留的最近可用版本（v{latest_completed['version_no']}）："
                        )
                        _render_photo_frame(
                            latest_completed.get("output_path"),
                            mode="hero",
                            max_px=1100,
                            missing_text="历史可用版本图像缺失或损坏",
                        )
                else:
                    _render_photo_frame(
                        detail.get("output_path"),
                        mode="hero",
                        max_px=1100,
                        missing_text="当前版本结果图缺失或损坏",
                    )
                    note_line = (
                        f"v{detail['version_no']} · {detail['operation_label']} · "
                        f"{_short_time(detail['created_at'])}"
                    )
                    if detail.get("user_instruction"):
                        note_line += f" · {detail['user_instruction']}"
                    st.caption(note_line)

            elif canvas_mode == "版本对比":
                if len(chain) < 2:
                    st.info("当前作品仅有 1 个版本；在右侧生成新版本后，即可在此等大对比差异。")
                    if detail["status"] == "completed":
                        _render_photo_frame(
                            detail.get("output_path"), mode="hero", max_px=1100
                        )
                else:
                    ver_options = {
                        f"v{c['version_no']} · {c['status_label']}（{_short_time(c['created_at']) or '-'}）": c[
                            "composition_id"
                        ]
                        for c in chain
                    }
                    ver_labels = list(ver_options)
                    cmp_c1, cmp_c2 = st.columns(2, gap="small")
                    label_a = cmp_c1.selectbox(
                        "左侧版本",
                        ver_labels,
                        index=0,
                        key=f"cmp_ver_a_{chain_root_id}",
                    )
                    label_b = cmp_c2.selectbox(
                        "右侧版本",
                        ver_labels,
                        index=len(ver_labels) - 1,
                        key=f"cmp_ver_b_{chain_root_id}",
                    )
                    if label_a == label_b:
                        st.info("请选择两个不同的版本进行并排对比。")
                    else:
                        cmp_res = compare_versions(ver_options[label_a], ver_options[label_b])
                        va, vb = cmp_res["version_a"], cmp_res["version_b"]
                        s1, s2 = st.columns(2, gap="small")
                        for side_col, ver_item in ((s1, va), (s2, vb)):
                            with side_col:
                                badge = _corner_badge(
                                    f"v{ver_item['version_no']} · {ver_item['status_label']}",
                                    tone="green" if ver_item["status"] == "completed" else "amber",
                                    side="left",
                                )
                                if ver_item["status"] == "completed":
                                    _render_photo_frame(
                                        ver_item.get("output_path"),
                                        mode="compare",
                                        max_px=800,
                                        overlay_html=badge,
                                        missing_text="该版本图片缺失或损坏",
                                    )
                                else:
                                    err_txt = html.escape(
                                        str(ver_item.get("error_message") or "未产生输出")
                                    )
                                    st.html(
                                        f'<div style="position:relative;width:100%;height:320px;border-radius:10px;'
                                        f'background:#FEF7EB;border:1px dashed #E9CCA0;display:flex;align-items:center;'
                                        f'justify-content:center;padding:14px;text-align:center;color:#94570D;font-size:13px">'
                                        f'生成失败：{err_txt}{badge}</div>'
                                    )
                                if ver_item.get("user_instruction"):
                                    st.caption(f"说明：{ver_item['user_instruction']}")

                        diff_labels = {
                            "blend_mode": "融合方式",
                            "resolved_blend_mode": "实际融合方式",
                            "mouth_strength": "嘴部强度",
                            "eye_strength": "眼部强度",
                            "lighting_strength": "光照强度",
                            "feather": "边缘羽化",
                            "color_strength": "颜色对齐",
                            "warp_strength": "嘴型贴合",
                            "hair_strength": "发色强度",
                            "clothes_strength": "衣色强度",
                            "background_mode": "背景处理",
                            "tone": "整体色调",
                            "tone_strength": "色调强度",
                            "strength": "重绘强度",
                        }
                        diff_parts = [
                            f"{diff_labels[k]}：{a} → {b}"
                            for k, (a, b) in (cmp_res.get("param_diffs") or {}).items()
                            if k in diff_labels
                        ]
                        if diff_parts:
                            st.caption("参数变化：" + " ｜ ".join(diff_parts))
                        elif cmp_res.get("instruction_changed") or cmp_res.get("prompt_changed"):
                            st.caption("调整说明或画面描述已变更。")
                        else:
                            st.caption("这两个版本核心参数相同。")

            else:  # 来源照片
                sources = detail.get("sources") or []
                if not sources:
                    st.info("该版本未关联来源照片记录。")
                else:
                    if detail.get("missing_source_count", 0) > 0:
                        st.warning(
                            "部分原始参考照片已缺失或无法读取，下列记录仍保留历史关联信息。"
                        )
                    src_cols = st.columns(min(2, len(sources)), gap="small")
                    for idx, src in enumerate(sources):
                        with src_cols[idx % len(src_cols)]:
                            role_badge = _corner_badge(
                                src["feature_label"], tone="dark", side="left"
                            )
                            _render_photo_frame(
                                src.get("thumbnail_path"),
                                fallback_path=src.get("file_path"),
                                mode="compare",
                                max_px=700,
                                overlay_html=role_badge,
                                missing_text="来源照片缺失或损坏",
                            )
                            dim_txt = (
                                f" · {src['width']}×{src['height']}"
                                if src.get("width") and src.get("height")
                                else ""
                            )
                            st.caption(f"{src['file_name']}{dim_txt}")
                    st.caption(TRACE_DISCLAIMER)

            st.divider()
            st.markdown(f"**版本历史**（共 {len(chain)} 个版本）")
            for row_s in range(0, len(chain), 5):
                # 始终固定 5 列宽度，避免仅有 1-2 个版本时缩略图与按钮被拉成巨型色块
                vcols = st.columns(5, gap="small")
                for idx, item in enumerate(chain[row_s:row_s + 5]):
                    is_curr = int(item["composition_id"]) == int(selected_id)
                    with vcols[idx]:
                        thumb_path = (
                            item.get("output_path")
                            if item["status"] == "completed"
                            else (latest_completed.get("output_path") if latest_completed else None)
                        )
                        _render_photo_frame(
                            thumb_path,
                            mode="mini",
                            active_ring=is_curr,
                            max_px=240,
                            missing_text="无预览",
                        )
                        btn_txt = f"v{item['version_no']}" + (
                            " ✕" if item["status"] == "failed" else ""
                        )
                        if st.button(
                            btn_txt,
                            type="primary" if is_curr else "secondary",
                            key=f"pick_ver_{chain_root_id}_{item['composition_id']}",
                            width="stretch",
                        ):
                            st.session_state["selected_comp_id"] = int(item["composition_id"])
                            st.rerun()

    preview_state_key = f"regen_preview_{chain_root_id}"
    next_vno = max(int(c["version_no"]) for c in chain) + 1

    with right_panel:
        with st.container(border=True, key="p5_work_detail_panel", height="stretch"):
            st.markdown("**基于当前作品生成新版本**")
            if latest_completed is None:
                st.info("该作品尚未有已完成的基线版本，无法从此链继续重生成。")
                return

            st.caption(
                f"将基于最新已完成版本 **v{latest_completed['version_no']}** 生成新版本 **v{next_vno}**，"
                "旧版本图片、来源与参数均保留不变。调整滑块后可先「预览效果」，满意再保存。"
            )
            lp = dict(latest_completed.get("params") or {})
            op_kind = latest_completed.get("operation_type") or "fusion"
            single_base_fusion = (
                op_kind in ("fusion", "quick_compose")
                and len(latest_completed.get("sources") or []) <= 1
            )
            if single_base_fusion:
                st.info(
                    "当前作品仅包含 1 张底图、未绑定表情或光线参考图，融合参数已自动锁定；"
                    "如需明显调整效果，请先在「AI 合成」页选择参考照片后再保存。"
                )
            engine_status = get_engine_status()
            caps = engine_status.get("capabilities") or {}

            blocked_msg = None
            if op_kind in ("recolor", "region_edit") and not caps.get(
                "region_segmentation", {}
            ).get("available"):
                blocked_msg = "当前环境未配置人像分割模型，此类型暂不可重新生成。"
            elif op_kind in ("generative_redraw", "generative_variant") and not caps.get(
                "generative_redraw", {}
            ).get("available"):
                blocked_msg = "当前环境未配置生成式重绘模型，此类型暂不可重新生成。"
            if blocked_msg:
                st.warning(blocked_msg)

            with st.form(key=f"regenerate_form_{chain_root_id}", border=False):
                regen_mode = st.selectbox(
                    "生成模式",
                    ["automatic", "manual"],
                    index=0 if latest_completed["mode"] == "automatic" else 1,
                    format_func=lambda m: "自动调整" if m == "automatic" else "手动调整",
                )
                regen_instruction = st.text_input(
                    "本次调整说明（可选）",
                    value=latest_completed.get("user_instruction", ""),
                    placeholder="例如：笑容再自然一点、光线稍微提亮",
                )

                param_overrides = {}
                if op_kind in ("fusion", "quick_compose"):
                    r1, r2 = st.columns(2)
                    param_overrides["mouth_strength"] = r1.slider(
                        "嘴部强度",
                        0.0,
                        1.0,
                        float(
                            lp["mouth_strength"] if lp.get("mouth_strength") is not None else 1.0
                        ),
                        0.05,
                        disabled=single_base_fusion,
                    )
                    param_overrides["lighting_strength"] = r2.slider(
                        "光线强度",
                        0.0,
                        1.0,
                        float(
                            lp["lighting_strength"]
                            if lp.get("lighting_strength") is not None
                            else 0.6
                        ),
                        0.05,
                        disabled=single_base_fusion,
                    )
                    with st.expander("更多融合微调参数", expanded=False):
                        blend_choices = ["auto", "alpha", "poisson", "multiband", "fidelity"]
                        cur_bm = lp.get("blend_mode", "auto")
                        if cur_bm not in blend_choices:
                            cur_bm = "auto"
                        param_overrides["blend_mode"] = st.selectbox(
                            "融合方式",
                            blend_choices,
                            index=blend_choices.index(cur_bm),
                            format_func=lambda b: {
                                "auto": "智能匹配",
                                "alpha": "柔和过渡",
                                "poisson": "自然融合",
                                "multiband": "光影保持",
                                "fidelity": "高度保真",
                            }[b],
                            disabled=single_base_fusion,
                        )
                        a1, a2 = st.columns(2)
                        param_overrides["eye_strength"] = a1.slider(
                            "眼部强度",
                            0.0,
                            1.0,
                            float(
                                lp["eye_strength"] if lp.get("eye_strength") is not None else 0.0
                            ),
                            0.05,
                            disabled=single_base_fusion,
                        )
                        param_overrides["feather"] = a2.slider(
                            "边缘羽化",
                            0,
                            30,
                            int(lp["feather"] if lp.get("feather") is not None else 9),
                            1,
                            disabled=single_base_fusion,
                        )
                        a3, a4 = st.columns(2)
                        param_overrides["warp_strength"] = a3.slider(
                            "嘴型贴合度",
                            0.0,
                            1.0,
                            float(
                                lp["warp_strength"] if lp.get("warp_strength") is not None else 0.0
                            ),
                            0.05,
                            disabled=single_base_fusion,
                        )
                        param_overrides["color_strength"] = a4.slider(
                            "肤色一致度",
                            0.0,
                            1.0,
                            float(
                                lp["color_strength"]
                                if lp.get("color_strength") is not None
                                else 1.0
                            ),
                            0.05,
                            disabled=single_base_fusion,
                        )
                        param_overrides["auto_fix"] = st.checkbox(
                            "生成后自动质检优化",
                            value=bool(True if lp.get("auto_fix") is None else lp["auto_fix"]),
                            disabled=single_base_fusion,
                        )
                    regen_prompt = latest_completed["prompt"]
                elif op_kind in ("recolor", "region_edit"):
                    r1, r2 = st.columns(2)
                    param_overrides["hair_strength"] = r1.slider(
                        "发色调整强度",
                        0.0,
                        1.0,
                        float(
                            lp["hair_strength"] if lp.get("hair_strength") is not None else 0.75
                        ),
                        0.05,
                    )
                    param_overrides["clothes_strength"] = r2.slider(
                        "衣色调整强度",
                        0.0,
                        1.0,
                        float(
                            lp["clothes_strength"]
                            if lp.get("clothes_strength") is not None
                            else 0.75
                        ),
                        0.05,
                    )
                    regen_prompt = latest_completed["prompt"]
                else:
                    regen_prompt = st.text_area("画面描述词", value=latest_completed["prompt"])

                regen_btn = st.form_submit_button(
                    "创建新版本并重新生成", type="primary", width="stretch"
                )
                preview_btn = st.form_submit_button(
                    "预览新参数效果（暂不保存）", width="stretch"
                )

            if preview_btn:
                try:
                    with st.spinner("正在按新参数生成临时预览（不会入库）..."):
                        prev_outcome = preview_regeneration(
                            latest_completed["composition_id"],
                            mode=regen_mode,
                            user_instruction=regen_instruction,
                            prompt=regen_prompt,
                            params=param_overrides if param_overrides else None,
                        )
                    if prev_outcome["ok"]:
                        st.session_state[preview_state_key] = prev_outcome
                        st.toast("临时预览已生成（尚未保存为新版本）")
                    else:
                        st.error(f"预览生成失败：{prev_outcome['error']}")
                except EngineNotReadyError:
                    st.warning("当前环境未就绪，无法预览此类型的重新生成。")
                except (VersionConflictError, ValueError) as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(f"预览出现异常：{exc}")

            if regen_btn:
                st.session_state.pop(preview_state_key, None)
                try:
                    outcome = regenerate_composition(
                        latest_completed["composition_id"],
                        mode=regen_mode,
                        user_instruction=regen_instruction,
                        prompt=regen_prompt,
                        params=param_overrides if param_overrides else None,
                    )
                    if outcome["ok"]:
                        new_comp = outcome["composition"]
                        st.session_state["selected_comp_id"] = int(new_comp["composition_id"])
                        st.toast(f"已生成 v{new_comp['version_no']}，旧版本已保留")
                        st.rerun()
                    else:
                        st.error(
                            f"生成失败（旧版本 v{latest_completed['version_no']} 完好）：{outcome['error']}"
                        )
                except EngineNotReadyError:
                    st.warning("当前环境未就绪，无法执行此类型的重新生成。")
                except (VersionConflictError, ValueError) as exc:
                    st.error(str(exc))
                except Exception as exc:
                    st.error(f"重新生成出现异常：{exc}")

    cached_preview = st.session_state.get(preview_state_key)
    if (
        latest_completed is not None
        and cached_preview
        and int(cached_preview.get("parent_composition_id", -1))
        == int(latest_completed["composition_id"])
    ):
        with st.container(border=True, key="p5_work_preview_card"):
            st.markdown("**新参数临时预览（尚未保存，不占版本号）**")
            p_left, p_right = st.columns(2, gap="medium")
            with p_left:
                _render_photo_frame(
                    latest_completed.get("output_path"),
                    mode="compare",
                    max_px=640,
                    overlay_html=_corner_badge(
                        f"当前 v{latest_completed['version_no']}", tone="dark", side="left"
                    ),
                    missing_text="当前版本图片缺失",
                )
            with p_right:
                try:
                    prev_pil = Image.open(BytesIO(cached_preview["image_bytes"]))
                    prev_uri = _pil_to_data_uri(prev_pil, max_px=640)
                    badge_new = _corner_badge("新参数预览（未入库）", tone="green", side="left")
                    st.html(
                        f'<div style="position:relative;width:100%;height:320px;border-radius:10px;'
                        f'overflow:hidden;background:#EDF2EE;border:1px solid {CARD_BORDER};'
                        f'display:flex;align-items:center;justify-content:center;margin-bottom:6px">'
                        f'<img src="{prev_uri}" alt="preview" style="max-width:100%;max-height:100%;'
                        f'object-fit:contain;display:block"/>{badge_new}</div>'
                    )
                except Exception:
                    st.image(cached_preview["image_bytes"], width="stretch")

            act1, act2 = st.columns(2, gap="small")
            if act1.button(
                f"满意，保存为 v{next_vno}",
                type="primary",
                key=f"commit_preview_{chain_root_id}_{latest_completed['composition_id']}",
                width="stretch",
            ):
                try:
                    snap = dict(cached_preview)
                    outcome = regenerate_composition(
                        latest_completed["composition_id"],
                        mode=snap["mode"],
                        user_instruction=snap["user_instruction"],
                        prompt=snap["prompt"],
                        model_name=snap["model_name"],
                        params=snap["params"],
                        engine_fn=lambda _req, _s=snap: {
                            "image_bytes": _s["image_bytes"],
                            "prompt": _s["prompt"],
                            "model_name": _s["model_name"],
                            "params": _s["params"],
                        },
                    )
                    if outcome["ok"]:
                        st.session_state.pop(preview_state_key, None)
                        new_comp = outcome["composition"]
                        st.session_state["selected_comp_id"] = int(
                            new_comp["composition_id"]
                        )
                        st.toast(f"已正式保存为 v{new_comp['version_no']}，旧版本已保留")
                        st.rerun()
                    else:
                        st.error(f"保存失败：{outcome['error']}")
                except Exception as exc:
                    st.error(f"保存预览失败：{exc}")
            if act2.button(
                "放弃预览",
                key=f"discard_preview_{chain_root_id}_{latest_completed['composition_id']}",
                width="stretch",
            ):
                st.session_state.pop(preview_state_key, None)
                st.rerun()


with tab_results:
    all_compositions = list_compositions()
    if not all_compositions:
        empty_state_card(
            "还没有已保存的合成作品",
            "请先前往「AI 合成」页面预览并保存作品，完成后将在此展示作品画廊与版本历史。",
        )
    else:
        works = _group_compositions_by_work(all_compositions)
        if st.session_state.get("work_gallery_open"):
            sel_id = st.session_state.get("selected_comp_id")
            if sel_id is None and works:
                sel_id = works[0]["cover"]["composition_id"]
                st.session_state["selected_comp_id"] = sel_id
            _render_work_detail(int(sel_id))
        else:
            _render_works_gallery(works)


# ==========================================
# 视图 2：照片选片（图 2 左右宽窄分栏：左 3 列网格 + 右评分详情面板）
# ==========================================

def _render_score_inspector_panel(
    item: dict,
    *,
    is_rec: bool,
    chosen_group_key: str,
    key_prefix: str,
) -> None:
    """渲染图 2 风格右侧评分详情面板（大号森林绿评分 + 浅绿底条对勾原因清单 + 底部主操作区）。"""
    mid = int(item["id"])
    is_kept = item["selection_status"] == SELECTION_KEEP
    is_ignored = item["selection_status"] == SELECTION_IGNORE
    safe_name = html.escape(str(item["file_name"]))

    with st.container(border=True, key="p5_score_inspector"):
        if is_kept:
            status_badge = semantic_badge_html("✓ 我已保留", "best")
        elif is_ignored:
            status_badge = semantic_badge_html("已忽略", "neutral")
        elif is_rec and item["has_score"]:
            status_badge = semantic_badge_html("建议保留", "best")
        elif item["has_score"]:
            status_badge = semantic_badge_html("已评分", "slate")
        else:
            status_badge = semantic_badge_html("待评分", "neutral")

        st.html(
            f'<div style="display:flex;align-items:center;justify-content:space-between;'
            f'gap:8px;padding-bottom:8px;margin-bottom:10px;border-bottom:1px solid {DIVIDER_HAIRLINE}">'
            f'<span style="font-size:15px;font-weight:700;color:{TEXT_PRIMARY}">评分详情</span>'
            f'{status_badge}</div>'
        )

        _render_photo_frame(
            item.get("thumbnail_path"),
            fallback_path=item.get("file_path"),
            mode="inspector",
            dimmed=is_ignored,
            max_px=640,
            missing_text="照片缺失或无法读取",
        )

        dims_txt = (
            f"{item['width']}×{item['height']}"
            if item.get("width") and item.get("height")
            else "分辨率未记录"
        )
        st.html(
            f'<div style="font-size:13.5px;font-weight:600;color:{TEXT_PRIMARY};'
            f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="{safe_name}">'
            f'{safe_name}</div>'
            f'<div style="font-size:12px;color:{TEXT_SECONDARY};margin-top:2px;margin-bottom:10px">'
            f'{html.escape(dims_txt)}</div>'
        )

        # 大号森林绿综合评分展示块
        if item["has_score"]:
            score_val = f"{item['score']:.1f}"
            score_caption = "综合质量分（满分 100）"
            sub_metrics = (
                f'<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:10px">'
                f'<div style="background:#FFFFFF;border:none;border-radius:9px;padding:7px 8px;text-align:center;'
                f'box-shadow:0 1px 3px rgba(24,48,36,0.04)">'
                f'<div style="font-size:11px;color:{TEXT_SECONDARY}">清晰度</div>'
                f'<div style="font-size:14px;font-weight:700;color:{TEXT_PRIMARY}">{item["sharpness"]:.0f}</div></div>'
                f'<div style="background:#FFFFFF;border:none;border-radius:9px;padding:7px 8px;text-align:center;'
                f'box-shadow:0 1px 3px rgba(24,48,36,0.04)">'
                f'<div style="font-size:11px;color:{TEXT_SECONDARY}">曝光</div>'
                f'<div style="font-size:14px;font-weight:700;color:{TEXT_PRIMARY}">{item["exposure"]:.0f}</div></div>'
                f'<div style="background:#FFFFFF;border:none;border-radius:9px;padding:7px 8px;text-align:center;'
                f'box-shadow:0 1px 3px rgba(24,48,36,0.04)">'
                f'<div style="font-size:11px;color:{TEXT_SECONDARY}">分辨率</div>'
                f'<div style="font-size:14px;font-weight:700;color:{TEXT_PRIMARY}">{item["resolution"]:.0f}</div></div>'
                f'</div>'
            )
        else:
            score_val = "--"
            score_caption = "尚未评分，点击上方「开始质量评分」"
            sub_metrics = ""

        st.html(
            f'<div style="background:{SURFACE_PANEL};border:none;border-radius:12px;'
            f'padding:13px 14px;margin-bottom:12px">'
            f'<div style="display:flex;align-items:baseline;gap:6px">'
            f'<span style="font-size:36px;font-weight:700;color:{PRIMARY};line-height:1.05;'
            f'letter-spacing:-0.8px">{score_val}</span>'
            f'<span style="font-size:13px;font-weight:600;color:{PRIMARY_HOVER}">分</span>'
            f'</div>'
            f'<div style="font-size:11.5px;color:{TEXT_SECONDARY};margin-top:4px">{score_caption}</div>'
            f'{sub_metrics}</div>'
        )

        # 浅绿底条 + 绿色对勾的评分原因清单（无硬边框）
        check_img = svg_icon_img("check_sm", PRIMARY, size=14, stroke_width=2.6)
        reasons = item.get("reasons") or []
        if item["has_score"] and reasons:
            reason_rows = "".join(
                f'<div style="display:flex;align-items:flex-start;gap:8px;padding:8px 11px;'
                f'border-radius:10px;background:{HIGHLIGHT_BG};border:none;'
                f'margin-bottom:6px;font-size:12.5px;color:{PRIMARY_HOVER};line-height:1.4">'
                f'<span style="margin-top:2px;flex-shrink:0">{check_img}</span>'
                f'<span>{html.escape(str(r))}</span></div>'
                for r in reasons
            )
        else:
            reason_rows = (
                f'<div style="padding:9px 11px;border-radius:10px;background:{SURFACE_PANEL};'
                f'border:none;font-size:12px;color:{TEXT_SECONDARY};'
                f'margin-bottom:8px">点击上方「开始质量评分」后，将在此列出清晰度、曝光与构图原因。</div>'
            )
        st.html(
            f'<div style="font-size:12.5px;font-weight:600;color:{TEXT_PRIMARY};margin-bottom:6px">'
            f'评分原因</div>{reason_rows}'
        )

        if item.get("preference_note"):
            st.caption(f"备注：{item['preference_note']}")

        # 底部主操作区
        next_keep_status = SELECTION_UNSET if is_kept else SELECTION_KEEP
        st.button(
            "✓ 已保留（点击取消）" if is_kept else "保留此照片",
            type="primary",
            key=f"p5_inspector_keep_{chosen_group_key}_{mid}",
            on_click=_on_toggle_keep_direct,
            args=(mid, next_keep_status),
            width="stretch",
        )
        sub_b1, sub_b2 = st.columns(2, gap="small")
        sub_b1.button(
            "★ 已收藏" if item["is_favorite"] else "☆ 收藏",
            key=f"p5_inspector_fav_{chosen_group_key}_{mid}",
            on_click=_on_toggle_favorite,
            args=(mid,),
            width="stretch",
        )
        if sub_b2.button(
            "查看大图",
            key=f"p5_inspector_zoom_{chosen_group_key}_{mid}",
            width="stretch",
        ):
            _open_media_dialog(
                {
                    "media_id": mid,
                    "display_title": item["file_name"],
                    "file_name": item["file_name"],
                    "file_path": item.get("file_path"),
                    "thumbnail_path": item.get("thumbnail_path"),
                    "selection_status": item["selection_status"],
                    "is_favorite": item["is_favorite"],
                    "quality_score": item["score"] if item["has_score"] else None,
                    "width": item.get("width"),
                    "height": item.get("height"),
                    "preference_note": item.get("preference_note"),
                }
            )


with tab_scoring:
    manual_groups = list_manual_groups()
    detected_groups = list_detected_groups()
    manual_name_counts = {}
    for g in manual_groups:
        gname = str(g["group_name"])
        manual_name_counts[gname] = manual_name_counts.get(gname, 0) + 1

    group_entries = {}
    for g in manual_groups:
        gid = int(g["group_id"])
        gname = str(g["group_name"])
        key = f"manual_{gid}"
        label = (
            f"{gname} · 组#{gid}（{len(g['members'])} 张）"
            if manual_name_counts.get(gname, 0) > 1
            else f"{gname}（{len(g['members'])} 张）"
        )
        group_entries[key] = {"label": label, "members": g["members"]}

    for g in detected_groups:
        gid = int(g["group_id"])
        kind = str(g["kind"])
        key = f"detected_{kind}_{gid}"
        label = f"{kind}候选组 #{gid}（{len(g['members'])} 张）"
        group_entries[key] = {"label": label, "members": g["members"]}

    if not group_entries:
        empty_state_card(
            "还没有可供选片的照片组",
            "请先在「照片分组」或「重复检测」建立或保存照片组，即可在此评分与挑选保留照片。",
        )
    else:
        with st.container(border=True, key="p5_cull_toolbar_card"):
            top1, top2, top3, top4 = st.columns(
                [2.3, 1.25, 1.05, 1.4], vertical_alignment="center", gap="small"
            )
            chosen_group_key = top1.selectbox(
                "选择照片组",
                list(group_entries),
                format_func=lambda k: group_entries[k]["label"] if k in group_entries else str(k),
                label_visibility="collapsed",
                key="week6_group_select",
            )
            members = group_entries[chosen_group_key]["members"]
            originals = [
                m for m in members if m.get("file_type") == "image" and not m.get("is_generated")
            ]

            analyze_clicked = top2.button(
                "开始质量评分",
                type="primary",
                disabled=len(originals) == 0,
                width="stretch",
            )

            global_pref = get_global_preferences()
            with top3.popover("选片设置", width="stretch"):
                with st.form("global_pref_form"):
                    priority_keys = list(VALID_SCORE_PRIORITIES)
                    new_priority = st.selectbox(
                        "排序优先级",
                        priority_keys,
                        index=priority_keys.index(global_pref["score_priority"]),
                        format_func=lambda k: SCORE_PRIORITY_LABELS[k],
                    )
                    new_default_note = st.text_input(
                        "我的选片习惯备注",
                        value=global_pref["default_note"],
                        placeholder="例如：优先保留清晰且光线自然的几张",
                    )
                    st.caption("系统默认支持同时保留多张满意照片。")
                    if st.form_submit_button("保存排序偏好"):
                        save_global_preferences(
                            score_priority=new_priority,
                            default_note=new_default_note,
                        )
                        st.toast("已保存排序偏好")
                        st.rerun()
                include_roles = st.checkbox(
                    "显示合成角色建议（底图 / 人脸 / 背景）",
                    value=False,
                    key="cull_show_roles",
                )

            if analyze_clicked:
                with st.spinner("正在评估组内照片清晰度与曝光……"):
                    summary = score_group_photos(members, force=True)
                if summary["errors"]:
                    st.warning(
                        f"有 {len(summary['errors'])} 张照片未能评分，其余照片已正常完成。"
                    )
                    with st.expander("查看未评分文件详情"):
                        for err in summary["errors"]:
                            st.text(err)
                else:
                    st.toast(f"已完成 {len(summary['scores'])} 张照片的技术评分")

            if originals:
                view = build_selection_view(members, include_roles=include_roles)
                with top4:
                    st.html(
                        f'<div style="text-align:right;font-size:13px;color:{TEXT_SECONDARY};white-space:nowrap">'
                        f'共 <b style="color:{TEXT_PRIMARY}">{view["total_originals"]}</b> 张 · '
                        f'已保留 <b style="color:{PRIMARY}">{view["kept_count"]}</b> · '
                        f'★ {view["favorite_count"]}</div>'
                    )

                guidance_parts = []
                if view["recommended_candidates"]:
                    cand_names = "、".join(
                        html.escape(item["file_name"]) for item in view["recommended_candidates"]
                    )
                    guidance_parts.append(
                        f"算法推荐（仅按清晰度与曝光参考）：<b style='color:{TEXT_PRIMARY}'>{cand_names}</b>"
                    )
                kept_names = [
                    html.escape(x["file_name"])
                    for x in view["items"]
                    if x["selection_status"] == SELECTION_KEEP
                ]
                if kept_names:
                    guidance_parts.append(
                        f"我已保留（{len(kept_names)} 张）：<b style='color:{PRIMARY}'>{'、'.join(kept_names)}</b>"
                    )
                guidance_parts.append("重评分不会覆盖人工标记，忽略也不会删除原图。")
                st.html(
                    f'<div style="font-size:12.5px;color:{TEXT_SECONDARY};margin-top:6px;line-height:1.5">'
                    f'{" ｜ ".join(guidance_parts)}</div>'
                )
            else:
                view = None

        if not originals or view is None:
            empty_state_card(
                "该照片组中没有可用于选片的原始照片",
                "视频与已合成作品不计入原始选片，请切换其他照片组。",
            )
        else:
            if include_roles and view["role_recommendations"]:
                rec = view["role_recommendations"]
                with st.expander("合成输入参考建议（算法建议与人工指定分开标注）", expanded=True):
                    best = rec["best"]
                    auto_best = rec.get("auto_best", best)
                    role_sources = rec.get("role_sources", {})
                    r_cols = st.columns(3)
                    for col, (role_key, role_label) in zip(
                        r_cols, [("base", "底图"), ("face", "人脸"), ("background", "背景")]
                    ):
                        src_kind = role_sources.get(role_key)
                        chosen = best.get(role_key)
                        auto_pick = auto_best.get(role_key)
                        if src_kind == "manual" and chosen:
                            col.write(f"**{role_label}（你已指定）：** {chosen['file_name']}")
                            if auto_pick and auto_pick.get("media_id") != chosen.get("media_id"):
                                col.caption(f"算法参考：{auto_pick['file_name']}")
                        elif src_kind == "manual_unavailable":
                            col.write(f"**{role_label}（你已指定）：** 当前不可用")
                            if auto_pick:
                                col.caption(f"算法可选：{auto_pick['file_name']}")
                        elif chosen:
                            col.write(f"**{role_label}（算法建议）：** {chosen['file_name']}")
                        else:
                            col.write(
                                f"**{role_label}：** {'未检测到人脸' if role_key == 'face' else '暂无可用'}"
                            )
                    for warn in rec.get("warnings", []):
                        st.warning(warn)
                    for err in rec.get("errors", []):
                        st.warning(f"已跳过无法读取的照片：{err}")

            # 筛选与分页
            rec_ids = {int(x["id"]) for x in view["recommended_candidates"]}

            # 图 2 左右宽窄分栏：左侧 3 列照片网格 + 右侧当前选中照片评分详情面板
            grid_col, inspector_col = st.columns([3.15, 1.15], gap="medium")

            with grid_col:
                with st.container(border=False, key="p5_cull_grid_card"):
                    f_col1, f_col2 = st.columns([2.5, 1.2], vertical_alignment="center")
                    with f_col1:
                        with st.container(key="p5_cull_filter_wrap"):
                            cull_filter = st.radio(
                                "选片列表筛选",
                                ["all", "keep", "active"],
                                format_func=lambda f: {
                                    "all": "全部照片",
                                    "keep": "只看已保留",
                                    "active": "隐藏已忽略",
                                }[f],
                                horizontal=True,
                                label_visibility="collapsed",
                                key="cull_status_filter",
                            )
                    if cull_filter == "keep":
                        display_items = [
                            x for x in view["items"] if x["selection_status"] == SELECTION_KEEP
                        ]
                    elif cull_filter == "active":
                        display_items = [
                            x for x in view["items"] if x["selection_status"] != SELECTION_IGNORE
                        ]
                    else:
                        display_items = view["items"]

                    page_size = 6
                    total_pages = max(1, (len(display_items) + page_size - 1) // page_size)
                    cur_page = 1
                    if total_pages > 1:
                        cur_page = int(
                            f_col2.number_input(
                                f"页码（共 {total_pages} 页）",
                                min_value=1,
                                max_value=total_pages,
                                value=min(int(st.session_state.get("cull_page_no", 1)), total_pages),
                                step=1,
                                key="cull_page_no",
                            )
                        )
                    start_idx = (cur_page - 1) * page_size
                    page_items = display_items[start_idx:start_idx + page_size]

                    # 确定右侧评分详情面板当前展示的照片
                    inspect_state_key = f"cull_selected_mid_{chosen_group_key}"
                    page_mids = [int(x["id"]) for x in page_items]
                    active_cull_mid = st.session_state.get(inspect_state_key)
                    if active_cull_mid not in page_mids:
                        rec_in_page = [m for m in page_mids if m in rec_ids]
                        active_cull_mid = (
                            rec_in_page[0]
                            if rec_in_page
                            else (page_mids[0] if page_mids else None)
                        )
                        if active_cull_mid is not None:
                            st.session_state[inspect_state_key] = active_cull_mid

                    if not page_items:
                        empty_state_card("当前筛选下没有照片", "可切换为「全部照片」查看组内所有原图。")
                    else:
                        key_prefix = f"group_{chosen_group_key}"
                        for row_start in range(0, len(page_items), 3):
                            cols = st.columns(3, gap="small")
                            for offset, item in enumerate(page_items[row_start:row_start + 3]):
                                mid = int(item["id"])
                                is_ignored = item["selection_status"] == SELECTION_IGNORE
                                is_kept = item["selection_status"] == SELECTION_KEEP
                                is_rec = mid in rec_ids and not is_ignored
                                is_selected_card = mid == active_cull_mid
                                highlight_border = (is_rec or is_kept) and not is_ignored

                                card_key = f"p5_cull_card_{chosen_group_key}_{mid}"
                                radio_wrap_key = f"p5_radio_wrap_{chosen_group_key}_{mid}"
                                border_rule = (
                                    f"2px solid {PRIMARY}"
                                    if is_selected_card
                                    else f"1px solid {CARD_BORDER}"
                                )
                                shadow_rule = (
                                    "0 8px 26px -4px rgba(22, 163, 74, 0.24), 0 0 0 2px rgba(22, 163, 74, 0.12)"
                                    if is_selected_card
                                    else SHADOW_CARD
                                )
                                inject_key_css(
                                    f"""
                                    .st-key-{card_key} {{
                                        background: {CARD_BG};
                                        border: {border_rule} !important;
                                        border-radius: {RADIUS_CARD} !important;
                                        box-shadow: {shadow_rule};
                                    }}
                                    .st-key-{card_key} button {{
                                        white-space: nowrap !important;
                                        padding-left: 6px !important;
                                        padding-right: 6px !important;
                                    }}
                                    .st-key-{radio_wrap_key} div[role="radiogroup"] {{
                                        display: flex !important;
                                        flex-wrap: nowrap !important;
                                        gap: 3px !important;
                                        width: 100%;
                                        background: {SURFACE_SUBTLE};
                                        border-radius: 10px;
                                        padding: 3px;
                                    }}
                                    .st-key-{radio_wrap_key} div[role="radiogroup"] label {{
                                        flex: 1 1 0;
                                        justify-content: center;
                                        background: transparent !important;
                                        border: none !important;
                                        border-radius: 7px !important;
                                        padding: 4px 5px !important;
                                        margin: 0 !important;
                                        transition: background 0.15s ease, box-shadow 0.15s ease;
                                    }}
                                    .st-key-{radio_wrap_key} div[role="radiogroup"] label:has(input:checked) {{
                                        background: #FFFFFF !important;
                                        border: none !important;
                                        box-shadow: 0 1px 3px rgba(24, 48, 36, 0.12) !important;
                                    }}
                                    .st-key-{radio_wrap_key} div[role="radiogroup"] label > div:first-child:not(:last-child) {{
                                        display: none !important;
                                    }}
                                    .st-key-{radio_wrap_key} div[role="radiogroup"] label p {{
                                        white-space: nowrap !important;
                                        font-size: 11.5px !important;
                                        color: {TEXT_SECONDARY} !important;
                                        margin: 0 !important;
                                    }}
                                    .st-key-{radio_wrap_key} div[role="radiogroup"] label:has(input:checked) p {{
                                        color: {PRIMARY} !important;
                                        font-weight: 600 !important;
                                    }}
                                    """
                                )

                                with cols[offset]:
                                    with st.container(border=True, key=card_key):
                                        left_badge = ""
                                        if is_ignored:
                                            left_badge = _corner_badge("已忽略", tone="dark", side="left")
                                        elif is_kept:
                                            left_badge = _corner_badge("✓ 已保留", tone="green", side="left")
                                        elif is_rec and item["has_score"]:
                                            left_badge = _corner_badge("建议保留", tone="green", side="left")
                                        elif item["has_score"]:
                                            left_badge = _corner_badge(
                                                f"{item['score']:.0f}分",
                                                tone="amber" if item["score"] < 55 else "dark",
                                                side="left",
                                            )

                                        right_badge = (
                                            _corner_badge("★", tone="light", side="right")
                                            if item["is_favorite"]
                                            else ""
                                        )

                                        _render_photo_frame(
                                            item.get("thumbnail_path"),
                                            fallback_path=item.get("file_path"),
                                            mode="card",
                                            dimmed=is_ignored,
                                            max_px=640,
                                            overlay_html=left_badge + right_badge,
                                            missing_text="照片缺失或无法读取",
                                        )

                                        # 卡片底部：文件名 + 森林绿加粗评分
                                        safe_fname = html.escape(str(item["file_name"]))
                                        score_display = (
                                            f'<span style="font-size:14px;font-weight:700;color:{PRIMARY};flex-shrink:0">'
                                            f'{item["score"]:.1f} 分</span>'
                                            if item["has_score"]
                                            else f'<span style="font-size:11.5px;color:{TEXT_SECONDARY};flex-shrink:0">待评分</span>'
                                        )
                                        st.html(
                                            f'<div style="display:flex;align-items:center;justify-content:space-between;'
                                            f'gap:6px;margin-bottom:6px">'
                                            f'<span style="font-size:12.5px;font-weight:600;color:{TEXT_PRIMARY};'
                                            f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0" '
                                            f'title="{safe_fname}">{safe_fname}</span>'
                                            f'{score_display}</div>'
                                        )

                                        # 紧凑操作条：右侧面板选中 + 收藏 + 详情弹窗（含角色/备注/重置契约）
                                        b_sel, b_fav, b_more = st.columns(
                                            [1.15, 0.65, 1.35], gap="small"
                                        )
                                        if b_sel.button(
                                            "查看中" if is_selected_card else "看评分",
                                            type="primary" if is_selected_card else "secondary",
                                            key=f"{key_prefix}_inspect_{mid}",
                                            width="stretch",
                                        ):
                                            st.session_state[inspect_state_key] = mid
                                            st.rerun()

                                        b_fav.button(
                                            "★" if item["is_favorite"] else "☆",
                                            key=f"{key_prefix}_fav_{mid}",
                                            on_click=_on_toggle_favorite,
                                            args=(mid,),
                                            width="stretch",
                                        )

                                        with b_more.popover("详情", width="stretch"):
                                            if st.button(
                                                "查看大图",
                                                key=f"{key_prefix}_zoom_{mid}",
                                                width="stretch",
                                            ):
                                                _open_media_dialog(
                                                    {
                                                        "media_id": mid,
                                                        "display_title": item["file_name"],
                                                        "file_name": item["file_name"],
                                                        "file_path": item.get("file_path"),
                                                        "thumbnail_path": item.get("thumbnail_path"),
                                                        "selection_status": item["selection_status"],
                                                        "is_favorite": item["is_favorite"],
                                                        "quality_score": (
                                                            item["score"] if item["has_score"] else None
                                                        ),
                                                        "width": item.get("width"),
                                                        "height": item.get("height"),
                                                        "preference_note": item.get("preference_note"),
                                                    }
                                                )
                                            if item["has_score"]:
                                                st.caption(
                                                    f"清晰度 {item['sharpness']:.1f} ｜ 曝光 {item['exposure']:.1f} ｜ "
                                                    f"分辨率 {item['resolution']:.1f}（{item['width']}×{item['height']}）"
                                                )

                                            pref = get_media_preference(mid)
                                            role_options = list(VALID_PREFERRED_ROLES)
                                            cur_role = (
                                                pref["preferred_role"]
                                                if pref["preferred_role"] in role_options
                                                else ""
                                            )
                                            role_key = f"{key_prefix}_role_{mid}"
                                            note_key = f"{key_prefix}_note_{mid}"
                                            if role_key not in st.session_state:
                                                st.session_state[role_key] = cur_role
                                            if note_key not in st.session_state:
                                                st.session_state[note_key] = pref["preference_note"]

                                            with st.form(key=f"{key_prefix}_note_form_{mid}"):
                                                st.selectbox(
                                                    "合成用途偏好",
                                                    role_options,
                                                    format_func=lambda r: ROLE_DISPLAY_LABELS.get(
                                                        r, r
                                                    ),
                                                    key=role_key,
                                                )
                                                st.text_input(
                                                    "选片备注",
                                                    placeholder="例如：表情自然、留作对比",
                                                    key=note_key,
                                                )
                                                st.form_submit_button(
                                                    "保存偏好设置",
                                                    on_click=_on_save_role_and_note,
                                                    args=(mid, role_key, note_key, True),
                                                )

                                            if pref.get("has_manual_choice"):
                                                st.button(
                                                    "重置偏好",
                                                    key=f"{key_prefix}_clear_{mid}",
                                                    on_click=_on_clear_preference,
                                                    args=(mid,),
                                                    width="stretch",
                                                )

                                        # 严格保留 st.radio 契约（*_status_{mid}）
                                        radio_key = f"{key_prefix}_status_{mid}"
                                        if radio_key not in st.session_state:
                                            st.session_state[radio_key] = item["selection_status"]
                                        with st.container(key=radio_wrap_key):
                                            st.radio(
                                                "选片标记",
                                                list(VALID_SELECTION_STATUSES),
                                                format_func=lambda s: SELECTION_LABELS[s],
                                                horizontal=True,
                                                key=radio_key,
                                                on_change=_on_status_change,
                                                args=(mid, radio_key),
                                                label_visibility="collapsed",
                                            )

            with inspector_col:
                active_item = next(
                    (x for x in page_items if int(x["id"]) == active_cull_mid),
                    page_items[0] if page_items else None,
                )
                if active_item is not None:
                    _render_score_inspector_panel(
                        active_item,
                        is_rec=int(active_item["id"]) in rec_ids,
                        chosen_group_key=chosen_group_key,
                        key_prefix=f"group_{chosen_group_key}",
                    )
                else:
                    with st.container(border=True, key="p5_score_inspector"):
                        empty_state_card("暂无选中照片", "在左侧照片网格中选择一张照片查看评分详情。")


# ==========================================
# 视图 3：我的收藏与保留（可浏览相册集 · 区分原图/合成作品 · 直达详情）
# ==========================================

with tab_prefs:
    with st.container(border=False, key="p5_album_card"):
        f_l, f_r = st.columns([3.4, 1.2], vertical_alignment="center")
        with f_l:
            with st.container(key="p5_album_filter_wrap"):
                album_filter = st.radio(
                    "相册筛选",
                    ["all", "keep", "favorite", "original", "generated", "ignore"],
                    format_func=lambda m: {
                        "all": "全部已选",
                        "keep": "✓ 已保留",
                        "favorite": "★ 已收藏",
                        "original": "仅原始照片",
                        "generated": "仅合成作品",
                        "ignore": "已忽略",
                    }[m],
                    horizontal=True,
                    label_visibility="collapsed",
                    key="album_pref_filter",
                )

        if album_filter in ("original", "generated"):
            base_entries = list_preferences("all")
            pref_items = [
                e
                for e in base_entries
                if (
                    not e["is_generated"]
                    if album_filter == "original"
                    else bool(e["is_generated"])
                )
            ]
        else:
            pref_items = list_preferences(album_filter)

        with f_r:
            st.html(
                f'<div style="text-align:right;font-size:13px;color:{TEXT_SECONDARY}">'
                f'共 <b style="color:{TEXT_PRIMARY}">{len(pref_items)}</b> 项</div>'
            )

        st.html(
            f'<div style="font-size:12.5px;color:{TEXT_SECONDARY};margin:4px 0 10px">'
            f'集中浏览并导出已收藏与保留的成品和原图；所有导出均为只读打包，绝不会修改或删除本地原文件。</div>'
        )

        if pref_items:
            exp_c1, exp_c2, exp_c3 = st.columns([1.75, 1.2, 2.05], vertical_alignment="center")
            zip_bytes, zip_count = _build_selection_export_zip(pref_items)
            exp_c1.download_button(
                f"导出照片（ZIP · {zip_count} 张）",
                data=zip_bytes,
                file_name=f"MediaOrganizer_选片导出_{album_filter}.zip",
                mime="application/zip",
                type="primary",
                key=f"export_album_zip_{album_filter}",
                disabled=(zip_count == 0),
                width="stretch",
            )
            exp_c2.download_button(
                "导出清单（CSV）",
                data=_build_selection_export_csv(pref_items),
                file_name=f"MediaOrganizer_选片清单_{album_filter}.csv",
                mime="text/csv",
                key=f"export_album_csv_{album_filter}",
                width="stretch",
            )
            exp_c3.caption("ZIP 内按「原始照片 / 合成作品」自动分目录，并附带选片清单 CSV。")

        if not pref_items:
            empty_state_card(
                "当前筛选下还没有记录",
                "可在「合成作品」或「照片选片」中收藏或保留喜欢的照片。",
            )
        else:
            album_page_size = 9
            album_pages = max(1, (len(pref_items) + album_page_size - 1) // album_page_size)
            album_page = 1
            if album_pages > 1:
                album_page = int(
                    st.number_input(
                        f"相册页码（共 {album_pages} 页）",
                        min_value=1,
                        max_value=album_pages,
                        value=min(int(st.session_state.get("album_page_no", 1)), album_pages),
                        step=1,
                        key="album_page_no",
                    )
                )
            start_a = (album_page - 1) * album_page_size
            shown_prefs = pref_items[start_a:start_a + album_page_size]

            for row_start in range(0, len(shown_prefs), 3):
                pref_cols = st.columns(3, gap="medium")
                for idx, entry in enumerate(shown_prefs[row_start:row_start + 3]):
                    ctrl_id = int(entry["media_id"])
                    is_gen = bool(entry["is_generated"])
                    kind_label = "合成作品" if is_gen else "原始照片"
                    left_badge = _corner_badge(
                        kind_label, tone="green" if is_gen else "dark", side="left"
                    )

                    state_tags = []
                    if entry["is_favorite"]:
                        state_tags.append("★")
                    if entry["selection_status"] == SELECTION_KEEP:
                        state_tags.append("✓ 保留")
                    elif entry["selection_status"] == SELECTION_IGNORE:
                        state_tags.append("忽略")
                    if entry.get("file_path") and not Path(entry["file_path"]).is_file():
                        state_tags.append("原文件已失效")
                    right_badge = (
                        _corner_badge(" · ".join(state_tags), tone="light", side="right")
                        if state_tags
                        else ""
                    )

                    album_item_key = f"p5_album_item_{ctrl_id}"
                    inject_key_css(
                        f".st-key-{album_item_key} {{ background: {CARD_BG}; border: 1px solid {CARD_BORDER} !important; "
                        f"border-radius: {RADIUS_CARD} !important; box-shadow: {SHADOW_CARD}; }}"
                        f".st-key-{album_item_key} button {{ white-space: nowrap; }}"
                    )
                    with pref_cols[idx]:
                        with st.container(border=True, key=album_item_key):
                            _render_photo_frame(
                                entry.get("thumbnail_path"),
                                fallback_path=entry.get("file_path"),
                                mode="card",
                                max_px=720,
                                overlay_html=left_badge + right_badge,
                                missing_text="图片缺失或损坏",
                            )

                            meta_bits = [kind_label]
                            if entry.get("quality_score") is not None:
                                meta_bits.append(f"{entry['quality_score']:.1f} 分")
                            if entry.get("preference_note"):
                                meta_bits.append(entry["preference_note"])
                            safe_title = html.escape(str(entry["display_title"]))
                            safe_meta = html.escape(" · ".join(meta_bits))
                            st.html(
                                f'<div style="font-size:13.5px;font-weight:600;color:{TEXT_PRIMARY};'
                                f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="{safe_title}">'
                                f'{safe_title}</div>'
                                f'<div style="font-size:12px;color:{TEXT_SECONDARY};margin:2px 0 8px;'
                                f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{safe_meta}</div>'
                            )

                            if entry.get("source_composition_id"):
                                b1, b2, b3 = st.columns(3, gap="small")
                                if b1.button(
                                    "查看大图", key=f"pref_zoom_{ctrl_id}", width="stretch"
                                ):
                                    _open_media_dialog(entry)
                                if b2.button(
                                    "作品详情",
                                    key=f"pref_detail_{ctrl_id}",
                                    on_click=_jump_to_composition_detail,
                                    args=(int(entry["source_composition_id"]),),
                                    width="stretch",
                                ):
                                    st.rerun()
                                b3.button(
                                    "清除标记",
                                    key=f"pref_tab_clear_{ctrl_id}",
                                    on_click=_on_clear_preference,
                                    args=(ctrl_id,),
                                    help="仅取消收藏/保留/忽略标记，不会删除本地文件",
                                    width="stretch",
                                )
                            else:
                                b1, b2 = st.columns(2, gap="small")
                                if b1.button(
                                    "查看大图", key=f"pref_zoom_{ctrl_id}", width="stretch"
                                ):
                                    _open_media_dialog(entry)
                                b2.button(
                                    "清除标记",
                                    key=f"pref_tab_clear_{ctrl_id}",
                                    on_click=_on_clear_preference,
                                    args=(ctrl_id,),
                                    help="仅取消收藏/保留/忽略标记，不会删除本地文件",
                                    width="stretch",
                                )
