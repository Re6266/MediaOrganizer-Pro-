"""MediaOrganizer-Pro 鲜翠绿果冻光泽 + 高清视觉资产纯前端组件层。

设计标杆：`static/ref/24670.png`（明快薄荷流光画布 + 立体果冻绿胶囊 + 3D 玻璃 KPI + 松林花海侧栏）。
约束：
1. 仅负责前端视图展示，不引入或修改任何后端业务逻辑。
2. 保留全部原有导出符号（兼容 `modules/ui_theme.py` 与 55 项自动化测试契约）。
"""

from __future__ import annotations

import base64
import html
from io import BytesIO
import mimetypes
import os
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
import streamlit as st
from streamlit.errors import StreamlitAPIException

# ==========================
# 设计令牌（鲜翠绿果冻光泽体系）
# ==========================

PRIMARY = "#158F49"
PRIMARY_HOVER = "#11753B"
JELLY_GRADIENT = (
    "linear-gradient(135deg, rgba(255, 255, 255, 0.24) 0%, rgba(255, 255, 255, 0.03) 44%, "
    "rgba(255, 255, 255, 0.10) 48%, rgba(255, 255, 255, 0.0) 70%), "
    "linear-gradient(105deg, #21AD5C 0%, #158C48 54%, #0E7038 100%)"
)
JELLY_GRADIENT_HOVER = (
    "linear-gradient(135deg, rgba(255, 255, 255, 0.28) 0%, rgba(255, 255, 255, 0.05) 44%, "
    "rgba(255, 255, 255, 0.14) 48%, rgba(255, 255, 255, 0.0) 70%), "
    "linear-gradient(105deg, #26BD65 0%, #189C51 54%, #117E3F 100%)"
)
JELLY_SHADOW = (
    "inset 0 1px 0 rgba(255, 255, 255, 0.42), "
    "inset 0 -1px 0 rgba(6, 62, 30, 0.22), "
    "0 6px 18px -4px rgba(14, 112, 56, 0.42)"
)

BG = "#EEF8F3"
SIDEBAR_BG = "#EDF7F2"
# 真实透明反光玻璃表面：高透半透明 + 清脆斜向镜面高光带（38%→46%→54%）
CARD_BG = (
    "linear-gradient(132deg, rgba(255, 255, 255, 0.78) 0%, "
    "rgba(255, 255, 255, 0.42) 38%, rgba(255, 255, 255, 0.70) 46%, "
    "rgba(255, 255, 255, 0.36) 54%, rgba(255, 255, 255, 0.56) 100%)"
)
CARD_BORDER = "rgba(255, 255, 255, 0.52)"
GLASS_BLUR = "blur(20px) saturate(170%)"
SURFACE_SUBTLE = "rgba(255, 255, 255, 0.52)"
SURFACE_HOVER = "rgba(232, 248, 241, 0.78)"
SURFACE_PANEL = (
    "linear-gradient(135deg, rgba(255, 255, 255, 0.64) 0%, "
    "rgba(255, 255, 255, 0.32) 52%, rgba(255, 255, 255, 0.48) 100%)"
)
DIVIDER_HAIRLINE = "rgba(15, 45, 42, 0.07)"
HIGHLIGHT_BG = "rgba(220, 252, 231, 0.82)"
TEXT_PRIMARY = "#0F291E"
TEXT_SECONDARY = "#46615B"
RADIUS_CARD = "18px"
# 物理光学玻璃双棱边：上左锐利纯白镜面切线 + 下右清冷微折射 + 轻盈悬浮影
SHADOW_CARD = (
    "0 10px 30px -8px rgba(15, 62, 58, 0.11), "
    "0 2px 8px -2px rgba(15, 62, 58, 0.05), "
    "inset 0 1.5px 0 rgba(255, 255, 255, 0.96), "
    "inset 1.5px 0 0 rgba(255, 255, 255, 0.82), "
    "inset 0 -1px 0 rgba(160, 206, 200, 0.28)"
)
GLASS_RIM_INLINE = (
    "border-top:1.5px solid rgba(255,255,255,0.96);"
    "border-left:1.5px solid rgba(255,255,255,0.86);"
    "border-right:1px solid rgba(255,255,255,0.45);"
    "border-bottom:1px solid rgba(168,208,202,0.48);"
)

STATIC_ASSETS_BASE = "/app/static/assets"

WORKFLOW_STEPS: list[tuple[int, str]] = [
    (1, "本地扫描"),
    (2, "重复检测"),
    (3, "照片分组"),
    (4, "AI 合成"),
    (5, "选片导出"),
    (6, "安全整理"),
]

_KPI_ASSET_BY_ICON: dict[str, str] = {
    "folder": "kpi_scan.png",
    "image": "kpi_scan.png",
    "copy": "kpi_groups.png",
    "layers": "kpi_groups.png",
    "storage": "kpi_space.png",
    "check": "kpi_best.png",
    "spark": "kpi_best.png",
    "video": "kpi_groups.png",
}

_ICON_PATHS: dict[str, str] = {
    "logo": (
        '<rect x="3" y="3" width="18" height="18" rx="4"/>'
        '<circle cx="8.5" cy="8.5" r="1.5"/>'
        '<path d="m21 15-5-5L5 21"/>'
    ),
    "folder": (
        '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>'
    ),
    "image": (
        '<rect x="3" y="3" width="18" height="18" rx="3"/>'
        '<circle cx="8.5" cy="8.5" r="1.5"/>'
        '<path d="m21 15-5-5L5 21"/>'
    ),
    "video": (
        '<rect x="2" y="6" width="14" height="12" rx="2.5"/>'
        '<path d="m22 8-6 4 6 4V8z"/>'
    ),
    "storage": (
        '<ellipse cx="12" cy="5" rx="9" ry="3"/>'
        '<path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/>'
        '<path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/>'
    ),
    "check": (
        '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/>'
        '<polyline points="22 4 12 14.01 9 11.01"/>'
    ),
    "check_sm": '<polyline points="20 6 9 17 4 12"/>',
    "copy": (
        '<rect x="9" y="9" width="13" height="13" rx="2.5"/>'
        '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>'
    ),
    "layers": (
        '<polygon points="12 2 2 7 12 12 22 7 12 2"/>'
        '<polyline points="2 17 12 22 22 17"/>'
        '<polyline points="2 12 12 17 22 12"/>'
    ),
    "spark": (
        '<path d="M12 3l2.2 5.8L20 11l-5.8 2.2L12 19l-2.2-5.8L4 11l5.8-2.2L12 3z"/>'
    ),
    "scan_box": (
        '<path d="M3 7V5a2 2 0 0 1 2-2h2"/>'
        '<path d="M17 3h2a2 2 0 0 1 2 2v2"/>'
        '<path d="M21 17v2a2 2 0 0 1-2 2h-2"/>'
        '<path d="M7 21H5a2 2 0 0 1-2-2v-2"/>'
        '<line x1="7" y1="12" x2="17" y2="12"/>'
    ),
    "crown": (
        '<path d="m2 18 2-10 5 4 3-7 3 7 5-4 2 10Z" fill="#FACC15" stroke="#CA8A04"/>'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06'
        'a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09'
        'A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06'
        'a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09'
        'A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06'
        'a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09'
        'a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06'
        'a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09'
        'a1.65 1.65 0 0 0-1.51 1z"/>'
    ),
    "cube": (
        '<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8'
        'a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/>'
        '<polyline points="3.27 6.96 12 12.01 20.73 6.96"/>'
        '<line x1="12" y1="22.08" x2="12" y2="12"/>'
    ),
    "info": (
        '<circle cx="12" cy="12" r="9.5"/>'
        '<line x1="12" y1="16" x2="12" y2="11.5"/>'
        '<line x1="12" y1="8.2" x2="12.01" y2="8.2"/>'
    ),
}


def static_asset_url(filename: str) -> str:
    """返回开启 enableStaticServing 后的静态资源直出 URL。"""
    return f"{STATIC_ASSETS_BASE}/{filename}"


def svg_icon_img(name: str, color: str, size: int = 18, stroke_width: float = 2.0) -> str:
    """将矢量图标编码为 Base64 SVG Data URI <img>，避免 st.html 过滤内联 <svg>。"""
    paths = _ICON_PATHS.get(name, _ICON_PATHS["folder"])
    svg_markup = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="{stroke_width}" stroke-linecap="round" stroke-linejoin="round">'
        f"{paths}</svg>"
    )
    b64 = base64.b64encode(svg_markup.encode("utf-8")).decode("ascii")
    return (
        f'<img src="data:image/svg+xml;base64,{b64}" width="{size}" height="{size}" '
        f'alt="" style="display:block;width:{size}px;height:{size}px;flex-shrink:0"/>'
    )


def inject_key_css(css_rules: str) -> None:
    """按 `.st-key-` 或轻量主题样式注入 CSS。"""
    st.html(f"<style>{css_rules}</style>")


