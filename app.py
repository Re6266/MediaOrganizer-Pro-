"""MediaOrganizer-Pro 媒体库概览首页（纯前端工作台总览）。"""

from __future__ import annotations

from contextlib import closing
import html
from pathlib import Path

import streamlit as st

from config import APP_NAME
from database import get_all_media, get_connection, init_database
from ui.components import (
    CARD_BG,
    CARD_BORDER,
    GLASS_BLUR,
    HIGHLIGHT_BG,
    PRIMARY,
    PRIMARY_HOVER,
    RADIUS_CARD,
    SHADOW_CARD,
    SURFACE_HOVER,
    SURFACE_PANEL,
    SURFACE_SUBTLE,
    TEXT_PRIMARY,
    TEXT_SECONDARY,
    apply_workbench_chrome,
    empty_state_card,
    encode_card_thumb_uri,
    format_file_size,
    hero_banner,
    inject_key_css,
    page_header,
    render_kpi_row,
    render_media_thumb_card,
    section_label,
    semantic_badge_html,
    svg_icon_img,
)

# ==========================
# 1. 页面底座与数据库初始化
# ==========================

apply_workbench_chrome(APP_NAME, ":material/home:", active_page="home")
init_database()

inject_key_css(
    f"""
    .st-key-home_workflow_card,
    .st-key-home_recent_card,
    .st-key-home_status_card {{
        background: {CARD_BG};
        backdrop-filter: {GLASS_BLUR};
        -webkit-backdrop-filter: {GLASS_BLUR};
        border-top: 1.5px solid rgba(255, 255, 255, 1) !important;
        border-left: 1.5px solid rgba(255, 255, 255, 0.92) !important;
        border-right: 1px solid {CARD_BORDER} !important;
        border-bottom: 1px solid rgba(162, 202, 192, 0.52) !important;
        border-radius: {RADIUS_CARD} !important;
        box-shadow: {SHADOW_CARD};
        margin-top: 2px;
    }}
    .st-key-home_workflow_card a {{
        border: 1px solid rgba(255, 255, 255, 0.90) !important;
        border-radius: 999px !important;
        background: rgba(255, 255, 255, 0.72) !important;
        backdrop-filter: blur(8px);
        -webkit-backdrop-filter: blur(8px);
        box-shadow: 0 2px 8px rgba(16, 110, 68, 0.06), inset 0 1px 0 rgba(255, 255, 255, 0.96);
        transition: background 0.16s ease, box-shadow 0.16s ease;
    }}
    .st-key-home_workflow_card a:hover {{
        background: {SURFACE_HOVER} !important;
        border-color: rgba(22, 163, 74, 0.24) !important;
        box-shadow: 0 4px 12px rgba(21, 128, 61, 0.14) !important;
    }}
    .st-key-home_workflow_card a p {{
        font-size: 14px !important;
        font-weight: 600 !important;
        color: {PRIMARY_HOVER} !important;
    }}
    """
)

page_header(
    "",
    "媒体库概览",
    "扫描、查重和评分在本机运行。可选在线 AI 的输入范围见合成页，移动或复制须在安全整理页确认。",
)

# ==========================
# 2. 媒体库统计概览（4 格圆角图标 KPI 卡片）
# ==========================

media_list = get_all_media()
image_count = sum(1 for item in media_list if item["file_type"] == "image")
video_count = sum(1 for item in media_list if item["file_type"] == "video")
total_size = sum(int(item["file_size"] or 0) for item in media_list)

render_kpi_row(
    [
        {
            "label": "媒体文件总数",
            "value": f"{len(media_list):,} 项",
            "tone": "green",
            "icon": "folder",
            "subtext": "已索引本地记录",
            "asset": "kpi_scan.png",
        },
        {
            "label": "图片数量",
            "value": f"{image_count:,} 张",
            "tone": "slate",
            "icon": "image",
            "subtext": "支持查重、分组与选片",
            "asset": "kpi_groups.png",
        },
        {
            "label": "视频数量",
            "value": f"{video_count:,} 项",
            "tone": "purple",
            "icon": "video",
            "subtext": "保留只读索引信息",
        },
        {
            "label": "总占用空间",
            "value": format_file_size(total_size),
            "tone": "amber",
            "icon": "storage",
            "subtext": "原始目录只读统计",
            "asset": "kpi_space.png",
        },
    ]
)

# ==========================
# 3. 5 大核心流程快捷入口卡片网格
# ==========================

WORKFLOW_ENTRIES = [
    (
        "01",
        "本地媒体扫描",
        "选择本机文件夹建立索引，自动识别图片与视频元数据。",
        "pages/1_本地媒体扫描.py",
        ":material/folder_open:",
        "进入扫描",
    ),
    (
        "02",
        "重复与相似检测",
        "通过 SHA-256 与 pHash 找出完全重复和连拍相似照片组。",
        "pages/2_重复检测.py",
        ":material/content_copy:",
        "开始查重",
    ),
    (
        "03",
        "照片分组管理",
        "按条件筛选媒体、转换候选组或自由创建自定义照片组。",
        "pages/3_媒体浏览与照片组.py",
        ":material/photo_library:",
        "管理分组",
    ),
    (
        "04",
        "本地 AI 合成",
        "对同组照片进行表情、光线融合或局部改色与重绘预览。",
        "pages/4_AI合成.py",
        ":material/auto_awesome:",
        "前往合成",
    ),
    (
        "05",
        "结果管理与选片",
        "对比多版本合成作品，按画质评分挑选并标记保留照片。",
        "pages/5_结果管理与选片.py",
        ":material/fact_check:",
        "选片导出",
    ),
]

