# MediaOrganizer-Pro 第 6 周 → 第 7 周交接文档（Handoff）

> 更新时间：2026-12-04 18:25（完成 Windows x64 桌面测试版 `v0.6.0-beta.1` 双产物构建、实机验收与交接）  
> 第 6 周负责人（F13–F16）：**李馨瑶**  
> 第 7 周接手负责人：**张璐**

---

## 0. Windows 桌面测试版交付（`v0.6.0-beta.1`，本地交付未推送）

- **构建基线**：
  - 仓库路径：`D:\MediaOrganizer-Pro`
  - 打包分支：`release/v0.6.0-beta.1`（基于 `66f0c800712eb346006acacb370d6dd15f2b0969` — `chore: snapshot week6-integration UI polish before desktop packaging`，完整保留新版 UI 改动）
  - 远程状态：仅本地完成代码调整、双产物构建与实机验收，**未执行 `git push`、未打远程标签、未发布 GitHub Release**。
- **改动与新增文件清单**：
  - 修改：`config.py`（打包态默认数据目录切至 `%LOCALAPPDATA%\MediaOrganizer-Pro\`，开发态保持 `BASE_DIR/data`）、`desktop_launcher.py`（`pywebview + WebView2` 独立桌面窗口、开启 `webview.settings["ALLOW_DOWNLOADS"] = True` 支持全站 7 处导出/下载弹出原生「另存为」框、无黑框启动 `127.0.0.1` 随机端口 Streamlit `app.py`、品牌图标与山湖启动封面、失败页含原因与日志路径、Win32 Job Object + 关窗事件回收后台进程、WebView2 缺失中文提示与官方下载引导；修复 `pywebview 6.1` 下 `js_api` 公开属性 `window` 递归反射导致 UI 线程假死的问题）、`ui/components.py`（将侧边栏底部「系统设置」三条目升级为真正可点击的 `st.popover` 轻量气泡弹窗：检测规则含 SHA-256/pHash ≤ 15 与「重复检测」快捷入口、本地引擎动态展示只读索引/pHash/人脸定位/区域分割/DeepSeek 配置状态、关于我们展示版本与本地隐私承诺；并通过 `::after` 底层伪元素与顶部羽化遮罩稳定恢复底部 `sidebar_scenery.png` 松林远山背景，不遮挡点击；55/55 单测与 `1440×900` 浏览器点击验收通过）、`pages/4_AI合成.py`（重塑「3. 快速合成（一句话）」交互与视觉布局：将多行指令输入框 `compose_command_text` 提至卡片 C 位，下方新增「快捷指令积木」照片序号/调整项拼装器与 `强度 50%`/`强度 80%`/`自然柔和`/`清空指令` 一键芯片；以 6 枚横向紧凑「场景灵感胶囊」替代原 3 条长灰条并保留 `example_0..2` 键名；「解析方式」单选收敛为单行横向排布；接入页面内 DeepSeek API 密钥直配与模型自动拉取切换卡片，写入 `os.environ` 并本地持久化至 `DATA_DIR/.env` 即刻生效无需重启；55/55 单测与 `1440×900` 浏览器点选+解析闭环验收通过，0 ConsoleError）、`modules/face_landmark.py`、`modules/face_mesh.py`、`modules/region_transfer.py`（模型相对路径兼容打包目录）、`modules/llm_client.py`（支持从 `%LOCALAPPDATA%\MediaOrganizer-Pro\.env` 读取配置）、`.gitignore`（忽略 `dist/`、`build_cache/`）。
  - 新增：`packaging/build_windows.ps1`（可重复执行的一键构建脚本，使用嵌入式 Python 3.11.9 + 锁定依赖、净度检查、同步生成 ZIP / Setup.exe / SHA256SUMS）、`packaging/launcher_stub.cs`（原生无黑框 `MediaOrganizer-Pro.exe` 启动壳，隔离宿主机 Python 环境变量并绑定 Win32 Job Object）、`packaging/MediaOrganizer-Pro.iss`（Inno Setup 6 脚本，默认当前用户免 UAC 安装、开始菜单入口、桌面快捷方式默认不勾选、卸载保留用户数据、安装前检测 WebView2）、`packaging/requirements-desktop.txt`、`packaging/requirements-desktop.lock.txt`、`packaging/README-Windows.txt`、`static/assets/app_icon.ico`（由项目现有品牌山湖图标 `static/assets/app_logo.png` 生成；用户消息未读取到额外附件）。
- **交付产物（由同一份干净 staging 目录 `D:\MediaOrganizer-Pro\dist\MediaOrganizer-Pro-0.6.0-beta.1-Windows-x64` 生成）**：
  - 免安装 ZIP：`D:\MediaOrganizer-Pro\dist\MediaOrganizer-Pro-0.6.0-beta.1-Windows-x64.zip`
    - 大小：`225,885,177` 字节（`215.42 MB`）
    - SHA-256：`52c3ab756375c7c056fcf08e815448402be320532f7c14036a920f45d8083828`
  - 安装包 Setup.exe：`D:\MediaOrganizer-Pro\dist\MediaOrganizer-Pro-0.6.0-beta.1-Windows-x64-Setup.exe`
    - 大小：`162,027,400` 字节（`154.52 MB`）
    - SHA-256：`ad432251bfc0c9c086e5bdf9a014008489849b90c3c458301e95f34723eef470`
  - 校验清单与预发布说明：`D:\MediaOrganizer-Pro\dist\SHA256SUMS.txt`、`D:\MediaOrganizer-Pro\dist\RELEASE_NOTES_v0.6.0-beta.1.md`
- **实机验收结果（基于最终产物）**：
  - [x] **单元测试基线**：55/55 全通过（`test_week6*.py` 42/42 + `test_week2.py` 13/13）。
  - [x] **发布目录净度与独立运行时**：不含 `.env`、`data/`、`*.db`、`.venv/`；在剥离宿主机 Python `PATH` / `PYTHONPATH` / `PYTHONHOME` / `VIRTUAL_ENV` 下正常运行随包 Python 3.11.9。
  - [x] **中文+空格路径解压启动 ZIP 版**：解压至 `D:\AI_CACHE\tmp\终验 解压目录 中文\` 启动 `MediaOrganizer-Pro.exe`，独立窗口 `MediaOrganizer-Pro` 可见且消息队列响应正常（`WM_NULL responsive=1`），后台 `127.0.0.1` 服务 2–3 秒就绪。
  - [x] **原生「选择文件夹」对话框**：在含中文与空格的解压路径下 `windows_folder_picker.cs` 编译正常，真实弹出 Win32 `IFileDialog`（`Class=#32770`，标题「选择要扫描的文件夹」）且关闭无卡死（640 ms 返回）。
  - [x] **端到端业务流（扫描 → 去重 → 选片 → 导出）**：对 4 张临时测试媒体完成扫描（4 成功 0 失败）、重复检测（完全重复 1 组 + 视觉相似 1 组）、选片保留（1 张）及只读导出（生成 `MediaOrganizer_选片导出_all.zip` 10,708 字节与 `MediaOrganizer_选片清单_all.csv` 203 字节），0 JS Console Error。
  - [x] **关窗进程回收与重开数据回读**：发送 `WM_CLOSE` 关闭窗口后主进程 `ExitCode=0`，后台 Streamlit 10 ms 内干净退出，残留进程数 `0`；重开后从 `%LOCALAPPDATA%\MediaOrganizer-Pro\organizer.db` 正常读回 4 条媒体与 1 条偏好。
  - [x] **Setup.exe 安装、跨版本数据互通与卸载**：免 UAC 静默安装至含中文与空格的目录，开始菜单快捷方式创建正常；安装版启动后完整读回 ZIP 版导入的 4 条媒体与 1 条偏好，关窗回收 0 残留；卸载后 `%LOCALAPPDATA%\MediaOrganizer-Pro\organizer.db` 完整保留。
  - [x] **WebView2 缺失检测**：`MEDIA_ORGANIZER_SIMULATE_NO_WEBVIEW2=1` 下 `detect_webview2_version()` 返回 `None`，启动器与 `.iss` 安装向导均具备中文提示与微软官方下载引导。
  - [ ] **无 Python 干净 Windows 机器 / 虚拟机复测**：**未执行**（当前仅在本机通过剥离 `PATH`/`PYTHON*`/`VIRTUAL_ENV` 做隔离验证，无独立干净虚拟机可用）。