def soft_secondary_buttons_css(container_keys: list[str]) -> str:
    """将指定容器内的次要按钮、下载按钮与 popover 触发器样式化为薄荷绿全圆角胶囊按键。"""
    btn_sel = ", ".join(
        f'.st-key-{k} button[kind="secondary"], '
        f'.st-key-{k} button[kind="secondaryFormSubmit"], '
        f'.st-key-{k} button[data-testid="stBaseButton-secondary"], '
        f'.st-key-{k} [data-testid="stPopover"] > div > button'
        for k in container_keys
    )
    hover_sel = ", ".join(
        f'.st-key-{k} button[kind="secondary"]:hover, '
        f'.st-key-{k} button[kind="secondaryFormSubmit"]:hover, '
        f'.st-key-{k} button[data-testid="stBaseButton-secondary"]:hover, '
        f'.st-key-{k} [data-testid="stPopover"] > div > button:hover'
        for k in container_keys
    )
    return (
        f"{btn_sel} {{\n"
        f"    background: linear-gradient(135deg, rgba(255, 255, 255, 0.94) 0%, rgba(246, 251, 251, 0.72) 100%) !important;\n"
        f"    backdrop-filter: blur(12px) saturate(150%);\n"
        f"    -webkit-backdrop-filter: blur(12px) saturate(150%);\n"
        f"    border-top: 1px solid rgba(255, 255, 255, 1) !important;\n"
        f"    border-left: 1px solid rgba(255, 255, 255, 0.92) !important;\n"
        f"    border-right: 1px solid rgba(176, 212, 204, 0.50) !important;\n"
        f"    border-bottom: 1px solid rgba(162, 202, 192, 0.56) !important;\n"
        f"    color: {TEXT_PRIMARY} !important;\n"
        f"    border-radius: 999px !important;\n"
        f"    font-size: 13.5px !important;\n"
        f"    font-weight: 600 !important;\n"
        f"    box-shadow: 0 3px 10px -2px rgba(15, 62, 56, 0.08), inset 0 1px 0 rgba(255, 255, 255, 1) !important;\n"
        f"    transition: background 0.16s ease, box-shadow 0.16s ease, border-color 0.16s ease;\n"
        f"}}\n"
        f"{hover_sel} {{\n"
        f"    background: linear-gradient(135deg, rgba(255, 255, 255, 1) 0%, rgba(235, 248, 242, 0.88) 100%) !important;\n"
        f"    border-color: rgba(21, 143, 73, 0.30) !important;\n"
        f"    color: {PRIMARY_HOVER} !important;\n"
        f"    box-shadow: 0 5px 14px -2px rgba(15, 62, 56, 0.12), inset 0 1px 0 rgba(255, 255, 255, 1) !important;\n"
        f"}}\n"
    )


def soft_expander_css(container_keys: list[str]) -> str:
    """将指定容器内的 expander 折叠条去硬框，转为淡文字轻按钮样式。"""
    details_sel = ", ".join(f".st-key-{k} details" for k in container_keys)
    summary_sel = ", ".join(f".st-key-{k} details > summary" for k in container_keys)
    summary_hover_sel = ", ".join(f".st-key-{k} details > summary:hover" for k in container_keys)
    return (
        f"{details_sel} {{\n"
        f"    border: none !important;\n"
        f"    background: transparent !important;\n"
        f"    box-shadow: none !important;\n"
        f"}}\n"
        f"{summary_sel} {{\n"
        f"    border: none !important;\n"
        f"    background: transparent !important;\n"
        f"    border-radius: 999px !important;\n"
        f"    padding-left: 10px !important;\n"
        f"    padding-right: 10px !important;\n"
        f"    color: {TEXT_SECONDARY} !important;\n"
        f"    font-size: 14px !important;\n"
        f"    transition: background 0.15s ease, color 0.15s ease;\n"
        f"}}\n"
        f"{summary_hover_sel} {{\n"
        f"    background: {SURFACE_SUBTLE} !important;\n"
        f"    color: {PRIMARY_HOVER} !important;\n"
        f"}}\n"
    )


def _inject_brand_atmosphere() -> None:
    """注入翡翠极光流光画布、高透磨砂玻璃侧栏（配底部松林花海）以及全站果冻绿主按钮材质。"""
    scenery_url = static_asset_url("sidebar_scenery.png")
    inject_key_css(
        f"""
        [data-testid="stHeader"] {{
            background: transparent !important;
        }}
        [data-testid="stMain"] {{
            overflow-x: hidden !important;
        }}
        [data-testid="stMainBlockContainer"] {{
            padding-left: 1.65rem !important;
            padding-right: 1.65rem !important;
            width: 100% !important;
            max-width: 100% !important;
            box-sizing: border-box !important;
            overflow-x: hidden !important;
        }}
        @media (max-width: 1260px) {{
            .mo-hero-scan {{ display: none !important; }}
        }}
        @media (max-width: 980px) {{
            .mo-hero-bubble {{ display: none !important; }}
        }}
        [data-testid="stMainBlockContainer"] > div > [data-testid="stVerticalBlock"] {{
            gap: 0.65rem !important;
        }}
        [data-testid="stAppViewContainer"] {{
            background:
                radial-gradient(ellipse 48% 26% at 56% 0%, rgba(146, 232, 190, 0.54) 0%, rgba(204, 244, 224, 0.28) 48%, transparent 74%),
                radial-gradient(ellipse 38% 28% at 10% 10%, rgba(220, 252, 234, 0.68) 0%, transparent 66%),
                radial-gradient(ellipse 46% 36% at 86% 42%, rgba(178, 242, 208, 0.38) 0%, transparent 68%),
                radial-gradient(ellipse 48% 38% at 22% 72%, rgba(196, 246, 220, 0.40) 0%, transparent 70%),
                radial-gradient(ellipse 42% 32% at 72% 86%, rgba(182, 242, 212, 0.36) 0%, transparent 68%),
                linear-gradient(165deg, #EEF9F4 0%, #E5F5ED 46%, #F0FAF5 100%) !important;
        }}
        [data-testid="stSidebar"] {{
            position: relative !important;
            background: linear-gradient(180deg, #F1FAF5 0%, #EEF9F2 65%, #E6F5EC 100%) !important;
            border-right: 1px solid rgba(255, 255, 255, 0.90) !important;
            box-shadow: 2px 0 18px rgba(18, 68, 48, 0.04) !important;
        }}
        [data-testid="stSidebar"]::after {{
            content: "" !important;
            position: absolute !important;
            left: 0 !important;
            right: 0 !important;
            bottom: 0 !important;
            height: 196px !important;
            background: url("{scenery_url}") bottom center / 100% auto no-repeat !important;
            -webkit-mask-image: linear-gradient(to bottom, transparent 0%, rgba(0, 0, 0, 0.55) 36%, #000 72%, #000 100%) !important;
            mask-image: linear-gradient(to bottom, transparent 0%, rgba(0, 0, 0, 0.55) 36%, #000 72%, #000 100%) !important;
            pointer-events: none !important;
            z-index: 0 !important;
        }}
        [data-testid="stSidebar"] > div:first-child {{
            position: relative !important;
            z-index: 1 !important;
            background: transparent !important;
            padding-bottom: 132px !important;
        }}
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {{
            gap: 0.28rem !important;
        }}
        button[kind="primary"],
        button[kind="primaryFormSubmit"],
        button[data-testid="stBaseButton-primary"] {{
            background: {JELLY_GRADIENT} !important;
            border: 1px solid rgba(255, 255, 255, 0.26) !important;
            border-radius: 999px !important;
            color: #FFFFFF !important;
            font-size: 14px !important;
            font-weight: 700 !important;
            box-shadow: {JELLY_SHADOW} !important;
            transition: filter 0.16s ease, box-shadow 0.16s ease, transform 0.12s ease !important;
        }}
        button[kind="primary"]:not(:disabled):hover,
        button[kind="primaryFormSubmit"]:not(:disabled):hover,
        button[data-testid="stBaseButton-primary"]:not(:disabled):hover {{
            background: {JELLY_GRADIENT_HOVER} !important;
            box-shadow: inset 0 1.5px 0 rgba(255,255,255,0.48), 0 8px 20px -3px rgba(22, 163, 74, 0.48) !important;
        }}
        button[kind="primary"]:disabled,
        button[kind="primaryFormSubmit"]:disabled,
        button[data-testid="stBaseButton-primary"]:disabled {{
            opacity: 0.44 !important;
            filter: grayscale(0.45) !important;
            box-shadow: none !important;
            cursor: not-allowed !important;
        }}
        [data-testid="stCheckbox"] label > div:not([data-testid="stWidgetLabel"]):first-of-type {{
            border: 1.5px solid #158F49 !important;
            background-color: #FFFFFF !important;
        }}
        [data-testid="stCheckbox"] label[data-selected="true"] > div:not([data-testid="stWidgetLabel"]):first-of-type,
        [data-testid="stCheckbox"] label:has(input:checked) > div:not([data-testid="stWidgetLabel"]):first-of-type {{
            background-color: {PRIMARY} !important;
            border-color: {PRIMARY} !important;
        }}
        button[kind="primary"] *,
        button[kind="primaryFormSubmit"] *,
        button[data-testid="stBaseButton-primary"] * {{
            color: #FFFFFF !important;
        }}
        """
    )


