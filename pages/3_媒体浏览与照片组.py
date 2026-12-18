import streamlit as st

from modules.media_library import (
    add_group_members, create_manual_group, list_detected_groups, list_manual_groups,
    list_media, remove_group_member,
)
from modules.ui_theme import apply_theme, page_header, section_label
from ui.components import (
    encode_card_thumb_uri, inject_key_css, open_media_detail_dialog,
    render_workflow_stepper, panel_card_css, render_media_thumb_card, soft_secondary_buttons_css,
)

apply_theme("媒体浏览与照片组", "🖼️", active_page="gallery")
page_header(
    "STEP 03 · 浏览与分组",
    "媒体浏览与照片组",
    "筛选媒体库中的照片，查看重复检测结果，或创建并调整照片组。分组只记录成员，不移动原文件。",
)
render_workflow_stepper(3)


_GALLERY_CARD_KEYS = ["gallery_filter_card", "gallery_media_card", "gallery_detected_card", "gallery_manual_card"]
inject_key_css(
    panel_card_css(_GALLERY_CARD_KEYS)
    + soft_secondary_buttons_css(_GALLERY_CARD_KEYS)
    + """
    .st-key-gallery_filter_card [data-testid="stExpander"] details {
        border: none !important;
        background: transparent !important;
    }
    """
)


def show_thumbnail(item):
    """复用扫描页与工作台的 4:3 媒体卡片。"""
    is_video = item["file_type"] == "video"
    thumb_uri = encode_card_thumb_uri(
        item.get("thumbnail_path"),
        None if is_video else item.get("file_path"),
    )
    media_type = "视频" if is_video else "图片"
    render_media_thumb_card(
        thumb_uri,
        item["file_name"],
        meta_text=f"{media_type} · {item['width'] or '-'} × {item['height'] or '-'}",
        is_video=is_video,
    )


with st.container(border=True, key="gallery_filter_card"):
    with st.expander("筛选媒体", expanded=True):
        left, middle, right = st.columns(3)
        keyword = left.text_input("文件名关键词")
        kind_label = middle.selectbox("媒体类型", ["全部", "图片", "视频"])
        folder = right.text_input("路径包含")
        dates = st.date_input("拍摄日期范围（可选）", value=())
kind = {"图片": "image", "视频": "video"}.get(kind_label, "全部")
start = dates[0] if isinstance(dates, tuple) and len(dates) == 2 else None
end = dates[1] if isinstance(dates, tuple) and len(dates) == 2 else None
media = list_media(keyword, kind, folder, start, end)

with st.container(border=True, key="gallery_media_card"):
    section_label("媒体库", f"{len(media)} 项")
    if not media:
        st.info("没有符合条件的媒体。请先在“本地媒体扫描”页面建立索引，或调整筛选条件。")
    else:
        size_col, page_col, layout_col = st.columns(3)
        page_size = size_col.selectbox("每页数量", [12, 24, 48], key="gallery_page_size")
        columns = layout_col.selectbox("缩略图大小", [3, 4, 6], index=1,
                                      format_func={3: "大", 4: "中", 6: "小"}.get)
        page_count = (len(media) + page_size - 1) // page_size
        page = page_col.selectbox("页码", range(1, page_count + 1), key="gallery_page_number")
        offset = (page - 1) * page_size
        visible_media = media[offset:offset + page_size]
        for start in range(0, len(visible_media), columns):
            cards = st.columns(columns, gap="medium")
            for card, item in zip(cards, visible_media[start:start + columns]):
                with card:
                    show_thumbnail(item)
                    if st.button("查看详情", key=f"gallery_detail_{item['id']}", width="stretch"):
                        open_media_detail_dialog(item)

with st.container(border=True, key="gallery_detected_card"):
    section_label("检测候选组", "来自已保存的重复与相似检测结果")
    detected = list_detected_groups()
    if not detected:
        st.info("尚无已保存的重复或相似检测结果。可先完成扫描并运行检测。")
    else:
        for group in detected:
            st.markdown(f"**{group['kind']}组 #{group['group_id']}**（{len(group['members'])} 项）")
            previews = st.columns(min(4, len(group["members"])))
            for index, member in enumerate(group["members"]):
                with previews[index % len(previews)]:
                    show_thumbnail(member)
            labels = {f"{member['file_name']} 〔#{member['id']}〕": member for member in group["members"]}
            chosen = st.multiselect(
                "选择要加入新照片组的照片（默认全选）",
                list(labels),
                default=list(labels),
                key=f"pick_{group['kind']}_{group['group_id']}",
            )
            if st.button("将所选照片创建为人工组", key=f"copy_{group['kind']}_{group['group_id']}"):
                try:
                    new_group_id = create_manual_group(
                        f"{group['kind']}候选组 {group['group_id']}",
                        [labels[label]["id"] for label in chosen],
                        group_type="review",
                    )
                    st.success(f"已创建照片组 #{new_group_id}，可在下方人工照片组管理中编辑。")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))


with st.container(border=True, key="gallery_manual_card"):
    section_label("人工照片组管理", "创建、添加或移除照片组成员")
    options = {f"{item['file_name']} 〔#{item['id']}〕": item["id"] for item in media}
    with st.form("create_manual_group", clear_on_submit=True):
        name = st.text_input("新照片组名称")
        selected = st.multiselect("选择至少两张已筛选的媒体", list(options))
        submitted = st.form_submit_button("创建人工照片组", type="primary")
    if submitted:
        try:
            group_id = create_manual_group(name, [options[label] for label in selected])
            st.success(f"已创建照片组 #{group_id}")
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))

    manual_groups = list_manual_groups()
    if not manual_groups:
        st.caption("尚未创建人工照片组。")
    for group in manual_groups:
        st.markdown(f"#### {group['group_name']} · {group['group_type']}")
        st.write("当前成员：", "、".join(member['file_name'] for member in group['members']))
        member_previews = st.columns(4)
        for index, member in enumerate(group['members']):
            with member_previews[index % 4]:
                show_thumbnail(member)
        member_ids = {member['id'] for member in group['members']}
        available = [label for label, media_id in options.items() if media_id not in member_ids]
        add_labels = st.multiselect("添加成员", available, key=f"add_{group['group_id']}")
        if st.button("添加所选成员", key=f"add_button_{group['group_id']}"):
            add_group_members(group['group_id'], [options[label] for label in add_labels])
            st.rerun()
        for member in group['members']:
            col_a, col_b = st.columns([5, 1])
            col_a.caption(f"{member['file_name']} · {member['relation_type']}")
            if col_b.button("移除", key=f"remove_{group['group_id']}_{member['id']}"):
                remove_group_member(group['group_id'], member['id'])
                st.rerun()
