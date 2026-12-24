# MediaOrganizer-Pro

> **当前版本：`v1.0.0` 正式版** · [下载 Windows x64 桌面安装包（Setup.exe / 免安装 ZIP）](https://github.com/Re6266/MediaOrganizer-Pro-/releases/tag/v1.0.0) · [第八周交付索引](验收交付相关文档/00-交付索引.md) · [部署说明](验收交付相关文档/05-部署说明.md)

面向个人本地相册与摄影整理的一站式媒体管理工作台，覆盖 **本地增量扫描 → 重复与相似检测 → 照片浏览与分组 → 本地 AI 合成 → 结果版本追踪与选片导出 → 安全整理与操作日志** 完整 6 步工作流。所有扫描、查重、评分与基础合成均在本机离线完成，**原始媒体文件全程只读、绝不自动删除或静默覆盖**。

---

## 1. 功能总览与八周研发里程碑

| 阶段 | 主责 | 核心模块与功能交付 | 状态 |
| --- | --- | --- | --- |
| 第 1–4 周 | 团队基础链 | 数据库架构、本地扫描与缩略图、SHA-256 完全重复与 pHash 视觉相似检测、媒体浏览与照片组（`pages/1`–`3`） | 已完成 |
| 第 5 周 | 任昕洁 | AI 合成核心链：`ai_analyzer`、`group_composition`、`command_parser`、`llm_client`、`region_transfer`、`generative_edit`、`pages/4_AI合成.py` | 已完成 |
| 第 6 周 | 李馨瑶 | 结果管理与选片（F13–F16）：`composition_manager`、`quality_scorer`、`user_preferences`、`week5_adapter`、`pages/5_结果管理与选片.py`、翡翠极光主题与 Windows 桌面端打包 | 已完成 |
| 第 7 周 | 张璐 | 安全整理与集成修复（F17 / F08 补强）：`modules/safe_organizer.py`、`modules/similarity_group.py`（30 秒时间窗连拍判定）、`pages/6_安全整理.py`、`photo_group_items.disposition`、默认阈值统一为 15 与集中 Bug 修复 | 已完成 |
| 第 8 周 | 孙昊然 & 全员 | 增量扫描（F18：`media_scan_state`、`scan_logs`、强制重扫）、媒体分页与视频首帧/内嵌播放、两步新手引导、扫描页单卡移出与二次确认清空索引、CPU 离线重绘兜底、全流程 QA 体验修复、全量 224 项回归与九项终验材料、**`v1.0.0` 正式版发布** | 已完成 |

---

## 2. 快速使用与启动方式

### 2.1 桌面正式版（开箱即用，推荐）

前往 [GitHub Release v1.0.0](https://github.com/Re6266/MediaOrganizer-Pro-/releases/tag/v1.0.0) 下载任意一种产物（无需本机安装 Python，支持含中文与空格路径）：
- **`MediaOrganizer-Pro-1.0.0-Windows-x64-Setup.exe`**：免管理员权限一键安装，自动创建开始菜单入口与可选桌面快捷方式。
- **`MediaOrganizer-Pro-1.0.0-Windows-x64.zip`**：免安装便携版，解压后双击 `MediaOrganizer-Pro.exe` 即用。
- 数据默认保存在 `%LOCALAPPDATA%\MediaOrganizer-Pro\`，免安装版与安装版数据互通，卸载默认保留用户数据。

### 2.2 开发模式（Web 浏览器）

推荐使用 **Python 3.11** 独立虚拟环境。请从本机 Windows PowerShell 启动，确保原生「选择文件夹」对话框正常弹出：

```powershell
# 1. 创建并激活虚拟环境
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. 安装统一依赖
pip install -r requirements.txt

# 3. 导入演示数据（可选）
.\.venv\Scripts\python.exe tools/import_week6_demo.py

# 4. 启动应用（统一入口 app.py）
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1 --server.port 8514
```

### 2.3 桌面独立窗口模式（`pywebview + WebView2`）

```powershell
# 依赖已包含在 requirements.txt（pywebview==6.1）；也可单独补装：
.\.venv\Scripts\python.exe -m pip install pywebview==6.1

# 启动桌面窗口（或直接双击根目录 启动媒体库.cmd）
.\.venv\Scripts\python.exe desktop_launcher.py
```

启动器自动在 `127.0.0.1` 分配空闲端口拉起 `app.py`，以独立桌面窗口展示（无地址栏、无黑色终端窗），支持导出时弹出原生「另存为」框，关闭窗口自动回收后台服务。

### 2.4 Windows x64 正式版一键打包

```powershell
powershell -ExecutionPolicy Bypass -File .\packaging\build_windows.ps1 -Version 1.0.0
```

复用 `build_cache/python-3.11.9-runtime/` 独立嵌入式 Python 运行时，严格按白名单组装并执行净度检查（剔除 `.env`、`data/`、`*.db`、`.venv/`），在 `dist/` 生成免安装 ZIP、`Setup.exe` 与 `SHA256SUMS.txt`。

### 2.5 可选 AI 增强配置

- **DeepSeek 自然语言指令解析（可选）**：直接在「4. AI 合成 → 3. 快速合成（一句话）」页内配置卡片填入 API Key，自动拉取可用模型并保存至 `DATA_DIR/.env`，无需重启。原图像素永不上传，未配置时自动退回本地离线规则解析。
- **生成式局部重绘（换发型 / 衣款，可选）**：支持独立 Python 环境与 CPU 兜底，可通过 `GEN_PYTHON` / `GEN_MODELS` 环境变量或相邻 `redraw/` 目录指定运行环境与 SD1.5 模型。

---

## 3. 项目目录结构

```text
MediaOrganizer-Pro/
├── app.py                         # 首页入口（媒体库概览工作台 + 两步新手引导）
├── config.py                      # 版本号（v1.0.0）、路径配置、开发态/打包态 DATA_DIR 分流
├── database.py                    # SQLite 初始化、增量迁移与基础 CRUD（含安全移出与清空索引）
├── desktop_launcher.py            # pywebview + WebView2 独立桌面启动器
├── 启动媒体库.cmd                  # 一键启动桌面独立窗口（依赖见 requirements.txt）
├── 测试一键运行.cmd                # 一键运行全量自动化测试
├── .streamlit/config.toml         # 翡翠极光主题色板与静态资源配置
├── pages/
│   ├── 1_本地媒体扫描.py          # 增量/强制扫描、扫描历史、单卡移出与二次确认清空索引
│   ├── 2_重复检测.py              # SHA-256 完全重复 + pHash 视觉相似检测（默认阈值 15）、一键智能最佳
│   ├── 3_媒体浏览与照片组.py      # 条件筛选、分页浏览（12/24/48）、视频详情播放、候选组与人工组管理
│   ├── 4_AI合成.py                # 快速合成（一句话）、精细融合、局部改色/背景替换与生成式重绘
│   ├── 5_结果管理与选片.py        # 合成作品画廊、版本链对照、重生成、画质评分、收藏保留与 ZIP/CSV 导出
│   └── 6_安全整理.py              # 整理预览、冲突检测、二次确认执行（默认复制副本）、人工标记与操作日志
├── ui/
│   ├── components.py              # 全站统一 UI 组件层（深绿侧栏导航、系统设置弹窗、Hero、3D KPI、6 步流程条、媒体详情弹窗）
│   └── workbench_tour.html        # 首页两步聚光灯新手引导组件
├── static/assets/                 # 品牌 Logo、3D 玻璃 KPI 图标、小助手、趴趴引导头像与侧栏松林花海插画
├── modules/
│   ├── scanner.py / metadata_extractor.py / thumbnail_generator.py / folder_dialog.py  # 增量扫描、元数据与目录选择
│   ├── duplicate_detector.py / similarity_detector.py / similarity_group.py / detection_storage.py  # 查重与连拍分组
│   ├── media_library.py           # 媒体检索与照片组读写
│   ├── ai_analyzer.py / group_composition.py / local_blend.py / advanced_blend.py      # 本地融合引擎
│   ├── face_landmark.py / face_mesh.py / region_transfer.py / generative_edit.py / gen_worker.py  # 定位、分割与重绘
│   ├── command_parser.py / llm_client.py / week5_adapter.py                             # 指令解析与第 5–6 周适配层
│   ├── composition_manager.py / quality_scorer.py / user_preferences.py                 # 版本追踪、画质评分与用户偏好
│   ├── safe_organizer.py          # 第 7 周 F17：两阶段安全整理（预览 → 校验 → 确认执行 → 哈希核对 → 审计日志）
│   └── ui_theme.py                # 旧主题兼容转发层（转发至 ui/components.py）
├── packaging/                     # Windows 桌面打包脚本、Win32 无黑框启动壳与 Inno Setup 脚本
├── tools/                         # 演示数据导入（import_week6_demo.py / prepare_week8_demo.py）与验收脚本
├── tests/                         # 自动化单元测试与 Streamlit AppTest 集成测试（全量 227 项）
├── 验收交付相关文档/              # 第八周完整终验交付文档（00 交付索引 ~ 11 试用报告 + 03 附件）
├── docs/
│   └── 历史归档/                  # 过程留档：第 2 周说明与验收清单、第 7 周全量测试报告、阶段交接 HANDOFF
├── weekly-report/                 # 第 1–8 周项目周报
└── AGENTS.md                      # 前端路由与 UI 开发约束规范
```

---

## 4. 数据库表结构（SQLite）

应用启动或调用 `database.init_database()` 时幂等建表并自动兼容迁移旧库字段（启用 `PRAGMA foreign_keys = ON`）：

| 表名 | 用途 | 关键字段与约束 |
| --- | --- | --- |
| `media` | 媒体文件总表（原图 + 生成图） | `id`, `file_path` (UNIQUE), `file_name`, `file_type`, `file_size`, `width`, `height`, `duration`, `capture_time`, `file_hash`, `similarity_group`, `quality_score`, `is_generated` (0/1), `source_composition_id` |
| `photo_groups` / `photo_group_items` | 照片组与成员关联表 | `group_id`, `group_name`, `group_type`；成员表含 `relation_type`、`disposition`（`unset`/`keep`/`delete`），`UNIQUE(group_id, media_id)`，外键级联删除 |
| `ai_compositions` / `composition_sources` | AI 合成任务版本链与来源映射 | `version_no`, `parent_composition_id`（自引用 FK）、`operation_type`、`user_instruction`、`params_json`、`feature_type`、`is_selected` |
| `photo_quality_details` | 技术质量评分明细缓存（F15） | `media_id` (PK, FK CASCADE), `source_size`, `source_mtime_ns`, `algorithm`, `details` (JSON) |
| `user_preferences` | 用户选片与全局偏好（F16） | `target_key` (UNIQUE), `media_id` (FK CASCADE), `is_favorite`, `selection_status` (`unset`/`keep`/`ignore`), `explicit_settings` |
| `operation_logs` | 安全整理审计日志（F17） | `id`, `operation_type`, `target_path`, `status`, `description`, `created_at` |
| `duplicate_groups` / `similarity_groups` / `similarity_pairs` | 检测结果持久化表 | 保存完全重复组、视觉相似组及汉明距离对（`modules/detection_storage.py` 管理，外键级联删除） |
| `media_thumbnails` / `video_date_metadata` / `media_scan_state` / `scan_logs` | 扫描缓存与增量历史表（F18） | 缩略图索引、视频日期、单文件 `(file_size, mtime_ns, sha256)` 签名及批次扫描日志（`modules/scanner.py` 管理） |

---

## 5. 核心模块接口速查

- **数据库层（`database.py`）**：`get_connection()`（调用方务必配合 `closing()`）、`init_database()`、`insert_media()`、`get_all_media()`、`delete_media_by_path()`、`delete_media_by_id()`、`clear_media_index()`、`add_operation_log()`、`list_operation_logs()`、`set_group_item_disposition()`。
- **扫描与媒体库（`modules/scanner.py`、`modules/media_library.py`）**：`scan_folder(folder, incremental=True, ...)`、`list_scan_runs()`、`list_media(keyword, file_type, folder, start_date, end_date)`、`list_detected_groups()`、`list_manual_groups()`、`create_manual_group()`。
- **查重与连拍分组（`modules/duplicate_detector.py`、`modules/similarity_detector.py`、`modules/similarity_group.py`）**：`find_duplicate_files()`、`find_similar_images(paths, threshold=15)`、`group_similar_images()`、`group_burst_candidates()`（结合 pHash 与 30 秒拍摄时间窗）。
- **AI 合成与指令解析（`modules/week5_adapter.py`、`modules/command_parser.py`、`modules/llm_client.py`、`modules/region_transfer.py`、`modules/generative_edit.py`）**：`get_capabilities_status()`、`parse_command()`、`parse_with_llm()`（含 JSON 容错与 3 次自动重试）、`replace_background()`、`redraw()` / `redraw_variants()`（支持 CPU 离线兜底）。表情融合通过 `modules/face_mesh.py` / `modules/face_landmark.py` 支持多人合影（单张最多 10 张脸，按位置匹配后逐脸迁移，底图与参考人脸数不一致时只处理能配对的人脸并提示）。
- **版本管理、评分与选片（`modules/composition_manager.py`、`modules/quality_scorer.py`、`modules/user_preferences.py`）**：`save_composition_result()`、`regenerate_composition()`、`get_version_chain()`、`compare_versions()`、`score_group_photos()`、`build_selection_view()`、`list_preferences()`。
- **安全整理（`modules/safe_organizer.py`）**：`collect_organization_entries(scope)`、`build_organization_plan(entries, target_root, operation, on_conflict)`、`execute_plan(plan, confirmed=True)`（执行前二次校验源文件 SHA-256 并写入 `operation_logs`）、`export_plan_csv()`。

---

## 6. 自动化测试与交付材料

全量自动化测试共 **227 项**（当前基线 **227 通过 / 0 跳过 / 0 失败**；保真与区域迁移样张随仓库放在 `tests/fixtures/`，人脸备用检测器 YuNet 模型放在 `models/`，无需额外配置即可跑满）：

```powershell
# 一键运行：直接双击根目录 测试一键运行.cmd，或执行：
.\.venv\Scripts\python.exe -m unittest discover -s tests -q

# 按周次单独运行测试
.\.venv\Scripts\python.exe -m unittest tests/test_week2.py tests/test_week6.py tests/test_week7.py tests/test_week8.py -v
```

### 终验交付文档索引

- **总索引与计划**：[00-交付索引](验收交付相关文档/00-交付索引.md) · [01-项目计划与跟踪](验收交付相关文档/01-项目计划与跟踪.md) · [八周周志合并稿](weekly-report/项目计划与跟踪总结.md) · [02-需求分析与跟踪](验收交付相关文档/02-需求分析与跟踪.md)
- **设计与测试**：[03-架构与关键设计](验收交付相关文档/03-架构与关键设计.md) · [03-附件·AI合成技术文档](验收交付相关文档/03-附件-AI合成技术文档.md) · [04-测试计划与报告](验收交付相关文档/04-测试计划与报告.md)
- **部署与演示**：[05-部署说明](验收交付相关文档/05-部署说明.md) · [06-系统使用手册](验收交付相关文档/06-系统使用手册.md) · [07-演示流程](验收交付相关文档/07-演示流程.md) · [10-优化清单](验收交付相关文档/10-优化清单.md)
- **总结与规范**：[08-AI使用情况与心得](验收交付相关文档/08-AI使用情况与心得.md) · [08-附录·完整决策日志](验收交付相关文档/08-附录-AI协作完整决策日志.md) · [11-用户试用报告](验收交付相关文档/11-用户试用报告.md) · [UI 开发规范](AGENTS.md)
- **历史归档**：[阶段交接记录](docs/历史归档/HANDOFF.md) · [第七周全量测试报告](docs/历史归档/第七周全量测试报告.md) · [第2周使用说明](docs/历史归档/第2周使用说明.md) · [第2周提交与验收清单](docs/历史归档/第2周提交与验收清单.md)