def _nav_group_title(text: str) -> None:
    safe_text = html.escape(text)
    st.html(
        f'<div style="font-size:12px;font-weight:600;color:{TEXT_SECONDARY};'
        f'padding:8px 12px 2px;letter-spacing:.4px">{safe_text}</div>'
    )


# 左侧边栏专属深绿色按钮令牌（仅作用于左侧导航与设置按钮，不影响右侧主区）
_SIDEBAR_BTN_BG = (
    "linear-gradient(135deg, rgba(255, 255, 255, 0.16) 0%, rgba(255, 255, 255, 0.02) 44%, "
    "rgba(255, 255, 255, 0.07) 48%, rgba(255, 255, 255, 0.0) 70%), "
    "linear-gradient(105deg, #136B3D 0%, #0B4F2C 54%, #07381E 100%)"
)
_SIDEBAR_BTN_BG_HOVER = (
    "linear-gradient(135deg, rgba(255, 255, 255, 0.20) 0%, rgba(255, 255, 255, 0.03) 44%, "
    "rgba(255, 255, 255, 0.10) 48%, rgba(255, 255, 255, 0.0) 70%), "
    "linear-gradient(105deg, #177D48 0%, #0E5E35 54%, #094526 100%)"
)
_SIDEBAR_BTN_BG_ACTIVE = (
    "linear-gradient(105deg, #0D522E 0%, #073B20 54%, #052916 100%)"
)
_SIDEBAR_BTN_BG_DISABLED = "#6E8F7D"
_SIDEBAR_BTN_SHADOW = (
    "inset 0 1px 0 rgba(255, 255, 255, 0.28), "
    "inset 0 -1px 0 rgba(4, 34, 18, 0.35), "
    "0 6px 18px -4px rgba(7, 56, 30, 0.48)"
)
_SIDEBAR_BTN_DEEP = "#0B4F2C"
_SIDEBAR_BTN_DEEP_ACTIVE = "#07381E"
_SIDEBAR_BTN_TINT_HOVER = "rgba(11, 79, 44, 0.10)"
_SIDEBAR_BTN_TINT_ACTIVE = "rgba(7, 56, 30, 0.16)"
_SIDEBAR_BTN_FOCUS_OUTLINE = "2px solid #0B4F2C"


def _nav_item(
    page_path: str,
    label: str,
    icon: str,
    active_page: str,
    item_key: str,
    *,
    pill_card: bool = False,
) -> None:
    is_active = active_page == item_key
    wrapper_key = f"mo_nav_{item_key}"
    with st.container(key=wrapper_key):
        try:
            st.page_link(page_path, label=label, icon=icon, width="stretch")
        except (KeyError, StreamlitAPIException):
            st.caption(label)

    if is_active:
        inject_key_css(
            f"""
            .st-key-{wrapper_key} a {{
                background: {_SIDEBAR_BTN_BG} !important;
                color: #FFFFFF !important;
                border-top: 1px solid rgba(255, 255, 255, 0.28) !important;
                border-bottom: 1px solid rgba(4, 34, 18, 0.38) !important;
                border-radius: 999px !important;
                padding: 6px 14px !important;
                min-height: 36px !important;
                box-shadow: {_SIDEBAR_BTN_SHADOW} !important;
                transition: background 0.16s ease, box-shadow 0.16s ease;
            }}
            .st-key-{wrapper_key} a:hover {{
                background: {_SIDEBAR_BTN_BG_HOVER} !important;
            }}
            .st-key-{wrapper_key} a:active {{
                background: {_SIDEBAR_BTN_BG_ACTIVE} !important;
                box-shadow: inset 0 2px 5px rgba(3, 24, 13, 0.42) !important;
            }}
            .st-key-{wrapper_key} a:focus-visible {{
                outline: {_SIDEBAR_BTN_FOCUS_OUTLINE} !important;
                outline-offset: 2px !important;
            }}
            .st-key-{wrapper_key} a[aria-disabled="true"] {{
                background: {_SIDEBAR_BTN_BG_DISABLED} !important;
                box-shadow: none !important;
                opacity: 0.72 !important;
                pointer-events: none !important;
            }}
            .st-key-{wrapper_key} a *,
            .st-key-{wrapper_key} a span,
            .st-key-{wrapper_key} a p {{
                color: #FFFFFF !important;
                font-size: 14.5px !important;
                font-weight: 600 !important;
            }}
            .st-key-{wrapper_key} a [data-testid="stIconMaterial"] {{
                font-size: 18px !important;
            }}
            """
        )
    else:
        base_bg = (
            "linear-gradient(135deg, rgba(255, 255, 255, 0.74) 0%, rgba(246, 251, 251, 0.46) 100%)"
            if pill_card
            else "transparent"
        )
        base_shadow = (
            "0 3px 10px -2px rgba(15, 62, 56, 0.06), inset 0 1px 0 rgba(255, 255, 255, 0.96)"
            if pill_card
            else "none"
        )
        base_border = (
            "1px solid rgba(255, 255, 255, 0.90)"
            if pill_card
            else "1px solid transparent"
        )
        hover_bg = (
            "rgba(227, 243, 234, 0.92)"
            if pill_card
            else _SIDEBAR_BTN_TINT_HOVER
        )
        hover_border = (
            "1px solid rgba(11, 79, 44, 0.28)"
            if pill_card
            else "1px solid transparent"
        )
        inject_key_css(
            f"""
            .st-key-{wrapper_key} a {{
                background: {base_bg} !important;
                backdrop-filter: {"blur(12px)" if pill_card else "none"};
                -webkit-backdrop-filter: {"blur(12px)" if pill_card else "none"};
                border: {base_border} !important;
                border-radius: 999px !important;
                padding: 5px 14px !important;
                min-height: 34px !important;
                color: {TEXT_PRIMARY} !important;
                box-shadow: {base_shadow} !important;
                transition: background 0.16s ease, border-color 0.16s ease, color 0.16s ease, box-shadow 0.16s ease;
            }}
            .st-key-{wrapper_key} a:hover {{
                background: {hover_bg} !important;
                border: {hover_border} !important;
                box-shadow: 0 3px 10px rgba(7, 56, 30, 0.10), inset 0 1px 0 rgba(255, 255, 255, 0.90) !important;
            }}
            .st-key-{wrapper_key} a:hover p,
            .st-key-{wrapper_key} a:hover [data-testid="stIconMaterial"] {{
                color: {_SIDEBAR_BTN_DEEP} !important;
            }}
            .st-key-{wrapper_key} a:active {{
                background: {_SIDEBAR_BTN_TINT_ACTIVE} !important;
                box-shadow: none !important;
            }}
            .st-key-{wrapper_key} a:active p,
            .st-key-{wrapper_key} a:active [data-testid="stIconMaterial"] {{
                color: {_SIDEBAR_BTN_DEEP_ACTIVE} !important;
            }}
            .st-key-{wrapper_key} a:focus-visible {{
                outline: {_SIDEBAR_BTN_FOCUS_OUTLINE} !important;
                outline-offset: 2px !important;
            }}
            .st-key-{wrapper_key} a[aria-disabled="true"] {{
                opacity: 0.50 !important;
                pointer-events: none !important;
            }}
            .st-key-{wrapper_key} a p {{
                font-size: 14.5px !important;
                font-weight: 500 !important;
                color: {TEXT_PRIMARY} !important;
            }}
            .st-key-{wrapper_key} a [data-testid="stIconMaterial"] {{
                font-size: 18px !important;
                color: {TEXT_SECONDARY} !important;
            }}
            """
        )


def _resolve_sidebar_reclaim_label() -> str:
    """跨页统一解析可释放空间徽章，避免首页显示「规划中」而切页后突变。"""
    cached = st.session_state.get("dedup_reclaimable_label")
    if cached:
        return str(cached)
    try:
        from modules.media_library import list_detected_groups

        groups = list_detected_groups()
        if not groups:
            return ""
        best_ids: set[int] = set()
        reclaim_by_id: dict[int, int] = {}
        for grp in groups:
            members = grp.get("members") or []
            if len(members) < 2:
                continue
            best = max(
                members,
                key=lambda m: (
                    int(m.get("width") or 0) * int(m.get("height") or 0),
                    int(m.get("file_size") or 0),
                    -int(m.get("id") or 0),
                ),
            )
            best_id = int(best["id"])
            best_ids.add(best_id)
            for m in members:
                mid = int(m["id"])
                if mid != best_id:
                    reclaim_by_id[mid] = max(
                        reclaim_by_id.get(mid, 0), int(m.get("file_size") or 0)
                    )
        total = sum(sz for mid, sz in reclaim_by_id.items() if mid not in best_ids)
        if total > 0:
            label = f"可释放 {format_file_size(total)}"
            st.session_state["dedup_reclaimable_label"] = label
            return label
    except Exception:
        pass
    return ""