- **已知限制**：
  1. 未在全新无 Python 的 Windows 物理机或虚拟机中做最终复测。
  2. 测试版未做代码签名，Windows SmartScreen 首次运行可能提示“未知发布者”，点“仍要运行”即可。
  3. 仅内置本地人脸关键点与人像分割基础模型；自然语言对话解析需用户自备 `DEEPSEEK_API_KEY`，生成式局部重绘/换发型需额外本地扩散模型（`GEN_MODELS`）。
  4. 图标与封面沿用了项目现有品牌素材 `static/assets/app_logo.png` 与 `static/assets/sidebar_scenery.png`（本次会话未收到外部图片附件）。

---

## 1. 仓库与当前分支状态

- **远程仓库**：`https://github.com/Re6266/MediaOrganizer-Pro-.git`
- **本地路径**：`D:\MediaOrganizer-Pro`
- **当前分支**：`week6-integration`（HEAD `4caa032`，领先 `origin/week6-integration` 2 个提交，**尚未推送**）
- **本地追踪分支**：
  - `week6-integration`：`4caa032`（`Merge branch 'week6-ui-polish' into week6-integration`），合并自 `61a3df3` 与 `5a37a2b`
  - `week6-ui-polish`：`5a37a2b`（同步自 `origin/week6-ui-polish`，原分支未改动）
