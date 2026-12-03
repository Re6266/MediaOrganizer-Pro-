"""统一界面主题：浅鼠尾草绿侧边栏 + 暖米白画布 + 森林绿主色 + 顶部五步工作流骨架。

只改样式与界面层组件，不改业务逻辑与数据流。
"""

import streamlit as st

# 核心设计令牌（图 3 森林绿画廊色调 + 图 1 结构化工作台骨架）
INK = "#1F2E28"
MUTED = "#6B7A73"
GREEN = "#1F6E50"
GREEN_DARK = "#17583F"
MINT = "#E6F0EA"
SAGE_SIDEBAR = "#DCE8DE"
LINE = "#E2E8E3"
LINE_SOFT = "#D5E0D7"
BG = "#F7F8F4"
WHITE = "#FFFFFF"
SHADOW = "0 4px 16px rgba(31, 46, 40, 0.045)"

WORKFLOW_STEPS = [
    (1, "本地扫描"),
    (2, "重复检测"),
    (3, "照片分组"),
    (4, "AI 合成"),
    (5, "选片导出"),
]

_KPI_ICONS = {
    "folder": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>',
    "image": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></svg>',
    "video": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="6" width="14" height="12" rx="2"/><path d="m22 8-6 4 6 4V8z"/></svg>',
    "storage": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/></svg>',
    "check": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>',
    "copy": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>',
    "layers": '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>',
}

