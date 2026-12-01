# MediaOrganizer-Pro

面向个人本地媒体库的媒体索引、重复与相似图片识别、照片组管理工具。

## 当前功能

- 扫描指定文件夹中的常见图片和视频，读取基础元数据并建立本地 SQLite 索引。
- 生成缩略图，展示媒体列表和文件详情；扫描不会移动或改写原始文件。
- 使用 SHA-256 识别完全重复文件，使用 pHash 识别视觉相似图片并形成候选组。
- 在“重复检测”页面设置相似判定阈值，一键检测并把结果保存到数据库。
- 在“媒体浏览与照片组”页面按文件名、类型、路径和日期筛选媒体，展开查看详情与大图。
- 查看已保存的重复和相似候选组，勾选成员后复制为可编辑的人工照片组。
- 新建人工照片组，为照片组添加或移除成员。

AI 最佳瞬间合成、结果来源追踪和安全整理仍在后续计划中，当前版本不会删除、移动或覆盖原始媒体文件。

## 运行方式

建议使用 Python 3.10 或更高版本；**请从已登录的本机 Windows PowerShell（处于用户默认桌面 `WinSta0\Default`）启动集成应用**，否则「本地媒体扫描 → 选择文件夹」的系统选择弹窗将无法显示到当前桌面：

```powershell
# 若尚未安装依赖（第2周视频元数据读取需要 pymediainfo）：
pip install -r requirements.txt -r requirements-week2.txt

# 推荐集成版统一入口（从项目根目录执行）：
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8513
```

> 说明：
> - 若服务是从隔离桌面/无界面后台会话（如 `exebox-*`、`CodexSandboxDesktop-*`）启动，点击「选择文件夹」会立即拦截并提示如何从本机终端重启，避免页面长时间假死；此时仍可直接在下方「文件夹路径」输入框手动填写目录后点击「开始扫描」。
> - 根目录的 `启动媒体库.cmd` 与 `desktop_launcher.py` 启动的是第 2 周独立入口 `预览主页.py`（且依赖 `.venv\Scripts\pythonw.exe`），与当前第 1–6 周集成多页入口 `app.py` 不同，集成验收请以 `app.py` 为准。

浏览器打开终端显示的本地地址后，可从侧边栏进入：

- 本地媒体扫描
- 重复检测
- 媒体浏览与照片组
- AI合成
- 结果管理与选片

## 界面与设计原型

界面视觉沿用小组交互原型（仓库外 `prototype/` 目录）的立体主义风格：米色画布、深褐墨色、2px 硬边框与偏移阴影、零圆角。实现方式为 `modules/ui_theme.py` 注入 CSS 与页面头组件，只改样式层，不改数据流与页面结构，因此不影响八周计划中的技术栈与分工。

原型本身是纯静态演示（12 个素材、浏览器 localStorage、不读写真实文件），仅作设计参考，不作为运行版本；真实功能由本仓库的 Streamlit 应用承担。

## 测试

```powershell
python -m unittest discover -s tests -p "test_week3.py" -v
python -m unittest discover -s tests -p "test_week4.py" -v
```

## 目录说明

```text
app.py                         Streamlit 首页入口
pages/                         各功能页面
modules/                       扫描、元数据、检测、媒体库与界面主题模块
database.py                    SQLite 初始化与基础数据访问
tests/                         自动化测试
weekly-report/                 周报
```
