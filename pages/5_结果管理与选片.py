"""结果与选片：合成作品画廊与详情、照片组选片对比、收藏与保留相册。"""

import base64
from io import BytesIO
import json
from pathlib import Path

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
from modules.ui_theme import apply_theme, workflow_stepper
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


apply_theme("作品与选片", "🖼️", active_page="select")
workflow_stepper(5)


def _inject_page5_css():
    """仅注入第 6 周页面自用排版样式，不改动公共主题对其他页面的影响。"""
    st.markdown(
        """
<style>
.main .block-container {
  max-width: 1260px !important;
  padding: 1.25rem 2rem 3rem 2rem !important;
}
.mo-p5-header {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px 16px;
  padding-bottom: 10px;
  border-bottom: 1px solid #e2e9e4;
  margin-bottom: 14px;
}
.mo-p5-header h1 {
  font-size: 24px !important;
  font-weight: 700 !important;
  color: #192620 !important;
  margin: 0 !important;
  line-height: 1.25 !important;
}
.mo-p5-header .mo-p5-sub {
  font-size: 13px;
  color: #6b7b73;
}

/* 第 6 周顶部导航与筛选：简洁底线 + 胶囊按钮，避免原生红点 */
[data-testid="stTabs"] [data-baseweb="tab-list"] {
  gap: 24px !important;
  border-bottom: 1px solid #e2e9e4 !important;
  margin-bottom: 16px !important;
}
[data-testid="stTabs"] button[role="tab"] {
  font-size: 15px !important;
  font-weight: 600 !important;
  color: #52625a !important;
  padding: 8px 2px !important;
}
[data-testid="stTabs"] button[aria-selected="true"] {
  color: #2a6b50 !important;
}
[data-testid="stTabs"] [data-baseweb="tab-highlight"] {
  background-color: #2a6b50 !important;
  height: 2px !important;
}

/* 横向 radio 统一改造为浅色胶囊切换器 */
[data-testid="stRadio"] > div[role="radiogroup"] {
  display: flex !important;
  flex-wrap: wrap !important;
  gap: 6px !important;
}
[data-testid="stRadio"] > div[role="radiogroup"] label {
  background: #ffffff !important;
  border: 1px solid #dce5de !important;
  border-radius: 999px !important;
  padding: 4px 12px !important;
  margin: 0 !important;
  cursor: pointer !important;
  transition: all 0.14s ease !important;
}
[data-testid="stRadio"] > div[role="radiogroup"] label:hover {
  background: #f2f7f3 !important;
  border-color: #b8cbbd !important;
}
[data-testid="stRadio"] > div[role="radiogroup"] label:has(input:checked) {
  background: #e6f0ea !important;
  border-color: #2a6b50 !important;
}
[data-testid="stRadio"] > div[role="radiogroup"] label > div:first-child {
  display: none !important;
}
[data-testid="stRadio"] > div[role="radiogroup"] label p,
[data-testid="stRadio"] > div[role="radiogroup"] label span,
[data-testid="stRadio"] > div[role="radiogroup"] label div {
  color: #192620 !important;
  font-size: 12.5px !important;
  font-weight: 500 !important;
  margin: 0 !important;
}
[data-testid="stRadio"] > div[role="radiogroup"] label:has(input:checked) p,
[data-testid="stRadio"] > div[role="radiogroup"] label:has(input:checked) span {
  color: #1f533d !important;
  font-weight: 600 !important;
}

/* 按钮与 Popover 保持统一浅色对比 */
.stButton > button,
[data-testid="stPopover"] button,
[data-testid="stPopoverButton"] {
  border-radius: 8px !important;
  font-size: 13px !important;
  font-weight: 500 !important;
  min-height: 34px !important;
  white-space: nowrap !important;
}
[data-testid="stPopover"] button,
[data-testid="stPopoverButton"] {
  background: #ffffff !important;
  color: #192620 !important;
  border: 1px solid #dce5de !important;
}
[data-testid="stPopover"] button *,
[data-testid="stPopoverButton"] * {
  color: #192620 !important;
  fill: #192620 !important;
}
[data-testid="stPopover"] button:hover,
[data-testid="stPopoverButton"]:hover {
  background: #f2f7f3 !important;
  border-color: #b8cbbd !important;
}
[data-baseweb="popover"],
[data-baseweb="popover"] > div,
[data-testid="stPopoverBody"],
[data-baseweb="menu"],
[data-baseweb="menu"] > div,
[data-baseweb="menu"] ul,
[data-baseweb="menu"] li,
ul[role="listbox"],
ul[role="listbox"] li,
[role="option"],
[data-testid="stToast"],
[data-testid="stToast"] > div,
[data-testid="stJson"] {
  background: #ffffff !important;
  background-color: #ffffff !important;
  color: #192620 !important;
}
[data-baseweb="popover"],
[data-baseweb="menu"],
ul[role="listbox"],
[data-testid="stToast"] {
  border: 1px solid #dce5de !important;
}
[data-baseweb="menu"] li:hover,
[data-baseweb="menu"] [aria-selected="true"],
[role="option"]:hover,
[role="option"][aria-selected="true"] {
  background: #eef4ef !important;
  background-color: #eef4ef !important;
}
[data-baseweb="popover"] *,
[data-baseweb="menu"] *,
ul[role="listbox"] *,
[role="option"] *,
[data-testid="stToast"] *,
[data-testid="stJson"] * {
  color: #192620 !important;
}

/* 统一图片框体 */
.mo-frame {
  position: relative;
  width: 100%;
  aspect-ratio: 4 / 3;
  border-radius: 12px;
  overflow: hidden;
  background: #edf1ed;
  margin-bottom: 8px;
}
.mo-frame img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: center 22%;
  display: block;
}
.mo-frame.dimmed img,
.mo-cull-stage.dimmed img {
  opacity: 0.42;
  filter: grayscale(35%);
}
.mo-cull-stage {
  position: relative;
  width: 100%;
  height: 310px;
  border-radius: 12px;
  overflow: hidden;
  background: #edf1ed;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-bottom: 8px;
}
.mo-cull-stage img {
  max-width: 100%;
  max-height: 100%;
  width: auto;
  height: auto;
  object-fit: contain;
  display: block;
}
.mo-hero-stage {
  position: relative;
  width: 100%;
  height: 365px;
  border-radius: 14px;
  overflow: hidden;
  background: #edf1ed;
  display: flex;
  align-items: center;
  justify-content: center;
}
.mo-hero-stage img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  display: block;
}
.mo-compare-stage {
  position: relative;
  width: 100%;
  height: 330px;
  border-radius: 12px;
  overflow: hidden;
  background: #edf1ed;
  display: flex;
  align-items: center;
  justify-content: center;
}
.mo-compare-stage img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  display: block;
}
.mo-mini-thumb {
  width: 100%;
  aspect-ratio: 1 / 1;
  border-radius: 8px;
  overflow: hidden;
  background: #edf1ed;
  border: 2px solid transparent;
  margin-bottom: 4px;
}
.mo-mini-thumb.active {
  border-color: #2a6b50;
}
.mo-mini-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: center 22%;
  display: block;
}
.mo-lightbox-stage {
  width: 100%;
  height: 52vh;
  border-radius: 12px;
  overflow: hidden;
  background: #edf1ed;
  display: flex;
  align-items: center;
  justify-content: center;
  margin: 6px 0 10px 0;
}
.mo-lightbox-stage img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  display: block;
}

/* 角标：仅点缀于图像角落 */
.mo-badge {
  position: absolute;
  top: 10px;
  left: 10px;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: rgba(25, 38, 32, 0.74);
  color: #ffffff;
  backdrop-filter: blur(6px);
}
.mo-badge.green { background: rgba(42, 107, 80, 0.9); color: #ffffff; }
.mo-badge.amber { background: rgba(154, 98, 22, 0.9); color: #ffffff; }
.mo-badge-right {
  position: absolute;
  top: 10px;
  right: 10px;
  padding: 3px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
  background: rgba(255, 255, 255, 0.92);
  color: #192620;
}

/* 卡片标题与辅助说明 */
.mo-card-title {
  font-size: 15px;
  font-weight: 600;
  color: #192620;
  line-height: 1.35;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mo-card-meta {
  font-size: 12.5px;
  color: #52625a;
  line-height: 1.4;
  margin: 2px 0 8px 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mo-quiet-bar {
  font-size: 13px;
  color: #52625a;
  margin: 2px 0 12px 0;
  line-height: 1.5;
}
.mo-quiet-right {
  text-align: right;
  font-size: 13px;
  color: #52625a;
  padding-top: 6px;
}

@media (max-width: 900px) {
  .main .block-container {
    padding: 0.9rem 1rem 2rem 1rem !important;
  }
  [data-testid="stHorizontalBlock"] {
    flex-direction: column !important;
  }
  [data-testid="column"] {
    width: 100% !important;
    flex: 1 1 100% !important;
  }
  .mo-cull-stage { height: 240px; }
  .mo-hero-stage { height: 280px; }
  .mo-compare-stage { height: 240px; }
  .mo-quiet-right { text-align: left; padding-top: 0; }
}
</style>
        """,
        unsafe_allow_html=True,
    )


