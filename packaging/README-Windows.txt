MediaOrganizer-Pro v0.6.0-beta.1 (Windows x64 桌面测试版)
================================================================

1. 启动方式
- 免安装 ZIP 版：解压到任意本地目录（支持含中文和空格的路径）后，双击 MediaOrganizer-Pro.exe 即可打开独立桌面工作台。
- Setup 安装版：运行安装包后，从开始菜单（或可选的桌面快捷方式）启动 MediaOrganizer-Pro。
- 首次启动会自动拉起仅监听本机 127.0.0.1 的本地服务，服务就绪后自动从启动封面切换至工作台。关闭窗口时会自动回收后台服务。

2. 系统要求
- Windows 10 / Windows 11 (64 位)
- 需要 Microsoft Edge WebView2 Runtime（Windows 11 及多数 Windows 10 已内置；如缺失，程序与安装器会弹出中文提示并引导前往微软官方页面下载安装）。
- 无需在电脑上单独安装 Python。

3. 用户数据与日志位置（免安装版与安装版共享）
- 原始媒体文件全程只读，绝不会自动修改或删除您的原图/原视频。
- 数据库、缩略图、AI 合成结果与运行日志默认保存在：
  %LOCALAPPDATA%\MediaOrganizer-Pro\
  ├─ organizer.db       （本地媒体索引与照片组数据库）
  ├─ thumbnails\        （缩略图缓存）
  ├─ generated\         （AI 合成作品保存目录）
  ├─ webview2_cache\    （桌面窗口缓存）
  └─ logs\              （launcher.log 与 streamlit.log）
- 卸载安装版时，默认完整保留上述用户数据目录；免安装版与安装版之间可无缝读取同一份媒体库数据。

4. AI 功能启用条件说明
- 内置离线可用（无需联网、无需 API Key）：
  * 本地媒体扫描、重复与相似照片检测（SHA-256 + pHash）
  * 照片分组管理、画质评估与智能选片、只读打包导出（ZIP / CSV）
  * 本地人脸关键点（face_landmarker.task）与多类人像分割（selfie_multiclass_256x256.tflite）已随包内置，可直接用于本地表情/光线融合、局部改色与背景替换。
- 可选增强功能（需自行配置）：
  * 「自然语言对话式合成解析」（DeepSeek API）：
    在 %LOCALAPPDATA%\MediaOrganizer-Pro\.env（或系统环境变量）中配置：
      DEEPSEEK_API_KEY=你的真实Key
      DEEPSEEK_MODEL=deepseek-chat
    未配置时自动使用内置本地规则解析，不影响基础功能。
  * 「生成式局部重绘 / 换发型」（外部扩散模型）：
    本测试版未内置数 GB 的扩散模型权重。如需使用，请按项目文档自行准备本地模型目录并设置环境变量 GEN_MODELS。

5. 故障排查
- 若启动失败，窗口会直接显示失败原因与日志路径，也可手动查看：
  %LOCALAPPDATA%\MediaOrganizer-Pro\logs\launcher.log
  %LOCALAPPDATA%\MediaOrganizer-Pro\logs\streamlit.log
