import html

import streamlit as st

from config import APP_NAME
from database import get_all_media, init_database
from modules.ui_theme import (
    apply_theme,
    badge_html,
    empty_state_card,
    format_file_size,
    hero_banner,
    kpi_card,
    page_header,
    section_label,
)


# ==========================
# 1. 页面配置与主题
# ==========================

apply_theme(APP_NAME, "🗂️", active_page="home")


# ==========================
# 2. 初始化数据库
# ==========================

init_database()


# ==========================
# 3. 页面标题与隐私声明
# ==========================

page_header(
    "",
    "媒体库概览",
    "本地照片与视频智能整理工作台 · 扫描、去重、分组与智能选片",
)

hero_banner(
    "PRIVACY FIRST · 全程本地处理",
    "所有分析都在本机完成，原始文件只读不动",
    "自动为您整理本地文件夹中的照片与视频，识别完全重复或画面相似的图片，并提供清晰的保留与选片建议。任何一步都不会自动删除您的原始文件。",
)


# ==========================
# 4. 媒体库统计概览（4 格 KPI 卡片）
# ==========================

media_list = get_all_media()
image_count = sum(1 for item in media_list if item["file_type"] == "image")
video_count = sum(1 for item in media_list if item["file_type"] == "video")
total_size = sum(int(item["file_size"] or 0) for item in media_list)

col1, col2, col3, col4 = st.columns(4)
with col1:
    kpi_card("媒体文件总数", f"{len(media_list):,}", tone="green", icon="folder")
with col2:
    kpi_card("图片数量", f"{image_count:,}", tone="blue", icon="image")
with col3:
    kpi_card("视频数量", f"{video_count:,}", tone="purple", icon="video")
with col4:
    kpi_card("总占用空间", format_file_size(total_size), tone="amber", icon="storage")


# ==========================
# 5. 下方双栏：最近导入媒体 + 快速开始
# ==========================

left_col, right_col = st.columns([3, 2])

with left_col:
    with st.container(border=True):
        section_label("最近导入媒体", f"共 {len(media_list)} 条记录")
        if media_list:
            rows_html = [
                '<div style="display:flex;align-items:center;justify-content:space-between;'
                'gap:12px;padding:6px 4px 8px;border-bottom:1px solid #E2E8E3;'
                'font-size:11px;font-weight:600;color:#6B7A73">'
                '<div style="flex:1">文件名</div>'
                '<div style="display:flex;align-items:center;gap:14px;flex-shrink:0">'
                '<span style="min-width:44px;text-align:center">类型</span>'
                '<span style="min-width:62px;text-align:right">大小</span>'
                '<span style="min-width:76px;text-align:right">拍摄日期</span>'
                '</div></div>'
            ]
            for item in media_list[:5]:
                fname = html.escape(item["file_name"])
                is_img = item["file_type"] == "image"
                type_badge = badge_html("图片" if is_img else "视频", "green" if is_img else "purple")
                size_str = format_file_size(item["file_size"])
                date_str = html.escape(str(item["capture_time"] or "未记录")[:10])
                rows_html.append(
                    f'<div style="display:flex;align-items:center;justify-content:space-between;'
                    f'gap:12px;padding:10px 4px;border-bottom:1px solid #EDF1EE">'
                    f'<div style="min-width:0;flex:1;overflow:hidden;text-overflow:ellipsis;'
                    f'white-space:nowrap;font-size:13px;font-weight:500;color:#1F2E28" '
                    f'title="{fname}">{fname}</div>'
                    f'<div style="display:flex;align-items:center;gap:14px;flex-shrink:0">'
                    f'{type_badge}'
                    f'<span style="font-size:12px;color:#6B7A73;min-width:62px;text-align:right">{size_str}</span>'
                    f'<span style="font-size:12px;color:#8A9891;min-width:76px;text-align:right">{date_str}</span>'
                    f'</div></div>'
                )
            st.markdown(
                f'<div style="margin-top:-4px">{"".join(rows_html)}</div>',
                unsafe_allow_html=True,
            )
        else:
            empty_state_card("媒体库暂无记录", "点击右侧「本地媒体扫描」选择文件夹即可开始导入")

with right_col:
    with st.container(border=True):
        section_label("快速开始", "按顺序完成整理")
        st.page_link(
            "pages/1_本地媒体扫描.py",
            label="1. 本地媒体扫描 — 导入文件夹建立索引",
            icon="📂",
            use_container_width=True,
        )
        st.page_link(
            "pages/2_重复检测.py",
            label="2. 重复与相似检测 — 找出冗余和连拍照片",
            icon="🔍",
            use_container_width=True,
        )
        st.page_link(
            "pages/3_媒体浏览与照片组.py",
            label="3. 媒体浏览与照片组 — 筛选并整理相册分组",
            icon="🖼️",
            use_container_width=True,
        )
        st.page_link(
            "pages/4_AI合成.py",
            label="4. AI 最佳瞬间合成 — 组内照片智能融合",
            icon="🪄",
            use_container_width=True,
        )
        st.page_link(
            "pages/5_结果管理与选片.py",
            label="5. 结果管理与选片 — 画质评分与保留标记",
            icon="✨",
            use_container_width=True,
        )
        st.caption("全程只读原始文件 · 数据仅保存在本地")
