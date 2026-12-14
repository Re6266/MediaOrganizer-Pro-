# MediaOrganizer-Pro

第八周候选版增加增量扫描、扫描历史、媒体分页和视频首帧详情。[交付索引](docs/验收交付/00-交付索引.md)记录当前状态与验收证据，[部署说明](docs/验收交付/05-部署说明.md)提供独立环境启动方式。下方保留第六周接口与历史交接说明。

面向个人本地相册与摄影整理的一站式媒体管理工作台，覆盖**本地媒体扫描、重复与相似检测、照片分组管理、本地 AI 合成（一句话快速合成 / 精细融合 / 局部改色与重绘）、结果版本追踪与智能选片导出**全流程。所有分析与图像处理默认在本机完成，**原始媒体文件全程只读、绝不自动删除或覆盖**。

> **当前项目进度**：已完成第 1–6 周全部核心功能与集成测试（55/55 自动化测试全绿），并提供 Windows x64 桌面测试版（免安装 ZIP + Inno Setup 安装包）。第 7 周（安全整理与集成修复）与第 8 周（增量扫描、性能优化与最终交付）接口与交接说明见文末。

---

## 1. 功能总览与周次分工

| 周次 | 主责 | 核心模块 / 页面 | 当前状态 |
| --- | --- | --- | --- |
| 第 1–4 周 | 团队基础链 | 媒体扫描、元数据提取、缩略图、SHA-256 完全重复、pHash 视觉相似、媒体浏览与人工照片组（`pages/1`–`3`） | 已完成 |
| 第 5 周 | 任昕洁 | AI 合成核心链：`ai_analyzer`、`group_composition`、`command_parser`、`llm_client`、`region_transfer`、`pages/4_AI合成.py` | 已完成 |
| 第 6 周 | 李馨瑶 | 结果管理与选片（F13–F16）：`composition_manager`、`quality_scorer`、`user_preferences`、`week5_adapter`、`pages/5_结果管理与选片.py`、全站浅薄荷磨砂玻璃 UI 与 Windows 桌面端打包 | 已完成 |
| 第 7 周 | 张璐 | **待接手**：F17 安全整理与校验（`modules/safe_organizer.py` + `pages/6_安全整理.py`）、F08 补强（`capture_time` 连拍判断）、`photo_group_items.disposition` 标记与清单导出、4 处集成 Bug 修复、全量 `test_week1–8` 测试报告 | 待开发 |
| 第 8 周 | 孙昊然 | **待接手**：F18 增量扫描与 `scan_logs`、媒体页分页/懒加载与视频首帧预览、统一 `requirements.txt` 与依赖清理、演示数据同步、全量回归与九项归档材料 | 待开发 |

---

## 2. 快速启动与运行方式

### 2.1 开发模式（Web 浏览器）

推荐使用 **Python 3.11** 独立虚拟环境（如项目内 `.venv`）。**请从已登录的本机 Windows PowerShell（默认桌面 `WinSta0\Default`）启动**，以确保第 1 页「选择文件夹」原生系统对话框正常弹出：

```powershell
# 1. 创建并激活虚拟环境（首次）
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. 安装依赖
pip install -r requirements.txt -r requirements-week2.txt

# 3. 导入第 6 周演示数据（可选，会在 data/organizer.db 中写入同场景演示照片组）
.\.venv\Scripts\python.exe tools/import_week6_demo.py

# 4. 启动多页集成应用（统一入口为 app.py）
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8514
```

### 2.2 桌面独立窗口模式（`pywebview + WebView2`）

```powershell
# 需确保当前环境已安装 pywebview（如 pip install pywebview==6.1）
.\.venv\Scripts\python.exe desktop_launcher.py
```

- 启动器会自动在 `127.0.0.1` 分配随机空闲端口拉起 `app.py`，使用原生桌面窗口展示，支持全站导出/下载弹出原生「另存为」框（`ALLOW_DOWNLOADS = True`），关闭窗口时自动回收后台 Streamlit 进程。