- **当前工作区未提交改动（纯前端 8 文件 + `ui/` 组件层 + `static/assets/` 高清静态资产，零后端/数据库/测试改动）**：
  - `.streamlit/config.toml`：开启 `[server] enableStaticServing = true`，采用精确采样自标杆图的冷调冰川青雾白色板（`primaryColor = "#16A34A"`、`backgroundColor = "#F2F8F8"`、`secondaryBackgroundColor = "#EAF4F4"`、`textColor = "#0F291E"`、`baseRadius = "1rem"`、`buttonRadius = "999px"`、`baseFontSize = 15`、`paddingTop = "0.2rem"`），关闭 `showWidgetBorder = false` 与 `showSidebarBorder = false`，保持 `showSidebarNavigation = false` 与 `toolbarMode = "minimal"`。
  - `static/assets/`（新增预处理高清透明视觉资产）：`mascot.png`（基于原画去背精抠的高清透明底小助手，零方底割裂感）、`hero_scan.png`（边缘连通域泛洪去白底 + 光晕羽化）、`sidebar_scenery.png`（上半部垂直 Alpha 渐变羽化松林花海）、以及从 `static/ref/24670.png` 精准裁切并去底羽化的 4 张 3D 玻璃 KPI 图标（`kpi_scan.png`、`kpi_groups.png`、`kpi_space.png`、`kpi_best.png`）。
  - `ui/__init__.py` & `ui/components.py`（纯前端组件层）：
    - 翡翠极光流动底板 + 高透磨砂玻璃材质体系（`CARD_BG` 半透明白渐变 + `GLASS_BLUR = blur(18px) saturate(165%)` + 亮白玻璃切面外框 `rgba(255,255,255,0.90)` + 内高光与绿调漫反射阴影），以及鲜翠绿果冻光泽主胶囊与磨砂白玻璃次要胶囊。
    - 磨砂玻璃松林花海侧边栏（亮白玻璃切面右边框、顶部「工作台」胶囊直链 `app.py`、15px 大字号分组导航、动态显示「可释放空间 / 规划中」标签、底部铺设 `sidebar_scenery.png`）。
    - 全站通用无框连贯顶部 Hero 氛围区（去掉孤立圆角白框，直接融于顶部翡翠极光大气层；34px 单行大标题 + 放大悬浮 `hero_scan.png` + 透明底小助手 `mascot.png` 底部柔隐衔接 + 磨砂玻璃气泡）。
    - 磨砂玻璃通栏 5 步果冻绿胶囊流程条、4 列 3D 玻璃高清图 KPI 卡片（34px `tabular-nums` 大数字 + 通栏副说明）及 96–108px 重复组金冠缩略图条。
  - `modules/ui_theme.py`：精简为兼容转发层，保留全部原有导出符号与函数签名。
  - `app.py`：媒体库概览工作台首页（Hero 氛围横幅 + 4 格 3D 玻璃 KPI + 5 列无框浅色填充核心流程卡片与薄荷绿胶囊入口 + 最近导入媒体 4:3 缩略图与工作台状态摘要）。
  - `pages/1_本地媒体扫描.py`：保留完整「选择文件夹 + 网页内浏览目录（`web_dir_toggle`）」双路径，去嵌套硬边框，同步 Hero 横幅、5 步流程条与 3D 玻璃 KPI。
  - `pages/2_重复检测.py`：按 `static/ref/24670.png` 标杆重塑（光泽进度控制台含发光绿环扫描图标、斜纹光泽翠绿进度条、`⚙️ 严格度 ≤ 15` popover 与果冻绿「▶ 开始检测」+ 4 列 3D 玻璃 KPI + 果冻绿筛选工具栏与「一键智能最佳 ✨」+ 独立大圆角重复组卡片含人像偏上裁剪缩略图、底部深色毛玻璃分辨率/体积条、最优图亮绿框金冠徽章及「对比 / 保留最优 / 查看详情」胶囊按钮）；新增 `_calc_deduped_reclaimable_bytes` 按媒体 ID 去重统计全局可释放空间。
  - `pages/3_媒体浏览与照片组.py`：拆掉外白框套内灰框嵌套结构，照片下方「查看详情」去硬外框，完整保留 `pick_*`/`copy_*`/`create_manual_group`/`add_*`/`remove_*` 契约。
  - `pages/4_AI合成.py`：同步鲜翠绿果冻材质与无硬边大圆角卡片，源照片组双图改用自适应完整比例浅底画框避免竖版人像上下裁切过紧，保留全部 `st.session_state` 键名与测试文案。
  - `pages/5_结果管理与选片.py`：去掉左侧照片网格外层大白框让照片卡片直接浮在薄荷流光画布上，仅当前查看的照片带 `#16A34A` 强调边框；重构「合成作品 → 作品详情」左右等高布局（版本历史移至左栏固定 5 列紧凑胶片条、去表单双层边框、全宽提交按钮无截断）；在「我的收藏与保留」补齐真实只读打包导出（ZIP 分目录含图与清单 + UTF-8-BOM CSV）；将选中态按钮文案「评分中」修正为「查看中」；完整守住全部 Week 6 测试契约。
- **本轮甲方视角 P0 + P1 + P2 缺陷修复与验收（全部闭环）**：
  - **P0 止血项（5/5 PASS）**：修复 `pages/4_AI合成.py` 漏导入 `ImageOps` 导致源照片组缩略图全员「暂无预览」；修复 `pages/2_重复检测.py` 跨组重复累加可释放空间（按媒体 ID 去重）；修复 `ui/components.py` Hero 响应式溢出与 `stMain` 横向滚动条（消除第 3 页标题遮挡及第 5 页关弹窗后流程条裁切）；第 5 页补齐只读打包导出（ZIP 分目录含图与清单 + UTF-8-BOM CSV）并将「评分中」修正为「查看中」；实测子页侧边栏「工作台」直跳首页。
  - **P1 UI 硬伤项（6/6 PASS）**：修复 `app.py` 视频 KPI 错配皇冠图、5 列流程卡齐平（`124px`）与底部双栏等高对齐；修复 `pages/1_本地媒体扫描.py` 占位符截断、KPI 单位统一与文件清单 8 行完整展示；修复 `pages/2_重复检测.py` 双重箭头 `› ⌄` 与 `pHash 100%` 截断；修复 `pages/3_媒体浏览与照片组.py` 卡片详情改为 `@st.dialog` 弹窗消除 400px 网格空洞、候选组固定 4 列消除巨型缩略图及中文化占位符；修复 `pages/4_AI合成.py` 示例芯片溢出、Tab 2/3 下拉框与高级参数挤压截断；修复 `pages/5_结果管理与选片.py` 导出按钮宽度与 Tab 3 卡片角标重叠。
  - **P2 专业度打磨项（3/3 PASS）**：清理 `pages/4_AI合成.py` 中工程术语（`warm`/`mediapipe`/`auto`/`SD1.5`/`.env`/本机绝对路径），全面转为面向用户的中文提示；优化 `pages/5_结果管理与选片.py`（单底图融合自动禁用无效滑块、生成详情默认展示中文摘要并将原始 JSON 与路径收进「高级记录」折叠区、画廊卡片按作品号区分标题、竖图画布改用柔和青雾底色、照片选片评分统一保留 1 位小数）；优化 `ui/components.py` 实现全站侧边栏可释放空间徽章首屏即同步，并将只读信息区明确命名为「运行状态」。
- **未跟踪本地文件/目录**：
  - `ui/` 与 `static/assets/`（新增纯前端组件与高清透明静态视觉资产，**务必随本次改动一并提交**）
  - `HANDOFF.md`（本交接文档）
  - `AGENTS.md` & `.agents/rules/streamlit-ui.md`（已落盘的 Streamlit UI 开发规范、强制浏览器视觉验收规则与里程碑更新 `HANDOFF.md` 规则）
  - `.agents/skills/`、`.claude/skills/`（项目级 AI 技能目录，其中 `developing-with-streamlit` 为指向本地 `.venv` 的符号链接，**不建议提交入库**）
- **第 6 周周报**：`weekly-report/第六周周报.md`

---

## 2. 本地环境、技能与启动方式

- **Python 环境**：务必使用项目独立虚拟环境 `D:\MediaOrganizer-Pro\.venv\Scripts\python.exe`（`Python 3.11.9`，`Streamlit 1.68.0`；**不要用全局 `C:\Python311`**，存在 `streamlit` / `starlette` 版本冲突）。
- **启动应用**（在 `D:\MediaOrganizer-Pro` 下执行）：
  ```powershell
  .\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8514
  ```
  > 注：若在隔离桌面/后台会话启动，第 1 页原生「选择文件夹」弹窗会被防假死保护拦截并提示改用「网页内浏览目录」，属于预期行为。