_CSS = """
<style>
:root {
  --mo-ink: #1F2E28;
  --mo-muted: #6B7A73;
  --mo-green: #1F6E50;
  --mo-green-dark: #17583F;
  --mo-mint: #E6F0EA;
  --mo-sage: #DCE8DE;
  --mo-line: #E2E8E3;
  --mo-line-soft: #D5E0D7;
  --mo-bg: #F7F8F4;
  --mo-white: #FFFFFF;
  --mo-shadow: 0 4px 16px rgba(31, 46, 40, 0.045);
}

html, body, .stApp, [data-testid="stAppViewContainer"] {
  background: var(--mo-bg) !important;
  color: var(--mo-ink);
  font-family: 'Noto Sans SC', 'Microsoft YaHei', 'PingFang SC', sans-serif;
  font-size: 14px;
  -webkit-font-smoothing: antialiased;
}
[data-testid="stHeader"] { background: transparent !important; height: 2.2rem !important; }
[data-testid="stToolbar"], [data-testid="stAppDeployButton"], #MainMenu, footer {
  display: none !important;
  visibility: hidden !important;
}
.block-container { padding-top: 1.1rem; padding-bottom: 2.5rem; max-width: 1440px; }

/* 标题层级 */
h1, h2, h3, h4, h5 { color: var(--mo-ink) !important; }
h1 { font-size: 24px !important; font-weight: 600 !important; letter-spacing: -.4px; }
h2 { font-size: 17px !important; font-weight: 600 !important; }
h3 { font-size: 14px !important; font-weight: 600 !important; }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {
  color: var(--mo-muted) !important; font-size: 12px !important; line-height: 1.65;
}

/* 侧边栏：鼠尾草绿 + 顶部品牌 + 分组导航 */
[data-testid="stSidebar"] {
  background: var(--mo-sage) !important;
  border-right: 1px solid #CEDCD1 !important;
  box-shadow: none !important;
}
[data-testid="stSidebar"] [data-testid="stSidebarContent"] {
  padding-top: 1.1rem !important;
}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] {
  border: none !important;
  background: transparent !important;
  border-radius: 9px !important;
  padding: 8px 12px !important;
  margin-bottom: 2px !important;
  min-height: 36px !important;
  color: #2B3F35 !important;
}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] p,
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"] span {
  color: #2B3F35 !important;
  font-size: 13px !important;
  font-weight: 500 !important;
}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"]:hover {
  background: rgba(255, 255, 255, 0.6) !important;
}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-current="page"],
[data-testid="stSidebar"] div:has(> div > .mo-nav-active-marker) + div [data-testid="stPageLink-NavLink"] {
  background: var(--mo-green) !important;
  box-shadow: 0 2px 8px rgba(31, 110, 80, 0.24) !important;
}
[data-testid="stSidebar"] [data-testid="stPageLink-NavLink"][aria-current="page"] *,
[data-testid="stSidebar"] div:has(> div > .mo-nav-active-marker) + div [data-testid="stPageLink-NavLink"] * {
  color: #FFFFFF !important;
  font-weight: 600 !important;
}

/* 卡片容器 (st.container(border=True)) */
[data-testid="stVerticalBlockBorderWrapper"] {
  background: var(--mo-white) !important;
  border: 1px solid var(--mo-line) !important;
  border-radius: 12px !important;
  box-shadow: var(--mo-shadow) !important;
  padding: 6px 8px;
}

/* 按钮：白底细边 / 主按钮森林绿 */
.stButton > button, .stFormSubmitButton > button, .stDownloadButton > button,
button[data-testid="baseButton-secondary"], button[data-testid="baseButton-primary"],
.block-container [data-testid="stPageLink-NavLink"] {
  border-radius: 8px !important;
  border: 1px solid #D5E0D7 !important;
  background: var(--mo-white) !important;
  color: var(--mo-ink) !important;
  font-size: 13px !important;
  font-weight: 500 !important;
  box-shadow: none !important;
  min-height: 38px;
  transition: background .18s, border-color .18s, color .18s;
}
.stButton > button:hover, .stFormSubmitButton > button:hover,
button[data-testid="baseButton-secondary"]:hover,
.block-container [data-testid="stPageLink-NavLink"]:hover {
  background: #F2F6F3 !important;
  border-color: #B9CCC0 !important;
  color: var(--mo-green) !important;
}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"],
button[data-testid="baseButton-primary"] {
  background: var(--mo-green) !important;
  border-color: var(--mo-green) !important;
  color: #FFFFFF !important;
  font-weight: 500 !important;
}
.stButton > button[kind="primary"] *, .stFormSubmitButton > button[kind="primary"] *,
button[data-testid="baseButton-primary"] * {
  color: #FFFFFF !important;
}
.stButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind="primary"]:hover,
button[data-testid="baseButton-primary"]:hover {
  background: var(--mo-green-dark) !important;
  border-color: var(--mo-green-dark) !important;
}
.stButton > button:focus-visible, .stFormSubmitButton > button:focus-visible {
  outline: 3px solid #67B49B !important; outline-offset: 2px;
}

/* 输入控件 */
input, textarea, [data-baseweb="input"], [data-baseweb="textarea"],
[data-baseweb="select"] > div, .stDateInput [data-baseweb="input"] {
  border-radius: 8px !important;
  border: 1px solid var(--mo-line-soft) !important;
  background: var(--mo-white) !important;
  color: var(--mo-ink) !important;
  box-shadow: none !important;
}
input:focus, textarea:focus, [data-baseweb="input"]:focus-within,
[data-baseweb="select"] > div:focus-within {
  border-color: var(--mo-green) !important;
  box-shadow: 0 0 0 3px #E6F0EA !important;
}
[data-baseweb="tag"] {
  border-radius: 6px !important; background: var(--mo-mint) !important;
  border: 1px solid #CBE0D2 !important;
}
[data-baseweb="tag"] span { color: var(--mo-green) !important; font-weight: 500; }
[data-baseweb="popover"], [data-baseweb="menu"] { border-radius: 10px !important; }
label, .stSelectbox label, .stTextInput label, .stMultiSelect label, .stSlider label {
  font-weight: 500 !important; font-size: 12px !important; color: #4A5E54 !important;
}

/* 原生 metric 兜底样式 */
[data-testid="stMetric"] {
  background: var(--mo-white);
  border: 1px solid var(--mo-line);
  border-radius: 12px;
  box-shadow: var(--mo-shadow);
  padding: 16px 18px;
}
[data-testid="stMetricLabel"] p {
  font-size: 12px !important; font-weight: 500 !important;
  color: var(--mo-muted) !important;
}
[data-testid="stMetricValue"] {
  color: var(--mo-ink) !important; font-weight: 600 !important;
  font-size: 24px !important; line-height: 1.3;
}

/* 折叠面板 */
[data-testid="stExpander"] details {
  border: 1px solid var(--mo-line) !important;
  border-radius: 12px !important;
  background: var(--mo-white) !important;
  box-shadow: var(--mo-shadow);
}
[data-testid="stExpander"] summary { font-weight: 500 !important; font-size: 13px !important; }
[data-testid="stExpander"] summary:hover { color: var(--mo-green) !important; }

/* 图片 */
[data-testid="stImage"] img {
  border-radius: 10px !important;
  border: 1px solid var(--mo-line);
}

/* 提示条 */
[data-testid="stAlert"] {
  border-radius: 10px !important;
  border: 1px solid #D3E4D7 !important;
  background: #EDF5EF !important;
  box-shadow: none;
}
[data-testid="stAlert"] p { color: #2D5342 !important; font-size: 13px !important; line-height: 1.6; }

/* 表格 */
[data-testid="stDataFrame"], [data-testid="stTable"] {
  border: 1px solid var(--mo-line); border-radius: 10px; overflow: hidden;
  background: var(--mo-white);
}

/* 分隔线、滑杆 */
hr { border-color: var(--mo-line) !important; border-width: 1px !important; opacity: 1 !important; margin: 1rem 0 !important; }
[data-testid="stSlider"] [data-baseweb="slider"] div[role="slider"] {
  border: 2px solid #FFFFFF !important; background: var(--mo-green) !important;
  box-shadow: 0 2px 8px rgba(31, 110, 80, .35) !important;
}
[data-testid="stSlider"] [data-baseweb="slider"] > div > div { background: var(--mo-green) !important; }

/* 代码块 */
code, pre, .stCode { border-radius: 8px !important; }
pre { border: 1px solid var(--mo-line) !important; background: #F5F8F5 !important; }
code { color: #1F6E50 !important; background: #EAF2EC !important; }

/* 标签页 */
[data-testid="stTabs"] [data-baseweb="tab-list"] {
  gap: 6px;
  border-bottom: 1px solid var(--mo-line);
  padding-bottom: 4px;
}
[data-testid="stTabs"] button {
  font-size: 13px; font-weight: 500;
  border-radius: 8px 8px 0 0 !important;
  padding: 6px 14px;
}
[data-testid="stTabs"] [aria-selected="true"] {
  color: var(--mo-green) !important;
  font-weight: 600 !important;
}

/* 复选框 / 单选框 */
[data-testid="stCheckbox"] label span, [data-testid="stRadio"] label span {
  font-size: 13px !important;
}
[data-baseweb="checkbox"] [aria-checked="true"] > div,
[data-baseweb="radio"] [aria-checked="true"] > div {
  background-color: var(--mo-green) !important; border-color: var(--mo-green) !important;
}
</style>
"""


