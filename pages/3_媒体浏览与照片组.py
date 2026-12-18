"""媒体浏览与照片组：筛选媒体、查看候选组并管理自定义照片组（纯前端重构版）。"""

from __future__ import annotations

import html
from pathlib import Path

import streamlit as st

from modules.media_library import (
    add_group_members,
    create_manual_group,
    list_detected_groups,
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

# ==========================
# 3. 系统识别候选组
# ==========================

with st.container(border=True, key="p3_detected_card"):
    section_label("系统识别候选组", "可直接转换为可编辑照片组用于 AI 合成与选片")
    detected = list_detected_groups()
    if not detected:
        empty_state_card(
            "暂无候选组",
            "请先前往「重复检测」运行一次检测，识别结果将自动同步至此。",
        )
    else:
        for group in detected:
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
                for index, member in enumerate(group["members"][:8]):
                    with previews[index % 4]:
                        _render_item_thumb_card(member, show_meta=False)

                labels = {
                    f"{member['file_name']} 〔#{member['id']}〕": member
                    for member in group["members"]
                }
                c_pick, c_btn = st.columns([3.8, 1.3], vertical_alignment="bottom", gap="small")
                chosen = c_pick.multiselect(
                    "选择要加入照片组的成员",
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
                        new_group_id = create_manual_group(
                            f"{group['kind']}候选组 {group['group_id']}",
                            [labels[label]["id"] for label in chosen],
                            group_type="review",
                        )
                        st.success(f"已创建照片组 #{new_group_id}")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))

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
    for group in manual_groups:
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
            for index, member in enumerate(group["members"]):
                with member_previews[index % 4]:
                    _render_item_thumb_card(member, show_meta=False)

            member_ids = {member["id"] for member in group["members"]}
            available = [
                label for label, media_id in options.items() if media_id not in member_ids
            ]
            add_c1, add_c2 = st.columns([3.8, 1.2], vertical_alignment="bottom", gap="small")
            add_labels = add_c1.multiselect(
                "添加成员", available, key=f"add_{group['group_id']}", placeholder="请选择要添加的成员"
            )
            if add_c2.button(
                "添加所选成员",
                key=f"add_button_{group['group_id']}",
                width="stretch",
            ):
                add_group_members(
                    group["group_id"], [options[label] for label in add_labels]
                )
                st.rerun()

            with st.expander(f"管理成员列表（{len(group['members'])} 项）", expanded=False):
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
