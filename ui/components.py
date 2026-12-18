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
# 设计令牌（绿色品牌 · 克制纸感体系）
# ==========================

PRIMARY = "#1D6B4F"
PRIMARY_HOVER = "#15563E"
JELLY_GRADIENT = PRIMARY
JELLY_GRADIENT_HOVER = PRIMARY_HOVER
JELLY_SHADOW = "0 1px 2px rgba(21, 86, 62, 0.16)"

BG = "#F7F7F4"
SIDEBAR_BG = "#F2F3EE"
CARD_BG = "#FFFFFF"
CARD_BORDER = "#E5E6DE"
GLASS_BLUR = "none"
SURFACE_SUBTLE = "#F4F5F0"
SURFACE_HOVER = "#EDF3EE"
SURFACE_PANEL = "#F4F5F0"
DIVIDER_HAIRLINE = "rgba(31, 43, 36, 0.10)"
HIGHLIGHT_BG = "#E7F0E9"
TEXT_PRIMARY = "#1F2B25"
TEXT_SECONDARY = "#5F6D63"
RADIUS_CARD = "12px"
SHADOW_CARD = "0 1px 2px rgba(31, 43, 36, 0.05)"
GLASS_RIM_INLINE = f"border:1px solid {CARD_BORDER};"

STATIC_ASSETS_BASE = "/app/static/assets"

WORKFLOW_STEPS: list[tuple[int, str]] = [
    (1, "本地扫描"),
    (2, "重复检测"),
    (3, "照片分组"),
    (4, "AI 合成"),
    (5, "选片导出"),
    (6, "安全整理"),
]

# 田园核线稿装饰（lucide / mdi 开源图标路径，24×24 viewBox）
_SPRIG_PATHS: dict[str, tuple[str, bool]] = {
    "flower": (
        '<path d="M12 5a3 3 0 1 1 3 3m-3-3a3 3 0 1 0-3 3m3-3v1M9 8a3 3 0 1 0 3 3M9 8h1m5 0a3 3 0 1 1-3 3m3-3h-1m-2 3v-1"/>'
        '<circle cx="12" cy="8" r="2"/>'
        '<path d="M12 10v12m0 0c4.2 0 7-1.667 7-5c-4.2 0-7 1.667-7 5m0 0c-4.2 0-7-1.667-7-5c4.2 0 7 1.667 7 5"/>',
        False,
    ),
    "leaf": (
        '<path d="M11 20a10 10 0 0 0 10-10a25.9 25.9 0 0 0-1.04-7.281a1 1 0 0 0-1.755-.325C15.833 5.5 13 5.5 9.8 6.1A7 7 0 0 0 11 20"/>'
        '<path d="M2 21a5 5 0 0 1 2.911-4.544C7.613 15.212 8.351 15.24 11 13"/>',
        False,
    ),
    "sprout": (
        '<path d="M14 9.536V7a4 4 0 0 1 4-4h1.5a.5.5 0 0 1 .5.5V5a4 4 0 0 1-4 4a4 4 0 0 0-4 4c0 2 1 3 1 5a5 5 0 0 1-1 3M4 9a5 5 0 0 1 8 4a5 5 0 0 1-8-4m1 12h14"/>',
        False,
    ),
    "clover": (
        '<path d="M16.17 7.83L2 22m2.02-10a2.827 2.827 0 1 1 3.81-4.17A2.827 2.827 0 1 1 12 4.02a2.827 2.827 0 1 1 4.17 3.81A2.827 2.827 0 1 1 19.98 12a2.827 2.827 0 1 1-3.81 4.17A2.827 2.827 0 1 1 12 19.98a2.827 2.827 0 1 1-4.17-3.81A1 1 0 1 1 4 12m3.83-4.17l8.34 8.34"/>',
        False,
    ),
    "tulip": (
        '<path d="M3 13a9 9 0 0 0 9 9a9 9 0 0 0-9-9m9 9a9 9 0 0 0 9-9a9 9 0 0 0-9 9m6-19v5a6 6 0 0 1-6 6a6 6 0 0 1-6-6V3c.74 0 1.47.12 2.16.39c.55.23 1.04.57 1.45 1L12 2l2.39 2.39c.41-.43.9-.77 1.45-1A5.9 5.9 0 0 1 18 3"/>',
        True,
    ),
    "mushroom": (
        '<path d="M12 2a10 10 0 0 1 10 10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2A10 10 0 0 1 12 2m0 6a2 2 0 0 0 2-2a2 2 0 0 0-2-2a2 2 0 0 0-2 2a2 2 0 0 0 2 2m5 4a2 2 0 0 0 2-2a2 2 0 0 0-2-2a2 2 0 0 0-2 2a2 2 0 0 0 2 2M7 12a2 2 0 0 0 2-2a2 2 0 0 0-2-2a2 2 0 0 0-2 2a2 2 0 0 0 2 2m8 3l1.27 4.45l.08.55c0 1.1-.9 2-2 2h-4.7a2 2 0 0 1-2-2l.08-.55L9 15z"/>',
        True,
    ),
    "poppy": (
        '<path d="M18.5 12A3.5 3.5 0 0 0 22 8.5A6.5 6.5 0 0 0 15.5 2A3.5 3.5 0 0 0 12 5.5A3.5 3.5 0 0 0 8.5 2A6.5 6.5 0 0 0 2 8.5A3.5 3.5 0 0 0 5.5 12A3.5 3.5 0 0 0 2 15.5A6.5 6.5 0 0 0 8.5 22a3.5 3.5 0 0 0 3.5-3.5a3.5 3.5 0 0 0 3.5 3.5a6.5 6.5 0 0 0 6.5-6.5a3.5 3.5 0 0 0-3.5-3.5M12 16a4 4 0 0 1-4-4a4 4 0 0 1 4-4a4 4 0 0 1 4 4a4 4 0 0 1-4 4m2.5-4a2.5 2.5 0 0 1-2.5 2.5A2.5 2.5 0 0 1 9.5 12A2.5 2.5 0 0 1 12 9.5a2.5 2.5 0 0 1 2.5 2.5"/>',
        True,
    ),
}


