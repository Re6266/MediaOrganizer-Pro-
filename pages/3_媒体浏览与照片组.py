"""媒体浏览与照片组：筛选媒体、查看候选组并管理自定义照片组（纯前端重构版）。"""

from __future__ import annotations

import html
from pathlib import Path

import streamlit as st

from modules.media_library import (
    PICKER_ALL_FOLDERS,
    PICKER_PAGE_SIZES,
    add_group_members,
    batch_dissolve_groups,
    batch_recycle_groups,
    create_manual_group,
    filter_picker_media,
    format_capture_time,
    list_recommended_groups,
    save_recommended_group,
    dissolve_group,
    recycle_group_preview,
    recycle_group_files,
    list_manual_groups,
    list_media,
    media_folder_name,
    page_picker_media,
    remove_group_member,
)
from ui.components import (
    CARD_BG,
    CARD_BORDER,
    DIVIDER_HAIRLINE,
    GLASS_BLUR,
    RADIUS_CARD,
    SHADOW_CARD,
    SURFACE_PANEL,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    apply_workbench_chrome,
    empty_state_card,
    encode_card_thumb_uri,
    encode_square_thumb_uri,
    format_file_size,
    inject_key_css,
    open_media_detail_dialog,
    page_header,
    render_media_thumb_card,
    render_workflow_stepper,
    section_label,
    semantic_badge_html,
    soft_expander_css,
    soft_secondary_buttons_css,
)

apply_workbench_chrome("媒体浏览与照片组", ":material/photo_library:", active_page="gallery")
page_header(
    "",
    "媒体浏览与照片组",
    "按条件筛选媒体，查看系统识别的候选组，或创建自定义照片组。所有分组仅保存在本地库，不会改动原始文件。",
)
render_workflow_stepper(3)

inject_key_css(
    f"""
    .st-key-p3_filter_card,
    .st-key-p3_media_card,
    .st-key-p3_detected_card,
    .st-key-p3_manual_card {{
        background: {CARD_BG};
        backdrop-filter: {GLASS_BLUR};
        -webkit-backdrop-filter: {GLASS_BLUR};
        border-top: 1.5px solid rgba(255, 255, 255, 1) !important;
        border-left: 1.5px solid rgba(255, 255, 255, 0.92) !important;
        border-right: 1px solid {CARD_BORDER} !important;
        border-bottom: 1px solid rgba(162, 202, 192, 0.52) !important;
        border-radius: {RADIUS_CARD} !important;
        box-shadow: {SHADOW_CARD};
        margin-bottom: 2px;
    }}
    .st-key-p3_detected_card button,
    .st-key-p3_manual_card button {{
        white-space: nowrap;
    }}
    /* 照片组批量管理工具条 */
    .st-key-p3_batch_bar {{
        background: #F3FAF6;
        border: 1px solid #CFE7DA;
        border-radius: 14px;
        padding: 10px 14px 12px;
        margin: 4px 0 12px;
    }}
    .st-key-p3_batch_bar [data-testid="stVerticalBlock"] {{ gap: 0.45rem !important; }}
    .st-key-p3_batch_bar [data-testid="stHorizontalBlock"] {{ gap: 0.5rem !important; }}
    .st-key-p3_batch_bar p {{ margin: 0; }}
    .st-key-p3_batch_delete button {{
        background: #B42318 !important;
        border: 1px solid #B42318 !important;
        color: #FFFFFF !important;
        box-shadow: none !important;
    }}
    .st-key-p3_batch_delete button:hover {{
        background: #971A11 !important;
        border-color: #971A11 !important;
    }}
    .st-key-p3_batch_delete button:disabled {{
        background: #E8ECEA !important;
        border-color: #E8ECEA !important;
        color: #9AA3AD !important;
        opacity: 1 !important;
    }}
    """
    + soft_secondary_buttons_css(["p3_detected_card", "p3_manual_card"])
    + soft_expander_css(["p3_media_card", "p3_manual_card"])
)


def _render_item_thumb_card(item: dict, *, show_meta: bool = True) -> None:
    """使用人像偏上裁剪（center 20%）的 4:3 缩略图卡片展示媒体，缺失时自动回退原图。"""
    is_video = item.get("file_type") == "video"
    thumb_uri = encode_card_thumb_uri(
        item.get("thumbnail_path"),
        None if is_video else item.get("file_path"),
        width=360,
        height=270,
    )
    meta_text = _media_meta_text(item)[0] if show_meta else ""
    render_media_thumb_card(
        thumb_uri=thumb_uri,
        file_name=item["file_name"],
        meta_text=meta_text,
        is_video=is_video,
    )


def _open_item_detail_dialog(item: dict) -> None:
    """在模态弹窗中展示图片高清预览或视频播放与完整元数据，避免撑乱 4 列卡片网格。"""
    open_media_detail_dialog(item)


# ==========================
# 照片选择器：可视化缩略图网格弹窗（创建照片组与组内添加照片共用）
# ==========================

PICKER_PAGE_SIZE = 12
PICKER_GRID_COLUMNS = 4
PICKER_STRIP_COLUMNS = 6
PICKER_SELECTED_CHIPS = 12


def _media_meta_text(item: dict) -> tuple[str, bool]:
    """生成卡片辅助信息（拍摄时间 + 类型 + 分辨率）与是否视频标记。"""
    is_video = item.get("file_type") == "video"
    dim_txt = (
        f"{item['width']}×{item['height']}"
        if item.get("width") and item.get("height")
        else "-"
    )
    parts = []
    capture_txt = format_capture_time(item.get("capture_time"))
    if capture_txt:
        parts.append(capture_txt)
    parts.append("视频" if is_video else "图片")
    parts.append(dim_txt)
    return " · ".join(parts), is_video


def _open_media_picker(target: str, selected_ids, *, exclude_ids=()) -> None:
    """打开照片选择器弹窗：target 为 create 或 add:<group_id>，已选结果作为草稿带入。"""
    st.session_state["p3_picker_target"] = target
    st.session_state["p3_picker_working"] = [int(item) for item in selected_ids]
    st.session_state["p3_picker_exclude"] = [int(item) for item in exclude_ids]
    st.session_state["p3_picker_query"] = ""
    st.session_state["p3_picker_folder"] = PICKER_ALL_FOLDERS
    st.session_state["p3_picker_page"] = 1
    if st.session_state.get("p3_picker_page_size") not in PICKER_PAGE_SIZES:
        st.session_state["p3_picker_page_size"] = PICKER_PAGE_SIZE
    st.rerun()


