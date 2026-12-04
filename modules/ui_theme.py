"""统一界面主题兼容层：转发至 `ui.components`，保留全部原有导出符号与签名。

视觉底座颜色、字体、圆角与侧边栏配色已收敛至 `.streamlit/config.toml`，
局部组件微调交由 `ui/components.py` 中的 `.st-key-` 样式处理，不再全局覆写内部 DOM。
"""

from ui.components import (
    BG,
    CARD_BG as WHITE,
    CARD_BORDER as LINE,
    CARD_BORDER as LINE_SOFT,
    HIGHLIGHT_BG as MINT,
    PRIMARY as GREEN,
    PRIMARY_HOVER as GREEN_DARK,
    SHADOW_CARD as SHADOW,
    SIDEBAR_BG as SAGE_SIDEBAR,
    TEXT_PRIMARY as INK,
    TEXT_SECONDARY as MUTED,
    WORKFLOW_STEPS,
    apply_workbench_chrome,
    badge_html,
    empty_state_card,
    format_file_size,
    hero_banner,
    kpi_card,
    page_header,
    render_workflow_stepper as workflow_stepper,
    section_label,
)


def apply_theme(page_title, page_icon="🗂️", layout="wide", active_page=""):
    """设置页面基础配置并渲染统一分组侧边栏（保留原签名兼容未迁移页面）。"""
    apply_workbench_chrome(
        page_title=page_title,
        page_icon=page_icon,
        layout=layout,
        active_page=active_page,
    )


__all__ = [
    "BG",
    "GREEN",
    "GREEN_DARK",
    "INK",
    "LINE",
    "LINE_SOFT",
    "MINT",
    "MUTED",
    "SAGE_SIDEBAR",
    "SHADOW",
    "WHITE",
    "WORKFLOW_STEPS",
    "apply_theme",
    "badge_html",
    "empty_state_card",
    "format_file_size",
    "hero_banner",
    "kpi_card",
    "page_header",
    "section_label",
    "workflow_stepper",
]