def sprig_svg(
    name: str,
    color: str,
    size: int = 20,
    *,
    stroke_width: float = 1.7,
    rotate: float = 0,
) -> str:
    """渲染田园核手绘感花卉 / 叶片 / 蘑菇装饰 <img>（Data URI SVG）。"""
    body, filled = _SPRIG_PATHS.get(name, _SPRIG_PATHS["leaf"])
    if filled:
        inner = f'<g fill="{color}">{body}</g>'
    else:
        inner = (
            f'<g fill="none" stroke="{color}" stroke-linecap="round" '
            f'stroke-linejoin="round" stroke-width="{stroke_width}">{body}</g>'
        )
    svg_markup = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 24 24">{inner}</svg>'
    )
    b64 = base64.b64encode(svg_markup.encode("utf-8")).decode("ascii")
    rotate_style = f"transform:rotate({rotate}deg);" if rotate else ""
    return (
        f'<img src="data:image/svg+xml;base64,{b64}" width="{size}" height="{size}" alt="" '
        f'data-mo-sprig="{name}" style="display:block;width:{size}px;height:{size}px;'
        f'flex-shrink:0;{rotate_style}"/>'
    )


def brand_flower_svg(size: int = 30) -> str:
    """品牌四瓣花标（按用户提供的 logo 重绘为矢量，麦黄花蕊点缀）。"""
    svg_markup = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 48 48" data-brand-flower="1">'
        '<g fill="#3e7c4f">'
        '<ellipse cx="24" cy="12.5" rx="8" ry="11"/>'
        '<ellipse cx="35.5" cy="24" rx="11" ry="8"/>'
        '<ellipse cx="24" cy="35.5" rx="8" ry="11"/>'
        '<ellipse cx="12.5" cy="24" rx="11" ry="8"/>'
        "</g>"
        '<circle cx="24" cy="24" r="4.2" fill="#f5d75f"/>'
        "</svg>"
    )
    b64 = base64.b64encode(svg_markup.encode("utf-8")).decode("ascii")
    return (
        f'<img src="data:image/svg+xml;base64,{b64}" width="{size}" height="{size}" '
        f'alt="MediaOrganizer-Pro" data-brand-flower="1" '
        f'style="display:block;width:{size}px;height:{size}px;flex-shrink:0"/>'
    )


