"""MediaOrganizer-Pro Windows 桌面客户端启动器（pywebview + WebView2）。

职责：
1. 校验 Microsoft Edge WebView2 Runtime 可用性，缺失时给出明确中文提示与官方安装引导。
2. 在后台以无终端方式启动仅监听 127.0.0.1 的 Streamlit 服务（入口为新版工作台 app.py）。
3. 使用 pywebview (edgechromium / WebView2) 打开独立桌面窗口，先展示山湖品牌启动封面，
   服务就绪后无缝切换至本地工作台；启动失败时在窗口内明确展示失败原因与日志路径。
4. 通过 Windows Job Object + 关窗事件 + atexit 三重保障，关闭窗口时彻底回收自己启动的后台进程。
"""

from __future__ import annotations

import atexit
import base64
import ctypes
from ctypes import wintypes
import html
import logging
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

APP_ROOT = Path(__file__).resolve().parent
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

import config  # noqa: E402

APP_TITLE = "MediaOrganizer-Pro"
APP_VERSION = getattr(config, "APP_VERSION", "0.6.0-beta.1")
APP_USER_MODEL_ID = "MediaOrganizerPro.Desktop.Client"
WEBVIEW2_DOWNLOAD_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
WEBVIEW2_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
STARTUP_TIMEOUT_SEC = 65.0
HEALTH_POLL_INTERVAL_SEC = 0.25


def _setup_logging() -> tuple[logging.Logger, Path, Path]:
    """初始化启动器日志与 Streamlit 子进程日志路径。"""
    logs_dir = config.DATA_DIR / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    launcher_log = logs_dir / "launcher.log"
    streamlit_log = logs_dir / "streamlit.log"

    logger = logging.getLogger("media_organizer.launcher")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    handler = logging.FileHandler(launcher_log, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(handler)
    return logger, launcher_log, streamlit_log


def detect_webview2_version() -> str | None:
    """检测系统是否已安装 Microsoft Edge WebView2 Runtime，返回版本号或 None。"""
    if os.environ.get("MEDIA_ORGANIZER_SIMULATE_NO_WEBVIEW2") == "1":
        return None
    if sys.platform != "win32":
        return "non-windows"

    import winreg

    candidates = [
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}"),
        (winreg.HKEY_CURRENT_USER, rf"Software\Microsoft\EdgeUpdate\Clients\{WEBVIEW2_GUID}"),
    ]
    for root, subkey in candidates:
        try:
            with winreg.OpenKey(root, subkey) as key:
                value, _ = winreg.QueryValueEx(key, "pv")
                version = str(value).strip()
                if version and version != "0.0.0.0":
                    return version
        except OSError:
            continue
    return None


def _show_native_message(title: str, message: str, flags: int = 0x10) -> int:
    if sys.platform == "win32":
        return ctypes.windll.user32.MessageBoxW(0, message, title, flags)
    print(f"[{title}] {message}", file=sys.stderr)
    return 0


def _prompt_missing_webview2(launcher_log: Path) -> None:
    """WebView2 缺失时弹出中文提示并引导打开官方安装页面。"""
    msg = (
        "未检测到 Microsoft Edge WebView2 Runtime，无法打开 MediaOrganizer-Pro 桌面窗口。\n\n"
        "请先安装微软官方 WebView2 Runtime（Evergreen 引导程序），安装完成后重新双击启动本程序。\n\n"
        f"日志文件位置：\n{launcher_log}\n\n"
        "是否立即打开微软官方 WebView2 下载页面？"
    )
    # MB_YESNO (0x04) | MB_ICONWARNING (0x30) | MB_TOPMOST (0x40000)
    choice = _show_native_message(f"{APP_TITLE} - 缺少运行组件", msg, 0x04 | 0x30 | 0x40000)
    if choice == 6:  # IDYES
        webbrowser.open(WEBVIEW2_DOWNLOAD_URL)


def _set_app_user_model_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def _read_asset_data_uri(rel_path: str, mime: str = "image/png") -> str:
    path = APP_ROOT / rel_path
    if not path.exists():
        return ""
    raw = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{raw}"