- **演示数据**：已运行过 `tools/import_week6_demo.py`，本地 `data/organizer.db` 内已有「同场景选片对比」和「真实人像合照」两组演示数据。

---

## 3. 第 6 周已完成交付（F13–F16 + 全站 6 页 UI 统合）

- **数据库与版本链（`database.py`、`models.py`，本次 UI 重构未触碰）**：
  - `ai_compositions` 支持 `version_no`、`parent_composition_id`、`operation_type`、`user_instruction`、`params_json` 及并发防分叉部分唯一索引 `idx_ai_compositions_active_parent`。
  - 已建 `photo_quality_details`、`user_preferences` 及 `operation_logs` 表。
- **核心后端模块（本次 UI 重构严格只读未触碰）**：
  - `modules/composition_manager.py`、`modules/week5_adapter.py`、`modules/photo_quality.py`、`modules/quality_scorer.py`、`modules/selection_recommender.py`、`modules/user_preferences.py`。
- **全站 6 页纯前端 UI 统合与甲方视角 QA 收官（已完成并闭环视觉验收）**：
  - 全部 6 个页面（`app.py`、`pages/1`–`5`）统一采用 `#F2F8F8` 冰川青雾画布、翡翠极光磨砂玻璃卡片、`#16A34A` 鲜翠绿果冻主胶囊、松林花海侧边栏（首屏自动同步可释放空间与「运行状态」区）、5 步流程条、3D 玻璃 KPI 图标、Base64 SVG 图标与人像自适应裁剪。

---

## 4. 自动化测试与浏览器视觉验收基线（全部通过）

```powershell
# 1. 全站 8 个前端文件语法检查（全部通过）
.\.venv\Scripts\python.exe -m py_compile app.py ui/components.py modules/ui_theme.py pages/1_本地媒体扫描.py pages/2_重复检测.py pages/3_媒体浏览与照片组.py pages/4_AI合成.py pages/5_结果管理与选片.py

# 2. 全量 55 项自动化单元测试（全部通过）
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_week6*.py" -v   # 42/42 OK
.\.venv\Scripts\python.exe -m unittest tests/test_week2.py -v                   # 13/13 OK
```

- **只读边界校验**：`git -c core.quotepath=false diff --name-only` 仅包含上述 8 个前端/主题文件，零后端、零数据库、零测试改动。
- **`1440×900` 真实浏览器逐页视觉与交互验收（6/6 页面 + P0/P1/P2 三批 14 项全部 PASS）**：
  - 依次覆盖 `app.py`、`pages/1_本地媒体扫描.py`、`pages/2_重复检测.py`（含真实触发检测与可释放空间去重校验）、`pages/3_媒体浏览与照片组.py`（含 `@st.dialog` 详情弹窗与 4 列候选组）、`pages/4_AI合成.py`（含 3 个 Tab 源图预览、控件排版与中文提示校验）、`pages/5_结果管理与选片.py`（含作品详情左右等高、单底图滑块锁定、弹窗关闭无横向溢出、照片选片 1 位小数评分统一、ZIP/CSV 真实导出下载）。
  - 确认全部页面 **0 JS ConsoleErrors / 0 HTTP ≥400 失败请求**、Streamlit 终端无 `config.toml` 配置警告、无空 SVG 色块、无按钮挤压截断或角标重叠、竖版人像展示自然、无默认「部署」顶栏。
- **已知历史遗留**：`tests/test_fidelity.py` 有 18 个用例报错，原因是第 5 周测试引用了原作者本机照片路径，与第 6 周及本次 UI 重构无关。

---

## 5. 待办与第 7 周交接事项

### A. 第 6 周收尾待确认项
1. **端到端人工走查与 Git 提交**：
   - 启动本地服务从第 1 页走到第 5 页（扫描 → 检测 → 分组 → 合成 → 选片）做最终业务流走查。
   - 提交 `.streamlit/config.toml`、`ui/`、`static/assets/`、`modules/ui_theme.py`、`app.py`、`pages/1`–`5`（以及按需提交 `AGENTS.md`、`HANDOFF.md`），推送至 `origin/week6-integration` 并合入 `main`。
   - **切勿误提交** `.agents/skills/developing-with-streamlit` 与 `.claude/skills/developing-with-streamlit` 软链接，以及临时日志或演示库变更。
   - 若本机 `gh` CLI 提 PR 提示 token 失效，可先执行 `gh auth refresh -h github.com` 或直接在 GitHub 网页端发起 PR。

### B. 给第 7 周（张璐）的模块衔接重点
1. **严格区分原始媒体与 AI 生成作品**：`media` 表已通过 `is_generated = 1` 和 `source_composition_id` 标识第 6 周保存的合成结果（位于 `data/generated/`）。第 7 周做存储清理与归档预览时请区分原图与生成图，避免误归档或重复迁移。
2. **复用选片与偏好数据作为整理输入**：直接调用 `modules/user_preferences.py`（`list_preferences`、`get_preferences_map`）读取 `keep`（保留）、`ignore`（忽略）和 `is_favorite`（收藏）状态，生成“待保留 / 待归档 / 待清理确认清单”。
3. **侧边栏预留入口**：`ui/components.py` 侧边栏「结果管理」下已预留「存储清理（第7周接入）」只读占位，第 7 周新增页面后可直接替换为 `_nav_item(...)`。
4. **操作日志与安全边界**：文件移动、重命名、归档或删除前务必提供**整理预览与二次确认**，并写入 `database.py` 的 `operation_logs`（`add_operation_log()`），严禁静默覆盖或删除用户原始文件。