def clay_character_html() -> str:
    """粘土质感趴姿云朵娃娃 + 不规则天空底斑（纯 SVG 手绘，用于页首右侧）。"""
    svg_markup = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="220" height="132" viewBox="0 0 220 132">'
        "<defs>"
        '<linearGradient id="moClaySky" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#eef6fb"/><stop offset="1" stop-color="#ddeaf3"/>'
        "</linearGradient>"
        '<linearGradient id="moClayBody" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#eef4f9"/>'
        "</linearGradient>"
        '<radialGradient id="moClayCheek" cx="0.5" cy="0.5" r="0.5">'
        '<stop offset="0" stop-color="#f6c3c3"/><stop offset="1" stop-color="#f6c3c3" stop-opacity="0"/>'
        "</radialGradient>"
        "</defs>"
        # 不规则天空底斑（填满右侧空白）
        '<path d="M12 76 C 2 48 30 18 78 14 C 130 9 188 24 200 56 C 208 82 178 108 124 112 C 72 116 22 102 12 76 Z" fill="url(#moClaySky)"/>'
        '<ellipse cx="168" cy="38" rx="26" ry="10" fill="#ffffff" opacity="0.85"/>'
        '<ellipse cx="186" cy="44" rx="16" ry="7" fill="#ffffff" opacity="0.7"/>'
        '<ellipse cx="36" cy="34" rx="18" ry="7" fill="#ffffff" opacity="0.75"/>'
        '<ellipse cx="102" cy="112" rx="66" ry="9" fill="#c9d9e6" opacity="0.45"/>'
        # 趴姿云朵身体（横向云团）
        '<g fill="url(#moClayBody)">'
        '<circle cx="56" cy="92" r="21"/>'
        '<circle cx="86" cy="80" r="27"/>'
        '<circle cx="120" cy="84" r="25"/>'
        '<circle cx="150" cy="94" r="19"/>'
        '<rect x="52" y="86" width="102" height="24" rx="12"/>'
        "</g>"
        '<g fill="#dde9f1" opacity="0.55">'
        '<ellipse cx="90" cy="104" rx="30" ry="7"/>'
        '<ellipse cx="140" cy="104" rx="22" ry="6"/>'
        "</g>"
        # 小手臂扶着爱心
        '<rect x="66" y="98" width="15" height="8" rx="4" fill="#ffffff"/>'
        '<rect x="96" y="100" width="15" height="8" rx="4" fill="#ffffff"/>'
        # 爱心
        '<path d="M74 106 C 74 100 80 98 84 102 C 88 98 94 100 94 106 C 94 112 84 118 84 118 C 84 118 74 112 74 106 Z" fill="#ef8f8a"/>'
        '<ellipse cx="79" cy="104" rx="3" ry="2" fill="#ffffff" opacity="0.5"/>'
        # 闭眼 + 腮红 + 微笑（朝向左侧）
        '<path d="M44 90 q4 4 8 0" stroke="#5f6b73" stroke-width="2" fill="none" stroke-linecap="round"/>'
        '<path d="M62 90 q4 4 8 0" stroke="#5f6b73" stroke-width="2" fill="none" stroke-linecap="round"/>'
        '<ellipse cx="42" cy="97" rx="4.5" ry="3" fill="url(#moClayCheek)"/>'
        '<ellipse cx="72" cy="97" rx="4.5" ry="3" fill="url(#moClayCheek)"/>'
        '<path d="M53 99 q4 3 8 0" stroke="#c98b84" stroke-width="1.8" fill="none" stroke-linecap="round"/>'
        # 高光与小星点
        '<ellipse cx="80" cy="66" rx="10" ry="5" fill="#ffffff" opacity="0.6" transform="rotate(-14 80 66)"/>'
        '<circle cx="176" cy="70" r="2" fill="#f5d75f"/>'
        '<circle cx="30" cy="60" r="2" fill="#ffffff" opacity="0.9"/>'
        "</svg>"
    )
    b64 = base64.b64encode(svg_markup.encode("utf-8")).decode("ascii")
    return (
        f'<img src="data:image/svg+xml;base64,{b64}" alt="" data-mo-clay="1" '
        f'style="display:block;width:220px;height:132px;flex-shrink:0"/>'
    )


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


