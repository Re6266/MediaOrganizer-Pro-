"""统一界面主题：把 prototype/MediaOrganizer-Pro-浅色简洁版.html 的视觉语言映射到 Streamlit。

只改样式，不改业务逻辑与数据流，因此不影响既有页面结构与后续模块计划。
设计令牌（--ink/--green/--mint/--line/--bg/--shadow）与原型 :root 保持一致。
"""

import streamlit as st

# 与 prototype/MediaOrganizer-Pro-浅色简洁版.html 的 :root 一致（适当加深辅助色提升可读性）
INK = "#24332f"
MUTED = "#566660"
GREEN = "#27836a"
GREEN_DARK = "#176850"
MINT = "#e8f3ed"
LINE = "#e8ece9"
BG = "#f6f8f7"
WHITE = "#ffffff"
SHADOW = "0 8px 28px rgba(38,59,46,.06)"
LINE_SOFT = "#dde5df"

_CSS = """
<style>
:root {
  --mo-ink: #24332f;
  --mo-muted: #566660;
  --mo-green: #27836a;
  --mo-green-dark: #176850;
  --mo-mint: #e8f3ed;
  --mo-line: #e8ece9;
  --mo-line-soft: #dde5df;
  --mo-bg: #f6f8f7;
  --mo-white: #ffffff;
  --mo-shadow: 0 8px 28px rgba(38,59,46,.06);
}

html, body, .stApp, [data-testid="stAppViewContainer"] {
  background: var(--mo-bg) !important;
  color: var(--mo-ink);
  font-family: 'Noto Sans SC', 'Microsoft YaHei', 'PingFang SC', sans-serif;
  font-size: 14px;
  -webkit-font-smoothing: antialiased;
}
[data-testid="stHeader"] { background: transparent !important; }
#MainMenu, footer { visibility: hidden; }
.block-container { padding-top: 2rem; padding-bottom: 3rem; max-width: 1420px; }

/* 标题层级 */
h1, h2, h3, h4, h5 { color: var(--mo-ink) !important; }
h1 { font-size: 26px !important; font-weight: 600 !important; letter-spacing: -.4px; }
h2 { font-size: 18px !important; font-weight: 600 !important; }
h3 { font-size: 15px !important; font-weight: 600 !important; }
p, li, label, span, div { color: var(--mo-ink); }
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {
  color: var(--mo-muted) !important; font-size: 13px !important; line-height: 1.65;
}

/* 侧边栏：白底 + 右侧细线 */
[data-testid="stSidebar"] {
  background: var(--mo-white) !important;
  border-right: 1px solid var(--mo-line);
  box-shadow: none !important;
}
[data-testid="stSidebar"] * { color: #3d4f47; }
[data-testid="stSidebarNav"] { padding-top: 10px; }
[data-testid="stSidebarNav"] ul { gap: 4px; }
[data-testid="stSidebarNav"] a {
  border-radius: 7px !important;
  padding: 9px 12px;
  font-size: 13px;
  font-weight: 500;
  transition: background .18s, color .18s;
}
[data-testid="stSidebarNav"] a:hover { background: #f4f8f5; }
[data-testid="stSidebarNav"] a[aria-current="page"] {
  background: var(--mo-mint);
}
[data-testid="stSidebarNav"] a[aria-current="page"] span {
  color: var(--mo-green-dark) !important; font-weight: 600;
}

/* 按钮：白底细边 / 主按钮绿底白字（兼容普通按钮与表单提交按钮，保证子元素 p/span 也为纯白） */
.stButton > button, .stFormSubmitButton > button, .stDownloadButton > button,
button[data-testid="baseButton-secondary"], button[data-testid="baseButton-primary"],
button[data-testid="stBaseButton-secondary"], button[data-testid="stBaseButton-primary"],
button[data-testid="stBaseButton-secondaryFormSubmit"], button[data-testid="stBaseButton-primaryFormSubmit"] {
  border-radius: 7px !important;
  border: 1px solid #d5e0d8 !important;
  background: var(--mo-white) !important;
  color: var(--mo-ink) !important;
  font-size: 13px !important;
  font-weight: 500 !important;
  box-shadow: none !important;
  min-height: 38px;
  transition: background .18s, border-color .18s;
}
.stButton > button:hover, .stFormSubmitButton > button:hover,
button[data-testid="baseButton-secondary"]:hover, button[data-testid="stBaseButton-secondary"]:hover,
button[data-testid="stBaseButton-secondaryFormSubmit"]:hover {
  background: #f4f8f5 !important;
  border-color: #b7ccc0 !important;
  color: var(--mo-green-dark) !important;
}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"],
button[data-testid="baseButton-primary"], button[data-testid="stBaseButton-primary"],
button[data-testid="stBaseButton-primaryFormSubmit"] {
  background: var(--mo-green) !important;
  border-color: var(--mo-green) !important;
  color: #ffffff !important;
  font-weight: 600 !important;
}
.stButton > button[kind="primary"] p, .stButton > button[kind="primary"] span,
.stFormSubmitButton > button[kind="primary"] p, .stFormSubmitButton > button[kind="primary"] span,
button[data-testid="baseButton-primary"] p, button[data-testid="baseButton-primary"] span,
button[data-testid="stBaseButton-primary"] p, button[data-testid="stBaseButton-primary"] span,
button[data-testid="stBaseButton-primaryFormSubmit"] p, button[data-testid="stBaseButton-primaryFormSubmit"] span {
  color: #ffffff !important;
}
.stButton > button[kind="primary"]:hover, .stFormSubmitButton > button[kind="primary"]:hover,
button[data-testid="baseButton-primary"]:hover, button[data-testid="stBaseButton-primary"]:hover,
button[data-testid="stBaseButton-primaryFormSubmit"]:hover {
  background: var(--mo-green-dark) !important;
  border-color: var(--mo-green-dark) !important;
  color: #ffffff !important;
}
.stButton > button[kind="primary"]:hover p, .stButton > button[kind="primary"]:hover span,
.stFormSubmitButton > button[kind="primary"]:hover p, .stFormSubmitButton > button[kind="primary"]:hover span,
button[data-testid="baseButton-primary"]:hover p, button[data-testid="baseButton-primary"]:hover span,
button[data-testid="stBaseButton-primary"]:hover p, button[data-testid="stBaseButton-primary"]:hover span,
button[data-testid="stBaseButton-primaryFormSubmit"]:hover p, button[data-testid="stBaseButton-primaryFormSubmit"]:hover span {
  color: #ffffff !important;
}
.stButton > button:disabled, .stFormSubmitButton > button:disabled {
  opacity: 0.55 !important;
}
.stButton > button:focus-visible, .stFormSubmitButton > button:focus-visible {
  outline: 3px solid #67b49b !important; outline-offset: 2px;
}

/* 输入控件 */
input, textarea, [data-baseweb="input"], [data-baseweb="textarea"],
[data-baseweb="select"] > div, .stDateInput [data-baseweb="input"] {
  border-radius: 7px !important;
  border: 1px solid var(--mo-line-soft) !important;
  background: var(--mo-white) !important;
  color: var(--mo-ink) !important;
  box-shadow: none !important;
}
input:focus, textarea:focus, [data-baseweb="input"]:focus-within,
[data-baseweb="select"] > div:focus-within {
  border-color: #91b29e !important;
  box-shadow: 0 0 0 3px #eef4ee !important;
}
[data-baseweb="tag"] {
  border-radius: 4px !important; background: var(--mo-mint) !important;
  border: 1px solid #d7e6dc !important;
}
[data-baseweb="tag"] span { color: var(--mo-green-dark) !important; font-weight: 500; }
[data-baseweb="popover"], [data-baseweb="menu"] { border-radius: 8px !important; }
label, .stSelectbox label, .stTextInput label, .stMultiSelect label, .stSlider label {
  font-weight: 500 !important; font-size: 13px !important; color: #364941 !important;
}

/* 指标卡：白卡 + 细边 + 极淡投影 */
[data-testid="stMetric"] {
  background: var(--mo-white);
  border: 1px solid var(--mo-line);
  border-radius: 10px;
  box-shadow: var(--mo-shadow);
  padding: 14px 16px;
}
[data-testid="stMetricLabel"] p {
  font-size: 12px !important; font-weight: 500 !important;
  color: var(--mo-muted) !important;
}
[data-testid="stMetricValue"] {
  color: var(--mo-ink) !important; font-weight: 600 !important;
  font-size: 22px !important; line-height: 1.3; letter-spacing: -.5px;
}

/* 折叠面板 */
[data-testid="stExpander"] details {
  border: 1px solid var(--mo-line) !important;
  border-radius: 10px !important;
  background: var(--mo-white) !important;
  box-shadow: var(--mo-shadow);
}
[data-testid="stExpander"] summary { font-weight: 500 !important; font-size: 13px !important; color: var(--mo-ink) !important; }
[data-testid="stExpander"] summary:hover { color: var(--mo-green-dark) !important; }

/* 图片：圆角，保持比例不裁剪 */
[data-testid="stImage"] img {
  border-radius: 9px !important;
  border: 1px solid var(--mo-line);
  box-shadow: var(--mo-shadow);
  object-fit: contain;
}

/* 提示条：浅绿 notice 风格，文字加深更易读 */
[data-testid="stAlert"] {
  border-radius: 8px !important;
  border: 1px solid #d6e4d5 !important;
  background: #edf4eb !important;
  box-shadow: none;
}
[data-testid="stAlert"] p { color: #2b4439 !important; font-size: 13px !important; line-height: 1.65; }
[data-testid="stNotification"] { border-radius: 9px !important; }

/* 表格 */
[data-testid="stDataFrame"], [data-testid="stTable"] {
  border: 1px solid var(--mo-line); border-radius: 10px; overflow: hidden;
  box-shadow: var(--mo-shadow);
}

/* 分隔线、滑杆 */
hr { border-color: var(--mo-line) !important; border-width: 1px !important; opacity: 1 !important; }
[data-testid="stSlider"] [data-baseweb="slider"] div[role="slider"] {
  border: 2px solid #fff !important; background: var(--mo-green) !important;
  box-shadow: 0 2px 8px rgba(39,131,106,.35) !important;
}
[data-testid="stSlider"] [data-testid="stTickBar"] { color: var(--mo-muted); }
[data-testid="stSlider"] [data-baseweb="slider"] > div > div { background: var(--mo-green) !important; }

/* 代码块与路径展示 */
code, pre, .stCode { border-radius: 7px !important; }
pre { border: 1px solid var(--mo-line) !important; background: #f7f9f7 !important; }
code { color: #2d624a !important; background: #eef4ef !important; }

/* 标签页 */
[data-testid="stTabs"] button { font-size: 14px !important; font-weight: 600 !important; }
[data-testid="stTabs"] [aria-selected="true"] { color: var(--mo-green-dark) !important; }

/* 复选框 / 单选框 */
[data-testid="stCheckbox"] label span, [data-testid="stRadio"] label span {
  font-size: 13px !important;
  color: var(--mo-ink) !important;
}
[data-baseweb="checkbox"] [aria-checked="true"] > div,
[data-baseweb="radio"] [aria-checked="true"] > div {
  background-color: var(--mo-green) !important; border-color: var(--mo-green) !important;
}
[data-testid="stToast"] { border-radius: 9px !important; border: 1px solid var(--mo-line) !important; }

/* 弹窗：浅色白底、高对比文字、限制图片高度避免撑爆视口 */
[data-testid="stDialog"] [role="dialog"] {
  background: var(--mo-white) !important;
  color: var(--mo-ink) !important;
  border: 1px solid var(--mo-line) !important;
  border-radius: 12px !important;
}
[data-testid="stDialog"] [role="dialog"] h1,
[data-testid="stDialog"] [role="dialog"] h2,
[data-testid="stDialog"] [role="dialog"] h3,
[data-testid="stDialog"] [role="dialog"] p,
[data-testid="stDialog"] [role="dialog"] span,
[data-testid="stDialog"] [role="dialog"] div {
  color: var(--mo-ink);
}
[data-testid="stDialog"] [data-testid="stImage"] img {
  max-height: 46vh !important;
  width: auto !important;
  max-width: 100% !important;
  margin: 0 auto !important;
  display: block !important;
}
[data-testid="stDialog"] [role="dialog"] button[aria-label="Close"] {
  color: var(--mo-ink) !important;
  background: #edf2ee !important;
  border: 1px solid var(--mo-line) !important;
  border-radius: 999px !important;
  opacity: 1 !important;
}
[data-testid="stDialog"] [role="dialog"] button[aria-label="Close"]:hover {
  background: #dce7df !important;
}
[data-testid="stDialog"] [role="dialog"] button[aria-label="Close"] svg {
  fill: var(--mo-ink) !important;
  color: var(--mo-ink) !important;
}
input::placeholder,
textarea::placeholder {
  color: #6b7b74 !important;
  opacity: 1 !important;
}
[data-testid="stPopover"] button,
[data-testid="stPopoverButton"] {
  background: var(--mo-white) !important;
  color: var(--mo-ink) !important;
  border: 1px solid var(--mo-line) !important;
  border-radius: 9px !important;
}
[data-testid="stPopover"] button *,
[data-testid="stPopoverButton"] * {
  color: var(--mo-ink) !important;
  fill: var(--mo-ink) !important;
}
[data-baseweb="popover"],
[data-baseweb="popover"] > div,
[data-testid="stPopoverBody"],
[data-baseweb="menu"],
[data-baseweb="menu"] > div,
[data-baseweb="menu"] ul,
[data-baseweb="menu"] li,
ul[role="listbox"],
ul[role="listbox"] li,
[role="option"],
[data-testid="stToast"],
[data-testid="stToast"] > div {
  background: var(--mo-white) !important;
  background-color: var(--mo-white) !important;
  color: var(--mo-ink) !important;
}
[data-baseweb="popover"],
[data-baseweb="menu"],
ul[role="listbox"] {
  border: 1px solid var(--mo-line) !important;
}
[data-baseweb="menu"] li:hover,
[data-baseweb="menu"] [aria-selected="true"],
[role="option"]:hover,
[role="option"][aria-selected="true"] {
  background: var(--mo-green-tint) !important;
  background-color: var(--mo-green-tint) !important;
}
[data-baseweb="popover"] *,
[data-baseweb="menu"] *,
ul[role="listbox"] *,
[role="option"] *,
[data-testid="stToast"] * {
  color: var(--mo-ink) !important;
}
</style>
"""