### C. 项目开发与交付规范（已落盘至 `AGENTS.md` 与 `.agents/rules/streamlit-ui.md`）
- 优先遵循 `.streamlit/config.toml` 与 `ui/components.py` 设计令牌，仅通过 `.st-key-` 局部注入 CSS，禁止大面积覆写全局 DOM。
- 保留 `app.py` + `pages/` 经典多页路由，仅通过 `showSidebarNavigation = false` + `ui/components.py` 渲染分组 `st.page_link`（防止破坏 `desktop_launcher.py` 与 `AppTest`）。
- 任何页面 UI 修改完成后，必须通过后台起服务 + `1440×900` 真实浏览器截图自检，再关闭临时进程交付。
- **里程碑交接约定**：每完成一个阶段性大步（如单页/多页重构完成、功能模块联调通过或测试基线更新），须同步更新本 `docs/历史归档/HANDOFF.md`。
- **2026-12-04 补充修复**：在 `ui/components.py` 新增统一 `open_media_detail_dialog`（图片高清预览、视频 `st.video` 内嵌播放、时长显示及 Windows「用系统默认播放器打开」兜底），`pages/1_本地媒体扫描.py` 与 `pages/3_媒体浏览与照片组.py` 均已接入，实测真实 HEVC MP4 播放正常、0 控制台错误。
# 第 8 周候选版交接（2026-12-14）

- 基线为主分支 `ea2a2f2`。扫描模块新增逐文件签名、批次日志、重扫复用。扫描页支持强制重扫和异常查询，媒体页提供分页及按需详情，视频详情可查看首帧。
- 依赖版本与桌面构建核心依赖对齐。保真素材目录可配置。综合测试计划、执行结果、风险及验收材料见 [第八周交付索引](../../验收交付相关文档/00-交付索引.md)。
- 组内复核事项包含第二台 Windows 安装、带授权素材的照片保真回归、贡献记录和终验评审。

# 翡翠极光 UI 恢复与修复合并（2026-12-18，分支 `feat/emerald-with-fixes`）

- 后续交互优化：照片组卡片、分页、搜索、推荐转自定义后隐藏、照片组解散与回收站确认；AI 合成仅展示 DeepSeek 配置状态，密钥通过 .env 配置，融合参数说明在交互时显示。生成式重绘兼容旧版 D 盘环境及模型目录，便携包和显式环境变量仍可使用。

- 基于 `main`（`f8d9e4b`，含第 7、8 周全部功能）新建独立分支，完整保留翡翠极光主题（薄荷流光画布、果冻绿胶囊、3D 玻璃 KPI、小助手与松林花海侧栏），不引入扁平暖米白换皮。
- 恢复第 7 周合并时意外回退的 `pages/2_重复检测.py`（955 行翡翠极光版，默认阈值 15，消除 `dedup_threshold` 告警）与 `pages/3_媒体浏览与照片组.py`（翡翠毛玻璃卡片 + 视频详情播放 + 融合第 8 周分页与缩略图列数控件）；补齐 `WORKFLOW_STEPS` 第 6 步「安全整理」。
- 从 `origin/delivery/ui-cpu-redraw-20261218` 精准合入功能与测试修复：`modules/region_transfer.py`（修复纯色背景残留原底色）、`modules/gen_worker.py` & `modules/generative_edit.py`（离线相对路径与 CPU 重绘兜底）、`pages/4_AI合成.py`（默认重绘步数 15 与计时提示）、`pages/6_安全整理.py`（默认改为复制副本 + 6 步流程条）、`tests/test_fidelity.py` & `tests/test_region_transfer.py`（测试断言与路径修正）。
- 接入两步聚光灯新手引导（`ui/workbench_tour.html` + `static/assets/mascot_peek.png`），适配翡翠极光配色并修复矮窗口下高亮框被隐藏的问题。
- 验收通过：全量 198 项测试（166 通过、32 跳过、0 失败）；`1440×900` 与 `1280×720` 真实浏览器实测首页两步新手引导、第 2 页重复检测、第 3 页照片分组、第 6 页安全整理均 0 Console Error，临时服务已关闭。
- **2026-12-18 深度体验与体验缺陷修复**：
  - 左侧边栏按钮专属深森林绿调色（`ui/components.py` 局部令牌，零影响右侧主区）。
  - 第 1 页 `pages/1_本地媒体扫描.py` 新增每卡「移出」与右上角二次确认「清空索引」（`database.py` 新增外键安全的 `delete_media_by_id` 与 `clear_media_index`，只删索引不动磁盘原图）。
  - 修复第 2 页 `pages/2_重复检测.py` 检测完成后（含 0 组重复/相似）控制台仍滞留「待检测」与空态误导的问题，支持媒体库变化自动回退待检测。
  - 全流程 7 页 QA 体验后修复：第 6 页安全整理目标路径 `\.` 反斜杠被 Markdown 转义吞掉、React Aria 复选框未勾选几乎隐形、禁用主按钮未置灰、竖图详情弹窗撑出首屏（约束至 `50vh` 居中）、首页 `pHash ≤ 15` 徽章被右下角「新手引导」遮挡，以及视频时长与 `<video>` 取整对齐；全量 198 项测试通过，全流程 0 Console Error。

# 交付启动与测试入口补齐（2026-12-23）