def panel_card_css(container_keys: list[str]) -> str:
    """为页面的功能区使用与扫描页一致的卡片表面。"""
    selectors = ", ".join(f".st-key-{key}" for key in container_keys)
    return f"""
        {selectors} {{
            background: {CARD_BG} !important;
            border: 1px solid {CARD_BORDER} !important;
            border-radius: {RADIUS_CARD} !important;
            box-shadow: {SHADOW_CARD};
        }}
    """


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
        f"    background: {CARD_BG} !important;\n"
        f"    border: 1px solid {CARD_BORDER} !important;\n"
        f"    color: {TEXT_PRIMARY} !important;\n"
        f"    border-radius: 8px !important;\n"
        f"    font-size: 13.5px !important;\n"
        f"    font-weight: 600 !important;\n"
        f"    box-shadow: none !important;\n"
        f"    transition: background 0.16s ease, border-color 0.16s ease;\n"
        f"}}\n"
        f"{hover_sel} {{\n"
        f"    background: {SURFACE_HOVER} !important;\n"
        f"    border-color: rgba(29, 107, 79, 0.35) !important;\n"
        f"    color: {PRIMARY_HOVER} !important;\n"
        f"    box-shadow: none !important;\n"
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
        f"    border-radius: 8px !important;\n"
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
    """注入克制的全局布局：纸感底色、细线侧边栏、深绿主按钮与底部风景点缀。"""
    inject_key_css(
        f"""
        [data-testid="stHeader"] {{
            background: transparent !important;
        }}
        [data-testid="stMain"] {{
            overflow-x: hidden !important;
        }}
        [data-testid="stMainBlockContainer"] {{
            padding-top: 4.5rem !important;
            padding-left: 1.65rem !important;
            padding-right: 1.65rem !important;
            width: 100% !important;
            max-width: 100% !important;
            box-sizing: border-box !important;
            overflow-x: hidden !important;
        }}
        [data-testid="stMainBlockContainer"] > div > [data-testid="stVerticalBlock"] {{
            gap: 0.5rem !important;
        }}
        @media (max-width: 900px) {{
            .mo-hero-garden {{ display: none !important; }}
        }}
        [data-testid="stSidebar"] {{
            position: relative !important;
            border-right: 1px solid {CARD_BORDER} !important;
        }}
        [data-testid="stSidebar"] > div:first-child {{
            position: relative !important;
            z-index: 1 !important;
            padding-bottom: 24px !important;
        }}
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {{
            gap: 0.28rem !important;
        }}
        button[kind="primary"],
        button[kind="primaryFormSubmit"],
        button[data-testid="stBaseButton-primary"] {{
            background: {PRIMARY} !important;
            border: 1px solid rgba(255, 255, 255, 0.12) !important;
            border-radius: 8px !important;
            color: #FFFFFF !important;
            font-size: 14px !important;
            font-weight: 700 !important;
            box-shadow: {JELLY_SHADOW} !important;
            transition: background 0.16s ease, box-shadow 0.16s ease !important;
        }}
        button[kind="primary"]:hover,
        button[kind="primaryFormSubmit"]:hover,
        button[data-testid="stBaseButton-primary"]:hover {{
            background: {PRIMARY_HOVER} !important;
            box-shadow: none !important;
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
                background: {PRIMARY} !important;
                color: #FFFFFF !important;
                border: 1px solid rgba(255, 255, 255, 0.12) !important;
                border-radius: 8px !important;
                padding: 6px 14px !important;
                min-height: 36px !important;
                box-shadow: {JELLY_SHADOW} !important;
            }}
            .st-key-{wrapper_key} a:hover {{
                background: {PRIMARY_HOVER} !important;
                box-shadow: none !important;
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
        base_bg = CARD_BG if pill_card else "transparent"
        base_border = f"1px solid {CARD_BORDER}" if pill_card else "1px solid transparent"
        inject_key_css(
            f"""
            .st-key-{wrapper_key} a {{
                background: {base_bg} !important;
                border: {base_border} !important;
                border-radius: 8px !important;
                padding: 5px 14px !important;
                min-height: 34px !important;
                color: {TEXT_PRIMARY} !important;
            }}
            .st-key-{wrapper_key} a:hover {{
                background: {SURFACE_HOVER} !important;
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
    badge_bg = HIGHLIGHT_BG if accent else CARD_BG
    badge_fg = PRIMARY_HOVER if accent else TEXT_SECONDARY
    st.html(
        f'<div style="display:flex;align-items:center;justify-content:space-between;'
        f'gap:8px;padding:4px 14px;border-radius:8px;color:{TEXT_SECONDARY};font-size:13.5px;'
        f'font-weight:500;cursor:default;user-select:none">'
        f'<span style="display:inline-flex;align-items:center;gap:9px;min-width:0">'
        f'<span style="display:inline-flex;align-items:center;opacity:.75">{icon_img}</span>'
        f'<span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{safe_label}</span>'
        f'</span>'
        f'<span style="font-size:11.5px;font-weight:600;padding:2px 9px;border-radius:8px;'
        f'border:1px solid {CARD_BORDER};background:{badge_bg};color:{badge_fg};'
        f'white-space:nowrap;flex-shrink:0">{safe_note}</span>'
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

    app_ver = str(getattr(config, "APP_VERSION", "0.6.0-beta.1"))

    inject_key_css(
        f"""
        .st-key-mo_sys_settings {{
            margin: 10px 4px 0 !important;
            padding: 10px 2px 2px !important;
            border-top: 1px solid rgba(82, 62, 46, 0.08) !important;
        }}
        .st-key-mo_sys_settings [data-testid="stVerticalBlock"] {{
            gap: 0.14rem !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button,
        .st-key-mo_sys_settings button {{
            background: transparent !important;
            border: 1px solid transparent !important;
            border-radius: 8px !important;
            padding: 5px 10px !important;
            min-height: 34px !important;
            justify-content: flex-start !important;
            color: {TEXT_PRIMARY} !important;
            font-size: 14.5px !important;
            font-weight: 500 !important;
            box-shadow: none !important;
            transition: background 0.16s ease, color 0.16s ease !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button:hover,
        .st-key-mo_sys_settings button:hover {{
            background: rgba(90, 143, 90, 0.10) !important;
            color: {PRIMARY_HOVER} !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button p {{
            font-size: 14.5px !important;
            font-weight: 500 !important;
            color: inherit !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button [data-testid="stIconMaterial"] {{
            font-size: 18px !important;
            color: {TEXT_PRIMARY} !important;
        }}
        .st-key-mo_sys_settings [data-testid="stPopover"] > button svg {{
            opacity: 0.35 !important;
            margin-left: auto !important;
        }}
        """
    )

    with st.container(key="mo_sys_settings"):
        st.html(
            '<div style="font-size:12px;font-weight:600;color:#6f675a;'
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
                f'面向个人与摄影整理的本地媒体智能工作台，覆盖目录扫描、重复与相似检测、照片分组、本地 AI 合成与选片导出全流程。'
                f'</div>'
                f'<div style="font-size:12px;color:{PRIMARY_HOVER};background:{HIGHLIGHT_BG};'
                f'padding:8px 10px;border-radius:8px;line-height:1.5">'
                f'<b>隐私与文件操作</b>：媒体扫描、查重与评分在本地运行。可选在线 AI 的数据范围见合成页。移动或复制须在安全整理页确认。'
                f'</div>'
            )


def render_sidebar_nav(active_page: str = "") -> None:
    """渲染克制纸感侧边栏（保留原生 st.page_link 与多页路由）。"""
    threshold_val = st.session_state.get("dedup_threshold", 15)
    brand_flower = brand_flower_svg(30)

    with st.sidebar:
        st.html(
            f'<div style="display:flex;align-items:center;gap:9px;padding:2px 6px 12px;'
            f'margin-bottom:4px">'
            f'{brand_flower}'
            f'<div style="min-width:0">'
            f'<div style="font-size:15.5px;font-weight:600;color:#2f5d3a;'
            f'line-height:1.25;letter-spacing:0.01em">MediaOrganizer-Pro</div>'
            f'<div style="font-size:11.5px;color:{TEXT_SECONDARY};margin-top:1px;'
            f'letter-spacing:0.06em">本地照片与视频整理</div>'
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
    """设置页面基础配置与统一克制风格侧边栏。"""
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
    mascot_message: str = "选择你需要的整理功能，从本机照片开始。",
    show_scan_graphic: bool = True,
) -> None:
    """全站统一页首：原图标章 + 大标题 + 右侧云朵娃娃（扣图版 / 趴姿粘土版）。"""
    del mascot_message, show_scan_graphic
    safe_title = html.escape(title)
    safe_subtitle = html.escape(subtitle)
    title_icon = svg_icon_img(icon, PRIMARY, size=18, stroke_width=2.0)
    st.html(
        f'<div class="mo-hero-banner" style="display:flex;align-items:flex-end;'
        f'justify-content:space-between;gap:14px;padding:0 2px;margin:0 0 2px">'
        f'<div style="min-width:0;flex:1 1 auto;padding-bottom:2px">'
        f'<div style="display:flex;align-items:center;gap:10px">'
        f'<span style="display:inline-flex;align-items:center;justify-content:center;'
        f'width:34px;height:34px;flex:0 0 34px;border-radius:10px;background:{HIGHLIGHT_BG}">'
        f'{title_icon}</span>'
        f'<h1 style="margin:0;padding:0;font-size:26px;font-weight:600;letter-spacing:0.01em;'
        f'line-height:1.2;color:{TEXT_PRIMARY}">{safe_title}</h1>'
        f'</div>'
        f'<p style="margin:4px 0 0;font-size:13.5px;line-height:1.5;color:{TEXT_SECONDARY};'
        f'max-width:640px">{safe_subtitle}</p>'
        f'</div>'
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
    """兼容原有签名的页面顶部标题，默认渲染全站页首横幅。"""
    del eyebrow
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
    )


def render_workflow_stepper(active_step: int = 1) -> None:
    """顶部六步流程条（当前步深绿，已完成步绿底对勾）。"""
    items_html: list[str] = []
    done_check_img = svg_icon_img("check_sm", "#FFFFFF", size=12, stroke_width=3.0)
    active_icon_img = svg_icon_img("scan_box", "#FFFFFF", size=15, stroke_width=2.2)

    for index, (step_no, label) in enumerate(WORKFLOW_STEPS):
        safe_label = html.escape(label)
        if step_no == active_step:
            pill = (
                f'<div style="background:{JELLY_GRADIENT};color:#FFFFFF;padding:7px 16px;'
                f'border-radius:8px;font-size:13.5px;font-weight:700;white-space:nowrap;'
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
            line_color = (
                DIVIDER_HAIRLINE
            )
            items_html.append(
                f'<div style="flex:1;height:2px;background:{line_color};min-width:10px;border-radius:2px"></div>'
            )

    st.html(
        f'<div translate="no" style="background:{CARD_BG};'
        f'{GLASS_RIM_INLINE}'
        f'border-radius:10px;box-shadow:{SHADOW_CARD};padding:6px 16px;'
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
            f'<span style="font-size:28px;font-weight:700;color:{TEXT_PRIMARY};'
            f'letter-spacing:-0.5px;line-height:1.1;font-variant-numeric:tabular-nums">{num_part}</span>'
            f'<span style="font-size:15px;font-weight:700;color:{TEXT_PRIMARY};margin-left:4px">'
            f'{unit_part}</span>'
        )
    return (
        f'<span style="font-size:28px;font-weight:700;color:{TEXT_PRIMARY};'
        f'letter-spacing:-0.5px;line-height:1.1;font-variant-numeric:tabular-nums">'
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
    """渲染扁平白卡 KPI：小标签 + 大数字 + 淡绿图标章（asset 参数保留兼容但不再渲染 3D 图片）。"""
    del tone, asset
    icon_markup = svg_icon_img(icon, PRIMARY, size=18, stroke_width=2.0)
    safe_label = html.escape(str(label))
    val_html = _format_kpi_value_html(value)
    sub_html = (
        f'<div style="font-size:12.5px;color:{TEXT_SECONDARY};margin-top:6px;line-height:1.35;'
        f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{html.escape(subtext)}</div>'
        if subtext
        else ""
    )
    st.html(
        f'<div style="background:{CARD_BG};'
        f'{GLASS_RIM_INLINE}'
        f'border-radius:{RADIUS_CARD};box-shadow:{SHADOW_CARD};padding:14px 16px;'
        f'height:100%;display:flex;flex-direction:column;justify-content:space-between;box-sizing:border-box">'
        f'<div style="display:flex;align-items:flex-start;justify-content:space-between;gap:10px">'
        f'<span style="font-size:13px;font-weight:600;color:{TEXT_SECONDARY};white-space:nowrap;'
        f'overflow:hidden;text-overflow:ellipsis;padding-top:8px">'
        f'{safe_label}</span>'
        f'<span style="display:inline-flex;align-items:center;justify-content:center;'
        f'width:34px;height:34px;flex:0 0 34px;border-radius:10px;background:{HIGHLIGHT_BG}">'
        f'{icon_markup}</span>'
        f'</div>'
        f'<div style="display:flex;align-items:baseline;flex-wrap:nowrap;margin-top:2px">{val_html}</div>'
        f'{sub_html}'
        f'</div>'
    )


def render_kpi_row(items: list[dict[str, str]]) -> None:
    """渲染等宽扁平 KPI 指标卡行。"""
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
        "best": ("#E3F0E8", "#15563E"),
        "green": ("#E3F0E8", "#15563E"),
        "phash": ("#FBF0E3", "#8A5A2B"),
        "amber": ("#FBF0E3", "#8A5A2B"),
        "sha256": ("#E8F0F6", "#2F5A78"),
        "slate": ("#E8F0F6", "#2F5A78"),
        "blue": ("#E8F0F6", "#2F5A78"),
        "purple": ("#F3E8FF", "#6D28D9"),
        "neutral": (SURFACE_SUBTLE, TEXT_SECONDARY),
    }
    bg, fg = tones.get(tone, tones["neutral"])
    safe_text = html.escape(str(text))
    return (
        f'<span style="display:inline-flex;align-items:center;padding:3px 11px;'
        f'border-radius:8px;font-size:12.5px;font-weight:600;background:{bg};'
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
    """兼容旧版调用的声明卡片。"""
    hint_html = (
        f'<div style="font-size:12.5px;color:{PRIMARY_HOVER};margin-top:10px;'
        f'background:{HIGHLIGHT_BG};border-radius:8px;'
        f'display:inline-block;padding:5px 14px;font-weight:600">{html.escape(action_hint)}</div>'
        if action_hint
        else ""
    )
    st.html(
        f'<div style="background:{CARD_BG};'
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
        f'<div style="width:46px;height:46px;border-radius:10px;background:{HIGHLIGHT_BG};'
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
        f'border:none;border-radius:8px;margin:10px 0 6px;'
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
                f'<div style="position:relative;width:68px;height:68px;border-radius:8px;'
                f'overflow:hidden;border:none;background:{SURFACE_SUBTLE};flex-shrink:0;'
                f'box-shadow:0 2px 8px rgba(15,41,30,0.10)">'
                f'<img src="{uri}" alt="缩略图" style="width:100%;height:100%;object-fit:cover;'
                f'object-position:center 20%;display:block"/>'
                f'{extra_overlay}</div>'
            )
        else:
            slots.append(
                f'<div style="position:relative;width:68px;height:68px;border-radius:8px;'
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
            f"border:2.5px solid #76947E;box-shadow:0 0 0 3px rgba(34,197,94,0.18), 0 4px 12px rgba(15,41,30,0.12);"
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
            f'<div style="position:absolute;top:5px;right:5px;padding:1px 6px;border-radius:8px;'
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
            f'<div style="position:relative;width:{size_px}px;height:{size_px}px;border-radius:10px;'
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
) -> None:
    """渲染 4:3 圆角媒体卡片（优先展示真实缩略图，缺失时展示规范居中占位图块）。"""
    safe_name = html.escape(str(file_name))
    safe_meta = html.escape(str(meta_text)) if meta_text else ""
    if thumb_uri:
        media_box = (
            f'<div style="width:100%;aspect-ratio:4/3;border-radius:10px;overflow:hidden;'
            f'border:none;background:{SURFACE_SUBTLE};box-shadow:0 3px 10px rgba(15,41,30,0.06)">'
            f'<img src="{thumb_uri}" alt="{safe_name}" '
            f'style="width:100%;height:100%;object-fit:cover;object-position:center 20%;display:block"/></div>'
        )
    else:
        placeholder_icon = svg_icon_img(
            "video" if is_video else "image", TEXT_SECONDARY, size=24, stroke_width=1.7
        )
        placeholder_label = "视频文件" if is_video else "暂无预览"
        media_box = (
            f'<div style="width:100%;aspect-ratio:4/3;border-radius:10px;'
            f'border:none;background:{SURFACE_PANEL};color:{TEXT_SECONDARY};'
            f'display:flex;flex-direction:column;align-items:center;justify-content:center;'
            f'gap:6px">{placeholder_icon}'
            f'<span style="font-size:12px;color:{TEXT_SECONDARY}">{placeholder_label}</span></div>'
        )
    meta_html = (
        f'<div style="font-size:12px;color:{TEXT_SECONDARY};margin-top:2px;'
        f'white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{safe_meta}</div>'
        if safe_meta
        else ""
    )
    st.html(
        f'<div style="margin-bottom:10px">{media_box}'
        f'<div style="font-size:13.5px;font-weight:600;color:{TEXT_PRIMARY};margin-top:7px;'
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
    mins, secs = divmod(int(round(total)), 60)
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
            st.image(str(file_path), width="stretch")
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