def _sidebar_readonly_item(
    label: str, note: str, icon_name: str, *, accent: bool = False
) -> None:
    safe_label = html.escape(label)
    safe_note = html.escape(note)
    icon_img = svg_icon_img(icon_name, TEXT_SECONDARY, size=17, stroke_width=1.8)
    badge_bg = HIGHLIGHT_BG if accent else "rgba(255,255,255,0.72)"
    badge_fg = PRIMARY_HOVER if accent else TEXT_SECONDARY
    st.html(
        f'<div style="display:flex;align-items:center;justify-content:space-between;'
        f'gap:8px;padding:4px 14px;border-radius:999px;color:{TEXT_SECONDARY};font-size:13.5px;'
        f'font-weight:500;cursor:default;user-select:none">'
        f'<span style="display:inline-flex;align-items:center;gap:9px;min-width:0">'
        f'<span style="display:inline-flex;align-items:center;opacity:.75">{icon_img}</span>'
        f'<span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{safe_label}</span>'
        f'</span>'
        f'<span style="font-size:11.5px;font-weight:600;padding:2px 9px;border-radius:999px;'
        f'background:{badge_bg};color:{badge_fg};white-space:nowrap;flex-shrink:0">{safe_note}</span>'
        f'</div>'
    )


def _read_local_engine_status() -> list[tuple[str, str, str]]:
    """轻量动态读取本机运行环境状态（不加载重型模型，毫秒级返回）。"""
    import importlib.util
    import config

    rows: list[tuple[str, str, str]] = [
        ("只读索引引擎", "已就绪 · SQLite + SHA-256", "green"),
    ]

    has_phash = (
        importlib.util.find_spec("cv2") is not None
        and importlib.util.find_spec("numpy") is not None
    )
    rows.append(
        (
            "感知哈希引擎",
            "已就绪 · pHash 相似检测" if has_phash else "缺少 OpenCV / NumPy",
            "green" if has_phash else "amber",
        )
    )

    models_dir = Path(getattr(config, "BASE_DIR", Path(__file__).resolve().parent.parent)) / "models"
    has_mp = importlib.util.find_spec("mediapipe") is not None
    has_lm = (models_dir / "face_landmarker.task").is_file()
    if has_mp and has_lm:
        rows.append(("人脸定位模块", "已就绪 · 478 点精确定位", "green"))
    else:
        rows.append(("人脸定位模块", "基础定位模式", "slate"))

    has_seg = (models_dir / "selfie_multiclass_256x256.tflite").is_file()
    rows.append(
        (
            "区域分割模块",
            "已就绪 · 局部改色可用" if has_seg else "未安装分割模型",
            "green" if has_seg else "neutral",
        )
    )

    try:
        from modules.llm_client import get_config as _get_llm_cfg

        api_key, model_name = _get_llm_cfg()
        if api_key:
            rows.append(("DeepSeek API", f"已配置 · {model_name}", "green"))
        else:
            rows.append(("DeepSeek API", "未配置 · 纯本地离线", "neutral"))
    except Exception:
        rows.append(("DeepSeek API", "未配置 · 纯本地离线", "neutral"))

    return rows


def _sidebar_system_settings(threshold_val: int) -> None:
    """渲染侧边栏底部可交互「系统设置」三项轻量气泡弹窗，自然过渡到底部远山松林。"""
    import config

    app_ver = str(getattr(config, "APP_VERSION", "1.0.0"))

    inject_key_css(
        f"""
        .st-key-mo_sys_settings {{
            margin: 10px 4px 0 !important;
            padding: 10px 2px 2px !important;
            border-top: 1px solid rgba(15, 45, 42, 0.08) !important;
        }}
        .st-key-mo_sys_settings [data-testid="stVerticalBlock"] {{
            gap: 0.14rem !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button,
        .st-key-mo_sys_settings button {{
            background: transparent !important;
            border: 1px solid transparent !important;
            border-radius: 10px !important;
            padding: 5px 10px !important;
            min-height: 34px !important;
            justify-content: flex-start !important;
            color: #1D352E !important;
            font-size: 14.5px !important;
            font-weight: 500 !important;
            box-shadow: none !important;
            transition: background 0.16s ease, color 0.16s ease !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button:hover,
        .st-key-mo_sys_settings button:hover {{
            background: {_SIDEBAR_BTN_TINT_HOVER} !important;
            color: {_SIDEBAR_BTN_DEEP} !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button:active,
        .st-key-mo_sys_settings button:active {{
            background: {_SIDEBAR_BTN_TINT_ACTIVE} !important;
            color: {_SIDEBAR_BTN_DEEP_ACTIVE} !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button:focus-visible,
        .st-key-mo_sys_settings button:focus-visible {{
            outline: {_SIDEBAR_BTN_FOCUS_OUTLINE} !important;
            outline-offset: 2px !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button:disabled,
        .st-key-mo_sys_settings button:disabled {{
            opacity: 0.50 !important;
            cursor: not-allowed !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button:hover [data-testid="stIconMaterial"],
        .st-key-mo_sys_settings [data-testid="stPopover"] > button:active [data-testid="stIconMaterial"] {{
            color: inherit !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button p {{
            font-size: 14.5px !important;
            font-weight: 500 !important;
            color: inherit !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button [data-testid="stIconMaterial"] {{
            font-size: 18px !important;
            color: #2C423D !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button svg {{
            opacity: 0.35 !important;
            margin-left: auto !important;
        }}
        """
    )

    with st.container(key="mo_sys_settings"):
        st.html(
            '<div style="font-size:12px;font-weight:600;color:#526C65;'
            'padding:0 10px 4px;letter-spacing:0.02em;user-select:none">系统设置</div>'
        )

        with st.popover("检测规则", icon=":material/settings:", width="stretch"):
            st.html(
                f'<div style="font-size:14px;font-weight:700;color:{TEXT_PRIMARY};margin-bottom:6px">'
                f'重复与相似检测规则</div>'
                f'<div style="font-size:12.5px;color:{TEXT_SECONDARY};line-height:1.6;margin-bottom:8px">'
                f'• <b>完全重复</b>：通过 <code>SHA-256</code> 文件指纹 100% 精确校验字节一致性。<br/>'
                f'• <b>视觉相似</b>：通过 <code>pHash</code> 感知哈希计算画面差异度（当前默认阈值 <b>≤ {int(threshold_val)}</b>，数值越小越严格）。<br/>'
                f'• <b>只读保护</b>：检测全程仅读取文件并建立本地索引，绝不自动删除或改动原图。'
                f'</div>'
            )
            try:
                st.page_link(
                    "pages/2_重复检测.py",
                    label="前往「重复检测」调整阈值",
                    icon=":material/arrow_forward:",
                    width="stretch",
                )
            except (KeyError, StreamlitAPIException):
                st.caption("可在左侧「重复检测」页面调整严格度阈值。")

        with st.popover("本地引擎", icon=":material/deployed_code:", width="stretch"):
            st.html(
                f'<div style="font-size:14px;font-weight:700;color:{TEXT_PRIMARY};margin-bottom:6px">'
                f'本地运行环境状态</div>'
            )
            status_rows = _read_local_engine_status()
            rows_markup = []
            for title, status_text, tone in status_rows:
                rows_markup.append(
                    f'<div style="display:flex;align-items:center;justify-content:space-between;'
                    f'gap:10px;padding:5px 0;border-bottom:1px solid rgba(15,41,30,0.06)">'
                    f'<span style="font-size:12.5px;font-weight:600;color:{TEXT_PRIMARY};white-space:nowrap">'
                    f'{html.escape(title)}</span>'
                    f'{semantic_badge_html(status_text, tone)}</div>'
                )
            st.html(f'<div>{"".join(rows_markup)}</div>')
            st.caption("本地分析与图像处理均在本机完成；仅在主动调用 DeepSeek 语义理解时发送文件名与统计摘要。")

        with st.popover("关于我们", icon=":material/info:", width="stretch"):
            st.html(
                f'<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px">'
                f'<span style="font-size:14.5px;font-weight:800;color:{TEXT_PRIMARY}">MediaOrganizer-Pro</span>'
                f'{semantic_badge_html(f"v{app_ver}", "green")}</div>'
                f'<div style="font-size:12.5px;color:{TEXT_SECONDARY};line-height:1.6;margin-bottom:8px">'
                f'面向个人与摄影整理的本地媒体智能工作台，覆盖目录扫描、重复与相似检测、照片分组、本地 AI 合成、选片导出与安全整理全流程。'
                f'</div>'
                f'<div style="font-size:12px;color:{PRIMARY_HOVER};background:{HIGHLIGHT_BG};'
                f'padding:8px 10px;border-radius:10px;line-height:1.5">'
                f'<b>隐私与文件操作</b>：媒体扫描、查重与评分在本地运行。可选在线 AI 的数据范围见合成页。移动或复制须在安全整理页确认。'
                f'</div>'
            )