with st.container(border=True, key="home_workflow_card"):
    section_label("核心整理流程", "按顺序推进，支持随时切换任意步骤")
    step_cols = st.columns(5, gap="small")
    for col, (step_code, title, desc, target_page, icon_name, link_label) in zip(
        step_cols, WORKFLOW_ENTRIES
    ):
        with col:
            st.html(
                f'<div style="background:{SURFACE_PANEL};'
                f'backdrop-filter:blur(12px) saturate(150%);-webkit-backdrop-filter:blur(12px) saturate(150%);'
                f'border-top:1px solid rgba(255,255,255,0.95);border-left:1px solid rgba(255,255,255,0.85);'
                f'border-right:1px solid rgba(255,255,255,0.42);border-bottom:1px solid rgba(170,208,202,0.40);'
                f'box-shadow:0 4px 14px -4px rgba(15,62,58,0.07), inset 0 1px 0 rgba(255,255,255,0.92);'
                f'border-radius:14px;padding:13px 13px 11px;margin-bottom:8px;height:124px;'
                f'box-sizing:border-box;display:flex;flex-direction:column;justify-content:flex-start">'
                f'<div style="display:inline-flex;align-items:center;padding:2px 8px;'
                f'border-radius:999px;background:{HIGHLIGHT_BG};color:{PRIMARY};'
                f'font-size:11px;font-weight:700;margin-bottom:8px">STEP {step_code}</div>'
                f'<div style="font-size:14px;font-weight:600;color:{TEXT_PRIMARY};margin-bottom:4px">'
                f'{html.escape(title)}</div>'
                f'<div style="font-size:12px;color:{TEXT_SECONDARY};line-height:1.45">'
                f'{html.escape(desc)}</div></div>'
            )
            st.page_link(target_page, label=link_label, icon=icon_name, width="stretch")

# ==========================
# 4. 下方双栏：最近导入媒体缩略图 + 工作台状态摘要
# ==========================

left_col, right_col = st.columns([3.1, 1.9], gap="small")

with left_col:
    with st.container(border=True, key="home_recent_card", height="stretch"):
        section_label("最近导入媒体", f"共 {len(media_list)} 条记录 · 展示最新 4 项")
        if media_list:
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
            thumb_cols = st.columns(4, gap="small")
            for idx, item in enumerate(media_list[:4]):
                with thumb_cols[idx]:
                    is_video = item["file_type"] == "video"
                    thumb_uri = encode_card_thumb_uri(
                        thumbnails.get(item["id"]),
                        None if is_video else item["file_path"],
                        width=320,
                        height=240,
                    )
                    size_str = format_file_size(item["file_size"])
                    date_str = str(item["capture_time"] or "已索引")[:10]
                    render_media_thumb_card(
                        thumb_uri=thumb_uri,
                        file_name=item["file_name"],
                        meta_text=f"{size_str} · {date_str}",
                        is_video=is_video,
                    )
            st.space("stretch")
            st.page_link(
                "pages/3_媒体浏览与照片组.py",
                label="浏览全部媒体与照片组",
                icon=":material/photo_library:",
                width="content",
            )
        else:
            empty_state_card(
                "媒体库暂无记录",
                "点击上方「进入扫描」选择本地文件夹，即可开始建立媒体索引。",
            )

with right_col:
    with st.container(border=True, key="home_status_card", height="stretch"):
        section_label("工作台状态", "本地运行与安全策略")
        check_icon = svg_icon_img("check_sm", PRIMARY, size=14, stroke_width=2.5)
        status_items = [
            ("原图安全策略", "全程只读，绝不自动删除或覆盖原文件"),
            ("本地索引库", f"已记录 {len(media_list)} 项媒体（图片 {image_count} · 视频 {video_count}）"),
            ("合成与版本管理", "所有 AI 合成先预览后入库，保留完整版本链"),
        ]
        rows = "".join(
            f'<div style="display:flex;align-items:flex-start;gap:9px;padding:10px 12px;'
            f'border-radius:12px;background:{SURFACE_PANEL};'
            f'border-top:1px solid rgba(255,255,255,0.94);border-left:1px solid rgba(255,255,255,0.82);'
            f'border-right:1px solid rgba(255,255,255,0.38);border-bottom:1px solid rgba(170,208,202,0.38);'
            f'box-shadow:0 3px 10px -3px rgba(15,62,58,0.06), inset 0 1px 0 rgba(255,255,255,0.9);margin-bottom:8px">'
            f'<span style="width:20px;height:20px;border-radius:50%;background:{HIGHLIGHT_BG};'
            f'display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;margin-top:1px">'
            f'{check_icon}</span>'
            f'<div style="min-width:0">'
            f'<div style="font-size:13px;font-weight:600;color:{TEXT_PRIMARY}">{html.escape(k)}</div>'
            f'<div style="font-size:12px;color:{TEXT_SECONDARY};margin-top:2px;line-height:1.45">'
            f'{html.escape(v)}</div></div></div>'
            for k, v in status_items
        )
        st.html(rows)
        threshold_val = st.session_state.get("dedup_threshold", 15)
        threshold_badge = semantic_badge_html(f"pHash ≤ {threshold_val}", "green")
        st.html(
            f'<div style="display:flex;align-items:center;justify-content:flex-start;gap:10px;'
            f'padding-top:4px;font-size:12px;color:{TEXT_SECONDARY}">'
            f'<span>当前检测默认阈值</span>'
            f'{threshold_badge}'
            f'</div>'
        )

with st.container(key="home_onboarding"):
    st.html(
        Path(__file__).with_name("ui") / "workbench_tour.html",
        unsafe_allow_javascript=True,
    )