def _build_splash_html() -> str:
    logo_uri = _read_asset_data_uri("static/assets/app_logo.png")
    scenery_uri = _read_asset_data_uri("static/assets/sidebar_scenery.png")
    logo_html = (
        f'<img src="{logo_uri}" alt="MediaOrganizer-Pro" class="logo" />'
        if logo_uri
        else '<div class="logo-fallback">M</div>'
    )
    scenery_style = (
        f"background-image: linear-gradient(180deg, rgba(238,248,243,0.92) 0%, rgba(238,248,243,0.52) 55%, rgba(238,248,243,0.18) 100%), url('{scenery_uri}');"
        if scenery_uri
        else "background: linear-gradient(135deg, #EEF8F3 0%, #DCFCE7 100%);"
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>{APP_TITLE}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%; height: 100%; overflow: hidden;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    color: #0F291E;
    {scenery_style}
    background-size: cover;
    background-position: center bottom;
    display: flex; align-items: center; justify-content: center;
  }}
  .card {{
    width: min(520px, 88vw);
    padding: 38px 36px 32px;
    border-radius: 24px;
    background: linear-gradient(135deg, rgba(255,255,255,0.88) 0%, rgba(255,255,255,0.68) 100%);
    backdrop-filter: blur(20px) saturate(165%);
    -webkit-backdrop-filter: blur(20px) saturate(165%);
    border: 1.5px solid rgba(255,255,255,0.92);
    box-shadow: 0 22px 50px -16px rgba(15, 62, 58, 0.20), inset 0 1.5px 0 rgba(255,255,255,0.95);
    text-align: center;
  }}
  .logo {{
    width: 88px; height: 88px;
    border-radius: 22px;
    box-shadow: 0 12px 28px -8px rgba(14, 112, 56, 0.35);
    margin-bottom: 18px;
  }}
  .logo-fallback {{
    width: 88px; height: 88px; margin: 0 auto 18px; border-radius: 22px;
    background: linear-gradient(135deg, #21AD5C, #0E7038);
    color: #fff; font-size: 38px; font-weight: 800;
    display: flex; align-items: center; justify-content: center;
  }}
  .title {{
    font-size: 26px; font-weight: 800; letter-spacing: -0.02em;
    color: #0F291E; margin-bottom: 8px;
  }}
  .badge {{
    display: inline-block; padding: 3px 12px; border-radius: 999px;
    background: rgba(22, 163, 74, 0.12); color: #11753B;
    font-size: 12px; font-weight: 700; margin-bottom: 14px;
  }}
  .subtitle {{
    font-size: 14px; color: #46615B; line-height: 1.6; margin-bottom: 24px;
  }}
  .bar-track {{
    width: 100%; height: 8px; border-radius: 999px;
    background: rgba(15, 45, 42, 0.08); overflow: hidden; margin-bottom: 14px;
  }}
  .bar-fill {{
    width: 42%; height: 100%; border-radius: 999px;
    background: linear-gradient(90deg, #21AD5C 0%, #158C48 55%, #0E7038 100%);
    animation: slide 1.4s ease-in-out infinite;
  }}
  @keyframes slide {{
    0% {{ transform: translateX(-100%); }}
    100% {{ transform: translateX(340%); }}
  }}
  .status {{
    font-size: 13px; font-weight: 600; color: #15803D;
  }}
  .note {{
    margin-top: 14px; font-size: 12px; color: #647F78;
  }}
</style>
</head>
<body>
  <div class="card">
    {logo_html}
    <div class="title">{APP_TITLE}</div>
    <div class="badge">Windows 桌面测试版 v{html.escape(APP_VERSION)}</div>
    <div class="subtitle">本地隐私优先 · 扫描、去重、分组、AI 合成与智能选片一站式工作台</div>
    <div class="bar-track"><div class="bar-fill"></div></div>
    <div class="status" id="status-text">正在启动本地工作台服务，请稍候…</div>
    <div class="note">所有扫描与分析均在本机完成，原始文件只读不动</div>
  </div>
</body>
</html>"""


def _build_error_html(reason: str, launcher_log: Path, streamlit_log: Path, log_tail: str) -> str:
    safe_reason = html.escape(reason)
    safe_launcher = html.escape(str(launcher_log))
    safe_st = html.escape(str(streamlit_log))
    safe_tail = html.escape(log_tail.strip() or "（无更多日志输出）")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>{APP_TITLE} - 启动失败</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    width: 100vw; min-height: 100vh;
    background: #EEF8F3; color: #0F291E;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    display: flex; align-items: center; justify-content: center; padding: 28px;
  }}
  .panel {{
    width: min(720px, 94vw); background: #FFFFFF;
    border-radius: 20px; padding: 30px 32px;
    border: 1px solid #DDF3E6;
    box-shadow: 0 18px 42px -14px rgba(15, 62, 58, 0.16);
  }}
  h1 {{ font-size: 22px; color: #B91C1C; margin-bottom: 12px; }}
  .reason {{
    background: #FEF2F2; border: 1px solid #FECACA; color: #991B1B;
    border-radius: 12px; padding: 12px 14px; font-size: 14px; line-height: 1.6;
    margin-bottom: 16px;
  }}
  .label {{ font-size: 13px; font-weight: 700; color: #0F291E; margin: 12px 0 6px; }}
  .path {{
    font-family: Consolas, monospace; font-size: 12px; color: #15803D;
    background: #F2FBF6; border: 1px solid #DDF3E6; border-radius: 8px;
    padding: 8px 10px; word-break: break-all;
  }}
  pre {{
    margin-top: 6px; max-height: 220px; overflow: auto;
    background: #0F172A; color: #E2E8F0; border-radius: 10px;
    padding: 12px; font-size: 12px; line-height: 1.5; white-space: pre-wrap;
    word-break: break-word;
  }}
  .actions {{ margin-top: 20px; display: flex; gap: 12px; }}
  button {{
    cursor: pointer; border: none; border-radius: 999px; padding: 10px 20px;
    font-size: 14px; font-weight: 600;
  }}
  .btn-primary {{ background: #16A34A; color: #fff; }}
  .btn-secondary {{ background: #E2E8F0; color: #0F291E; }}
</style>
</head>
<body>
  <div class="panel">
    <h1>MediaOrganizer-Pro 本地服务启动失败</h1>
    <div class="reason">{safe_reason}</div>
    <div class="label">日志文件位置</div>
    <div class="path">启动器日志：{safe_launcher}<br/>服务日志：{safe_st}</div>
    <div class="label">最近日志摘要</div>
    <pre>{safe_tail}</pre>
    <div class="actions">
      <button class="btn-primary" onclick="window.pywebview && window.pywebview.api.open_logs_folder()">打开日志目录</button>
      <button class="btn-secondary" onclick="window.pywebview && window.pywebview.api.close_window()">关闭窗口</button>
    </div>
  </div>
</body>
</html>"""


class _Win32JobObject:
    """将后台子进程绑定到 Win32 Job Object，主进程退出或异常终止时自动清理整棵进程树。"""

    def __init__(self) -> None:
        self._handle = None
        if sys.platform != "win32":
            return
        try:
            kernel32 = ctypes.windll.kernel32
            job = kernel32.CreateJobObjectW(None, None)
            if not job:
                return

            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("ReadOperationCount", ctypes.c_uint64),
                    ("WriteOperationCount", ctypes.c_uint64),
                    ("OtherOperationCount", ctypes.c_uint64),
                    ("ReadTransferCount", ctypes.c_uint64),
                    ("WriteTransferCount", ctypes.c_uint64),
                    ("OtherTransferCount", ctypes.c_uint64),
                ]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
            JobObjectExtendedLimitInformation = 9

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok = kernel32.SetInformationJobObject(
                job,
                JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if ok:
                self._handle = job
            else:
                kernel32.CloseHandle(job)
        except Exception:
            self._handle = None

    def assign(self, pid: int) -> None:
        if not self._handle or sys.platform != "win32":
            return
        try:
            kernel32 = ctypes.windll.kernel32
            PROCESS_SET_QUOTA = 0x0100
            PROCESS_TERMINATE = 0x0001
            proc_handle = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)
            if proc_handle:
                try:
                    kernel32.AssignProcessToJobObject(self._handle, proc_handle)
                finally:
                    kernel32.CloseHandle(proc_handle)
        except Exception:
            pass

    def close(self) -> None:
        if self._handle and sys.platform == "win32":
            try:
                ctypes.windll.kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _tail_file(path: Path, max_lines: int = 30) -> str:
    if not path.exists():
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-max_lines:])
    except OSError:
        return ""