def _nav_group_label(text):
    st.markdown(
        f'<div style="font-size:11px;font-weight:600;color:#556B5F;'
        f'padding:10px 10px 4px;letter-spacing:.4px">{text}</div>',
        unsafe_allow_html=True,
    )


def _nav_item(page_path, label, icon, active_key, item_key):
    is_active = active_key == item_key
    if is_active:
        st.markdown('<div class="mo-nav-active-marker" style="display:none"></div>', unsafe_allow_html=True)
    try:
        st.page_link(page_path, label=label, icon=icon, use_container_width=True)
    except KeyError:
        st.caption(f"{icon} {label}")


def _render_sidebar_nav(active_page=""):
    """在侧边栏顶部渲染品牌与分组导航（替代默认丑陋的文件名列表）。"""
    with st.sidebar:
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:10px;padding:4px 6px 14px;'
            f'border-bottom:1px solid #C8D9CC;margin-bottom:6px">'
            f'<div style="width:32px;height:32px;border-radius:9px;background:{GREEN};'
            f'display:flex;align-items:center;justify-content:center;color:#fff;'
            f'font-weight:700;font-size:15px;box-shadow:0 2px 6px rgba(31,110,80,.25)">M</div>'
            f'<div>'
            f'<div style="font-size:15px;font-weight:700;color:{INK};line-height:1.2">MediaOrganizer Pro</div>'
            f'<div style="font-size:11px;color:#52695D">本地智能相册整理</div>'
            f'</div>'
            f'</div>',
            unsafe_allow_html=True,
        )
        _nav_item("app.py", "媒体库概览", "🏠", active_page, "home")

        _nav_group_label("核心流程")
        _nav_item("pages/1_本地媒体扫描.py", "本地媒体扫描", "📂", active_page, "scan")
        _nav_item("pages/2_重复检测.py", "重复检测", "🔍", active_page, "dedup")
        _nav_item("pages/3_媒体浏览与照片组.py", "媒体浏览与照片组", "🖼️", active_page, "gallery")
        _nav_item("pages/4_AI合成.py", "AI 最佳瞬间合成", "🪄", active_page, "ai")

        _nav_group_label("结果管理")
        _nav_item("pages/5_结果管理与选片.py", "结果管理与选片", "✨", active_page, "select")