def apply_theme(page_title, page_icon="🗂️", layout="wide"):
    """设置页面基础配置并注入统一主题，应在每个页面开头调用一次。"""
    st.set_page_config(page_title=page_title, page_icon=page_icon, layout=layout)
    st.markdown(_CSS, unsafe_allow_html=True)


def page_header(eyebrow, title, subtitle=""):
    """页面头：可选导语 + 26px 标题 + 清晰副标题。"""
    eyebrow_html = (
        f'<div style="font-size:11px;font-weight:600;letter-spacing:1.4px;'
        f'color:#4e7762;margin-bottom:6px">{eyebrow}</div>'
    ) if eyebrow else ""
    subtitle_html = (
        f'<div style="font-size:14px;color:{MUTED};line-height:1.65;margin-top:6px;'
        f'max-width:820px">{subtitle}</div>'
    ) if subtitle else ""
    st.markdown(
        f'<div style="margin-bottom:20px">'
        f'{eyebrow_html}'
        f'<div style="font-size:26px;font-weight:600;letter-spacing:-.4px;'
        f'line-height:1.35;color:{INK}">{title}</div>'
        f'{subtitle_html}</div>',
        unsafe_allow_html=True,
    )


def section_label(text, hint=""):
    """区块小标题：标题独占一行绝不被长说明挤断，说明文字自然置于下方。"""
    hint_html = (
        f'<div style="font-size:13px;color:{MUTED};line-height:1.6;margin-top:4px">{hint}</div>'
    ) if hint else ""
    st.markdown(
        f'<div style="margin:22px 0 12px">'
        f'<div style="font-size:17px;font-weight:600;line-height:1.4;color:{INK}">{text}</div>'
        f'{hint_html}</div>',
        unsafe_allow_html=True,
    )