### 2.3 Windows x64 桌面发行版一键打包

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1 -Version 0.6.0-beta.1
```

- 复用 `build_cache/python-3.11.9-runtime/` 独立嵌入式 Python 运行时，自动做发布目录净度检查（确保不包含 `.env`、`data/`、`*.db`、`.venv/`），在 `dist/` 生成免安装 ZIP、Inno Setup 安装包 `Setup.exe` 与 `SHA256SUMS.txt`。
- **数据目录隔离**：开发态默认写入 `BASE_DIR/data/`；打包态（存在 `.desktop_packaged` 标记）自动写入 `%LOCALAPPDATA%\MediaOrganizer-Pro\`，卸载软件时保留用户数据。

### 2.4 DeepSeek 语义理解配置（可选）

- **推荐方式**：直接在「4. AI 合成 → 3. 快速合成（一句话）」页面的 **DeepSeek 配置卡片**中粘贴 API Key，保存后自动拉取可用模型列表（默认优先 `deepseek-flash`），即时写入当前进程 `os.environ` 与本地 `DATA_DIR/.env`，**无需重启应用**。
- **隐私边界**：原图像素永不上传，仅发送文件名与本地亮度/色温/清晰度统计摘要；未配置 Key 时自动使用本地规则离线解析。

---

## 3. 项目目录结构

```text
MediaOrganizer-Pro/
├── app.py                         # 首页入口（媒体库概览工作台）
├── config.py                      # 路径配置、支持格式、开发态/打包态 DATA_DIR 分流
├── database.py                    # SQLite 初始化、增量迁移与基础 CRUD（8 张表）
├── desktop_launcher.py            # pywebview + WebView2 独立桌面启动器
├── .streamlit/config.toml         # 全站主题色板（浅薄荷/纯白 + 翠绿 #16A34A）与静态资源开关
├── pages/
│   ├── 1_本地媒体扫描.py          # 本地文件夹扫描与网页内目录浏览
│   ├── 2_重复检测.py              # SHA-256 完全重复 + pHash 视觉相似检测
│   ├── 3_媒体浏览与照片组.py      # 媒体检索、候选组转人工组、人工照片组维护
│   ├── 4_AI合成.py                # 快速合成（一句话）、精细融合、局部编辑与改色
│   └── 5_结果管理与选片.py        # 合成作品画廊、版本链对照、重生成、质量评分与选片导出
├── ui/
│   └── components.py              # 全站统一 UI 组件层（侧边栏导航、系统设置弹窗、Hero、KPI、流程条）
├── static/assets/                 # 品牌 Logo、3D 玻璃 KPI 图标、小助手与侧边栏远山松林插画
├── modules/
│   ├── scanner.py / metadata.py / thumbnail.py / folder_dialog.py  # 扫描与元数据
│   ├── duplicate_detector.py / similarity_detector.py / detection_storage.py # 去重与相似检测
│   ├── media_library.py           # 媒体筛选与照片组读写
│   ├── ai_analyzer.py / group_composition.py / local_blend.py / advanced_blend.py # 本地融合引擎
│   ├── face_landmark.py / face_mesh.py / region_transfer.py / generative_edit.py  # 人脸定位与区域分割
│   ├── command_parser.py          # A 层：一句话指令本地规则解析器（离线零成本）
│   ├── llm_client.py              # B 层：DeepSeek 语义理解客户端（含 JSON 容错与 3 次自动重试）
│   ├── week5_adapter.py           # 第 5–6 周适配层（能力检查、批次持久化、参数归一化与任务执行）
│   ├── composition_manager.py     # 第 6 周 F13–F14：合成结果入库、版本链追踪、对照与重生成
│   ├── quality_scorer.py          # 第 6 周 F15：Laplacian 清晰度/曝光/分辨率评分与选片视图
│   ├── user_preferences.py        # 第 6 周 F16：收藏/保留/忽略与全局选片偏好
│   └── ui_theme.py                # 旧主题兼容转发层（转发至 ui/components.py）
├── packaging/                     # Windows 打包脚本、Win32 原生启动壳与 Inno Setup 脚本
├── tools/import_week6_demo.py     # 可复现演示数据导入工具
├── tests/                         # 自动化单元测试与 Streamlit AppTest 集成测试
├── docs/                          # 技术文档与阶段交接记录（HANDOFF.md）
└── AGENTS.md                      # 前端路由与 UI 开发约束规范
```

---

## 4. 数据库表结构（SQLite · `database.py`）

应用启动或调用 `database.init_database()` 时自动建表并执行旧库字段兼容迁移（启用 `PRAGMA foreign_keys = ON`）。当前共 **8 张表**：

| 表名 | 用途 | 关键字段与约束 |
| --- | --- | --- |
| `media` | 媒体文件总表（原图 + 生成图） | `id`, `file_path` (UNIQUE), `file_name`, `file_type`, `file_size`, `width`, `height`, `duration`, `capture_time`, `file_hash`, `similarity_group`, `quality_score`, `is_generated` (0/1), `source_composition_id` |
| `photo_groups` | 照片组表 | `group_id`, `group_name`, `group_type` (`burst` / `manual` / `automatic`), `created_at` |
| `photo_group_items` | 照片组成员关联表 | `group_id` (FK CASCADE), `media_id` (FK CASCADE), `relation_type`, `UNIQUE(group_id, media_id)` *(第 7 周可增量加 `disposition` 字段)* |
| `ai_compositions` | AI 合成任务与版本链表 | `composition_id`, `group_id`, `mode`, `status` (`pending`/`processing`/`completed`/`failed`), `output_path`, `prompt`, `model_name`, `error_message`, `version_no`, `parent_composition_id` (自引用 FK), `operation_type` (`fusion`/`quick_compose`/`recolor`/`region_edit`/`generative_variant`), `user_instruction`, `params_json`；带部分唯一索引 `idx_ai_compositions_active_parent` 防止同一父版本并发分叉 |
| `composition_sources` | 合成来源映射表 | `composition_id` (FK CASCADE), `media_id` (FK), `feature_type` (`base`/`expression`/`lighting`/`hair_color`/`clothes_color`/`style_ref`), `is_selected` |
| `operation_logs` | 文件安全操作日志表（供第 7 周 F17 使用） | `id`, `operation_type`, `target_path`, `status`, `description`, `created_at` |
| `photo_quality_details` | 技术质量评分明细缓存表（F15） | `media_id` (PK, FK CASCADE), `source_size`, `source_mtime_ns`, `algorithm`, `details` (JSON), `analyzed_at` |
| `user_preferences` | 用户选片与全局偏好表（F16） | `target_key` (UNIQUE, `media:<id>` 或 `global`), `media_id` (UNIQUE FK CASCADE), `is_favorite` (0/1), `selection_status` (`unset`/`keep`/`ignore`), `preferred_role`, `preference_note`, `explicit_settings` (JSON), `updated_at` |

---

## 5. 核心模块接口速查（供第 7–8 周直接调用）

### 5.1 数据库层：`database.py`
- `get_connection() -> sqlite3.Connection`：返回 `Row` 工厂且开启外键约束的连接（**调用方务必 `with closing(get_connection()) as conn:` 防止连接泄漏**）。
- `init_database() -> None`：幂等建表与字段兼容迁移；第 7–8 周新增表或字段请沿用 `_get_columns(cursor, table)` + `ALTER TABLE` 模式。
- `insert_media(media: dict) -> int` / `get_all_media() -> list[dict]` / `delete_media_by_path(file_path: str)`
- `create_photo_group(group_name, group_type="burst") -> int` / `add_photo_to_group(group_id, media_id, relation_type="similar")` / `get_photo_group_items(group_id) -> list[dict]`
- `add_operation_log(operation_type: str, target_path: str, status: str, description: str | None = None) -> int`：**第 7 周 F17 安全整理执行后直接调用此接口写审计日志**。

### 5.2 媒体库与照片组：`modules/media_library.py`
- `list_media(keyword="", file_type="全部", folder="", start_date=None, end_date=None) -> list[dict]`
- `list_detected_groups() -> list[dict]`：返回重复与相似候选组列表（含 `kind`, `group_id`, `members`）。
- `list_manual_groups() -> list[dict]`：返回人工照片组列表（含 `group_id`, `group_name`, `group_type`, `members`）。
- `create_manual_group(name, media_ids, group_type="manual") -> int` / `add_group_members(group_id, media_ids)` / `remove_group_member(group_id, media_id)`

### 5.3 第 6 周结果与版本管理：`modules/composition_manager.py`
- `save_composition_result(*, group_id=None, mode="manual", operation_type="fusion", user_instruction="", params=None, prompt=None, model_name=None, sources=None, image_bytes=None, composition_id=None, ...) -> dict`
  - 正式保存合成图至 `GENERATED_DIR`、登记 `media`（`is_generated=1`）、写入 `ai_compositions` 与 `composition_sources`，支持幂等接管已有任务。
- `record_failed_composition(*, composition_id=None, group_id=None, error_message="", ...) -> dict`：记录失败任务，绝不将已 `completed` 的记录回退为 `failed`。
- `regenerate_composition(parent_composition_id, *, mode=None, operation_type=None, user_instruction=None, params=None, sources=None, engine_fn=None) -> dict`
  - 基于父版本继承参数并生成 `version_no + 1` 的新版本（不覆盖旧文件）；缺失来源图时抛 `SourceUnavailableError`，扩展引擎未就绪抛 `EngineNotReadyError`。
- `list_compositions(group_id=None, status=None) -> list[dict]`
- `get_composition_detail(composition_id: int) -> dict`（含 `sources`、`missing_source_count`、`params`）
- `get_version_chain(composition_id: int) -> list[dict]` / `compare_versions(comp_id_a: int, comp_id_b: int) -> dict`

### 5.4 第 6 周质量评分与选片偏好：`modules/quality_scorer.py` & `modules/user_preferences.py`
- `score_group_photos(members: list[dict], force=False) -> list[dict]`：计算并缓存清晰度（Laplacian 方差）、曝光、分辨率综合得分并写回 `media.quality_score` 与 `photo_quality_details`。
- `build_selection_view(members: list[dict], *, include_roles=False, detect_faces=None) -> dict`：输出排序后的选片视图、推荐依据与角色建议。
- `get_media_preference(media_id)` / `get_preferences_map(media_ids=None)` / `set_media_preference(media_id, ...)` / `toggle_favorite(media_id)` / `set_selection_status(media_id, status)` / `clear_media_preference(media_id)`
- `list_preferences(filter_mode="all") -> list[dict]`：`filter_mode` 支持 `"all"` / `"favorite"` / `"keep"` / `"ignore"`，**第 7 周 F17 安全整理可直接按 `"keep"` / `"ignore"` 拉取用户已标记媒体**。
- `get_global_preferences() -> dict` / `save_global_preferences(*, score_priority="balanced", allow_multi_keep=True, default_note="")`

### 5.5 第 5–6 周 AI 合成适配与指令解析：`modules/week5_adapter.py`、`modules/command_parser.py`、`modules/llm_client.py`
- `get_capabilities_status() -> dict`：分层返回 `basic_fusion` / `face_landmarks` / `region_segmentation` / `generative_redraw` / `external_llm` 实时可用状态。
- `validate_group_media_items(items) -> tuple[list[dict], list[dict]]`：校验本地文件存在且可被 PIL 解码，返回 `(valid, invalid)`。
- `register_uploaded_batch(uploaded_files, *, group_name=None, upload_dir=None) -> dict`：为上传批次创建独立目录并原子写入 `media` + `photo_groups`（任一步骤异常自动回滚数据库与磁盘文件）。
- `parse_command(text: str, labels: list[str]) -> ComposeCommand` / `need_llm(cmd, mode="auto") -> bool`
- `get_config() -> tuple[str, str]` / `is_configured() -> bool` / `parse_with_llm(command, labels, photos=None, model=None) -> ComposeCommand`（内置 JSON 容错提取与最多 3 次自动重试）。

---

## 6. 前端架构与开发规范（接手必看）

项目根目录 [AGENTS.md](AGENTS.md) 约定了以下规范，新增页面时请务必遵循：
1. **保持 `app.py` + `pages/` 多页路由**：`.streamlit/config.toml` 关闭了原生侧边栏导航（`showSidebarNavigation = false`），由 `ui/components.py` 中的 `render_sidebar_nav(active_page)` 统一渲染 `st.page_link` 分组导航。**请勿改写为 `st.navigation`**，以免破坏 `desktop_launcher.py` 与 `AppTest` 路径契约。
2. **新增第 7 周 `pages/6_安全整理.py` 接入方式**：
   - 页面顶部调用 `apply_workbench_chrome("安全整理", ":material/shield:", active_page="organize")` 与 `page_header(...)`。
   - 在 `ui/components.py` 的 `render_sidebar_nav()` 中「结果管理」分组下新增一条 `_nav_item("pages/6_安全整理.py", "安全整理", ":material/shield:", active_page, "organize")`。
3. **样式与主题统一**：延续浅薄荷/纯白磨砂玻璃 + 翠绿 `#16A34A` 主题；自定义 CSS 必须使用组件 `key` 对应的 `.st-key-<key>` 局部注入（`inject_key_css`），不要大面积覆写 Streamlit 全局内部类名。
4. **验收自检**：修改页面 UI 后，请确保 `py_compile` + 自动化测试全绿，并在 `1440×900` 浏览器中核对排版与控制台零报错。