def _apply_window_icon(title: str, icon_path: Path) -> None:
    """为 pywebview Win32 顶层窗口设置任务栏与标题栏山湖图标。"""
    if sys.platform != "win32" or not icon_path.exists():
        return
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        hicon_big = user32.LoadImageW(0, str(icon_path), IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        hicon_small = user32.LoadImageW(0, str(icon_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if hicon_big:
            user32.SendMessageW(hwnd, WM_SETICON, 1, hicon_big)
        if hicon_small:
            user32.SendMessageW(hwnd, WM_SETICON, 0, hicon_small)
    except Exception:
        pass


def _calc_window_size() -> tuple[int, int]:
    width, height = 1440, 900
    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32
            sw = user32.GetSystemMetrics(0)
            sh = user32.GetSystemMetrics(1)
            if sw > 0 and sh > 0:
                width = min(width, max(1080, int(sw * 0.90)))
                height = min(height, max(700, int(sh * 0.88)))
        except Exception:
            pass
    return width, height


def _terminate_process_tree(proc: subprocess.Popen | None, logger: logging.Logger) -> None:
    if proc is None:
        return
    if proc.poll() is not None:
        return
    pid = proc.pid
    logger.info("Terminating Streamlit server process tree (pid=%s)...", pid)
    try:
        proc.terminate()
        proc.wait(timeout=3.0)
        logger.info("Streamlit server exited cleanly (pid=%s).", pid)
        return
    except Exception:
        pass

    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=5,
                check=False,
            )
            logger.info("Streamlit server tree force-killed via taskkill (pid=%s).", pid)
        except Exception as exc:
            logger.warning("taskkill failed for pid=%s: %s", pid, exc)
    else:
        try:
            proc.kill()
        except Exception:
            pass


def main() -> int:
    _set_app_user_model_id()

    # 若处于打包目录且未手动指定数据目录，显式固化给子进程
    if config.is_packaged_mode() and not os.environ.get("MEDIA_ORGANIZER_DATA_DIR"):
        os.environ["MEDIA_ORGANIZER_DATA_DIR"] = str(config.DATA_DIR)

    logger, launcher_log, streamlit_log = _setup_logging()
    logger.info("=== %s v%s starting ===", APP_TITLE, APP_VERSION)
    logger.info("APP_ROOT=%s", APP_ROOT)
    logger.info("DATA_DIR=%s", config.DATA_DIR)
    logger.info("PYTHON=%s", sys.executable)

    wv2_version = detect_webview2_version()
    if not wv2_version:
        logger.error("Microsoft Edge WebView2 Runtime not detected.")
        _prompt_missing_webview2(launcher_log)
        return 2
    logger.info("Detected WebView2 Runtime: %s", wv2_version)

    try:
        import webview  # type: ignore
    except Exception as exc:
        logger.exception("Failed to import pywebview: %s", exc)
        _show_native_message(
            f"{APP_TITLE} - 启动失败",
            f"桌面窗口组件 pywebview 加载失败：{exc}\n\n日志文件：{launcher_log}",
            0x10,
        )
        return 3

    app_entry = APP_ROOT / "app.py"
    if not app_entry.exists():
        msg = f"未找到工作台入口文件：{app_entry}"
        logger.error(msg)
        _show_native_message(f"{APP_TITLE} - 启动失败", f"{msg}\n\n日志文件：{launcher_log}", 0x10)
        return 4

    port = _pick_free_port()
    url = f"http://127.0.0.1:{port}"
    health_url = f"{url}/_stcore/health"
    logger.info("Starting local Streamlit server on %s", url)

    child_env = os.environ.copy()
    child_env["PYTHONUTF8"] = "1"
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["STREAMLIT_BROWSER_GATHER_USAGE_STATS"] = "false"
    child_env["MEDIA_ORGANIZER_DATA_DIR"] = str(config.DATA_DIR)
    if config.is_packaged_mode():
        child_env["MEDIA_ORGANIZER_PACKAGED"] = "1"

    st_log_handle = open(streamlit_log, "w", encoding="utf-8", errors="replace")
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    job = _Win32JobObject()

    proc: subprocess.Popen | None = None
    cleaned_up = threading.Event()
    closing_event = threading.Event()

    def cleanup() -> None:
        if cleaned_up.is_set():
            return
        cleaned_up.set()
        closing_event.set()
        _terminate_process_tree(proc, logger)
        try:
            st_log_handle.close()
        except Exception:
            pass
        job.close()
        logger.info("=== %s exited ===", APP_TITLE)

    atexit.register(cleanup)

    try:
        cmd = [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(app_entry),
            "--server.headless",
            "true",
            "--server.address",
            "127.0.0.1",
            "--server.port",
            str(port),
            "--server.fileWatcherType",
            "none",
            "--browser.gatherUsageStats",
            "false",
            "--global.developmentMode",
            "false",
        ]
        proc = subprocess.Popen(
            cmd,
            cwd=str(APP_ROOT),
            env=child_env,
            stdin=subprocess.DEVNULL,
            stdout=st_log_handle,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        job.assign(proc.pid)
        logger.info("Spawned Streamlit subprocess pid=%s", proc.pid)
    except Exception as exc:
        logger.exception("Failed to launch Streamlit subprocess: %s", exc)
        cleanup()
        _show_native_message(
            f"{APP_TITLE} - 启动失败",
            f"无法启动本地工作台服务：{exc}\n\n日志文件：{launcher_log}",
            0x10,
        )
        return 5

    window_ref: list = [None]

    class _DesktopApi:
        def open_logs_folder(self) -> None:
            logs_dir = launcher_log.parent
            if sys.platform == "win32":
                os.startfile(str(logs_dir))  # type: ignore[attr-defined]
            else:
                webbrowser.open(logs_dir.as_uri())

        def close_window(self) -> None:
            win = window_ref[0]
            if win is not None:
                win.destroy()

    api = _DesktopApi()
    win_w, win_h = _calc_window_size()
    webview_storage = config.DATA_DIR / "webview2_cache"
    webview_storage.mkdir(parents=True, exist_ok=True)

    window = webview.create_window(
        title=APP_TITLE,
        html=_build_splash_html(),
        width=win_w,
        height=win_h,
        min_size=(1024, 680),
        resizable=True,
        background_color="#EEF8F3",
        text_select=True,
        js_api=api,
    )
    window_ref[0] = window

    def on_closed() -> None:
        logger.info("Main window closed by user.")
        cleanup()

    window.events.closed += on_closed

    def wait_for_server_and_switch(win) -> None:
        icon_path = APP_ROOT / "static" / "assets" / "app_icon.ico"
        for _ in range(8):
            _apply_window_icon(APP_TITLE, icon_path)
            time.sleep(0.15)

        deadline = time.monotonic() + STARTUP_TIMEOUT_SEC
        last_error = ""
        while time.monotonic() < deadline and not closing_event.is_set():
            if proc is not None and proc.poll() is not None:
                code = proc.returncode
                reason = f"本地 Streamlit 服务提前退出（退出码 {code}）。"
                logger.error("%s", reason)
                st_log_handle.flush()
                tail = _tail_file(streamlit_log)
                if not closing_event.is_set():
                    win.load_html(_build_error_html(reason, launcher_log, streamlit_log, tail))
                return
            try:
                with urllib.request.urlopen(health_url, timeout=0.6) as resp:
                    if resp.status == 200:
                        logger.info("Streamlit health check passed; loading %s", url)
                        if not closing_event.is_set():
                            win.load_url(url)
                        return
            except (OSError, urllib.error.URLError) as exc:
                last_error = str(exc)
            time.sleep(HEALTH_POLL_INTERVAL_SEC)

        if closing_event.is_set():
            return
        reason = f"等待本地服务就绪超时（>{int(STARTUP_TIMEOUT_SEC)} 秒）。最后一次连接状态：{last_error or '无响应'}"
        logger.error("%s", reason)
        st_log_handle.flush()
        tail = _tail_file(streamlit_log)
        win.load_html(_build_error_html(reason, launcher_log, streamlit_log, tail))

    webview.settings["ALLOW_DOWNLOADS"] = True

    # 禁止 Edge WebView2 因 Streamlit 默认 <html lang="en"> 触发自动翻译，避免中文按钮被机翻串词
    existing_wv2_args = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "").strip()
    if "--disable-features=Translate" not in existing_wv2_args:
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (
            f"{existing_wv2_args} --disable-features=Translate".strip()
        )

    try:
        webview.start(
            func=wait_for_server_and_switch,
            args=(window,),
            gui="edgechromium",
            private_mode=False,
            storage_path=str(webview_storage),
            debug=False,
        )
    except Exception as exc:
        logger.exception("pywebview runtime error: %s", exc)
        _show_native_message(
            f"{APP_TITLE} - 窗口异常",
            f"桌面窗口启动失败：{exc}\n\n日志文件：{launcher_log}",
            0x10,
        )
        cleanup()
        return 6
    finally:
        cleanup()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