def render_sidebar_nav(active_page: str = "") -> None:
    """渲染标杆级松林花海侧边栏（保留原生 st.page_link 与多页路由）。"""
    threshold_val = st.session_state.get("dedup_threshold", 15)
    logo_url = static_asset_url("app_logo.png")

    with st.sidebar:
        st.html(
            f'<div style="display:flex;align-items:center;gap:11px;padding:2px 6px 12px;'
            f'margin-bottom:4px">'
            f'<img src="{logo_url}" alt="MediaOrganizer-Pro" '
            f'style="width:44px;height:44px;object-fit:contain;flex-shrink:0;'
            f'filter:drop-shadow(0 4px 10px rgba(14,112,56,0.22))"/>'
            f'<div style="min-width:0">'
            f'<div style="font-size:16px;font-weight:800;color:{TEXT_PRIMARY};'
            f'line-height:1.2;letter-spacing:-0.3px">MediaOrganizer-Pro</div>'
            f'<div style="font-size:12px;color:{TEXT_SECONDARY};margin-top:1px">专业媒体整理与管理工具</div>'
            f'</div></div>'
        )

        # 顶部胶囊式「工作台」直链首页 app.py
        _nav_item(
            "app.py",
            "工作台",
            ":material/home:",
            active_page,
            "home",
            pill_card=True,
        )

        _nav_group_title("核心流程")
        _nav_item("pages/1_本地媒体扫描.py", "本地扫描", ":material/folder_open:", active_page, "scan")
        _nav_item("pages/2_重复检测.py", "重复检测", ":material/layers:", active_page, "dedup")
        _nav_item("pages/3_媒体浏览与照片组.py", "照片分组", ":material/photo_library:", active_page, "gallery")
        _nav_item("pages/4_AI合成.py", "AI 合成", ":material/auto_awesome:", active_page, "ai")

        _nav_group_title("结果管理")
        _nav_item("pages/5_结果管理与选片.py", "选片导出", ":material/fact_check:", active_page, "select")
        _nav_item("pages/6_安全整理.py", "安全整理", ":material/cleaning_services:", active_page, "storage")

        _sidebar_system_settings(threshold_val)


def apply_workbench_chrome(
    page_title: str,
    page_icon: str = ":material/photo_library:",
    layout: str = "wide",
    active_page: str = "",
) -> None:
    """设置页面基础配置、流光材质与统一松林花海侧边栏。"""
    logo_file = Path(__file__).resolve().parent.parent / "static" / "assets" / "app_logo.png"
    resolved_icon = str(logo_file) if logo_file.is_file() else page_icon
    st.set_page_config(page_title=page_title, page_icon=resolved_icon, layout=layout)
    _inject_brand_atmosphere()
    render_sidebar_nav(active_page)


def render_hero_banner(
    title: str,
    subtitle: str = "",
    *,
    icon: str = "layers",
    mascot_message: str = "我正在帮你整理本地照片与视频，让相册更清爽、更有序！💚",
    show_scan_graphic: bool = True,
) -> None:
    """全站通用无框连贯顶部 Hero 氛围区：直接融于翡翠极光顶栏 + 34px 大标题 + 悬浮 3D 玻璃相框 + 透明底小助手与磨砂气泡。"""
    safe_title = html.escape(title)
    safe_subtitle = html.escape(subtitle)
    safe_msg = html.escape(mascot_message)
    title_icon = svg_icon_img(icon, PRIMARY, size=36, stroke_width=2.2)
    hero_scan_url = static_asset_url("hero_scan.png")
    mascot_url = static_asset_url("mascot.png")

    scan_html = (
        f'<img class="mo-hero-scan" src="{hero_scan_url}" alt="" '
        f'style="height:clamp(96px, 9.5vw, 136px);max-width:190px;width:auto;object-fit:contain;'
        f'flex-shrink:1;filter:drop-shadow(0 12px 22px rgba(22,163,74,0.18));margin:-6px 2px -10px 0"/>'
        if show_scan_graphic
        else ""
    )

    st.html(
        f'<div class="mo-hero-banner" style="position:relative;overflow:hidden;max-width:100%;'
        f'box-sizing:border-box;background:transparent;'
        f'padding:6px 168px 8px 6px;margin:-4px 0 6px;min-height:142px;'
        f'display:flex;align-items:center;justify-content:space-between;gap:12px">'
        # 柔和顶部冰青极光辉晕（精准贴合标杆图清透浅青）
        f'<div style="position:absolute;inset:-24px -18px -22px -18px;pointer-events:none;z-index:0;'
        f'background:radial-gradient(ellipse 42% 85% at 58% 42%, rgba(167,232,212,0.34) 0%, rgba(212,238,230,0.16) 54%, transparent 76%),'
        f'radial-gradient(ellipse 26% 75% at 88% 48%, rgba(255,255,255,0.45) 0%, transparent 70%)"></div>'
        # 左侧标题与副标题（去白底方块，直接清爽大图标 + 自适应大字）
        f'<div style="min-width:0;flex:1 1 260px;position:relative;z-index:2">'
        f'<div style="display:flex;align-items:center;gap:10px;margin-bottom:8px;min-width:0">'
        f'<span style="display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;'
        f'filter:drop-shadow(0 4px 10px rgba(22,163,74,0.22))">{title_icon}</span>'
        f'<div style="font-size:clamp(24px, 2.2vw, 32px);font-weight:800;letter-spacing:-0.6px;line-height:1.15;'
        f'color:{TEXT_PRIMARY};white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{safe_title}</div>'
        f'</div>'
        f'<div style="font-size:14px;color:{TEXT_SECONDARY};line-height:1.55;max-width:480px">'
        f'{safe_subtitle}</div>'
        f'</div>'
        # 中右：悬浮 3D 玻璃相框 + 高透磨砂玻璃气泡
        f'<div style="display:flex;align-items:center;gap:10px;flex:0 1 auto;min-width:0;position:relative;z-index:2">'
        f'{scan_html}'
        f'<div class="mo-hero-bubble" style="max-width:220px;min-width:160px;'
        f'background:linear-gradient(135deg, rgba(255,255,255,0.82) 0%, rgba(255,255,255,0.48) 52%, rgba(255,255,255,0.68) 100%);'
        f'backdrop-filter:blur(18px) saturate(165%);-webkit-backdrop-filter:blur(18px) saturate(165%);'
        f'{GLASS_RIM_INLINE}'
        f'border-radius:20px 20px 6px 20px;padding:10px 14px;'
        f'box-shadow:0 8px 24px -4px rgba(15,62,58,0.10), inset 0 1.5px 0 rgba(255,255,255,0.96);'
        f'font-size:12.5px;font-weight:500;color:{TEXT_PRIMARY};line-height:1.5">'
        f'{safe_msg}</div>'
        f'</div>'
        # 最右侧：纯透明底小助手贴底自然融入（底部柔和渐隐去平切边）
        f'<img src="{mascot_url}" alt="智能整理小助手" '
        f'style="position:absolute;right:0;bottom:-10px;height:152px;width:auto;'
        f'object-fit:contain;pointer-events:none;z-index:3;'
        f'-webkit-mask-image:linear-gradient(to bottom, #000 84%, transparent 100%);'
        f'mask-image:linear-gradient(to bottom, #000 84%, transparent 100%);'
        f'filter:drop-shadow(0 8px 18px rgba(16,110,68,0.14))"/>'
        f'</div>'
    )


def page_header(
    eyebrow: str,
    title: str,
    subtitle: str = "",
    *,
    icon: str = "layers",
    mascot_message: str = "",
) -> None:
    """兼容原有签名的页面顶部标题，默认渲染全站 Hero 氛围横幅。"""
    del eyebrow
    default_msgs = {
        "媒体库概览": "从本地扫描开始。查重和选片可直接在本机完成。💚",
        "本地媒体扫描": "选好本地文件夹后，我会帮你极速建立照片与视频索引，绝不改动原文件！💚",
        "重复检测": "我正在帮你识别重复和相似的媒体，让相册更清爽、更有序！💚",
        "媒体浏览与照片组": "可以把相似照片一键转成照片组，方便后续 AI 合成与智能选片哦！💚",
        "本地 AI 合成": "挑一组同场景照片，先看本地合成预览，满意后再正式入库保存版本！💚",
        "作品与选片": "结合清晰度与曝光评分帮你挑出最佳照片，选片和版本对照都一目了然！💚",
    }
    msg = mascot_message or default_msgs.get(
        title, "我正在帮你智能整理本地相册，让每张好照片都更容易被找到！💚"
    )
    icon_by_title = {
        "媒体库概览": "image",
        "本地媒体扫描": "folder",
        "重复检测": "layers",
        "媒体浏览与照片组": "image",
        "本地 AI 合成": "spark",
        "作品与选片": "check",
    }
    chosen_icon = icon if icon != "layers" else icon_by_title.get(title, "layers")
    render_hero_banner(
        title=title,
        subtitle=subtitle,
        icon=chosen_icon,
        mascot_message=msg,
    )