- 微信图片拍摄时间兜底：`modules/metadata_extractor.py` 在缺少 `DateTimeOriginal` 时解析 EXIF IFD1 的 `DateTime`（兼容微信截断字段），真实微信原图可读出 `2026-12-14 23:42`；对应新增 `tests/test_week2.py` 2 个用例。
- 桌面独立窗口：`.venv` 补装 `pywebview==6.1` 并写入 `requirements.txt`，双击根目录 `启动媒体库.cmd` 或运行 `desktop_launcher.py` 可打开独立桌面窗口（已实测 WebView2 健康检查通过、窗口标题 `MediaOrganizer-Pro`）。
- 一键测试：新增根目录 `测试一键运行.cmd`（自动调用 `.venv` 的 `unittest discover -s tests -p "test_*.py" -v`，保留退出码并暂停显示结果）；修复集成测试对生成式重绘环境的本机依赖，改为固定模拟未配置环境。
- 全量测试基线更新：**200 项，168 通过 / 32 条件跳过 / 0 失败**；README 已同步测试数、桌面启动方式与一键测试入口。
- 重复检测保留/待删标记同步：`modules/safe_organizer.py` 新增 `sync_keep_mark()`（同时写选片偏好与整理 disposition，取消保留不覆盖手动待删），`collect_organization_entries("keep")` 兼容早期仅写入 `user_preferences.selection_status` 的保留项；`pages/2_重复检测.py` 的「保留最优」「一键智能最佳」改为调用同步方法，对比弹窗「整理标记」按生效标记显示，并新增工具栏按钮「一键标其余待删」（仅处理已标记保留最优的分组，未标记保留的分组跳过并提示；有勾选组时作用于勾选组）；全量测试基线更新：**204 项，172 通过 / 32 条件跳过 / 0 失败**（`tests/test_week7.py` 新增 4 项用例），README 已同步。
- 照片分组可视化选择器：`pages/3_媒体浏览与照片组.py` 的「创建照片组」与组内「添加照片」由纯文字 `st.multiselect` 改为共用 `st.dialog` 缩略图网格选择器（4 列卡片、搜索文件名/按文件夹筛选/分页、点选高亮与已选序号角标、卡片区内部滚动 + 底部常驻操作栏显示已选张数与清空/取消/确认；确认后回填为小缩略图条并可单张移除；组内添加时自动隐藏已有成员）；`ui/components.py` 的 `render_media_thumb_card` 增加可选 `selected` / `badge_text` 参数；`modules/media_library.py` 新增 `media_folder_name()` / `filter_picker_media()` 供选择器筛选复用；`tests/test_week4.py` 新增 3 项用例（筛选辅助 1 项 + 弹窗流程 AppTest 2 项）；`1440×900` 真实浏览器验收：弹窗宽 1200px、底栏与确认按钮始终可见、12 张卡片无破图且按钮无换行、卡片区滚动位置在点选后保持、移除与组内添加正常、0 Console Error；全量测试基线更新：**207 项，175 通过 / 32 条件跳过 / 0 失败**（临时服务与无头浏览器已关闭），README 已同步。
- 照片选择器人性化增强（经用户确认截图 6 项）：① 卡片辅助信息显示拍摄时间（`format_capture_time` 输出 `MM-DD HH:MM`，无时间则省略），媒体浏览卡片同步；② `filter_picker_media` 关键词同时匹配文件名与所在文件夹名，支持空格分隔多关键词（全部命中）；③ 整张卡片可点切换选中：透明按钮覆盖卡片（修正 `st.key` 元素容器 `position:relative` 导致覆盖层高度为 0 的问题），悬停时缩略图叠加「点击选择/点击取消」提示层；④ 工具行新增「本页全选 / 取消本页 / 全选筛选结果」；⑤ 底栏单行布局：左侧最多 12 张已选缩略图（带序号与右上角 × 单张移除）+ 右侧「已选 N 张」/清空/取消/确认，未选时退回原 4 列布局，弹窗 `max-height:92vh`、网格滚动区 `55vh` 确保 1440×900 下底栏完整可见；⑥ 上一页/下一页按钮 + 页码文字 + 「每页显示」12/24/48 切换，翻页/切换每页时通过动态 grid key 重建滚动容器使滚动归零，`page_picker_media()` 统一分页夹紧；`PICKER_PAGE_SIZES` 常量。`tests/test_week4.py` 新增 4 项（文件夹名/多关键词 1 项、`format_capture_time`/`page_picker_media` 1 项、分页与每页切换 AppTest 1 项、批量选择与底栏 × 移除 AppTest 1 项）；全量测试基线：**211 项，179 通过 / 32 条件跳过 / 0 失败**；1440×900 真实 Chrome 验收（隔离数据目录）：弹窗 1200×827、底栏与确认按钮可见、整卡点击生效、12 张已选缩略图与 × 移除正常、翻页后 `scrollTop` 归零、24 张/页生效、搜索「樱花 G10」命中 4 张、0 按钮换行、0 破图、0 Console Error；临时服务与无头浏览器已关闭，README 已同步。
- 照片组批量删除：`pages/3_媒体浏览与照片组.py` 的自定义照片组列表新增「批量管理」模式——开启后每张组卡片按钮变为「选择此组 / 已选 · 取消」并显示「已选」徽章，工具条提供已选组数与照片数统计、「全选本页 / 取消本页」「全选筛选结果 / 取消筛选结果」「清空选择」「批量删除所选」「退出批量」（支持跨页选择，搜索无结果时仍可退出批量）；「批量删除所选」弹出与单组删除同风格的确认弹窗，列出所选组清单（组名 / #编号 / 照片数），两种方式：① 仅解散（保留照片、索引与合成作品）；② 删除照片组及本地照片（汇总去重表格显示照片组 / 文件名 / 其他组引用 / 合成来源，存在已用于 AI 合成的来源照片时整批禁用并提示先取消勾选对应组；需勾选确认框；弹窗 `max-height:90vh` 内部可滚动，表格限高滚动查看）。`modules/media_library.py` 新增 `batch_dissolve_groups()` 与 `batch_recycle_groups()`（逐组实时预览→空组仅解散→含来源照片跳过→调用 `recycle_group_files` 回收并汇总 recycled/dissolved/skipped/failures；`recycle_group_files` 缺少 Send2Trash 时改为抛出可读 `ValueError` 而非崩溃）；`tests/test_week4.py` 新增 `PhotoGroupBatchDeleteTests` 4 项（批量解散保留文件 1 项、批量回收含来源跳过/共享照片/空组 1 项、批量模式工具栏与解散弹窗 AppTest 1 项、回收弹窗阻止来源组与确认回收 AppTest 1 项）；全量测试基线：**215 项，183 通过 / 32 条件跳过 / 0 失败**；1440×900 真实 Chrome（隔离数据目录）：批量条 1079×114、5 个按钮无换行、12 张卡片无破图、勾选 2 组显示「已选 2 组 · 共 6 张照片」、全选筛选结果 14 组/35 张、清空后归零、弹窗仅解散完整可见（751×538）、回收模式弹窗 751×810 完整落在 900 视口内且勾选确认后按钮变为可用、确认解散 2 组后列表 14→12 并显示成功提示、0 Console Error；临时服务与无头浏览器已关闭，README 已同步。
- 候选组转换去重与回收站依赖补齐（经用户确认）：`modules/week5_adapter.py` 的 `ensure_manual_group_from_detected()` 改为先按「未解散 review 组 + 有效成员集合完全一致」查找已有组，找到即复用其 `group_id`（同一候选即使检测 ID 变化、重复点击转换按钮也不会再累积同名人工组；成员集合变化或原组已解散时才新建），新增 `find_existing_manual_group()`；`pages/4_AI合成.py` 转换成功提示区分「已复用已有可合成人工组」与「已创建可合成人工组」；`.venv` 补装 `Send2Trash 2.2.0`（`requirements.txt` 原有 `Send2Trash>=1.8.3`），照片组及本地照片回收可正常移入系统回收站；`tests/test_week6_integration.py` 新增 `test_detected_group_conversion_reuses_existing_group`（同候选复用、成员变化新建、解散后重建）；全量测试基线更新：**216 项，184 通过 / 32 条件跳过 / 0 失败**，README 已同步。
- 页面顶部留白优化（经用户确认，参照其期望截图）：`.streamlit/config.toml` 的 `paddingTop` 由 `"0.2rem"` 调整为 `"6rem"`，全站各页标题与顶部保持约 112px 的舒展间距（侧栏与弹窗不受影响）。1440×900 与 1920×1205 真实浏览器复核：首页、本地媒体扫描页标题距顶部均为 112px，1920×1205 下首页完整一屏展示，1440×900 下首页轻微滚动；全量 216 项测试通过（184 通过 / 32 跳过 / 0 失败）。
- 多人合影表情融合（修复“照片 1 做底图、照片 4 的表情”双人照只改动一人的问题，经用户确认并补充支持两张以上人脸）：`modules/face_mesh.py` 改为 `num_faces=MAX_FACES`（10，可按需调整），新增 `detect_face_landmarks()` 返回按人脸框从左到右排序的全部人脸，`detect_landmarks()` / `detect_face_region()` 保持单脸主脸取面积最大者的旧行为；`modules/face_landmark.py` 新增 `detect_faces()`（MediaPipe 多脸优先，不可用时回退单脸级联/肤色/中心）；`modules/group_composition.py` 拆出 `_transfer_one_face()` 与 `_match_expression_faces()`，`apply_expression_transfer()` 支持 N 张脸：两边人脸数相同按从左到右一一配对（左对左、右对右），数量不同按归一化中心最近距离贪心配对、未匹配人脸保持原样并警告；`expression_info` 保留原顶层字段（取面积最大主脸，兼容质检与旧调用），新增 `face_count` / `multi_face` / `primary_face_index` / `faces` 明细，多人时 warnings 按 `人脸N：` 前缀汇总；`pages/4_AI合成.py` 的快速合成与精细融合预览新增“人脸匹配：底图 X 张 / 表情参考 Y 张，已按位置分别处理 Z 张人脸”提示，快速预览同步展示 warnings。真实双人照复现验证（宴会敬酒 01 底图 + 04 表情，两张图各 2 张脸、左女右男）：`face_count={'base':2,'ref':2,'matched':2}`，女士人脸 `identity=1.0` 走照搬保真、男士人脸因侧头姿态差异 `identity=0.0` 回退泊松并提示；改动像素覆盖两侧人脸区域（女士 5985 px、男士 9685 px，旧版仅男士 9765 px 且女士 0 改动）；`tests/test_multiface.py` 新增 6 项（多脸排序/主脸、降级单脸列表、随机小图不空、3 人脸全部迁移、数量不一致最近配对+警告、单脸旧字段兼容）；全量测试基线更新：**222 项，190 通过 / 32 条件跳过 / 0 失败**，README 已同步。局限：表情迁移只改眼/嘴局部，不改变头部姿态；同组照片头部朝向差异大时仍可能显得不自然，需尽量选择角度相近的照片。
- 质检新增「表情协调度」（经用户确认，针对闭嘴底图贴大笑参考、低强度插值把牙齿压成暗缝导致的瘆人观感）：`modules/quality_check.py` 新增 `_expression_coordination_score()`——仅在嘴部确有变化且结果确实张嘴（开合比≥0.03）时评分，比较嘴内牙齿/口腔亮度（内唇多边形内 L 通道 p80）与嘴周皮肤亮度，并对「嘴角已拉宽但张开不足」计罚；`expression` 0-100 纳入综合分（权重 0.25：接缝 0.35/色差 0.25/位移 0.15/表情 0.25），≥40 记「表情不协调」问题并判未通过；眼周变化仅记明细不计分（默认只迁嘴部，避免误伤）。`modules/group_composition.py` 自动修正新增表情分支：张嘴不足时先降嘴型变形、再提高嘴部强度（<0.95 时 +0.25），牙齿偏暗时依次提颜色对齐、降光照强度；`compose_group` 的自动修正参数补入 `lighting_strength`。`pages/4_AI合成.py` 质检行显示「表情协调」分值；`tests/test_week5.py` 新增 2 项合成关键点用例（暗嘴张开不足判不协调、亮牙张嘴判协调）。真实图复测：截图中暗唇压缝结果 `expression=73.4` 判未通过；同组正常默认/低强度但亮牙的结果 `expression≈0` 通过，侧脸参考闭嘴变化不再误报。全量测试基线更新：**224 项，192 通过 / 32 条件跳过 / 0 失败**，README 与验收交付 00/04/06 已同步。


