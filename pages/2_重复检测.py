"""重复与相似检测页面：识别完全重复文件与视觉相似照片。"""

from pathlib import Path

import streamlit as st

from modules.detection_storage import (
    ensure_detection_tables,
    get_saved_detection_results,
    save_detection_results,
)
from modules.duplicate_detector import find_duplicate_files
from modules.media_library import list_media
from modules.similarity_detector import find_similar_images
from modules.similarity_group import group_similar_images
from modules.ui_theme import (
    apply_theme,
    badge_html,
    empty_state_card,
    kpi_card,
    page_header,
    section_label,
    workflow_stepper,
)

apply_theme("重复与相似检测", "🔍", active_page="dedup")
page_header(
    "",
    "重复检测",
    "自动识别内容完全相同的重复文件，以及连拍、角度相近的视觉相似照片。所有检测只读取图片，不改动原图。",
)
workflow_stepper(2)

# ==========================
# 1. 读取已索引图片
# ==========================

indexed = list_media(file_type="image")
available = [item for item in indexed if Path(item["file_path"]).is_file()]
missing_count = len(indexed) - len(available)
thumbnail_map = {item["id"]: item.get("thumbnail_path") for item in indexed}
path_to_id = {item["file_path"]: item["id"] for item in available}

ensure_detection_tables()
saved_dup_rows, saved_sim_rows = get_saved_detection_results()
saved_dup_ids = {row["group_id"] for row in saved_dup_rows}
saved_sim_ids = {row["group_id"] for row in saved_sim_rows}

c1, c2, c3, c4 = st.columns(4)
with c1:
    kpi_card("已扫描图片", f"{len(indexed):,}", tone="green", icon="image")
with c2:
    kpi_card("可检测图片", f"{len(available):,}", tone="blue", icon="check")
with c3:
    kpi_card("完全重复组", f"{len(saved_dup_ids)} 组", tone="purple", icon="copy")
with c4:
    kpi_card("视觉相似组", f"{len(saved_sim_ids)} 组", tone="amber", icon="layers")

if missing_count:
    st.warning(f"有 {missing_count} 条记录对应的原文件已不在原路径，本次检测会自动跳过。")

if not available:
    st.info("还没有可检测的图片。请先前往「本地媒体扫描」页面选择文件夹并完成扫描。")
    st.stop()

# ==========================
# 2. 检测参数卡片
# ==========================

with st.container(border=True):
    section_label("检测设置", "数值越小判定越严格")
    threshold = st.slider(
        "相似判定严格度（差异度上限，0-32）",
        min_value=0,
        max_value=32,
        value=15,
    )
    cap_col, btn_col = st.columns([4, 1.3], vertical_alignment="center")
    with cap_col:
        st.caption(f"当前设置：两张图片视觉差异度不超过 {threshold} 时，将自动归为同一组相似照片。")
    with btn_col:
        run = st.button("开始检测", type="primary", use_container_width=True)
    if len(available) > 200:
        st.warning(f"当前共有 {len(available)} 张图片需要两两比对，耗时可能较长，请耐心等待。")

# ==========================
# 3. 执行检测
# ==========================

if run:
    image_paths = [item["file_path"] for item in available]
    with st.spinner("正在比对图片相似度，请稍候……"):
        duplicate_result = find_duplicate_files(image_paths)
        similarity_result = find_similar_images(image_paths, threshold)
        similar_groups = group_similar_images(similarity_result["pairs"])
        summary = save_detection_results(duplicate_result, similarity_result, similar_groups)

    st.session_state["detection_run"] = {
        "threshold": threshold,
        "duplicate_result": duplicate_result,
        "similarity_result": similarity_result,
        "similar_groups": similar_groups,
        "summary": summary,
    }
    st.success(
        f"检测完成：发现完全重复 {summary['duplicate_groups']} 组（{summary['duplicate_files']} 个文件）、"
        f"视觉相似 {summary['similarity_groups']} 组（{summary['similarity_pairs']} 对），结果已保存。"
    )

    errors = duplicate_result["errors"] + similarity_result["errors"]
    if errors:
        with st.expander(f"查看未能处理的文件（{len(errors)} 个）"):
            for error in errors:
                st.write(f"{error['path']}：{error['error']}")