def _picker_dismissed() -> None:
    """弹窗被关闭按钮或 Esc 关闭时仅清理打开状态，不覆盖页面原有已选结果。"""
    st.session_state["p3_picker_target"] = None


def _reset_picker_page() -> None:
    st.session_state["p3_picker_page"] = 1


def _toggle_picker_choice(media_id: int) -> None:
    """点选/取消选择器中的一张照片（按钮回调，先改草稿再触发重绘）。"""
    media_id = int(media_id)
    working = [int(item) for item in st.session_state.get("p3_picker_working", [])]
    if media_id in working:
        st.session_state["p3_picker_working"] = [item for item in working if item != media_id]
    else:
        st.session_state["p3_picker_working"] = working + [media_id]


def _add_picker_choices(media_ids) -> None:
    """把一组照片按给定顺序加入已选草稿，已在草稿中的自动跳过。"""
    working = [int(item) for item in st.session_state.get("p3_picker_working", [])]
    known = set(working)
    for media_id in media_ids or ():
        media_id = int(media_id)
        if media_id not in known:
            working.append(media_id)
            known.add(media_id)
    st.session_state["p3_picker_working"] = working


def _remove_picker_choices(media_ids) -> None:
    """从已选草稿中批量移除照片（取消本页或缩略图条 × 按钮）。"""
    drop = {int(item) for item in (media_ids or ())}
    st.session_state["p3_picker_working"] = [
        int(item)
        for item in st.session_state.get("p3_picker_working", [])
        if int(item) not in drop
    ]


def _set_picker_page(page: int) -> None:
    st.session_state["p3_picker_page"] = max(1, int(page))


def _clear_picker_choices() -> None:
    st.session_state["p3_picker_working"] = []


def _submit_create_group() -> None:
    """创建照片组表单按钮回调：成功清空输入与已选，失败保留现场并给出提示。"""
    name_value = st.session_state.get("p3_new_group_name", "")
    selected_ids = list(st.session_state.get("p3_create_selected", []))
    try:
        new_group_id = create_manual_group(name_value, selected_ids)
    except ValueError as exc:
        st.session_state["p3_create_notice"] = ("error", str(exc))
        return
    st.session_state["p3_create_notice"] = ("success", f"已创建照片组 #{new_group_id}")
    st.session_state["p3_new_group_name"] = ""
    st.session_state["p3_create_selected"] = []