def apply_theme(page_title, page_icon="🗂️", layout="wide", active_page=""):
    """设置页面基础配置并注入统一主题，应在每个页面开头调用一次。"""
    st.set_page_config(page_title=page_title, page_icon=page_icon, layout=layout)
    st.markdown(_CSS, unsafe_allow_html=True)
    _render_sidebar_nav(active_page)


def page_header(eyebrow, title, subtitle=""):
    """页面头：简洁主标题 + 用户向副标题。"""
    subtitle_html = (
        f'<div style="font-size:13px;color:{MUTED};line-height:1.55;margin-top:4px;'
        f'max-width:780px">{subtitle}</div>'
    ) if subtitle else ""
    st.markdown(
        f'<div style="margin-bottom:14px">'
        f'<div style="font-size:24px;font-weight:600;letter-spacing:-.4px;'
        f'line-height:1.3;color:{INK}">{title}</div>'
        f'{subtitle_html}</div>',
        unsafe_allow_html=True,
    )


def workflow_stepper(active_step=1):
    """顶部五步流程条：所有步骤统一带编号圆标/完成钩，等距连接。"""
    items_html = []
    for index, (step_no, label) in enumerate(WORKFLOW_STEPS):
        if step_no < active_step:
            pill = (
                f'<div style="display:flex;align-items:center;gap:7px;white-space:nowrap">'
                f'<span style="width:22px;height:22px;border-radius:50%;background:{MINT};'
                f'color:{GREEN};display:inline-flex;align-items:center;justify-content:center;'
                f'font-size:12px;font-weight:700">✓</span>'
                f'<span style="font-size:13px;font-weight:500;color:{INK}">{step_no}. {label}</span>'
                f'</div>'
            )
        elif step_no == active_step:
            pill = (
                f'<div style="background:{GREEN};color:#FFFFFF;padding:6px 14px;'
                f'border-radius:8px;font-size:13px;font-weight:600;white-space:nowrap;'
                f'display:flex;align-items:center;gap:6px;'
                f'box-shadow:0 2px 8px rgba(31,110,80,.22)">'
                f'<span style="width:18px;height:18px;border-radius:50%;background:rgba(255,255,255,.22);'
                f'display:inline-flex;align-items:center;justify-content:center;font-size:11px">{step_no}</span>'
                f'<span>{label}</span></div>'
            )
        else:
            pill = (
                f'<div style="display:flex;align-items:center;gap:7px;white-space:nowrap">'
                f'<span style="width:22px;height:22px;border-radius:50%;background:#EEF2EF;'
                f'color:{MUTED};display:inline-flex;align-items:center;justify-content:center;'
                f'font-size:11px;font-weight:600">{step_no}</span>'
                f'<span style="font-size:13px;font-weight:500;color:{MUTED}">{label}</span>'
                f'</div>'
            )
        items_html.append(pill)
        if index < len(WORKFLOW_STEPS) - 1:
            line_color = "#9EC4B2" if step_no < active_step else "#DCE4DE"
            items_html.append(
                f'<div style="flex:1;height:2px;background:{line_color};min-width:16px"></div>'
            )

    st.markdown(
        f'<div style="background:{WHITE};border:1px solid {LINE};border-radius:12px;'
        f'box-shadow:{SHADOW};padding:12px 22px;margin-bottom:16px;'
        f'display:flex;align-items:center;justify-content:space-between;gap:12px;overflow-x:auto">'
        f'{"".join(items_html)}</div>',
        unsafe_allow_html=True,
    )