## 收尾补强（2026-12-24 晚）

- 外部 AI 外发范围核对：`modules/llm_client.py` 对外仅 `https://api.deepseek.com`。`parse_with_llm`（自动/智能理解且本地规则不够时）发指令文本、文件名与亮度/色温/清晰度摘要，无图片像素；`describe_hairstyle` 发参考图最长边 1024px JPEG；`rank_candidates` 发参考图+底图+4 张候选，模型 `deepseek-flash`；`/models` 仅带 API Key；均按平台用量计费。`pages/4_AI合成.py`「AI 看图」说明、勾选标签（默认不勾选）与 DeepSeek 配置卡补联网范围；`06-系统使用手册.md` 两处问答同步（原写「默认开」有误）。
- 扫描中断状态：`modules/scanner.py` 开始新扫描时把残留 `running` 的 `scan_logs` 记为 `aborted`（summary 记 `aborted:true`）；`pages/1_本地媒体扫描.py` 显示 未结束 / 已中断 / 完成 / 部分失败 并分别提示；`tests/test_week8.py` 补断言。
- 失效条目提示（T8 部分）：`pages/2_重复检测.py` 组卡片头部显示「原文件已失效 N 项」、对比弹窗逐张标「原文件已失效」并提示重新检测；`pages/5_结果管理与选片.py` 相册卡片角标加「原文件已失效」。自动失效（索引版本标记）仍列 P1。
- 表情协调度真实图复测（闭嘴底图 `1_底图_自然光平和.jpg` + 大笑参考 `2_表情参考_大笑_旧版有重影.jpg`，隔离数据目录）：`mouth_strength=0.5` 首轮 71.7 判未通过，auto_fix 两轮到 1.0，最终 expression 31.9 / 综合 81.5 通过；`1.0` 直接 31.9 通过；`0.2` 为 `change:none`、expression 0 通过。
- 文档：`10-优化清单.md` 三条状态更新、`11-用户试用报告.md` T6/T8/T10 处理状态、`04-测试计划与报告.md` 4.4 与 D9/D10、`06-系统使用手册.md` 已知限制与联网问答。
- 干净环境验证：临时 venv（Python 3.12.7，本机无 3.11）按 `requirements.txt` 安装 streamlit 1.68.0 / opencv-python 5.1.0.95 / numpy 2.4.6 / Pillow 13.0.0 / mediapipe 1.2.3 / pywebview 6.1，复跑全量 224 项 `OK (skipped=32)`（61.246s）。
- 未在今晚改动（保持已知项）：跨磁盘崩溃恢复、增量内容校验、大库分页性能、检测结果自动失效、32 项授权样张跳过（无法伪造授权素材）。