@st.dialog("选择照片", width="large", on_dismiss=_picker_dismissed)
def _media_picker_dialog() -> None:
    target = str(st.session_state.get("p3_picker_target") or "")
    is_create = target == "create"
    min_count = 2 if is_create else 1
    working = [int(item) for item in st.session_state.get("p3_picker_working", [])]
    exclude_ids = {int(item) for item in st.session_state.get("p3_picker_exclude", [])}
    if st.session_state.get("p3_picker_page_size") not in PICKER_PAGE_SIZES:
        st.session_state["p3_picker_page_size"] = PICKER_PAGE_SIZE

    inject_key_css(
        soft_secondary_buttons_css(["p3_picker_root"])
        + f"""
        [data-testid="stDialog"]:has(.st-key-p3_picker_root) [role="dialog"] {{
            max-height: 92vh !important;
        }}
        [data-testid="stDialog"]:has(.st-key-p3_picker_root) [class*="st-key-p3_picker_scroll_"] {{
            max-height: 55vh;
            overflow-y: auto;
            overflow-x: hidden;
            padding-right: 6px;
            margin-bottom: 2px;
        }}
        [data-testid="stDialog"]:has(.st-key-p3_picker_root) .st-key-p3_picker_footer {{
            border-top: 1px solid #D5E9DE;
            padding: 8px 0 2px;
            margin-top: 2px;
        }}
        .st-key-p3_picker_root button {{ white-space: nowrap; }}
        .st-key-p3_picker_root [data-testid="stVerticalBlock"] {{ gap: 0.4rem !important; }}
        .st-key-p3_picker_root [data-testid="stButton"] {{ margin-top: -4px; }}
        [data-testid="stDialog"]:has(.st-key-p3_picker_root) .st-key-p3_picker_pageno p {{
            text-align: center;
            font-size: 13px;
            font-weight: 600;
            margin: 0;
        }}
        /* 整张卡片可点：透明按钮覆盖在卡片之上，悬停时缩略图叠加提示 */
        [class*="st-key-p3_picker_card_"] {{ position: relative; }}
        [class*="st-key-p3_pick_toggle_"] {{ position: static !important; }}
        [class*="st-key-p3_picker_card_"] [data-testid="stButton"] {{
            position: absolute;
            inset: 0;
            height: 100%;
            margin: 0 !important;
            z-index: 5;
            opacity: 0;
        }}
        [class*="st-key-p3_picker_card_"] [data-testid="stButton"] button {{
            width: 100%;
            height: 100%;
            cursor: pointer;
        }}
        [class*="st-key-p3_picker_card_"]:hover .p3-thumb-hover-hint {{ opacity: 1 !important; }}
        [class*="st-key-p3_picker_card_"]:has(button:focus-visible) [data-testid="stHtml"] {{
            outline: 2px solid #2E7D5B;
            outline-offset: 3px;
            border-radius: 14px;
        }}
        /* 底栏已选缩略图条：缩略图右上角悬浮 × 移除按钮 */
        .st-key-p3_picker_footer [data-testid="stHorizontalBlock"] {{ gap: 0.35rem !important; }}
        .st-key-p3_picker_footer [data-testid="stVerticalBlock"] {{ gap: 0.2rem !important; }}
        [class*="st-key-p3_picker_chip_"] {{ position: relative; }}
        [class*="st-key-p3_picker_unpick_"] {{ position: static !important; }}
        [class*="st-key-p3_picker_chip_"] [data-testid="stButton"] {{
            position: absolute;
            top: -6px;
            left: 50%;
            transform: translateX(10px);
            margin: 0 !important;
            width: 22px;
            min-height: 0;
            z-index: 3;
        }}
        [class*="st-key-p3_picker_chip_"] button {{
            width: 22px;
            height: 22px;
            min-height: 22px;
            padding: 0;
            border-radius: 999px;
            background: #FFFFFF;
            border: 1px solid #D5E9DE;
            color: #1F3D2F;
            font-size: 12px;
            line-height: 1;
            box-shadow: 0 2px 6px rgba(15, 41, 30, 0.18);
        }}
        """
    )
    all_media = list_media()
    media_by_id = {int(item["id"]): item for item in all_media}
    with st.container(key="p3_picker_root"):
        if is_create:
            st.caption(f"点击卡片即可选择/取消；至少选 {min_count} 张，选好后在底部确认。")
        else:
            st.caption("点击卡片即可选择/取消；组内已有的照片已自动隐藏。")
        folder_names = sorted({media_folder_name(item.get("file_path")) for item in all_media})
        folder_options = [PICKER_ALL_FOLDERS] + folder_names
        if st.session_state.get("p3_picker_folder") not in folder_options:
            st.session_state["p3_picker_folder"] = PICKER_ALL_FOLDERS
        f_query, f_folder, f_size = st.columns([2.2, 1.7, 1.0], vertical_alignment="bottom", gap="small")
        query = f_query.text_input(
            "搜索文件名或文件夹",
            placeholder="多个词用空格分隔，如：樱花 G10",
            key="p3_picker_query",
            on_change=_reset_picker_page,
        )
        folder = f_folder.selectbox(
            "所在文件夹",
            folder_options,
            key="p3_picker_folder",
            on_change=_reset_picker_page,
        )
        f_size.selectbox(
            "每页显示",
            list(PICKER_PAGE_SIZES),
            key="p3_picker_page_size",
            format_func=lambda value: f"{value} 张 / 页",
            on_change=_reset_picker_page,
        )
        page_size = int(st.session_state.get("p3_picker_page_size") or PICKER_PAGE_SIZE)
        candidates = filter_picker_media(all_media, query, folder, exclude_ids)
        total = len(candidates)
        page_items, page, page_count = page_picker_media(
            candidates, st.session_state.get("p3_picker_page", 1), page_size
        )
        if st.session_state.get("p3_picker_page") != page:
            st.session_state["p3_picker_page"] = page

        working_set = set(working)
        page_ids = [int(item["id"]) for item in page_items]
        unselected_page = [mid for mid in page_ids if mid not in working_set]
        selected_page = [mid for mid in page_ids if mid in working_set]
        unselected_all = [int(item["id"]) for item in candidates if int(item["id"]) not in working_set]
        tool_select, tool_unselect, tool_all, tool_info, tool_prev, tool_pageno, tool_next = st.columns(
            [0.95, 0.95, 1.35, 1.45, 0.8, 0.95, 0.8], vertical_alignment="center", gap="small"
        )
        tool_select.button(
            "本页全选",
            key="p3_picker_select_page",
            width="stretch",
            disabled=not unselected_page,
            on_click=_add_picker_choices,
            args=(unselected_page,),
        )
        tool_unselect.button(
            "取消本页",
            key="p3_picker_unselect_page",
            width="stretch",
            disabled=not selected_page,
            on_click=_remove_picker_choices,
            args=(selected_page,),
        )
        tool_all.button(
            "全选筛选结果",
            key="p3_picker_select_filtered",
            width="stretch",
            disabled=not unselected_all,
            on_click=_add_picker_choices,
            args=(unselected_all,),
        )
        tool_info.caption(f"共 {total} 张")
        tool_prev.button(
            "上一页",
            key="p3_picker_prev_page",
            width="stretch",
            disabled=page <= 1,
            on_click=_set_picker_page,
            args=(page - 1,),
        )
        with tool_pageno:
            with st.container(key="p3_picker_pageno"):
                st.markdown(f"第 {page} / {page_count} 页")
        tool_next.button(
            "下一页",
            key="p3_picker_next_page",
            width="stretch",
            disabled=page >= page_count,
            on_click=_set_picker_page,
            args=(page + 1,),
        )

        with st.container(key=f"p3_picker_scroll_{page}_{page_size}"):
            if total == 0:
                st.info("没有符合筛选条件的照片，试试清空关键词或切换文件夹。")
            else:
                grid = st.columns(PICKER_GRID_COLUMNS, gap="small")
                for index, item in enumerate(page_items):
                    mid = int(item["id"])
                    selected = mid in working_set
                    meta_text, is_video = _media_meta_text(item)
                    thumb_uri = encode_card_thumb_uri(
                        item.get("thumbnail_path"),
                        None if is_video else item.get("file_path"),
                        width=360,
                        height=270,
                    )
                    with grid[index % PICKER_GRID_COLUMNS]:
                        with st.container(key=f"p3_picker_card_{mid}"):
                            render_media_thumb_card(
                                thumb_uri=thumb_uri,
                                file_name=item["file_name"],
                                meta_text=meta_text,
                                is_video=is_video,
                                selected=selected,
                                badge_text=f"已选 {working.index(mid) + 1}" if selected else "",
                                hover_hint="点击取消" if selected else "点击选择",
                            )
                            st.button(
                                "已选 · 取消" if selected else "选择",
                                key=f"p3_pick_toggle_{mid}",
                                type="primary" if selected else "secondary",
                                width="stretch",
                                on_click=_toggle_picker_choice,
                                args=(mid,),
                            )
                hidden_note = f"（已隐藏组内 {len(exclude_ids)} 张）" if exclude_ids else ""
                st.caption(f"共 {total} 张候选照片{hidden_note} · 点击卡片可多选，底栏缩略图可单张移除")

    working_now = [int(item) for item in st.session_state.get("p3_picker_working", [])]
    with st.container(key="p3_picker_footer"):
        if working_now:
            footer_cols = st.columns(
                [0.5] * PICKER_SELECTED_CHIPS + [1.05, 0.72, 0.72, 1.34],
                vertical_alignment="center",
                gap="small",
            )
            for index, mid in enumerate(working_now[:PICKER_SELECTED_CHIPS]):
                item = media_by_id.get(mid)
                with footer_cols[index]:
                    with st.container(key=f"p3_picker_chip_{mid}"):
                        is_video = bool(item and item.get("file_type") == "video")
                        chip_uri = (
                            encode_square_thumb_uri(
                                item.get("thumbnail_path"),
                                None if is_video else item.get("file_path"),
                                px=120,
                            )
                            if item
                            else None
                        )
                        safe_name = html.escape(
                            str(item.get("file_name") if item else f"照片 #{mid}")
                        )
                        chip_img = (
                            f'<img src="{chip_uri}" alt="{safe_name}" '
                            f'style="width:100%;height:100%;object-fit:cover;'
                            f'object-position:center 20%;display:block"/>'
                            if chip_uri
                            else f'<div style="width:100%;height:100%;display:flex;align-items:center;'
                            f'justify-content:center;font-size:10px;color:{TEXT_SECONDARY}">无图</div>'
                        )
                        st.html(
                            f'<div style="position:relative;width:44px;height:44px;margin:0 auto;'
                            f'border-radius:10px;overflow:hidden;background:{SURFACE_PANEL};'
                            f'box-shadow:0 2px 7px rgba(15, 41, 30, 0.14)">{chip_img}'
                            f'<span style="position:absolute;left:3px;bottom:2px;padding:0 4px;'
                            f'border-radius:6px;background:rgba(15, 41, 30, 0.66);color:#FFFFFF;'
                            f'font-size:9.5px;font-weight:700;line-height:14px">{index + 1}</span></div>'
                        )
                        st.button(
                            "×",
                            key=f"p3_picker_unpick_{mid}",
                            on_click=_toggle_picker_choice,
                            args=(mid,),
                        )
            foot_info = footer_cols[PICKER_SELECTED_CHIPS]
            foot_clear = footer_cols[PICKER_SELECTED_CHIPS + 1]
            foot_cancel = footer_cols[PICKER_SELECTED_CHIPS + 2]
            foot_ok = footer_cols[PICKER_SELECTED_CHIPS + 3]
            foot_info.markdown(f"**已选 {len(working_now)} 张**")
        else:
            foot_info, foot_clear, foot_cancel, foot_ok = st.columns(
                [2.6, 0.9, 0.9, 1.4], vertical_alignment="center", gap="small"
            )
            foot_info.caption(f"已选 0 张，还需至少选 {min_count} 张")
        foot_clear.button(
            "清空",
            key="p3_picker_clear",
            width="stretch",
            disabled=not working_now,
            on_click=_clear_picker_choices,
        )
        if foot_cancel.button("取消", key="p3_picker_cancel", width="stretch"):
            st.session_state["p3_picker_target"] = None
            st.rerun()
        if foot_ok.button(
            f"确认选择（{len(working_now)}）",
            key="p3_picker_confirm",
            type="primary",
            width="stretch",
            disabled=len(working_now) < min_count,
        ):
            current_target = str(st.session_state.get("p3_picker_target") or "")
            if current_target == "create":
                st.session_state["p3_create_selected"] = list(working_now)
            elif current_target.startswith("add:"):
                st.session_state[f"p3_add_selected_{current_target.split(':', 1)[1]}"] = list(working_now)
            st.session_state["p3_picker_target"] = None
            st.rerun()