_inject_page5_css()
st.markdown(
    """
<div class="mo-p5-header">
  <h1>作品与选片</h1>
  <div class="mo-p5-sub">查看合成作品与版本变化 · 对比并挑选值得保留的照片</div>
</div>
    """,
    unsafe_allow_html=True,
)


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


@st.cache_data(show_spinner=False)
def _encode_thumb_uri(resolved_path: str, size: int, mtime_ns: int, max_px: int = 900) -> str:
    """按文件签名缓存轻量缩略图 Data URI，保证统一画幅比与高速渲染。"""
    del size, mtime_ns
    with Image.open(resolved_path) as img:
        im = ImageOps.exif_transpose(img)
        if im.mode in ("RGBA", "LA", "P"):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (237, 241, 237))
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
        bg = Image.new("RGB", rgba.size, (237, 241, 237))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        im = bg
    elif im.mode != "RGB":
        im = im.convert("RGB")
    im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    buf = BytesIO()
    im.save(buf, format="JPEG", quality=88, optimize=True)
    return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"


def _render_photo_frame(
    image_path,
    *,
    fallback_path=None,
    frame_class="mo-frame",
    max_px=900,
    overlay_html="",
    missing_text="图片缺失或损坏",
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

    if decoded is None:
        st.markdown(
            f"<div class='{frame_class}' style='padding:16px;text-align:center;color:#7a6a52;font-size:13px;'>"
            f"暂无可预览图像{overlay_html}</div>",
            unsafe_allow_html=True,
        )
        st.warning(f"{missing_text}：{primary_err}")
        return False

    try:
        try:
            stat = Path(used_path).stat()
            uri = _encode_thumb_uri(str(Path(used_path).resolve()), stat.st_size, stat.st_mtime_ns, max_px=max_px)
        except OSError:
            uri = _pil_to_data_uri(decoded, max_px=max_px)
        st.markdown(
            f"<div class='{frame_class}'><img src='{uri}' alt='photo'>{overlay_html}</div>",
            unsafe_allow_html=True,
        )
        if used_fallback and image_path:
            st.caption("缩略图不可用或已损坏，已回退显示原图。")
        return True
    except Exception as exc:
        st.warning(f"{missing_text}（渲染失败：{exc}）")
        return False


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
        frame_class="mo-lightbox-stage",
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


# 三个核心视图采用有状态 Tabs，支持从「收藏与保留」一键直达「合成作品」详情
tab_results, tab_scoring, tab_prefs = st.tabs(
    ["合成作品", "照片选片", "我的收藏与保留"],
    key="week6_nav_tab",
    on_change="rerun",
)


# ==========================================
# 视图 1：合成作品（作品画廊 ↔ 作品详情分层）
# ==========================================
def _render_works_gallery(works: list[dict]):
    bar_l, bar_r = st.columns([3.0, 1.3], vertical_alignment="center")
    with bar_l:
        status_filter = st.radio(
            "作品筛选",
            ["all", "completed", "failed"],
            format_func=lambda s: {"all": "全部作品", "completed": "仅看正常完成", "failed": "含失败记录"}[s],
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

    bar_r.markdown(
        f"<div class='mo-quiet-right'>共 {len(shown)} 组作品</div>",
        unsafe_allow_html=True,
    )

    if not shown:
        st.info("当前筛选条件下没有作品。")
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
                    left_badge = f"<span class='mo-badge amber'>新版 v{latest['version_no']} 失败 · 显示 v{cover['version_no']}</span>"
                else:
                    left_badge = f"<span class='mo-badge amber'>v{latest['version_no']} 生成失败</span>"
            else:
                left_badge = f"<span class='mo-badge green'>最新 v{cover['version_no']}</span>"

            right_parts = []
            if cover_pref.get("is_favorite"):
                right_parts.append("★")
            if cover_pref.get("selection_status") == SELECTION_KEEP:
                right_parts.append("✓ 保留")
            right_parts.append(f"{work['version_count']} 版")
            right_badge = f"<span class='mo-badge-right'>{' · '.join(right_parts)}</span>"

            with cols[col_idx]:
                if cover["status"] == "completed":
                    _render_photo_frame(
                        cover.get("output_path"),
                        frame_class="mo-frame",
                        max_px=720,
                        overlay_html=left_badge + right_badge,
                        missing_text="作品封面缺失或损坏",
                    )
                else:
                    st.markdown(
                        f"<div class='mo-frame' style='padding:16px;text-align:center;color:#8a5b18;font-size:13px;'>"
                        f"暂未生成可用成品{left_badge}{right_badge}</div>",
                        unsafe_allow_html=True,
                    )

                title_text = cover["group_name"]
                if cover.get("user_instruction"):
                    title_text = f"{cover['group_name']} · {cover['user_instruction']}"
                st.markdown(
                    f"<div class='mo-card-title' title='{title_text}'>{title_text}</div>"
                    f"<div class='mo-card-meta'>{cover['operation_label']} · {_short_time(latest['created_at'])}</div>",
                    unsafe_allow_html=True,
                )
                btn_label = "查看作品与失败记录" if work["latest_failed"] else "查看作品"
                if st.button(
                    btn_label,
                    key=f"open_work_{work['root_id']}",
                    use_container_width=True,
                ):
                    target_id = int(latest["composition_id"]) if work["latest_failed"] else int(cover["composition_id"])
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
    pref_media_id = detail.get("media_id") or (latest_completed.get("media_id") if latest_completed else None)
    pref = get_media_preference(pref_media_id) if pref_media_id else {}

    # 顶部返回栏 + 作品收藏/保留
    nav_l, nav_m, nav_r1, nav_r2 = st.columns([1.2, 3.2, 0.9, 0.9], vertical_alignment="center")
    nav_l.button(
        "← 返回作品列表",
        key="back_to_works_gallery",
        on_click=_back_to_works_gallery,
    )

    nav_m.markdown(
        f"<div style='font-size:17px;font-weight:700;color:#192620;'>{detail['group_name']}"
        f"<span style='font-size:13px;font-weight:500;color:#52625a;margin-left:10px;'>"
        f"当前 v{detail['version_no']} · 共 {len(chain)} 个版本</span></div>",
        unsafe_allow_html=True,
    )
    if pref_media_id:
        nav_r1.button(
            "★ 已收藏" if pref.get("is_favorite") else "☆ 收藏",
            key=f"detail_fav_{pref_media_id}",
            on_click=_on_toggle_favorite,
            args=(int(pref_media_id),),
            use_container_width=True,
        )
        is_kept = pref.get("selection_status") == SELECTION_KEEP
        next_status = SELECTION_UNSET if is_kept else SELECTION_KEEP
        nav_r2.button(
            "✓ 已保留" if is_kept else "保留作品",
            type="primary" if is_kept else "secondary",
            key=f"detail_keep_{pref_media_id}",
            on_click=lambda mid, st_val: (
                set_media_preference(mid, selection_status=st_val),
                _sync_media_widget_keys(mid, status=st_val),
            ),
            args=(int(pref_media_id), next_status),
            use_container_width=True,
        )

    st.markdown("<div style='height:6px'></div>", unsafe_allow_html=True)

    left_stage, right_panel = st.columns([1.55, 1.0], gap="large")

    with left_stage:
        canvas_mode = st.radio(
            "画布视图",
            ["当前成品", "版本对比", "来源照片"],
            horizontal=True,
            label_visibility="collapsed",
            key=f"detail_canvas_mode_{chain_root_id}",
        )

        if canvas_mode == "当前成品":
            if detail["status"] == "failed":
                st.error(
                    f"版本 v{detail['version_no']} 生成失败：{detail['error_message'] or '未知错误'}。"
                    "旧版本文件与参数均保持完好，可在右侧调整后重试。"
                )
                if latest_completed:
                    st.caption(f"以下为你保留的最近可用版本（v{latest_completed['version_no']}）：")
                    _render_photo_frame(
                        latest_completed.get("output_path"),
                        frame_class="mo-hero-stage",
                        max_px=1100,
                        missing_text="历史可用版本图像缺失或损坏",
                    )
            else:
                _render_photo_frame(
                    detail.get("output_path"),
                    frame_class="mo-hero-stage",
                    max_px=1100,
                    missing_text="当前版本结果图缺失或损坏",
                )
                note_line = f"v{detail['version_no']} · {detail['operation_label']} · {_short_time(detail['created_at'])}"
                if detail.get("user_instruction"):
                    note_line += f" · {detail['user_instruction']}"
                st.caption(note_line)

        elif canvas_mode == "版本对比":
            if len(chain) < 2:
                st.info("当前作品仅有 1 个版本；在右侧生成新版本后，即可在此等大对比差异。")
                if detail["status"] == "completed":
                    _render_photo_frame(detail.get("output_path"), frame_class="mo-hero-stage", max_px=1100)
            else:
                ver_options = {
                    f"v{c['version_no']} · {c['status_label']}（{_short_time(c['created_at']) or '-'}）": c["composition_id"]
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
                            badge = f"<span class='mo-badge {'green' if ver_item['status'] == 'completed' else 'amber'}'>v{ver_item['version_no']} · {ver_item['status_label']}</span>"
                            if ver_item["status"] == "completed":
                                _render_photo_frame(
                                    ver_item.get("output_path"),
                                    frame_class="mo-compare-stage",
                                    max_px=800,
                                    overlay_html=badge,
                                    missing_text="该版本图片缺失或损坏",
                                )
                            else:
                                st.markdown(
                                    f"<div class='mo-compare-stage' style='padding:14px;text-align:center;color:#8a5b18;'>"
                                    f"生成失败：{ver_item.get('error_message') or '未产生输出'}{badge}</div>",
                                    unsafe_allow_html=True,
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
                    st.warning("部分原始参考照片已缺失或无法读取，下列记录仍保留历史关联信息。")
                src_cols = st.columns(min(2, len(sources)), gap="small")
                for idx, src in enumerate(sources):
                    with src_cols[idx % len(src_cols)]:
                        role_badge = f"<span class='mo-badge'>{src['feature_label']}</span>"
                        _render_photo_frame(
                            src.get("thumbnail_path"),
                            fallback_path=src.get("file_path"),
                            frame_class="mo-compare-stage",
                            max_px=700,
                            overlay_html=role_badge,
                            missing_text="来源照片缺失或损坏",
                        )
                        dim_txt = f" · {src['width']}×{src['height']}" if src.get("width") and src.get("height") else ""
                        st.caption(f"{src['file_name']}{dim_txt}")
                st.caption(TRACE_DISCLAIMER)

    with right_panel:
        # 1. 历史版本切换条
        st.markdown("**版本历史**")
        for row_s in range(0, len(chain), 4):
            vcols = st.columns(min(4, len(chain[row_s:row_s + 4])), gap="small")
            for idx, item in enumerate(chain[row_s:row_s + 4]):
                is_curr = int(item["composition_id"]) == int(selected_id)
                with vcols[idx]:
                    thumb_path = item.get("output_path") if item["status"] == "completed" else (latest_completed.get("output_path") if latest_completed else None)
                    _render_photo_frame(
                        thumb_path,
                        frame_class="mo-mini-thumb active" if is_curr else "mo-mini-thumb",
                        max_px=260,
                        missing_text="无预览",
                    )
                    btn_txt = f"v{item['version_no']}" + (" ✕" if item["status"] == "failed" else "")
                    if st.button(
                        btn_txt,
                        type="primary" if is_curr else "secondary",
                        key=f"pick_ver_{chain_root_id}_{item['composition_id']}",
                        use_container_width=True,
                    ):
                        st.session_state["selected_comp_id"] = int(item["composition_id"])
                        st.rerun()

        # 2. 技术详情弹窗（默认收起，保留完整字段追溯）
        with st.popover("生成详情（模型、参数与记录）", use_container_width=True):
            st.caption(f"操作类型：{detail['operation_label']}（{'自动' if detail['mode'] == 'automatic' else '手动'}）")
            st.caption(f"创建时间：{detail['created_at'] or '-'}")
            model_display = detail["model_name"] if detail["model_name"] else "纯本地算法（未使用生成式大模型）"
            prompt_display = detail["prompt"] if detail["prompt"] else "未使用文本提示词"
            instr_display = detail["user_instruction"] if detail["user_instruction"] else "未填写"
            st.caption(f"使用模型：{model_display}")
            st.caption(f"生成提示词：{prompt_display}")
            st.caption(f"用户调整指令：{instr_display}")
            st.caption(f"本地执行引擎：{detail['engine'] or '标准本地流程'}")
            st.caption(f"输出路径：{detail['output_path'] or '未生成输出文件'}")
            if detail.get("sources"):
                src_text = "、".join(f"{s['file_name']}（{s['feature_label']}）" for s in detail["sources"])
                st.caption(f"历史来源：{src_text}")
            st.code(json.dumps(detail.get("params") or {}, ensure_ascii=False, indent=2), language="json")

        st.markdown("<div style='height:8px'></div>", unsafe_allow_html=True)

        # 3. 基于最新已完成版本重新生成
        st.markdown("**基于当前作品生成新版本**")
        if latest_completed is None:
            st.info("该作品尚未有已完成的基线版本，无法从此链继续重生成。")
            return

        next_vno = max(int(c["version_no"]) for c in chain) + 1
        st.caption(
            f"将基于最新已完成版本 **v{latest_completed['version_no']}** 生成新版本 **v{next_vno}**，"
            "旧版本图片、来源与参数均保留不变。调整滑块后可先「预览效果」，满意再保存。"
        )
        lp = dict(latest_completed.get("params") or {})
        op_kind = latest_completed.get("operation_type") or "fusion"
        if op_kind in ("fusion", "quick_compose") and len(latest_completed.get("sources") or []) <= 1:
            st.info(
                "当前作品仅包含 1 张底图、未绑定表情或光线参考图，拖动融合滑块不会产生明显变化；"
                "如需明显调整效果，请先在「AI 合成」页选择参考照片后再保存。"
            )
        engine_status = get_engine_status()
        caps = engine_status.get("capabilities") or {}

        blocked_msg = None
        if op_kind in ("recolor", "region_edit") and not caps.get("region_segmentation", {}).get("available"):
            blocked_msg = "当前环境未配置人像分割模型，此类型暂不可重新生成。"
        elif op_kind in ("generative_redraw", "generative_variant") and not caps.get("generative_redraw", {}).get("available"):
            blocked_msg = "当前环境未配置生成式重绘模型，此类型暂不可重新生成。"
        if blocked_msg:
            st.warning(blocked_msg)

        with st.form(key=f"regenerate_form_{chain_root_id}"):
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
                    float(lp["mouth_strength"] if lp.get("mouth_strength") is not None else 1.0),
                    0.05,
                )
                param_overrides["lighting_strength"] = r2.slider(
                    "光线强度",
                    0.0,
                    1.0,
                    float(lp["lighting_strength"] if lp.get("lighting_strength") is not None else 0.6),
                    0.05,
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
                    )
                    a1, a2 = st.columns(2)
                    param_overrides["eye_strength"] = a1.slider(
                        "眼部强度",
                        0.0,
                        1.0,
                        float(lp["eye_strength"] if lp.get("eye_strength") is not None else 0.0),
                        0.05,
                    )
                    param_overrides["feather"] = a2.slider(
                        "边缘羽化",
                        0,
                        30,
                        int(lp["feather"] if lp.get("feather") is not None else 9),
                        1,
                    )
                    a3, a4 = st.columns(2)
                    param_overrides["warp_strength"] = a3.slider(
                        "嘴型贴合度",
                        0.0,
                        1.0,
                        float(lp["warp_strength"] if lp.get("warp_strength") is not None else 0.0),
                        0.05,
                    )
                    param_overrides["color_strength"] = a4.slider(
                        "肤色一致度",
                        0.0,
                        1.0,
                        float(lp["color_strength"] if lp.get("color_strength") is not None else 1.0),
                        0.05,
                    )
                    param_overrides["auto_fix"] = st.checkbox(
                        "生成后自动质检优化",
                        value=bool(True if lp.get("auto_fix") is None else lp["auto_fix"]),
                    )
                regen_prompt = latest_completed["prompt"]
            elif op_kind in ("recolor", "region_edit"):
                r1, r2 = st.columns(2)
                param_overrides["hair_strength"] = r1.slider(
                    "发色调整强度",
                    0.0,
                    1.0,
                    float(lp["hair_strength"] if lp.get("hair_strength") is not None else 0.75),
                    0.05,
                )
                param_overrides["clothes_strength"] = r2.slider(
                    "衣色调整强度",
                    0.0,
                    1.0,
                    float(lp["clothes_strength"] if lp.get("clothes_strength") is not None else 0.75),
                    0.05,
                )
                regen_prompt = latest_completed["prompt"]
            else:
                regen_prompt = st.text_area("画面描述词", value=latest_completed["prompt"])

            pb1, pb2 = st.columns(2, gap="small")
            preview_btn = pb1.form_submit_button("预览新参数效果（暂不保存）", use_container_width=True)
            regen_btn = pb2.form_submit_button("创建新版本并重新生成", type="primary", use_container_width=True)

        preview_state_key = f"regen_preview_{chain_root_id}"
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
                    st.error(f"生成失败（旧版本 v{latest_completed['version_no']} 完好）：{outcome['error']}")
            except EngineNotReadyError:
                st.warning("当前环境未就绪，无法执行此类型的重新生成。")
            except (VersionConflictError, ValueError) as exc:
                st.error(str(exc))
            except Exception as exc:
                st.error(f"重新生成出现异常：{exc}")

        cached_preview = st.session_state.get(preview_state_key)
        if cached_preview and int(cached_preview.get("parent_composition_id", -1)) == int(latest_completed["composition_id"]):
            st.markdown("---")
            st.markdown(f"**新参数临时预览（尚未保存，不占版本号）**")
            p_left, p_right = st.columns(2, gap="small")
            with p_left:
                _render_photo_frame(
                    latest_completed.get("output_path"),
                    frame_class="mo-compare-stage",
                    max_px=520,
                    overlay_html=f"<span class='mo-badge'>当前 v{latest_completed['version_no']}</span>",
                    missing_text="当前版本图片缺失",
                )
            with p_right:
                try:
                    prev_pil = Image.open(BytesIO(cached_preview["image_bytes"]))
                    prev_uri = _pil_to_data_uri(prev_pil, max_px=520)
                    st.markdown(
                        f"<div class='mo-photo-frame mo-compare-stage'>"
                        f"<img src='{prev_uri}' alt='preview' />"
                        f"<span class='mo-badge mo-badge-accent'>新参数预览（未入库）</span>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                except Exception:
                    st.image(cached_preview["image_bytes"], use_container_width=True)

            act1, act2 = st.columns(2, gap="small")
            if act1.button(
                f"满意，保存为 v{next_vno}",
                type="primary",
                key=f"commit_preview_{chain_root_id}_{latest_completed['composition_id']}",
                use_container_width=True,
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
                        st.session_state["selected_comp_id"] = int(new_comp["composition_id"])
                        st.toast(f"已正式保存为 v{new_comp['version_no']}，旧版本已保留")
                        st.rerun()
                    else:
                        st.error(f"保存失败：{outcome['error']}")
                except Exception as exc:
                    st.error(f"保存预览失败：{exc}")
            if act2.button(
                "放弃预览",
                key=f"discard_preview_{chain_root_id}_{latest_completed['composition_id']}",
                use_container_width=True,
            ):
                st.session_state.pop(preview_state_key, None)
                st.rerun()


with tab_results:
    all_compositions = list_compositions()
    if not all_compositions:
        st.info("还没有已保存的合成作品。请先前往「AI 合成」页面预览并保存作品。")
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
# 视图 2：照片选片（大图直观对比 · 轻量化辅助评分与保留）
# ==========================================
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
        st.info("还没有可供选片的照片组。请先在「媒体浏览与照片组」或「AI 合成」建立照片组。")
    else:
        top1, top2, top3, top4 = st.columns([2.2, 1.2, 1.0, 1.3], vertical_alignment="center")
        chosen_group_key = top1.selectbox(
            "选择照片组",
            list(group_entries),
            format_func=lambda k: group_entries[k]["label"] if k in group_entries else str(k),
            label_visibility="collapsed",
            key="week6_group_select",
        )
        members = group_entries[chosen_group_key]["members"]
        originals = [m for m in members if m.get("file_type") == "image" and not m.get("is_generated")]

        analyze_clicked = top2.button(
            "开始质量评分",
            type="primary",
            disabled=len(originals) == 0,
            use_container_width=True,
        )

        global_pref = get_global_preferences()
        with top3.popover("选片设置", use_container_width=True):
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
            include_roles = st.checkbox("显示合成角色建议（底图 / 人脸 / 背景）", value=False, key="cull_show_roles")

        if analyze_clicked:
            with st.spinner("正在评估组内照片清晰度与曝光……"):
                summary = score_group_photos(members, force=True)
            if summary["errors"]:
                st.warning(f"有 {len(summary['errors'])} 张照片未能评分，其余照片已正常完成。")
                with st.expander("查看未评分文件详情"):
                    for err in summary["errors"]:
                        st.text(err)
            else:
                st.toast(f"已完成 {len(summary['scores'])} 张照片的技术评分")

        if not originals:
            st.info("该照片组中没有可用于选片的原始照片（视频与已合成作品不计入原始选片）。")
        else:
            view = build_selection_view(members, include_roles=include_roles)
            top4.markdown(
                f"<div class='mo-quiet-right'>共 {view['total_originals']} 张 · 已保留 <b>{view['kept_count']}</b> · ★ {view['favorite_count']}</div>",
                unsafe_allow_html=True,
            )

            # 明确区分“算法推荐”与“我已保留”
            guidance_parts = []
            if view["recommended_candidates"]:
                cand_names = "、".join(item["file_name"] for item in view["recommended_candidates"])
                guidance_parts.append(f"算法推荐（仅按清晰度与曝光参考）：<b>{cand_names}</b>")
            kept_names = [x["file_name"] for x in view["items"] if x["selection_status"] == SELECTION_KEEP]
            if kept_names:
                guidance_parts.append(f"我已保留（{len(kept_names)} 张）：<b>{'、'.join(kept_names)}</b>")
            guidance_parts.append("重评分不会覆盖人工标记，忽略也不会删除原图。")
            st.markdown(
                f"<div class='mo-quiet-bar'>{' ｜ '.join(guidance_parts)}</div>",
                unsafe_allow_html=True,
            )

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
                            col.write(f"**{role_label}：** {'未检测到人脸' if role_key == 'face' else '暂无可用'}")
                    for warn in rec.get("warnings", []):
                        st.warning(warn)
                    for err in rec.get("errors", []):
                        st.warning(f"已跳过无法读取的照片：{err}")

            # 筛选与分页（保留当前浏览位置）
            f_col1, f_col2, _ = st.columns([2.2, 1.3, 2.5], vertical_alignment="center")
            with f_col1:
                cull_filter = st.radio(
                    "选片列表筛选",
                    ["all", "keep", "active"],
                    format_func=lambda f: {"all": "全部照片", "keep": "只看已保留", "active": "隐藏已忽略"}[f],
                    horizontal=True,
                    label_visibility="collapsed",
                    key="cull_status_filter",
                )
            if cull_filter == "keep":
                display_items = [x for x in view["items"] if x["selection_status"] == SELECTION_KEEP]
            elif cull_filter == "active":
                display_items = [x for x in view["items"] if x["selection_status"] != SELECTION_IGNORE]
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

            if not page_items:
                st.info("当前筛选下没有照片。")
            else:
                rec_ids = {int(x["id"]) for x in view["recommended_candidates"]}
                for row_start in range(0, len(page_items), 2):
                    cols = st.columns(2, gap="medium")
                    for offset, item in enumerate(page_items[row_start:row_start + 2]):
                        mid = int(item["id"])
                        with cols[offset]:
                            is_ignored = item["selection_status"] == SELECTION_IGNORE
                            is_kept = item["selection_status"] == SELECTION_KEEP
                            is_rec = mid in rec_ids and not is_ignored

                            left_badge = ""
                            if is_ignored:
                                left_badge = "<span class='mo-badge'>已忽略</span>"
                            elif is_rec and item["has_score"]:
                                left_badge = f"<span class='mo-badge green'>算法推荐 · {item['score']:.0f}分</span>"
                            elif item["has_score"]:
                                tone = "amber" if item["score"] < 55 else ""
                                left_badge = f"<span class='mo-badge {tone}'>{item['score']:.0f}分</span>"

                            right_parts = []
                            if item["is_favorite"]:
                                right_parts.append("★ 已收藏")
                            if is_kept:
                                right_parts.append("✓ 我已保留")
                            right_badge = (
                                f"<span class='mo-badge-right'>{' · '.join(right_parts)}</span>"
                                if right_parts
                                else ""
                            )

                            _render_photo_frame(
                                item.get("thumbnail_path"),
                                fallback_path=item.get("file_path"),
                                frame_class="mo-cull-stage dimmed" if is_ignored else "mo-cull-stage",
                                max_px=900,
                                overlay_html=left_badge + right_badge,
                                missing_text="照片缺失或无法读取",
                            )

                            # 1 行标题与简短理由 + 详情弹窗（细项评分、备注与角色按需展开）
                            info_l, info_r = st.columns([3.8, 1.1], vertical_alignment="center")
                            reason_txt = " · ".join(item["reasons"]) if item["has_score"] else "尚未评分，点击上方「开始质量评分」"
                            score_suffix = f" · {item['score']:.1f}分" if item["has_score"] else ""
                            info_l.markdown(
                                f"<div class='mo-card-title'>{item['file_name']}</div>"
                                f"<div class='mo-card-meta'>{reason_txt}{score_suffix}</div>",
                                unsafe_allow_html=True,
                            )

                            key_prefix = f"group_{chosen_group_key}"
                            with info_r.popover("详情", use_container_width=True):
                                if st.button("查看大图", key=f"{key_prefix}_zoom_{mid}", use_container_width=True):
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
                                if item["has_score"]:
                                    st.caption(
                                        f"清晰度 {item['sharpness']:.1f} ｜ 曝光 {item['exposure']:.1f} ｜ "
                                        f"分辨率 {item['resolution']:.1f}（{item['width']}×{item['height']}）"
                                    )

                                pref = get_media_preference(mid)
                                role_options = list(VALID_PREFERRED_ROLES)
                                cur_role = pref["preferred_role"] if pref["preferred_role"] in role_options else ""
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
                                        format_func=lambda r: ROLE_DISPLAY_LABELS.get(r, r),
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
                                        use_container_width=True,
                                    )

                            # 紧贴照片的简洁操作条：收藏 + 保留/忽略/未设置
                            act_fav, act_status = st.columns([1.0, 2.2], vertical_alignment="center")
                            act_fav.button(
                                "★ 已收藏" if item["is_favorite"] else "☆ 收藏",
                                key=f"{key_prefix}_fav_{mid}",
                                on_click=_on_toggle_favorite,
                                args=(mid,),
                                use_container_width=True,
                            )
                            radio_key = f"{key_prefix}_status_{mid}"
                            if radio_key not in st.session_state:
                                st.session_state[radio_key] = item["selection_status"]
                            with act_status:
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

                            st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)


# ==========================================
# 视图 3：我的收藏与保留（可浏览相册集 · 区分原图/合成作品 · 直达详情）
# ==========================================
with tab_prefs:
    f_l, f_r = st.columns([3.4, 1.2], vertical_alignment="center")
    with f_l:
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
            e for e in base_entries
            if (not e["is_generated"] if album_filter == "original" else bool(e["is_generated"]))
        ]
    else:
        pref_items = list_preferences(album_filter)

    f_r.markdown(
        f"<div class='mo-quiet-right'>共 {len(pref_items)} 项</div>",
        unsafe_allow_html=True,
    )
    st.markdown(
        "<div class='mo-quiet-bar'>集中浏览已收藏与保留的成品和原图；「清除标记」只取消选片记录，绝不会删除本地照片文件。</div>",
        unsafe_allow_html=True,
    )

    if not pref_items:
        st.info("当前筛选下还没有记录。可在「合成作品」或「照片选片」中收藏或保留喜欢的照片。")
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
                left_badge = f"<span class='mo-badge {'green' if is_gen else ''}'>{kind_label}</span>"

                state_tags = []
                if entry["is_favorite"]:
                    state_tags.append("★ 收藏")
                if entry["selection_status"] == SELECTION_KEEP:
                    state_tags.append("✓ 保留")
                elif entry["selection_status"] == SELECTION_IGNORE:
                    state_tags.append("已忽略")
                right_badge = (
                    f"<span class='mo-badge-right'>{' · '.join(state_tags)}</span>"
                    if state_tags
                    else ""
                )

                with pref_cols[idx]:
                    _render_photo_frame(
                        entry.get("thumbnail_path"),
                        fallback_path=entry.get("file_path"),
                        frame_class="mo-frame",
                        max_px=720,
                        overlay_html=left_badge + right_badge,
                        missing_text="图片缺失或损坏",
                    )

                    meta_bits = [kind_label]
                    if entry.get("quality_score") is not None:
                        meta_bits.append(f"{entry['quality_score']:.1f} 分")
                    if entry.get("preference_note"):
                        meta_bits.append(entry["preference_note"])
                    st.markdown(
                        f"<div class='mo-card-title' title='{entry['display_title']}'>{entry['display_title']}</div>"
                        f"<div class='mo-card-meta'>{' · '.join(meta_bits)}</div>",
                        unsafe_allow_html=True,
                    )

                    if entry.get("source_composition_id"):
                        b1, b2, b3 = st.columns(3, gap="small")
                        if b1.button("查看大图", key=f"pref_zoom_{ctrl_id}", use_container_width=True):
                            _open_media_dialog(entry)
                        if b2.button(
                            "作品详情",
                            key=f"pref_detail_{ctrl_id}",
                            on_click=_jump_to_composition_detail,
                            args=(int(entry["source_composition_id"]),),
                            use_container_width=True,
                        ):
                            st.rerun()
                        b3.button(
                            "清除标记",
                            key=f"pref_tab_clear_{ctrl_id}",
                            on_click=_on_clear_preference,
                            args=(ctrl_id,),
                            help="仅取消收藏/保留/忽略标记，不会删除本地文件",
                            use_container_width=True,
                        )
                    else:
                        b1, b2 = st.columns(2, gap="small")
                        if b1.button("查看大图", key=f"pref_zoom_{ctrl_id}", use_container_width=True):
                            _open_media_dialog(entry)
                        b2.button(
                            "清除标记",
                            key=f"pref_tab_clear_{ctrl_id}",
                            on_click=_on_clear_preference,
                            args=(ctrl_id,),
                            help="仅取消收藏/保留/忽略标记，不会删除本地文件",
                            use_container_width=True,
                        )

                    st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)