def render_workflow_stepper(active_step: int = 1) -> None:
    """顶部 5 步纯白通栏胶囊流程条（当前步果冻绿，已完成步翠绿对勾）。"""
    items_html: list[str] = []
    done_check_img = svg_icon_img("check_sm", "#FFFFFF", size=12, stroke_width=3.0)
    active_icon_img = svg_icon_img("scan_box", "#FFFFFF", size=15, stroke_width=2.2)

    for index, (step_no, label) in enumerate(WORKFLOW_STEPS):
        safe_label = html.escape(label)
        if step_no < active_step:
            pill = (
                f'<div style="display:inline-flex;align-items:center;gap:6px;white-space:nowrap">'
                f'<span style="width:20px;height:20px;border-radius:50%;background:{PRIMARY};'
                f'display:inline-flex;align-items:center;justify-content:center;flex-shrink:0;'
                f'box-shadow:0 2px 6px rgba(22,163,74,0.28)">{done_check_img}</span>'
                f'<span style="font-size:13.5px;font-weight:600;color:{TEXT_PRIMARY}">'
                f'{step_no}. {safe_label}</span></div>'
            )
        elif step_no == active_step:
            pill = (
                f'<div style="background:{JELLY_GRADIENT};color:#FFFFFF;padding:7px 16px;'
                f'border-radius:999px;font-size:13.5px;font-weight:700;white-space:nowrap;'
                f'display:inline-flex;align-items:center;gap:6px;'
                f'box-shadow:{JELLY_SHADOW}">'
                f'{active_icon_img}<span>{step_no}. {safe_label}</span></div>'
            )
        else:
            pill = (
                f'<div style="display:inline-flex;align-items:center;gap:6px;white-space:nowrap">'
                f'<span style="font-size:13.5px;font-weight:500;color:{TEXT_SECONDARY}">'
                f'{step_no}. {safe_label}</span></div>'
            )
        items_html.append(pill)
        if index < len(WORKFLOW_STEPS) - 1:
            line_color = "rgba(22, 163, 74, 0.45)" if step_no < active_step else "rgba(15, 41, 30, 0.10)"
            items_html.append(
                f'<div style="flex:1;height:2px;background:{line_color};min-width:10px;border-radius:2px"></div>'
            )

    st.html(
        f'<div translate="no" style="background:{CARD_BG};'
        f'backdrop-filter:{GLASS_BLUR};-webkit-backdrop-filter:{GLASS_BLUR};'
        f'{GLASS_RIM_INLINE}'
        f'border-radius:999px;box-shadow:{SHADOW_CARD};padding:8px 16px;'
        f'margin-bottom:2px;display:flex;align-items:center;justify-content:space-between;'
        f'gap:8px;max-width:100%;box-sizing:border-box;overflow-x:auto;position:relative;z-index:2">{"".join(items_html)}</div>'
    )


def _format_kpi_value_html(value: str) -> str:
    """将 KPI 主数字与末尾单位拆分，让数字 34px 800 加粗（tabular-nums）、单位 16px 精致对齐。"""
    text = str(value).strip()
    parts = text.split(" ", 1)
    if len(parts) == 2 and parts[1] in ("项", "组", "张", "B", "KB", "MB", "GB", "TB"):
        num_part, unit_part = html.escape(parts[0]), html.escape(parts[1])
        return (
            f'<span style="font-size:34px;font-weight:800;color:{TEXT_PRIMARY};'
            f'letter-spacing:-0.8px;line-height:1.1;font-variant-numeric:tabular-nums">{num_part}</span>'
            f'<span style="font-size:16px;font-weight:700;color:{TEXT_PRIMARY};margin-left:5px">'
            f'{unit_part}</span>'
        )
    return (
        f'<span style="font-size:34px;font-weight:800;color:{TEXT_PRIMARY};'
        f'letter-spacing:-0.8px;line-height:1.1;font-variant-numeric:tabular-nums">'
        f'{html.escape(text)}</span>'
    )


def kpi_card(
    label: str,
    value: str,
    tone: str = "green",
    icon: str = "folder",
    subtext: str = "",
    asset: str = "",
) -> None:
    """渲染带右侧 3D 玻璃高清图的 KPI 指标卡（34px tabular-nums 大数字）。"""
    tones = {
        "green": PRIMARY,
        "mint": PRIMARY,
        "slate": "#0EA5E9",
        "blue": "#0EA5E9",
        "amber": "#D97706",
        "purple": "#7C3AED",
        "sage": PRIMARY_HOVER,
    }
    fg = tones.get(tone, PRIMARY)
    small_icon = svg_icon_img(icon, fg, size=18, stroke_width=2.1)
    safe_label = html.escape(str(label))
    val_html = _format_kpi_value_html(value)
    sub_html = (
        f'<div style="font-size:12.5px;color:{TEXT_SECONDARY};margin-top:6px;line-height:1.35;'
        f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{html.escape(subtext)}</div>'
        if subtext
        else ""
    )
    asset_file = asset or _KPI_ASSET_BY_ICON.get(icon, "kpi_scan.png")
    asset_url = static_asset_url(asset_file)

    st.html(
        f'<div style="background:{CARD_BG};'
        f'backdrop-filter:{GLASS_BLUR};-webkit-backdrop-filter:{GLASS_BLUR};'
        f'{GLASS_RIM_INLINE}'
        f'border-radius:{RADIUS_CARD};box-shadow:{SHADOW_CARD};padding:15px 17px;'
        f'height:100%;display:flex;flex-direction:column;justify-content:space-between">'
        f'<div style="display:flex;align-items:center;justify-content:space-between;gap:8px">'
        f'<div style="min-width:0;flex:1">'
        f'<div style="display:flex;align-items:center;gap:7px;margin-bottom:6px">'
        f'{small_icon}'
        f'<span style="font-size:14px;font-weight:600;color:{TEXT_PRIMARY};white-space:nowrap">'
        f'{safe_label}</span>'
        f'</div>'
        f'<div style="display:flex;align-items:baseline;flex-wrap:nowrap">{val_html}</div>'
        f'</div>'
        f'<img src="{asset_url}" alt="" style="width:66px;height:66px;object-fit:contain;'
        f'flex-shrink:0;pointer-events:none"/>'
        f'</div>'
        f'{sub_html}'
        f'</div>'
    )


def render_kpi_row(items: list[dict[str, str]]) -> None:
    """渲染 4 列等宽 3D 玻璃 KPI 指标卡行。"""
    if not items:
        return
    cols = st.columns(len(items), gap="small")
    for col, item in zip(cols, items):
        with col:
            kpi_card(
                label=item["label"],
                value=item["value"],
                tone=item.get("tone", "green"),
                icon=item.get("icon", "folder"),
                subtext=item.get("subtext", ""),
                asset=item.get("asset", ""),
            )


def semantic_badge_html(text: str, tone: str = "best") -> str:
    """生成无边框柔和色块语义徽章 HTML。"""
    tones = {
        "best": ("#DCFCE7", "#15803D"),
        "green": ("#DCFCE7", "#15803D"),
        "phash": ("#FEF3C7", "#B45309"),
        "amber": ("#FEF3C7", "#B45309"),
        "sha256": ("#E0F2FE", "#0369A1"),
        "slate": ("#E0F2FE", "#0369A1"),
        "blue": ("#E0F2FE", "#0369A1"),
        "purple": ("#F3E8FF", "#6D28D9"),
        "neutral": (SURFACE_SUBTLE, TEXT_SECONDARY),
    }
    bg, fg = tones.get(tone, tones["neutral"])
    safe_text = html.escape(str(text))
    return (
        f'<span style="display:inline-flex;align-items:center;padding:3px 11px;'
        f'border-radius:999px;font-size:12.5px;font-weight:600;background:{bg};'
        f'color:{fg};border:none;white-space:nowrap;line-height:1.35">'
        f'{safe_text}</span>'
    )


def badge_html(text: str, tone: str = "green") -> str:
    """兼容旧版调用的语义徽章封装。"""
    return semantic_badge_html(text, tone=tone)


def section_label(text: str, hint: str = "") -> None:
    """区块大字号小标题与右侧轻提示。"""
    safe_text = html.escape(text)
    hint_html = (
        f'<span style="font-size:13px;color:{TEXT_SECONDARY};margin-left:10px">'
        f'{html.escape(hint)}</span>'
        if hint
        else ""
    )
    st.html(
        f'<div style="display:flex;align-items:baseline;margin:4px 0 12px">'
        f'<span style="font-size:17px;font-weight:700;color:{TEXT_PRIMARY}">{safe_text}</span>'
        f'{hint_html}</div>'
    )


def hero_banner(kicker: str, title: str, description: str, action_hint: str = "") -> None:
    """兼容旧版调用的柔和薄荷绿渐变声明卡片。"""
    hint_html = (
        f'<div style="font-size:12.5px;color:{PRIMARY_HOVER};margin-top:10px;'
        f'background:rgba(255,255,255,0.88);border-radius:999px;'
        f'display:inline-block;padding:5px 14px;font-weight:600">{html.escape(action_hint)}</div>'
        if action_hint
        else ""
    )
    st.html(
        f'<div style="background:linear-gradient(108deg,#ECFDF3,#F4FCF7 58%,#DCFCE7);'
        f'border:1px solid {CARD_BORDER};border-radius:{RADIUS_CARD};box-shadow:{SHADOW_CARD};'
        f'padding:18px 22px;margin-bottom:14px">'
        f'<div style="font-size:12px;font-weight:700;letter-spacing:1px;color:{PRIMARY};'
        f'margin-bottom:5px">{html.escape(kicker)}</div>'
        f'<div style="font-size:18px;font-weight:700;color:{TEXT_PRIMARY}">{html.escape(title)}</div>'
        f'<div style="font-size:13.5px;color:{TEXT_SECONDARY};margin-top:5px;'
        f'max-width:780px;line-height:1.6">{html.escape(description)}</div>'
        f'{hint_html}</div>'
    )