def _render_picked_strip(selected_ids, media_by_id: dict, *, state_key: str, max_show: int = 12) -> None:
    """展示已选/待添加照片的小缩略图条，支持单张移除。"""
    items = [media_by_id[int(mid)] for mid in selected_ids if int(mid) in media_by_id]
    if not items:
        return
    shown = items[:max_show]
    columns = st.columns(PICKER_STRIP_COLUMNS, gap="small")
    for index, item in enumerate(shown):
        mid = int(item["id"])
        is_video = item.get("file_type") == "video"
        uri = encode_square_thumb_uri(
            item.get("thumbnail_path"),
            None if is_video else item.get("file_path"),
            px=160,
        )
        safe_name = html.escape(str(item.get("file_name") or ""))
        if uri:
            thumb_html = (
                f'<img src="{uri}" alt="{safe_name}" style="width:100%;height:100%;object-fit:cover;'
                f'object-position:center 20%;display:block"/>'
            )
        else:
            thumb_html = (
                f'<div style="width:100%;height:100%;display:flex;align-items:center;'
                f'justify-content:center;font-size:11px;color:{TEXT_SECONDARY}">无图</div>'
            )
        with columns[index % PICKER_STRIP_COLUMNS]:
            st.html(
                f'<div style="width:100%;aspect-ratio:1/1;border-radius:12px;overflow:hidden;'
                f'background:{SURFACE_PANEL};box-shadow:0 3px 10px rgba(15, 41, 30, 0.08)">'
                f'{thumb_html}</div>'
                f'<div style="font-size:12px;color:{TEXT_SECONDARY};margin-top:4px;'
                f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="{safe_name}">'
                f'{safe_name}</div>'
            )
            if st.button("移除", key=f"{state_key}_remove_{mid}", width="stretch"):
                st.session_state[state_key] = [x for x in selected_ids if int(x) != mid]
                st.rerun()
    if len(items) > max_show:
        st.caption(f"另有 {len(items) - max_show} 张已选照片，可在选择器中查看。")


def _inject_delete_dialog_style() -> None:
    """单组与批量删除弹窗共用的白底危险确认弹窗样式。"""
    st.html("""
    <style>
    [data-testid="stDialog"]:has(.st-key-p3_delete_panel) {
        background-color: rgba(25, 29, 33, .48) !important;
    }
    [data-testid="stDialog"]:has(.st-key-p3_delete_panel) [role="dialog"] {
        background: #ffffff !important; color: #24282e !important;
        border-radius: 20px !important; box-shadow: 0 18px 64px #0003 !important;
        max-height: 90vh !important;
        overflow-y: auto !important;
    }
    .st-key-p3_delete_panel [data-testid="stRadio"] label {
        border: 1px solid #dce0e5; background: #f8f9fa;
        border-radius: 12px; padding: 14px 16px; margin: 0 0 10px;
        min-height: 56px; align-items: center !important;
    }
    .st-key-p3_delete_panel [data-testid="stRadio"] label:has(input:checked) {
        border: 2px solid #525c68; background: #f0f2f4; padding: 13px 15px;
    }
    .st-key-p3_delete_panel [data-testid="stRadio"] label p {
        color: #24282e !important; font-size: 15px; font-weight: 600;
    }
    .st-key-p3_delete_panel [data-testid="stButton"] button {
        border-radius: 10px !important; min-height: 42px; box-shadow: none !important;
    }
    .st-key-p3_delete_panel [data-testid="stButton"] button[kind="primary"] {
        background: #b42318 !important; color: white !important; border-color: #b42318 !important;
    }
    .st-key-p3_delete_panel [data-testid="stButton"] button[kind="primary"]:disabled { opacity:.45; }
    /* 批量组清单：限制表格高度，避免弹窗内容过长 */
    .st-key-p3_delete_panel [data-testid="stDataFrame"] { max-height: 190px; }
    .st-key-p3_delete_panel [data-testid="stCaptionContainer"] p { margin-bottom: 0; }
    </style>
    """)


