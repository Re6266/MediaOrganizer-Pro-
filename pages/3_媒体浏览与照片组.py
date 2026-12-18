"""媒体浏览与照片组：筛选媒体、查看候选组并管理自定义照片组（纯前端重构版）。"""

from __future__ import annotations

import html
from pathlib import Path

import streamlit as st

from modules.media_library import (
    add_group_members,
    create_manual_group,
    list_recommended_groups,
    save_recommended_group,
    dissolve_group,
    recycle_group_preview,
    recycle_group_files,
    list_manual_groups,
    list_media,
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
    meta_text = ""
    if show_meta:
        kind_txt = "视频" if is_video else "图片"
        dim_txt = (
            f"{item['width']}×{item['height']}"
            if item.get("width") and item.get("height")
            else "-"
        )
        meta_text = f"{kind_txt} · {dim_txt}"
    render_media_thumb_card(
        thumb_uri=thumb_uri,
        file_name=item["file_name"],
        meta_text=meta_text,
        is_video=is_video,
    )


def _open_item_detail_dialog(item: dict) -> None:
    """在模态弹窗中展示图片高清预览或视频播放与完整元数据，避免撑乱 4 列卡片网格。"""
    open_media_detail_dialog(item)


@st.dialog("删除照片组", width="medium")
def _delete_group_dialog(group):
    gid = group["group_id"]
    st.html("""
    <style>
    [data-testid="stDialog"]:has(.st-key-p3_delete_panel) {
        background-color: rgba(25, 29, 33, .48) !important;
    }
    [data-testid="stDialog"]:has(.st-key-p3_delete_panel) [role="dialog"] {
        background: #ffffff !important; color: #24282e !important;
        border-radius: 20px !important; box-shadow: 0 18px 64px #0003 !important;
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
    </style>
    """)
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


def _member_page(group, category):
    members = group["members"]
    pages = max(1, (len(members) + 12 - 1) // 12)
    page = st.selectbox("照片页码", range(1, pages + 1),
                        key=f"p3_members_{category}_{group.get('kind', '')}_{group['group_id']}") if pages > 1 else 1
    return members[(page - 1) * 12:page * 12]


def _album_picker(groups, category):
    """Show compact cover cards; render management for a single selected group."""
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
        return []
    count = len(filtered)
    page_count = (count + 11) // 12
    page_key = f"p3_album_page_{category}"
    if st.session_state.get(page_key, 1) > page_count:
        st.session_state[page_key] = 1
    page = st.selectbox(f"照片组页码（共 {count} 组）", range(1, page_count + 1),
                        key=page_key) if page_count > 1 else 1
    selection_key = f"p3_open_album_{category}"
    columns = st.columns(3, gap="small")
    for index, group in enumerate(filtered[(page - 1)*12:page*12]):
        group_key = identity(group)
        key = f"p3_album_{category}_{group_key}"
        members = group["members"]
        cover = members[0] if members else {}
        uri = encode_card_thumb_uri(cover.get("thumbnail_path"), cover.get("file_path"),
                                    width=120, height=120)
        with columns[index % 3]:
            with st.container(border=True, key=key):
                safe_title = html.escape(title(group))
                thumbnail = f'<img src="{html.escape(uri, quote=True)}" style="width:58px;height:58px;object-fit:cover;border-radius:10px">' if uri else '<span style="width:58px;height:58px;background:#DDF3E6;border-radius:10px"></span>'
                st.html(
                    '<div style="display:flex;align-items:center;gap:12px;min-width:0">'
                    + thumbnail
                    + f'<div style="min-width:0"><div style="font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="{safe_title}">{safe_title}</div>'
                    + f'<div style="font-size:13px;color:{TEXT_SECONDARY}">{len(members)} 张</div></div></div>'
                )
                opened = st.session_state.get(selection_key) == group_key
                if st.button("收起照片组" if opened else "打开照片组",
                             key=f"open_{key}", width="stretch"):
                    st.session_state[selection_key] = None if opened else group_key
                    st.rerun()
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
        options = {f"{item['file_name']} 〔#{item['id']}〕": item["id"] for item in media}
        with st.form("create_manual_group", clear_on_submit=True, border=False):
            f1, f2, f3 = st.columns([1.6, 2.8, 1.0], vertical_alignment="bottom", gap="small")
            name = f1.text_input("新照片组名称", placeholder="例如：2024春游精选")
            selected = f2.multiselect("选择至少两张媒体", list(options), placeholder="请选择照片")
            submitted = f3.form_submit_button("创建照片组", type="primary", width="stretch")
        if submitted:
            try:
                group_id = create_manual_group(name, [options[label] for label in selected])
                st.success(f"已创建照片组 #{group_id}")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

        manual_groups = list_manual_groups()
        if not manual_groups:
            st.caption("尚未创建自定义照片组。")
        for group in _album_picker(manual_groups, "manual"):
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

                member_ids = {member["id"] for member in group["members"]}
                available = [
                    label for label, media_id in options.items() if media_id not in member_ids
                ]
                add_c1, add_c2 = st.columns([3.8, 1.2], vertical_alignment="bottom", gap="small")
                add_labels = add_c1.multiselect(
                    "添加照片", available, key=f"add_{group['group_id']}", placeholder="请选择要添加的照片"
                )
                if add_c2.button(
                    "添加所选照片",
                    key=f"add_button_{group['group_id']}",
                    width="stretch",
                ):
                    add_group_members(
                        group["group_id"], [options[label] for label in add_labels]
                    )
                    st.rerun()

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
