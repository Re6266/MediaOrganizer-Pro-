# Streamlit UI 开发规范
- 修改界面前优先遵循项目内的 `.streamlit/config.toml` 与持久化设计规范，不随意引入体系外颜色。
- 保留 `app.py` + `pages/` 多页路由结构，通过 `showSidebarNavigation = false` 与 `ui/components.py` 渲染分组 `st.page_link`，不改写成 `st.navigation`（避免破坏 `desktop_launcher.py` 与 `AppTest` 路径契约）。
- 优先使用 Streamlit 官方原生布局与主题参数（`st.container(border=True)`、`st.dialog`、`st.fragment`），不引入 Tailwind 类名。
- 自定义 CSS 必须通过组件 `key` 对应的 `.st-key-` 选择器局部注入，禁止大面积覆写 Streamlit 内部全局 DOM 类名。
- 新增页面或图表时，主动复用 `config.toml` 中的图表色板与 `ui/components.py` 统一组件，保持指标卡间距一致。
- 任何页面 UI 修改完成后，须以后台进程启动本地服务并在 `1440×900` 真实浏览器中截图自检（无空图标、无按钮换行挤压、无 Console/终端警告、缩略图正常），验收通过后关闭临时进程再交付。

# 交接文档维护规范
- 每完成一个阶段性大步（例如页面重构收官、核心模块联调通过或测试基线变更），必须同步更新 `docs/历史归档/HANDOFF.md`，确保进度、已改文件清单、验收结果与后续待办始终准确。