@st.dialog("删除照片组", width="medium")
def _delete_group_dialog(group):
    gid = group["group_id"]
    _inject_delete_dialog_style()
    with st.container(key="p3_delete_panel"):
        st.markdown(f"**{group['group_name']}** · {len(group['members'])} 张照片")
        st.caption("请选择如何处理这个照片组。")
        mode = st.radio("删除方式", ["仅解散照片组", "删除照片组及本地照片"],
                        label_visibility="collapsed", key="p3_delete_mode")
        _render_delete_actions(group, mode)


def _render_delete_actions(group, mode):
    gid = group["group_id"]
    if mode == "仅解散照片组":
        st.caption("保留本地照片、媒体库索引和已有合成作品。")
        st.divider()
        cancel, action = st.columns(2)
        if cancel.button("取消", width="stretch"):
            st.rerun()
        if action.button("确认解散", type="primary", width="stretch"):
            dissolve_group(gid)
            st.rerun()
    else:
        preview = recycle_group_preview(gid)
        st.warning("照片将从媒体库及其他照片组移除，并进入系统回收站。")
        st.dataframe(preview, column_order=["file_name", "file_path", "other_groups", "used_as_source"],
                     hide_index=True, width="stretch")
        blocked = any(item["used_as_source"] for item in preview)
        if blocked:
            st.warning("组内有已用于 AI 合成的来源照片，暂不能批量删除。")
        confirmed = st.checkbox("我已核对上述文件，确认移入系统回收站")
        st.divider()
        cancel, action = st.columns(2)
        if cancel.button("取消", width="stretch"):
            st.rerun()
        if action.button("移入回收站", type="primary", width="stretch",
                         disabled=blocked or not confirmed or not preview):
            try:
                failures = recycle_group_files(gid, preview)
                if failures:
                    for error in failures:
                        st.error(error)
                else:
                    st.rerun()
            except ValueError as exc:
                st.error(str(exc))


# ==========================
# 照片组批量管理
# ==========================

BATCH_MODE_KEY = "p3_batch_mode"
BATCH_SELECTED_KEY = "p3_batch_selected_manual"
BATCH_DELETE_IDS_KEY = "p3_batch_delete_ids"
BATCH_SHOW_DELETE_KEY = "p3_show_batch_delete"


def _batch_picked_ids() -> list[int]:
    return [int(item) for item in st.session_state.get(BATCH_SELECTED_KEY, [])]


def _batch_toggle_group(group_id: int) -> None:
    group_id = int(group_id)
    picked = _batch_picked_ids()
    if group_id in picked:
        picked = [item for item in picked if item != group_id]
    else:
        picked.append(group_id)
    st.session_state[BATCH_SELECTED_KEY] = picked


def _batch_set_groups(group_ids) -> None:
    picked = _batch_picked_ids()
    for gid in group_ids:
        gid = int(gid)
        if gid not in picked:
            picked.append(gid)
    st.session_state[BATCH_SELECTED_KEY] = picked


def _batch_unselect_groups(group_ids) -> None:
    drop = {int(item) for item in group_ids}
    st.session_state[BATCH_SELECTED_KEY] = [
        item for item in _batch_picked_ids() if item not in drop
    ]


def _batch_clear_groups() -> None:
    st.session_state[BATCH_SELECTED_KEY] = []


def _batch_enter_mode() -> None:
    st.session_state[BATCH_MODE_KEY] = True
    st.session_state[BATCH_SELECTED_KEY] = []
    st.session_state["p3_open_album_manual"] = None


def _batch_exit_mode() -> None:
    st.session_state[BATCH_MODE_KEY] = False
    st.session_state[BATCH_SELECTED_KEY] = []


def _batch_open_delete() -> None:
    st.session_state[BATCH_DELETE_IDS_KEY] = sorted(set(_batch_picked_ids()))
    st.session_state[BATCH_SHOW_DELETE_KEY] = True


def _batch_close_delete() -> None:
    st.session_state[BATCH_SHOW_DELETE_KEY] = False
    st.session_state[BATCH_DELETE_IDS_KEY] = []


@st.dialog("批量删除照片组", width="medium")
def _batch_delete_groups_dialog() -> None:
    ids = {int(item) for item in st.session_state.get(BATCH_DELETE_IDS_KEY, [])}
    groups = [g for g in list_manual_groups() if int(g["group_id"]) in ids]
    _inject_delete_dialog_style()
    with st.container(key="p3_delete_panel"):
        if not groups:
            st.caption("所选照片组已不存在或已被删除。")
            if st.button("关闭", width="stretch", key="p3_batch_close"):
                _batch_close_delete()
                st.rerun()
            return
        total_photos = sum(len(g["members"]) for g in groups)
        st.markdown(f"**已选 {len(groups)} 个照片组** · 共 {total_photos} 张照片")
        st.dataframe(
            [
                {
                    "照片组": g["group_name"],
                    "编号": f"#{g['group_id']}",
                    "照片数": len(g["members"]),
                }
                for g in groups
            ],
            hide_index=True,
            width="stretch",
            height=min(200, 42 + 35 * len(groups)),
        )
        mode = st.radio(
            "删除方式",
            ["仅解散照片组", "删除照片组及本地照片"],
            label_visibility="collapsed",
            key="p3_batch_delete_mode",
        )
        if mode == "仅解散照片组":
            st.caption("保留本地照片、媒体库索引和已有合成作品，只把所选照片组从列表移除。")
            st.divider()
            cancel, action = st.columns(2)
            if cancel.button("取消", width="stretch", key="p3_batch_cancel"):
                _batch_close_delete()
                st.rerun()
            if action.button(
                f"确认解散（{len(groups)} 组）",
                type="primary",
                width="stretch",
                key="p3_batch_confirm_dissolve",
            ):
                count = batch_dissolve_groups([g["group_id"] for g in groups])
                st.session_state["p3_batch_notice"] = (
                    "success",
                    f"已解散 {count} 个照片组，照片、媒体库索引与已有合成作品均已保留。",
                )
                _batch_clear_groups()
                _batch_close_delete()
                st.rerun()
        else:
            rows = []
            blocked_names = []
            shared_count = 0
            for g in groups:
                preview = recycle_group_preview(g["group_id"])
                if any(item["used_as_source"] for item in preview):
                    blocked_names.append(g["group_name"])
                for item in preview:
                    if item["other_groups"]:
                        shared_count += 1
                    rows.append(
                        {
                            "照片组": g["group_name"],
                            "文件名": item["file_name"],
                            "其他组引用": item["other_groups"],
                            "合成来源": "是" if item["used_as_source"] else "",
                        }
                    )
            if rows:
                st.warning(
                    f"以下组内共 {len(rows)} 张照片将移入系统回收站并从媒体库移除，可在表格内滚动核对。"
                )
                st.dataframe(
                    rows,
                    hide_index=True,
                    width="stretch",
                    height=min(165, 42 + 35 * len(rows)),
                )
            else:
                st.info("所选照片组目前没有成员照片，确认后只会把空组解散。")
            if shared_count:
                st.caption(
                    f"提示：其中 {shared_count} 张照片同时属于其他照片组，删除后会从那些组中一并移除。"
                )
            if blocked_names:
                listed = "、".join(f"「{name}」" for name in blocked_names[:3])
                more = f" 等 {len(blocked_names)} 组" if len(blocked_names) > 3 else ""
                st.warning(
                    f"{listed}{more}含已用于 AI 合成的来源照片，暂不能批量删除；请取消勾选这些组后再试。"
                )
            confirmed = st.checkbox(
                "我已核对上述文件，确认移入系统回收站", key="p3_batch_confirm_check"
            )
            st.divider()
            cancel, action = st.columns(2)
            if cancel.button("取消", width="stretch", key="p3_batch_cancel"):
                _batch_close_delete()
                st.rerun()
            if action.button(
                "移入回收站并解散" if rows else "确认解散空组",
                type="primary",
                width="stretch",
                key="p3_batch_confirm_recycle",
                disabled=bool(blocked_names) or not confirmed,
            ):
                result = batch_recycle_groups([g["group_id"] for g in groups])
                parts = []
                if result["recycled"]:
                    parts.append(f"已将 {len(result['recycled'])} 个组的照片移入系统回收站并解散")
                if result["dissolved"]:
                    parts.append(f"{len(result['dissolved'])} 个空组已解散")
                if result["skipped"]:
                    parts.append(f"{len(result['skipped'])} 个组因含合成来源照片被跳过")
                if result["failures"]:
                    parts.append(f"{len(result['failures'])} 个组回收失败")
                kind = "success" if not (result["skipped"] or result["failures"]) else "warning"
                message = "；".join(parts) + "。" if parts else "没有可处理的照片组。"
                if result["failures"]:
                    detail = "；".join(
                        f"{item['group_name']}：{item['errors'][0]}"
                        for item in result["failures"]
                    )
                    message += f" 失败原因：{detail}"
                st.session_state["p3_batch_notice"] = (kind, message)
                _batch_clear_groups()
                _batch_close_delete()
                st.rerun()