def kpi_card(label, value, tone="green", icon="folder"):
    """渲染带柔和图标徽章的 KPI 卡片（对齐图 1 质感 + 图 3 绿色调）。"""
    tones = {
        "green": ("#E6F3EC", "#1F6E50"),
        "blue": ("#EAF2FE", "#1D5FD6"),
        "amber": ("#FEF4E4", "#B76E14"),
        "purple": ("#EFEBFB", "#6D4AFF"),
    }
    bg, fg = tones.get(tone, tones["green"])
    svg = _KPI_ICONS.get(icon, _KPI_ICONS["folder"])
    st.markdown(
        f'<div style="background:{WHITE};border:1px solid {LINE};border-radius:12px;'
        f'box-shadow:{SHADOW};padding:16px 18px;margin-bottom:12px">'
        f'<div style="display:flex;align-items:center;gap:10px;margin-bottom:10px">'
        f'<div style="width:32px;height:32px;border-radius:8px;background:{bg};color:{fg};'
        f'display:flex;align-items:center;justify-content:center;flex-shrink:0">{svg}</div>'
        f'<span style="font-size:13px;font-weight:500;color:{MUTED}">{label}</span>'
        f'</div>'
        f'<div style="font-size:26px;font-weight:700;color:{INK};letter-spacing:-.5px;line-height:1.2">{value}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def section_label(text, hint=""):
    """区块小标题：15px 标题 + 右侧说明。"""
    hint_html = (
        f'<span style="font-size:12px;color:{MUTED};margin-left:10px">{hint}</span>'
    ) if hint else ""
    st.markdown(
        f'<div style="display:flex;align-items:baseline;margin:8px 0 12px">'
        f'<span style="font-size:15px;font-weight:600;color:{INK}">{text}</span>'
        f'{hint_html}</div>',
        unsafe_allow_html=True,
    )


def hero_banner(kicker, title, description, action_hint=""):
    """首页隐私声明横幅：柔和浅绿渐变卡片。"""
    hint_html = (
        f'<div style="font-size:12px;color:{GREEN};margin-top:10px;'
        f'background:rgba(255,255,255,0.75);border:1px solid #C8DDD0;border-radius:8px;'
        f'display:inline-block;padding:5px 12px;font-weight:500">{action_hint}</div>'
    ) if action_hint else ""
    st.markdown(
        f'<div style="position:relative;overflow:hidden;'
        f'background:linear-gradient(105deg,#E7F1EA,#F0F6F1 60%,#E3EFE6);'
        f'border:1px solid #D3E3D7;border-radius:12px;padding:18px 22px;'
        f'margin-bottom:16px">'
        f'<div style="font-size:11px;font-weight:600;letter-spacing:1.2px;color:{GREEN};'
        f'margin-bottom:5px">{kicker}</div>'
        f'<div style="font-size:18px;font-weight:600;color:{INK}">{title}</div>'
        f'<div style="font-size:13px;color:#4F655A;margin-top:5px;'
        f'max-width:740px;line-height:1.6">{description}</div>'
        f'{hint_html}</div>',
        unsafe_allow_html=True,
    )


def empty_state_card(title, description):
    """带图标的柔和空状态提示块。"""
    st.markdown(
        f'<div style="text-align:center;padding:28px 16px;background:#FAFBF9;'
        f'border:1px dashed #D3DFD6;border-radius:10px;margin:6px 0">'
        f'<div style="width:40px;height:40px;border-radius:10px;background:{MINT};color:{GREEN};'
        f'display:inline-flex;align-items:center;justify-content:center;margin-bottom:10px">'
        f'{_KPI_ICONS["image"]}</div>'
        f'<div style="font-size:14px;font-weight:600;color:{INK};margin-bottom:4px">{title}</div>'
        f'<div style="font-size:12px;color:{MUTED}">{description}</div>'
        f'</div>',
        unsafe_allow_html=True,
    )


def badge_html(text, tone="green"):
    """生成统一风格的圆角状态徽章 HTML。"""
    tones = {
        "green": ("#E6F3EC", "#1F6E50", "#CBE3D5"),
        "purple": ("#EFEBFB", "#6D4AFF", "#DFD7F7"),
        "amber": ("#FEF4E4", "#B76E14", "#F7E2BE"),
        "blue": ("#EAF2FE", "#1D5FD6", "#CFE0FC"),
        "neutral": ("#F1F4F2", "#5A6B62", "#DFE5E1"),
    }
    bg, fg, bd = tones.get(tone, tones["neutral"])
    return (
        f'<span style="display:inline-block;padding:2px 9px;border-radius:999px;'
        f'font-size:11px;font-weight:600;background:{bg};color:{fg};'
        f'border:1px solid {bd};white-space:nowrap">{text}</span>'
    )


def format_file_size(size_bytes):
    """把字节数格式化为易读的文件大小。"""
    if not size_bytes:
        return "0 B"
    size = float(size_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{size:.1f} TB"
