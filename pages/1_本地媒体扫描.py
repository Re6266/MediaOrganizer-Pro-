from contextlib import closing
from pathlib import Path

import streamlit as st
from database import get_all_media, get_connection, init_database
from modules.folder_dialog import choose_folder
from modules.scanner import scan_folder
from modules.ui_theme import (
    apply_theme,
    format_file_size,
    kpi_card,
    page_header,
    section_label,
    workflow_stepper,
)

apply_theme("本地媒体扫描", "📂", active_page="scan")
page_header(
    "",
    "本地媒体扫描",
    "选择本机文件夹，自动扫描其中的图片和视频并建立索引。原始文件不会被移动或修改。",
)
workflow_stepper(1)

def _on_pick_folder():
    """在控件实例化前通过回调更新文件夹路径，避免 StreamlitAPIException。"""
    try:
        selected = choose_folder()
        if selected:
            st.session_state["scan_folder_path"] = selected
    except (OSError, RuntimeError, UnicodeError) as exc:
        st.session_state["scan_folder_picker_error"] = str(exc)


with st.container(border=True):
    section_label("选择扫描文件夹", "支持自动扫描子文件夹")
    path_col, pick_col, run_col = st.columns([5, 1.3, 1.4], vertical_alignment="bottom")
    with path_col:
        folder = st.text_input(
            "文件夹路径",
            key="scan_folder_path",
            placeholder="点击右侧「选择文件夹」，或直接输入本地目录路径",
        )
    with pick_col:
        st.button(
            "选择文件夹",
            use_container_width=True,
            on_click=_on_pick_folder,
        )
    with run_col:
        start_scan = st.button("开始扫描", type="primary", use_container_width=True)

    picker_error = st.session_state.pop("scan_folder_picker_error", None)
    if picker_error:
        st.error(picker_error)

    if start_scan:
        try:
            with st.spinner("正在扫描文件夹，请稍候……"):
                result = scan_folder(folder)
            st.success(f"扫描完成：成功导入 {result['success']} 个文件，跳过 {result['failed']} 个。")
            if result["errors"]:
                with st.expander("查看未能处理的文件"):
                    for error in result["errors"]:
                        st.write(error)
        except (ValueError, OSError) as exc:
            st.error(str(exc))

init_database()
items = get_all_media()

total_size = sum(int(item["file_size"] or 0) for item in items)
c1, c2, c3, c4 = st.columns(4)
with c1:
    kpi_card("媒体总数", f"{len(items):,}", tone="green", icon="folder")
with c2:
    kpi_card("图片", f"{sum(item['file_type'] == 'image' for item in items):,}", tone="blue", icon="image")
with c3:
    kpi_card("视频", f"{sum(item['file_type'] == 'video' for item in items):,}", tone="purple", icon="video")
with c4:
    kpi_card("总大小", format_file_size(total_size), tone="amber", icon="storage")

if not items:
    st.info("媒体库暂无记录。选择文件夹后点击「开始扫描」即可导入。")
else:
    with st.container(border=True):
        section_label("最近添加的媒体", "最多预览 12 项")
        with closing(get_connection()) as conn:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='media_thumbnails'"
            ).fetchone()
            thumbnails = (
                {
                    row["media_id"]: row["thumbnail_path"]
                    for row in conn.execute(
                        "SELECT media_id, thumbnail_path FROM media_thumbnails"
                    ).fetchall()
                }
                if exists
                else {}
            )
        columns = st.columns(4)
        for index, item in enumerate(items[:12]):
            with columns[index % len(columns)]:
                thumbnail = thumbnails.get(item["id"])
                if thumbnail and Path(thumbnail).is_file():
                    st.image(thumbnail, use_container_width=True)
                else:
                    st.info("暂无缩略图")
                st.caption(item["file_name"])

        with st.expander("查看完整文件清单"):
            st.dataframe(
                [
                    {
                        "文件名": item["file_name"],
                        "类型": "图片" if item["file_type"] == "image" else "视频",
                        "大小": format_file_size(item["file_size"]),
                        "分辨率": (
                            f"{item['width']} × {item['height']}"
                            if item["width"] and item["height"]
                            else "-"
                        ),
                        "拍摄时间": item["capture_time"] or "-",
                        "所在路径": item["file_path"],
                    }
                    for item in items
                ],
                use_container_width=True,
                hide_index=True,
            )