def hero_banner(kicker, title, description, action_hint=""):
    """首页横幅（对应原型 .hero）：浅绿渐变 + 装饰圆环。"""
    hint_html = (
        f'<div style="font-size:10px;color:#4e7754;margin-top:14px;'
        f'background:#ffffff60;border:1px solid #cbdcc9;border-radius:6px;'
        f'display:inline-block;padding:6px 10px">{action_hint}</div>'
    ) if action_hint else ""
    st.markdown(
        f'<div style="position:relative;overflow:hidden;'
        f'background:linear-gradient(105deg,#e8f1e8,#eef4e9 58%,#e1ede4);'
        f'border:1px solid #dfe9de;border-radius:12px;padding:24px 28px;'
        f'margin-bottom:22px">'
        f'<div style="height:290px;width:290px;border:1px solid rgba(199,216,199,.45);'
        f'border-radius:50%;position:absolute;right:40px;top:-110px"></div>'
        f'<div style="font-size:9px;letter-spacing:2px;color:#6b9375;'
        f'margin-bottom:10px;position:relative">{kicker}</div>'
        f'<div style="font-size:21px;font-weight:500;letter-spacing:.3px;'
        f'color:{INK};position:relative">{title}</div>'
        f'<div style="font-size:11px;color:#879b86;margin-top:10px;'
        f'max-width:620px;line-height:1.9;position:relative">{description}</div>'
        f'{hint_html}</div>',
        unsafe_allow_html=True,
    )