## 收尾二轮：样张入仓 + YuNet 备用检测器（2026-12-24 晚）

- 测试样张入仓：把项目此前按代码判据用 AI 生成的 6 张写实样张（无真实人物肖像）放入 `tests/fixtures/fidelity/`（`base.png`、`reference.png`、`different-person.png`）与 `tests/fixtures/region_transfer/`（`base.png`、`hair-reference.png`、`clothes-reference.png`），并补写两目录 `README.md`。默认基线 224 项（192 通过 / 32 条件跳过）变为 **227 项全部通过 / 0 跳过**：`test_fidelity.py` 21/21、`test_region_transfer.py` 19/19。原有两个环境变量覆盖入口保留。
- YuNet 人脸备用检测器：下载 OpenCV Model Zoo 的 YuNet 模型到 `models/face_detection_yunet_2023mar.onnx`（232 KB）。`modules/face_landmark.py` 降级链改为 MediaPipe → YuNet → 旧版级联（若 `CascadeClassifier` 存在）→ 肤色 → 中心，`detect_face_region` 的 `source` 新增 `yunet`。`modules/selection_recommender.py` 的 `_default_detector` 改为 YuNet 优先，修复 `.venv`（OpenCV 5.0.0 无 CascadeClassifier）下选片页「人脸」角色检测为空的问题。缓存检测器实例、按图更新输入尺寸，失败静默回退。
- 新增 `tests/test_face_fallback.py` 3 项：YuNet 检出入脸框、`_fallback_face_region` 来源为 `yunet`、选片默认检测器可检出人脸。`tests/test_week5.py`、`tests/test_multiface.py` 的来源断言加入 `yunet`。
- 测试结果：`.venv` `Ran 227 tests in 40.974s` / `OK`（0 跳过）；干净环境（Python 3.12.7 + requirements 锁定包）`Ran 227 tests in 43.271s` / `OK`（0 跳过）。
- 文档同步：`README.md`、`验收交付相关文档/00-交付索引.md`、`04-测试计划与报告.md`（4.1–4.4、D1/D2/D6/D11、退出条件与遗留）、`05-部署说明.md`、`06-系统使用手册.md`、`08-AI使用情况与心得.md`（仅文首编者说明）、`10-优化清单.md`（P0 样张、OpenCV 条目）、`weekly-report/项目计划与跟踪总结.md`、`验收交付相关文档/03-附件-AI合成技术文档.md`。
- 未变项：其余四项已知边界（跨盘崩溃恢复、增量同大小同时间戳漏检、大库分页性能、旧检测结果自动失效）保持原状。

## 演示保护：合成失败自动回退 + 未通过结果拦截（2026-12-24 22:xx）

- `modules/group_composition.py`：`auto_fix=True` 且两轮修正后质检仍未通过时，先以保守参数（嘴部 0.25 / 变形 0 / 颜色对齐 1.0 / 光照 ≤0.3 / alpha）再融合一次；通过则采用并在 `fix_log` 记「第3轮：退回保守融合」、`warnings` 提示换更接近的参考图。仍不通过则输出底图本身，`expression_info.fallback="kept_base"`，提示「未执行表情迁移，已保留底图」。
- `pages/4_AI合成.py`：精细融合预览与一句话改图预览在 `quality.passed` 为 False 时不再直接展示大图，改为红色错误提示 + 折叠「仍要查看未通过的结果（不建议现场演示）」；质检通过（含保守回退）正常展示。
- 实测：之前默认参数下 25 组典型配对中有 8 组不通过（均为闭嘴底图 + 大张嘴参考：宴会敬酒04 / h03_02_连拍 / 咖啡馆人像03 等），加回退后全部转为通过（多数为保守融合或保留底图，并带提示）；安全配对如 `1_底图_自然光平和 ← 2_表情参考_大笑` 仍为 81.5 分、真实完成表情迁移。现场演示建议使用 `1_底图_自然光平和` 配 `2_表情参考_大笑_旧版有重影` / `02_露齿开怀大笑` / `02_男生微倾头笑`（实测 81.5 / 90.3 / 90.6 分通过）。