def empty_state_card(title: str, description: str) -> None:
    """带图标的无边框柔和空状态提示卡。"""
    icon_img = svg_icon_img("image", PRIMARY, size=22, stroke_width=1.9)
    st.html(
        f'<div style="text-align:center;padding:30px 18px;background:{SURFACE_PANEL};'
        f'border:none;border-radius:{RADIUS_CARD};margin:8px 0">'
        f'<div style="width:46px;height:46px;border-radius:14px;background:{HIGHLIGHT_BG};'
        f'display:inline-flex;align-items:center;justify-content:center;'
        f'margin-bottom:10px">{icon_img}</div>'
        f'<div style="font-size:15.5px;font-weight:700;color:{TEXT_PRIMARY};margin-bottom:5px">'
        f'{html.escape(title)}</div>'
        f'<div style="font-size:13.5px;color:{TEXT_SECONDARY}">{html.escape(description)}</div>'
        f'</div>'
    )


def render_group_table_header() -> None:
    """保留兼容导出（标杆版重复检测页采用独立大圆角重复组卡片）。"""
    st.html(
        f'<div style="display:grid;grid-template-columns:36px 144px minmax(170px,2.2fr) '
        f'minmax(115px,1.15fr) minmax(100px,1fr) minmax(115px,1.15fr) minmax(160px,1.5fr);'
        f'align-items:center;gap:10px;padding:10px 14px;background:{SURFACE_SUBTLE};'
        f'border:none;border-radius:12px;margin:10px 0 6px;'
        f'font-size:13px;font-weight:600;color:{TEXT_SECONDARY}">'
        f'<span></span><span>缩略图</span><span>文件信息</span><span>哈希校验</span>'
        f'<span>相似度</span><span>画质状态</span><span style="text-align:right">操作</span>'
        f'</div>'
    )


def render_group_banner(title: str, subtitle: str = "", right_badge_html: str = "") -> None:
    """渲染单组卡片的分组标题栏（16px 加粗）。"""
    safe_title = html.escape(title)
    sub_html = (
        f'<span style="font-size:13px;font-weight:500;color:{TEXT_SECONDARY};margin-left:8px">'
        f'{html.escape(subtitle)}</span>'
        if subtitle
        else ""
    )
    st.html(
        f'<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;'
        f'padding:2px 0 6px">'
        f'<div style="font-size:16px;font-weight:700;color:{TEXT_PRIMARY}">'
        f'{safe_title}{sub_html}</div>'
        f'<div style="display:inline-flex;align-items:center;gap:6px">{right_badge_html}</div>'
        f'</div>'
    )


@st.cache_data(max_entries=512, show_spinner=False)
def _encode_square_thumb_cached(
    resolved_path: str, file_size: int, mtime_ns: int, px: int, anchor_y: float = 0.2
) -> str:
    del file_size, mtime_ns
    with Image.open(resolved_path) as img:
        im = ImageOps.exif_transpose(img)
        if im.mode in ("RGBA", "LA", "P"):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (242, 251, 246))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        fitted = ImageOps.fit(
            im, (px, px), method=Image.Resampling.LANCZOS, centering=(0.5, anchor_y)
        )
        buf = BytesIO()
        fitted.save(buf, format="JPEG", quality=86, optimize=True)
        return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"


def encode_square_thumb_uri(
    primary_path: str | None,
    fallback_path: str | None = None,
    px: int = 216,
) -> str | None:
    """安全生成缓存方形缩略图 Data URI，缺失或损坏时返回 None。"""
    for candidate in (primary_path, fallback_path):
        if not candidate:
            continue
        target = Path(candidate)
        if not target.is_file():
            continue
        try:
            stat = target.stat()
            return _encode_square_thumb_cached(
                str(target.resolve()), stat.st_size, stat.st_mtime_ns, px
            )
        except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
            continue
    return None


def render_dual_thumbs_html(thumb_uris: list[str | None], total_count: int) -> str:
    """兼容旧版调用的双联缩略图 HTML。"""
    slots: list[str] = []
    shown = thumb_uris[:2]
    while len(shown) < 2:
        shown.append(None)

    for idx, uri in enumerate(shown):
        extra_overlay = ""
        if idx == 1 and total_count > 2:
            extra_overlay = (
                f'<span style="position:absolute;right:4px;bottom:4px;padding:1px 6px;'
                f'border-radius:6px;background:rgba(15,41,30,0.78);color:#FFFFFF;'
                f'font-size:11px;font-weight:700">+{total_count - 2}</span>'
            )
        if uri:
            slots.append(
                f'<div style="position:relative;width:68px;height:68px;border-radius:12px;'
                f'overflow:hidden;border:none;background:{SURFACE_SUBTLE};flex-shrink:0;'
                f'box-shadow:0 2px 8px rgba(15,41,30,0.10)">'
                f'<img src="{uri}" alt="缩略图" style="width:100%;height:100%;object-fit:cover;'
                f'object-position:center 20%;display:block"/>'
                f'{extra_overlay}</div>'
            )
        else:
            slots.append(
                f'<div style="position:relative;width:68px;height:68px;border-radius:12px;'
                f'border:none;background:{SURFACE_PANEL};color:{TEXT_SECONDARY};'
                f'display:flex;align-items:center;justify-content:center;font-size:11px;flex-shrink:0">'
                f'无图{extra_overlay}</div>'
            )
    return f'<div style="display:flex;align-items:center;gap:8px">{"".join(slots)}</div>'


def render_group_thumbs_strip_html(
    items: list[dict],
    best_id: int,
    *,
    max_thumbs: int = 3,
    size_px: int = 108,
) -> str:
    """渲染标杆图风格 108×108 放大缩略图条：底部深色毛玻璃分辨率/体积条 + 最优图亮绿框与左上角金冠徽章。"""
    crown_img = svg_icon_img("crown", "#CA8A04", size=14, stroke_width=1.8)
    total = len(items)
    shown = items[:max_thumbs]
    tiles: list[str] = []

    for idx, member in enumerate(shown):
        mid = int(member["id"])
        is_best = mid == best_id
        uri = encode_square_thumb_uri(
            member.get("thumbnail_path"), member.get("file_path"), px=size_px * 2
        )
        dims = (
            f"{member['width']} × {member['height']}"
            if member.get("width") and member.get("height")
            else "本地图片"
        )
        size_txt = format_file_size(member.get("file_size"))
        border_css = (
            f"border:2.5px solid #22C55E;box-shadow:0 0 0 3px rgba(34,197,94,0.18), 0 4px 12px rgba(15,41,30,0.12);"
            if is_best
            else "border:1px solid rgba(15,41,30,0.08);box-shadow:0 3px 10px rgba(15,41,30,0.08);"
        )
        crown_badge = (
            f'<div style="position:absolute;top:5px;left:5px;width:24px;height:24px;'
            f'border-radius:8px;background:rgba(15,41,30,0.72);backdrop-filter:blur(4px);'
            f'display:flex;align-items:center;justify-content:center">{crown_img}</div>'
            if is_best
            else ""
        )
        more_badge = (
            f'<div style="position:absolute;top:5px;right:5px;padding:1px 6px;border-radius:999px;'
            f'background:rgba(15,41,30,0.76);color:#FFFFFF;font-size:11px;font-weight:700">'
            f'+{total - max_thumbs}</div>'
            if idx == len(shown) - 1 and total > max_thumbs
            else ""
        )
        footer_bar = (
            f'<div style="position:absolute;left:0;right:0;bottom:0;padding:4px 6px;'
            f'background:linear-gradient(180deg, rgba(15,41,30,0.0) 0%, rgba(15,41,30,0.78) 45%, rgba(15,41,30,0.88) 100%);'
            f'color:#FFFFFF;font-size:10.5px;line-height:1.25;backdrop-filter:blur(2px)">'
            f'<div style="font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'
            f'{html.escape(dims)}</div>'
            f'<div style="opacity:.92">{html.escape(size_txt)}</div>'
            f'</div>'
        )
        if uri:
            img_tag = (
                f'<img src="{uri}" alt="{html.escape(str(member.get("file_name", "")))}" '
                f'style="width:100%;height:100%;object-fit:cover;object-position:center 20%;display:block"/>'
            )
        else:
            img_tag = (
                f'<div style="width:100%;height:100%;display:flex;align-items:center;'
                f'justify-content:center;color:{TEXT_SECONDARY};font-size:11px">无图</div>'
            )
        tiles.append(
            f'<div style="position:relative;width:{size_px}px;height:{size_px}px;border-radius:14px;'
            f'overflow:hidden;background:{SURFACE_PANEL};flex-shrink:0;{border_css}">'
            f'{img_tag}{crown_badge}{more_badge}{footer_bar}</div>'
        )

    return f'<div style="display:flex;align-items:center;gap:8px;flex-wrap:nowrap">{"".join(tiles)}</div>'


