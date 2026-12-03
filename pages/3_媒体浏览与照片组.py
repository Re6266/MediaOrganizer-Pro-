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
from modules.ui_theme import (
    apply_theme,
    badge_html,
    format_file_size,
    page_header,
    section_label,
    workflow_stepper,
)

apply_theme("媒体浏览与照片组", "🖼️", active_page="gallery")
page_header(
    "",
    "媒体浏览与照片组",
    "按条件筛选媒体，查看系统识别的候选组，或创建自定义照片组。所有分组仅保存在本地库，不会改动原始文件。",
)
workflow_stepper(3)


def show_thumbnail(item, caption_prefix=""):
    """统一展示缩略图，缺失时给出提示。"""
    thumbnail = item.get("thumbnail_path")
    if thumbnail and Path(thumbnail).is_file():
        st.image(thumbnail, use_container_width=True)
    else:
        st.info("暂无缩略图")
    if caption_prefix:
        st.caption(f"{caption_prefix}{item['file_name']}")


with st.container(border=True):
    section_label("筛选媒体")
    left, middle, right, date_col = st.columns([2, 1.2, 2, 1.8])
    keyword = left.text_input("文件名关键词", placeholder="输入文件名筛选…")
    kind_label = middle.selectbox("媒体类型", ["全部", "图片", "视频"])
    folder = right.text_input("路径包含", placeholder="例如：2024婚礼")
    dates = date_col.date_input("拍摄日期范围（可选）", value=())

kind = {"图片": "image", "视频": "video"}.get(kind_label, "全部")
start = dates[0] if isinstance(dates, tuple) and len(dates) == 2 else None
end = dates[1] if isinstance(dates, tuple) and len(dates) == 2 else None
media = list_media(keyword, kind, folder, start, end)

with st.container(border=True):
    section_label("媒体库", f"共 {len(media)} 项")
    if not media:
        st.info("没有符合条件的媒体。请先在「本地媒体扫描」建立索引，或放宽筛选条件。")
    else:
        cards = st.columns(4)
        for index, item in enumerate(media):
            with cards[index % 4]:
                show_thumbnail(item)
                st.write(f"**{item['file_name']}**")
                st.caption(
                    f"{'图片' if item['file_type'] == 'image' else '视频'} · "
                    f"{item['width'] or '-'} × {item['height'] or '-'}"
                )
                with st.expander("查看详情"):
                    preview = item["file_path"] if item["file_type"] == "image" else None
                    if preview and Path(preview).is_file():
                        st.image(preview, use_container_width=True)
                    st.write("拍摄时间：", item["capture_time"] or "未记录")
                    st.write("文件大小：", format_file_size(item["file_size"]))
                    st.code(item["file_path"], language=None)

with st.container(border=True):
    section_label("系统识别候选组", "可直接复制为可编辑照片组")
    detected = list_detected_groups()
    if not detected:
        st.info("暂无候选组。请先前往「重复检测」运行一次检测。")
    else:
        for group in detected:
            with st.container(border=True):
                st.markdown(
                    f"**{group['kind']}组 #{group['group_id']}** &nbsp; "
                    f"{badge_html(str(len(group['members'])) + ' 项', 'green')}",
                    unsafe_allow_html=True,
                )
                previews = st.columns(min(4, len(group["members"])))
                for index, member in enumerate(group["members"]):
                    with previews[index % len(previews)]:
                        show_thumbnail(member)
                labels = {
                    f"{member['file_name']} 〔#{member['id']}〕": member
                    for member in group["members"]
                }
                chosen = st.multiselect(
                    "选择要加入照片组的成员",
                    list(labels),
                    default=list(labels),
                    key=f"pick_{group['kind']}_{group['group_id']}",
                )
                if st.button(
                    "保存为可编辑照片组",
                    key=f"copy_{group['kind']}_{group['group_id']}",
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

with st.container(border=True):
    section_label("自定义照片组管理", "自由组合照片进行后续选片")
    options = {f"{item['file_name']} 〔#{item['id']}〕": item["id"] for item in media}
    with st.form("create_manual_group", clear_on_submit=True):
        name = st.text_input("新照片组名称", placeholder="例如：2024春游精选")
        selected = st.multiselect("选择至少两张媒体", list(options))
        submitted = st.form_submit_button("创建照片组", type="primary")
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
        with st.container(border=True):
            st.markdown(
                f"**{group['group_name']}** &nbsp; {badge_html(str(len(group['members'])) + ' 项', 'green')}",
                unsafe_allow_html=True,
            )
            member_previews = st.columns(4)
            for index, member in enumerate(group["members"]):
                with member_previews[index % 4]:
                    show_thumbnail(member)
            member_ids = {member["id"] for member in group["members"]}
            available = [
                label for label, media_id in options.items() if media_id not in member_ids
            ]
            add_labels = st.multiselect(
                "添加成员", available, key=f"add_{group['group_id']}"
            )
            if st.button("添加所选成员", key=f"add_button_{group['group_id']}"):
                add_group_members(
                    group["group_id"], [options[label] for label in add_labels]
                )
                st.rerun()
            for member in group["members"]:
                col_a, col_b = st.columns([5, 1])
                col_a.caption(member["file_name"])
                if col_b.button("移除", key=f"remove_{group['group_id']}_{member['id']}"):
                    remove_group_member(group["group_id"], member["id"])
                    st.rerun()