# ==========================
# 4. 展示本次检测结果（结构化分组卡片）
# ==========================

run_data = st.session_state.get("detection_run")


def render_members(paths, caption_builder=None):
    """按缩略图网格展示一组文件。"""
    columns = st.columns(min(4, len(paths)))
    for index, path in enumerate(paths):
        with columns[index % len(columns)]:
            thumbnail = thumbnail_map.get(path_to_id.get(path))
            if thumbnail and Path(thumbnail).is_file():
                st.image(thumbnail, use_container_width=True)
            else:
                st.info("暂无缩略图")
            st.caption(Path(path).name)
            if caption_builder:
                st.caption(caption_builder(path))


if run_data:
    duplicate_groups = run_data["duplicate_result"]["groups"]
    hashes = run_data["similarity_result"]["hashes"]
    similar_groups = run_data["similar_groups"]

    with st.container(border=True):
        section_label("本次检测结果", "可前往「媒体浏览与照片组」进一步筛选保留")
        tab_all, tab_dup, tab_sim = st.tabs([
            f"全部结果 ({len(duplicate_groups) + len(similar_groups)})",
            f"完全重复 ({len(duplicate_groups)})",
            f"视觉相似 ({len(similar_groups)})",
        ])

        def _render_dup_list():
            if not duplicate_groups:
                st.caption("没有发现内容完全一致的文件。")
            for index, group in enumerate(duplicate_groups, start=1):
                with st.container(border=True):
                    st.markdown(
                        f"**完全重复组 #{index}** &nbsp; {badge_html('内容完全一致', 'purple')} &nbsp; "
                        f"{badge_html(str(len(group['files'])) + ' 个文件', 'neutral')}",
                        unsafe_allow_html=True,
                    )
                    member_paths = [path for path in group["files"] if path in path_to_id]
                    if member_paths:
                        render_members(member_paths)

        def _render_sim_list():
            if not similar_groups:
                st.caption("当前设置下没有发现视觉相似图片，可适当调大严格度上限后重试。")
            for index, group in enumerate(similar_groups, start=1):
                with st.container(border=True):
                    st.markdown(
                        f"**视觉相似组 #{index}** &nbsp; {badge_html('画面相似', 'amber')} &nbsp; "
                        f"{badge_html(str(len(group)) + ' 张照片', 'green')}",
                        unsafe_allow_html=True,
                    )
                    member_paths = [path for path in group if path in path_to_id]
                    if member_paths:
                        render_members(member_paths)

        with tab_all:
            _render_dup_list()
            _render_sim_list()
        with tab_dup:
            _render_dup_list()
        with tab_sim:
            _render_sim_list()

# ==========================
# 5. 已保存的历史检测摘要
# ==========================

duplicate_rows, similar_rows = get_saved_detection_results()
with st.container(border=True):
    section_label("已保存的检测分组", "可直接用于后续照片分组与选片")
    if not duplicate_rows and not similar_rows:
        empty_state_card("还没有检测记录", "点击上方「开始检测」即可自动识别重复与相似照片并保存结果")
    else:
        duplicate_ids = {row["group_id"] for row in duplicate_rows}
        similar_ids = {row["group_id"] for row in similar_rows}
        if duplicate_ids:
            for group_id in sorted(duplicate_ids):
                names = "、".join(
                    row["file_name"] for row in duplicate_rows if row["group_id"] == group_id
                )
                st.markdown(
                    f"{badge_html('完全重复', 'purple')} &nbsp; **组 #{group_id}**：{names}",
                    unsafe_allow_html=True,
                )
        if similar_ids:
            for group_id in sorted(similar_ids):
                names = "、".join(
                    row["file_name"] for row in similar_rows if row["group_id"] == group_id
                )
                st.markdown(
                    f"{badge_html('视觉相似', 'amber')} &nbsp; **组 #{group_id}**：{names}",
                    unsafe_allow_html=True,
                )