def _member_page(group, category):
    members = group["members"]
    pages = max(1, (len(members) + 12 - 1) // 12)
    page = st.selectbox("照片页码", range(1, pages + 1),
                        key=f"p3_members_{category}_{group.get('kind', '')}_{group['group_id']}") if pages > 1 else 1
    return members[(page - 1) * 12:page * 12]


def _album_picker(groups, category, *, batch_enabled=False):
    """Show compact cover cards; render management for a single selected group.

    batch_enabled=True 时（自定义照片组）提供「批量管理」入口：开启后可多选照片组并
    批量解散或移入回收站；批量模式下不展开单组管理区。
    """
    if not groups:
        return []
    def identity(group):
        return f"{group.get('kind', '')}_{group['group_id']}"
    def title(group):
        return group.get("group_name") or f"{group['kind']}组 #{group['group_id']}"

    search = st.text_input("搜索照片组", key=f"p3_search_{category}",
                           placeholder="输入照片组名称")
    filtered = [g for g in groups if search.casefold().strip() in title(g).casefold()]
    if not filtered:
        st.caption("没有匹配的照片组。")
        if batch_enabled and bool(st.session_state.get(BATCH_MODE_KEY)):
            st.button(
                "退出批量",
                key="p3_batch_exit",
                width="stretch",
                on_click=_batch_exit_mode,
            )
        return []
    count = len(filtered)
    page_count = (count + 11) // 12
    page_key = f"p3_album_page_{category}"
    if st.session_state.get(page_key, 1) > page_count:
        st.session_state[page_key] = 1
    page = st.selectbox(f"照片组页码（共 {count} 组）", range(1, page_count + 1),
                        key=page_key) if page_count > 1 else 1
    page_groups = filtered[(page - 1) * 12:page * 12]

    batch_mode = False
    picked_ids = set()
    if batch_enabled:
        batch_mode = bool(st.session_state.get(BATCH_MODE_KEY))
        if not batch_mode:
            tip_col, toggle_col = st.columns([3.4, 1.2], vertical_alignment="center", gap="small")
            tip_col.caption(f"共 {len(groups)} 个照片组 · 需要一次清理多个照片组时开启批量管理")
            toggle_col.button(
                "批量管理",
                key="p3_batch_toggle_mode",
                icon=":material/checklist:",
                width="stretch",
                on_click=_batch_enter_mode,
            )
        else:
            valid_ids = {int(g["group_id"]) for g in groups}
            picked_ids = {item for item in _batch_picked_ids() if item in valid_ids}
            if set(_batch_picked_ids()) != picked_ids:
                st.session_state[BATCH_SELECTED_KEY] = sorted(picked_ids)
            picked_photos = sum(
                len(g["members"]) for g in groups if int(g["group_id"]) in picked_ids
            )
            page_ids = [int(g["group_id"]) for g in page_groups]
            filter_ids = [int(g["group_id"]) for g in filtered]
            page_all_picked = bool(page_ids) and all(gid in picked_ids for gid in page_ids)
            filter_all_picked = all(gid in picked_ids for gid in filter_ids)
            with st.container(key="p3_batch_bar"):
                head_info, head_delete, head_exit = st.columns(
                    [3.1, 1.7, 1.0], vertical_alignment="center", gap="small"
                )
                if picked_ids:
                    head_info.markdown(f"**已选 {len(picked_ids)} 组** · 共 {picked_photos} 张照片")
                else:
                    head_info.caption("勾选要清理的照片组（可跨页选择）")
                head_delete.button(
                    f"批量删除所选（{len(picked_ids)}）",
                    key="p3_batch_delete",
                    width="stretch",
                    icon=":material/delete_sweep:",
                    disabled=not picked_ids,
                    on_click=_batch_open_delete,
                )
                head_exit.button(
                    "退出批量",
                    key="p3_batch_exit",
                    width="stretch",
                    on_click=_batch_exit_mode,
                )
                op_page, op_filter, op_clear, op_info = st.columns(
                    [1.0, 1.35, 1.0, 2.2], vertical_alignment="center", gap="small"
                )
                op_page.button(
                    "取消本页" if page_all_picked else "全选本页",
                    key="p3_batch_select_page",
                    width="stretch",
                    on_click=_batch_unselect_groups if page_all_picked else _batch_set_groups,
                    args=(page_ids,),
                )
                op_filter.button(
                    "取消筛选结果" if filter_all_picked else f"全选筛选结果（{count} 组）",
                    key="p3_batch_select_filtered",
                    width="stretch",
                    on_click=_batch_unselect_groups if filter_all_picked else _batch_set_groups,
                    args=(filter_ids,),
                )
                op_clear.button(
                    "清空选择",
                    key="p3_batch_clear",
                    width="stretch",
                    disabled=not picked_ids,
                    on_click=_batch_clear_groups,
                )
                op_info.caption(f"本页 {len(page_groups)} 组 · 筛选共 {count} 组")
    selection_key = f"p3_open_album_{category}"
    columns = st.columns(3, gap="small")
    for index, group in enumerate(page_groups):
        group_key = identity(group)
        key = f"p3_album_{category}_{group_key}"
        members = group["members"]
        cover = members[0] if members else {}
        uri = encode_card_thumb_uri(cover.get("thumbnail_path"), cover.get("file_path"),
                                    width=120, height=120)
        picked = batch_mode and int(group["group_id"]) in picked_ids
        with columns[index % 3]:
            with st.container(border=True, key=key):
                safe_title = html.escape(title(group))
                thumbnail = f'<img src="{html.escape(uri, quote=True)}" style="width:58px;height:58px;object-fit:cover;border-radius:10px">' if uri else '<span style="width:58px;height:58px;background:#DDF3E6;border-radius:10px"></span>'
                picked_badge = (
                    f'<span style="margin-left:6px;vertical-align:middle">'
                    f'{semantic_badge_html("已选", "green")}</span>'
                    if picked
                    else ""
                )
                st.html(
                    '<div style="display:flex;align-items:center;gap:12px;min-width:0">'
                    + thumbnail
                    + f'<div style="min-width:0"><div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="{safe_title}">{safe_title}</div>'
                    + f'<div style="font-size:13px;color:{TEXT_SECONDARY}">{len(members)} 张{picked_badge}</div></div></div>'
                )
                if batch_mode:
                    st.button(
                        "已选 · 取消" if picked else "选择此组",
                        key=f"p3_batch_pick_{category}_{group_key}",
                        type="primary" if picked else "secondary",
                        width="stretch",
                        on_click=_batch_toggle_group,
                        args=(int(group["group_id"]),),
                    )
                else:
                    opened = st.session_state.get(selection_key) == group_key
                    if st.button("收起照片组" if opened else "打开照片组",
                                 key=f"open_{key}", width="stretch"):
                        st.session_state[selection_key] = None if opened else group_key
                        st.rerun()
    if batch_mode:
        return []
    selected = next((g for g in groups if identity(g) == st.session_state.get(selection_key)), None)
    return [selected] if selected else []


view = st.radio("页面", ["媒体浏览", "照片组"], horizontal=True, label_visibility="collapsed", key="p3_view")

if view == "媒体浏览":
    # ==========================
    # 1. 筛选查询卡片
    # ==========================

    with st.container(border=True, key="p3_filter_card"):
        section_label("筛选媒体", "支持按文件名、类型、路径与拍摄日期组合查询")
        left, middle, right, date_col = st.columns([2.0, 1.15, 2.0, 1.85], gap="small")
        keyword = left.text_input("文件名关键词", placeholder="输入文件名筛选…")
        kind_label = middle.selectbox("媒体类型", ["全部", "图片", "视频"])
        folder = right.text_input("路径包含", placeholder="例如：2024婚礼")
        dates = date_col.date_input("拍摄日期范围（可选）", value=())

    kind = {"图片": "image", "视频": "video"}.get(kind_label, "全部")
    start = dates[0] if isinstance(dates, tuple) and len(dates) == 2 else None
    end = dates[1] if isinstance(dates, tuple) and len(dates) == 2 else None
    media = list_media(keyword, kind, folder, start, end)

    # ==========================
    # 2. 媒体库网格卡片
    # ==========================

    with st.container(border=True, key="p3_media_card"):
        section_label("媒体库", f"共 {len(media)} 项")
        if not media:
            empty_state_card(
                "没有符合条件的媒体",
                "请先在「本地扫描」建立索引，或放宽上方筛选条件。",
            )
        else:
            size_col, page_col, layout_col = st.columns([1.2, 1.2, 1.2], gap="small")
            page_size = size_col.selectbox("每页数量", [12, 24, 48], key="gallery_page_size")
            col_count = layout_col.selectbox(
                "缩略图大小",
                [3, 4, 6],
                index=1,
                format_func={3: "大", 4: "中", 6: "小"}.get,
                key="gallery_thumb_columns",
            )
            page_count = max(1, (len(media) + page_size - 1) // page_size)
            if st.session_state.get("gallery_page_number", 1) > page_count:
                st.session_state["gallery_page_number"] = 1
            page = page_col.selectbox(
                f"页码（共 {page_count} 页）",
                range(1, page_count + 1),
                key="gallery_page_number",
            )
            offset = (page - 1) * page_size
            page_items = media[offset : offset + page_size]

            cards = st.columns(col_count, gap="medium")
            for index, item in enumerate(page_items):
                with cards[index % col_count]:
                    _render_item_thumb_card(item, show_meta=True)
                    if st.button(
                        "查看详情",
                        key=f"p3_detail_{item['id']}",
                        width="stretch",
                    ):
                        _open_item_detail_dialog(item)
else:
    media = list_media()
    # ==========================
    # 4. 自定义照片组管理
    # ==========================

    with st.container(border=True, key="p3_manual_card"):
        section_label("自定义照片组管理", "自由组合照片进行 AI 合成或质量选片")
        media_by_id = {int(item["id"]): item for item in media}
        create_selected = [int(item) for item in st.session_state.get("p3_create_selected", [])]
        f1, f2, f3 = st.columns([1.6, 1.9, 1.0], vertical_alignment="bottom", gap="small")
        f1.text_input(
            "新照片组名称",
            placeholder="例如：2024春游精选",
            key="p3_new_group_name",
        )
        picker_label = (
            f"已选 {len(create_selected)} 张 · 点击修改"
            if create_selected
            else "选择照片（至少 2 张）"
        )
        if f2.button(
            picker_label,
            key="p3_open_create_picker",
            icon=":material/photo_library:",
            width="stretch",
        ):
            _open_media_picker("create", create_selected)
        f3.button(
            "创建照片组",
            type="primary",
            width="stretch",
            key="p3_create_group_submit",
            disabled=len(create_selected) < 2,
            on_click=_submit_create_group,
        )
        notice = st.session_state.pop("p3_create_notice", None)
        if notice:
            notice_kind, notice_message = notice
            (st.success if notice_kind == "success" else st.error)(notice_message)
        batch_notice = st.session_state.pop("p3_batch_notice", None)
        if batch_notice:
            batch_kind, batch_message = batch_notice
            {"success": st.success, "warning": st.warning}.get(batch_kind, st.info)(batch_message)
        _render_picked_strip(create_selected, media_by_id, state_key="p3_create_selected")

        manual_groups = list_manual_groups()
        if not manual_groups:
            st.caption("尚未创建自定义照片组。")
        for group in _album_picker(manual_groups, "manual", batch_enabled=True):
            if st.button("删除照片组", key=f"delete_group_{group['group_id']}", icon=":material/delete:"):
                _delete_group_dialog(group)
            m_key = f"p3_man_grp_{group['group_id']}"
            inject_key_css(
                f".st-key-{m_key} {{ background: {SURFACE_PANEL}; border: none !important; "
                f"border-radius: 12px !important; padding: 14px 16px; margin-bottom: 10px; }}"
            )
            with st.container(border=False, key=m_key):
                safe_gname = html.escape(str(group["group_name"]))
                g_badge = semantic_badge_html(f"{len(group['members'])} 项", "green")
                st.html(
                    f'<div style="display:flex;align-items:center;justify-content:space-between;'
                    f'gap:8px;padding-bottom:8px;margin-bottom:10px;border-bottom:1px solid {DIVIDER_HAIRLINE}">'
                    f'<span style="font-size:14px;font-weight:600;color:{TEXT_PRIMARY}">{safe_gname}</span>'
                    f'{g_badge}</div>'
                )
                member_previews = st.columns(4, gap="small")
                for index, member in enumerate(_member_page(group, "manual")):
                    with member_previews[index % 4]:
                        _render_item_thumb_card(member, show_meta=False)

                member_ids = {int(member["id"]) for member in group["members"]}
                add_state_key = f"p3_add_selected_{group['group_id']}"
                add_selected = [
                    int(item)
                    for item in st.session_state.get(add_state_key, [])
                    if int(item) not in member_ids
                ]
                add_c1, add_c2 = st.columns([1.5, 1.3], vertical_alignment="bottom", gap="small")
                add_label = (
                    f"已选 {len(add_selected)} 张 · 点击修改"
                    if add_selected
                    else "选择要添加的照片"
                )
                if add_c1.button(
                    add_label,
                    key=f"p3_add_pick_{group['group_id']}",
                    icon=":material/add_photo_alternate:",
                    width="stretch",
                ):
                    _open_media_picker(
                        f"add:{group['group_id']}", add_selected, exclude_ids=member_ids
                    )
                if add_c2.button(
                    "添加所选照片",
                    key=f"add_button_{group['group_id']}",
                    width="stretch",
                    disabled=not add_selected,
                ):
                    add_group_members(group["group_id"], add_selected)
                    st.session_state[add_state_key] = []
                    st.rerun()
                _render_picked_strip(add_selected, media_by_id, state_key=add_state_key)

                with st.expander(f"管理组内照片（{len(group['members'])} 张）", expanded=False):
                    for member in group["members"]:
                        col_a, col_b = st.columns([4.8, 1.0], vertical_alignment="center")
                        col_a.caption(member["file_name"])
                        if col_b.button(
                            "移除",
                            key=f"remove_{group['group_id']}_{member['id']}",
                            width="stretch",
                        ):
                            remove_group_member(group["group_id"], member["id"])
                            st.rerun()
    # ==========================
    # 3. 系统识别候选组
    # ==========================

    with st.container(border=True, key="p3_detected_card"):
        section_label("系统识别候选组", "可直接转换为可编辑照片组用于 AI 合成与选片")
        detected = list_recommended_groups()
        if not detected:
            empty_state_card(
                "暂无候选组",
                "请先前往「重复检测」运行一次检测，识别结果将自动同步至此。",
            )
        else:
            for group in _album_picker(detected, "recommended"):
                sub_key = f"p3_det_grp_{group['kind']}_{group['group_id']}"
                inject_key_css(
                    f".st-key-{sub_key} {{ background: {SURFACE_PANEL}; border: none !important; "
                    f"border-radius: 12px !important; padding: 14px 16px; margin-bottom: 10px; }}"
                )
                with st.container(border=False, key=sub_key):
                    title_txt = html.escape(f"{group['kind']}组 #{group['group_id']}")
                    count_badge = semantic_badge_html(f"{len(group['members'])} 项", "green")
                    st.html(
                        f'<div style="display:flex;align-items:center;justify-content:space-between;'
                        f'gap:8px;padding-bottom:8px;margin-bottom:10px;border-bottom:1px solid {DIVIDER_HAIRLINE}">'
                        f'<span style="font-size:14px;font-weight:600;color:{TEXT_PRIMARY}">{title_txt}</span>'
                        f'{count_badge}</div>'
                    )
                    previews = st.columns(4, gap="small")
                    for index, member in enumerate(_member_page(group, "recommended")):
                        with previews[index % 4]:
                            _render_item_thumb_card(member, show_meta=False)

                    labels = {
                        f"{member['file_name']} 〔#{member['id']}〕": member
                        for member in group["members"]
                    }
                    c_pick, c_btn = st.columns([3.8, 1.3], vertical_alignment="bottom", gap="small")
                    chosen = c_pick.multiselect(
                        "选择要加入照片组的照片",
                        list(labels),
                        default=list(labels),
                        key=f"pick_{group['kind']}_{group['group_id']}",
                    )
                    if c_btn.button(
                        "保存为可编辑照片组",
                        type="primary",
                        key=f"copy_{group['kind']}_{group['group_id']}",
                        width="stretch",
                    ):
                        try:
                            new_group_id = save_recommended_group(
                                group,
                                f"{group['kind']}候选组 {group['group_id']}",
                                [labels[label]["id"] for label in chosen],
                            )
                            st.success(f"已创建照片组 #{new_group_id}")
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))

if st.session_state.get("p3_picker_target"):
    _media_picker_dialog()
if st.session_state.get(BATCH_SHOW_DELETE_KEY):
    _batch_delete_groups_dialog()