---

## 7. 第 7–8 周接手对接清单

### 第 7 周（张璐 — 安全整理与集成修复）
- **F17 安全整理与校验**：新建 `modules/safe_organizer.py` 与 `pages/6_安全整理.py`，实现「预览源/目标路径 → 冲突检查 → 用户二次确认执行 → 核对目标文件结果 → 调用 `database.add_operation_log()` 落盘日志」，**严禁静默覆盖或未经确认删除原文件**。
- **F08 连拍分组补强**：在相似/连拍分组逻辑中结合 `media.capture_time` 时间差判断，不再仅依赖单一 pHash。
- **人工组保留/待删标记**：在 `database.init_database()` 中为 `photo_group_items` 兼容新增 `disposition` 字段（`keep`/`delete` 等），补齐整理清单导出。
- **集中修 Bug**：排查数据库连接泄漏（确保使用 `closing(get_connection())`）、扫描路径统一 `Path(p).resolve()` 避免相对路径入库异常、将 `similarity_detector.py` 与全站默认阈值统一为 `15`。
- **测试报告**：跑通 `test_week1`–`test_week8` 并产出测试报告。

### 第 8 周（孙昊然 — 优化与交付）
- **F18 增量扫描与异常记录**：扫描按 `file_hash` + 修改时间比对跳过未变文件；在 `database.py` 中新增 `scan_logs` 表记录扫描进度、跳过原因与失败明细。
- **性能优化**：媒体浏览页增加分页/懒加载与视频首帧大图预览。
- **环境与依赖收口**：将 `pymediainfo` 合并入统一 `requirements.txt`、清理 `.local_dependencies` 硬编码并对齐 `numpy` 版本约束。
- **收尾交付**：同步演示数据、完成全量回归测试与课程九项归档材料。

---

## 8. 自动化测试

当前第 2 周与第 6 周核心自动化测试基线共 **55 项（42 + 13）**，全部通过：

```powershell
# 第 6 周集成与 UI 契约测试（42 项）
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_week6*.py" -v

# 第 2 周扫描与元数据测试（13 项）
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_week2.py" -v

# 其他历史模块测试（按需运行）
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_week3.py" -v
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_week4.py" -v
```