@st.cache_data(max_entries=512, show_spinner=False)
def _encode_card_thumb_cached(
    resolved_path: str,
    file_size: int,
    mtime_ns: int,
    width: int,
    height: int,
    anchor_y: float = 0.2,
) -> str:
    del file_size, mtime_ns
    with Image.open(resolved_path) as img:
        im = ImageOps.exif_transpose(img)
        if im.mode in ("RGBA", "LA", "P"):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (242, 251, 246))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        fitted = ImageOps.fit(
            im, (width, height), method=Image.Resampling.LANCZOS, centering=(0.5, anchor_y)
        )
        buf = BytesIO()
        fitted.save(buf, format="JPEG", quality=86, optimize=True)
        return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"


def encode_card_thumb_uri(
    primary_path: str | None,
    fallback_path: str | None = None,
    width: int = 360,
    height: int = 270,
) -> str | None:
    """生成 4:3 缓存媒体缩略图 Data URI，缩略图缺失时自动回退读取原图。"""
    for candidate in (primary_path, fallback_path):
        if not candidate:
            continue
        target = Path(candidate)
        if not target.is_file():
            continue
        try:
            stat = target.stat()
            return _encode_card_thumb_cached(
                str(target.resolve()), stat.st_size, stat.st_mtime_ns, width, height
            )
        except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
            continue
    return None


def render_media_thumb_card(
    thumb_uri: str | None,
    file_name: str,
    meta_text: str = "",
    is_video: bool = False,
    *,
    selected: bool = False,
    badge_text: str = "",
    hover_hint: str = "",
) -> None:
    """渲染 4:3 圆角媒体卡片（优先真实缩略图，缺失时规范居中占位；selected 时高亮并叠加角标）。

    hover_hint 非空时在缩略图上叠加一层悬停提示（由调用方 CSS 控制显隐），用于整卡可点击的场景。
    """
    safe_name = html.escape(str(file_name))
    safe_meta = html.escape(str(meta_text)) if meta_text else ""
    card_shadow = (
        f"0 0 0 2.5px {PRIMARY}, 0 8px 20px -6px rgba(21, 143, 73, 0.38)"
        if selected
        else "0 3px 10px rgba(15, 41, 30, 0.06)"
    )
    badge_html = (
        f'<span style="position:absolute;top:8px;right:8px;padding:2px 9px;border-radius:999px;'
        f'background:{PRIMARY};color:#FFFFFF;font-size:11.5px;font-weight:700;line-height:1.5;'
        f'box-shadow:0 2px 8px rgba(15, 41, 30, 0.24)">{html.escape(str(badge_text))}</span>'
        if selected and badge_text
        else ""
    )
    hint_html = (
        '<div class="p3-thumb-hover-hint" style="position:absolute;inset:0;display:flex;'
        'align-items:center;justify-content:center;background:rgba(15,41,30,0.30);'
        'color:#FFFFFF;font-size:12.5px;font-weight:700;letter-spacing:0.4px;'
        'opacity:0;transition:opacity 0.12s ease;pointer-events:none">'
        f"{html.escape(hover_hint)}</div>"
        if hover_hint
        else ""
    )
    if thumb_uri:
        media_box = (
            f'<div style="position:relative;width:100%;aspect-ratio:4/3;border-radius:13px;overflow:hidden;'
            f'border:none;background:{SURFACE_SUBTLE};box-shadow:{card_shadow}">'
            f'<img src="{thumb_uri}" alt="{safe_name}" '
            f'style="width:100%;height:100%;object-fit:cover;object-position:center 20%;display:block"/>'
            f'{hint_html}{badge_html}</div>'
        )
    else:
        placeholder_icon = svg_icon_img(
            "video" if is_video else "image", TEXT_SECONDARY, size=24, stroke_width=1.7
        )
        placeholder_label = "视频文件" if is_video else "暂无预览"
        media_box = (
            f'<div style="position:relative;width:100%;aspect-ratio:4/3;border-radius:13px;'
            f'border:none;background:{SURFACE_PANEL};color:{TEXT_SECONDARY};box-shadow:{card_shadow};'
            f'display:flex;flex-direction:column;align-items:center;justify-content:center;'
            f'gap:6px">{placeholder_icon}'
            f'<span style="font-size:12px;color:{TEXT_SECONDARY}">{placeholder_label}</span>'
            f'{hint_html}{badge_html}</div>'
        )
    meta_html = (
        f'<div style="font-size:12px;color:{TEXT_SECONDARY};margin-top:2px;'
        f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{safe_meta}</div>'
        if safe_meta
        else ""
    )
    name_color = PRIMARY_HOVER if selected else TEXT_PRIMARY
    st.html(
        f'<div style="margin-bottom:10px">{media_box}'
        f'<div style="font-size:13.5px;font-weight:600;color:{name_color};margin-top:7px;'
        f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="{safe_name}">'
        f'{safe_name}</div>{meta_html}</div>'
    )


def format_file_size(size_bytes: int | float | None) -> str:
    """把字节数格式化为易读的文件大小。"""
    if not size_bytes:
        return "0 B"
    size = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return "0 B"


_VIDEO_MIME_MAP = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/mp4",
    ".webm": "video/webm",
    ".ogg": "video/ogg",
    ".ogv": "video/ogg",
}


def _guess_video_mime(file_path: Path) -> str:
    ext = file_path.suffix.lower()
    if ext in _VIDEO_MIME_MAP:
        return _VIDEO_MIME_MAP[ext]
    guessed, _ = mimetypes.guess_type(str(file_path))
    return guessed or "video/mp4"


def _format_media_duration(seconds) -> str:
    if seconds is None:
        return ""
    try:
        total = max(0.0, float(seconds))
    except (TypeError, ValueError):
        return ""
    if total <= 0:
        return ""
    mins, secs = divmod(int(total), 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


@st.dialog("媒体详情", width="medium")
def open_media_detail_dialog(item) -> None:
    """在模态弹窗中展示图片高清预览或视频内嵌播放与完整元数据（兼容 dict 与 sqlite3.Row）。"""
    data = dict(item)
    file_name = data.get("file_name") or "未命名媒体"
    st.markdown(f"**{file_name}**")
    raw_path = data.get("file_path")
    file_path = Path(raw_path) if raw_path else None
    is_video = data.get("file_type") == "video"

    if is_video:
        if file_path and file_path.is_file():
            thumbnail = data.get("thumbnail_path")
            if thumbnail and Path(thumbnail).is_file():
                st.image(str(thumbnail), caption="视频首帧", width=256)
            st.video(str(file_path), format=_guess_video_mime(file_path))
            if file_path.suffix.lower() not in {".mp4", ".m4v", ".webm", ".ogg", ".ogv"}:
                st.caption(
                    "提示：该格式或部分编码视频可能受内置浏览器解码器限制，如无法播放可点击下方用系统播放器打开。"
                )
            if hasattr(os, "startfile"):
                if st.button(
                    "用系统默认播放器打开",
                    key=f"media_detail_open_ext_{data.get('id', file_name)}",
                    icon=":material/open_in_new:",
                    width="content",
                ):
                    try:
                        os.startfile(str(file_path))
                    except OSError as exc:
                        st.error(f"无法调用系统播放器：{exc}")
        else:
            st.warning("本地视频文件已移动或不存在，无法播放。")
    else:
        if file_path and file_path.is_file():
            inject_key_css(
                """
                .st-key-mo_media_detail_preview [data-testid="stImage"],
                .st-key-mo_media_detail_preview [data-testid="stImageContainer"] {
                    display: flex !important;
                    justify-content: center !important;
                    width: 100% !important;
                }
                .st-key-mo_media_detail_preview img {
                    max-height: 50vh !important;
                    width: auto !important;
                    max-width: 100% !important;
                    object-fit: contain !important;
                    margin: 0 auto !important;
                    border-radius: 12px !important;
                }
                """
            )
            with st.container(key="mo_media_detail_preview"):
                st.image(str(file_path))
        else:
            st.warning("本地图片文件已移动或不存在，无法预览。")

    m1, m2 = st.columns(2)
    m1.caption(f"拍摄时间：{data.get('capture_time') or '未记录'}")
    m2.caption(f"文件大小：{format_file_size(data.get('file_size'))}")
    meta_extra = []
    if data.get("width") and data.get("height"):
        meta_extra.append(f"分辨率：{data['width']} × {data['height']}")
    dur_txt = _format_media_duration(data.get("duration"))
    if dur_txt:
        meta_extra.append(f"时长：{dur_txt}")
    if meta_extra:
        st.caption(" · ".join(meta_extra))
    st.code(raw_path or "", language=None)
