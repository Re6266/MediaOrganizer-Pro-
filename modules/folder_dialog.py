"""Windows system pickers for a locally launched desktop session."""
import base64
import ctypes
import json
import subprocess
import sys
from pathlib import Path

FOLDER_DIALOG_REV = 2


def _get_desktop_identity():
    """Return (window_station_name, desktop_name) on Windows, or (None, None) if unavailable."""
    if sys.platform != "win32":
        return None, None
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    UOI_NAME = 2

    def _read_uoi_name(handle):
        if not handle:
            return None
        buf = ctypes.create_unicode_buffer(256)
        needed = ctypes.c_ulong()
        ok = user32.GetUserObjectInformationW(handle, UOI_NAME, buf, ctypes.sizeof(buf), ctypes.byref(needed))
        return buf.value if ok else None

    winsta = _read_uoi_name(user32.GetProcessWindowStation())
    desktop = _read_uoi_name(user32.GetThreadDesktop(kernel32.GetCurrentThreadId()))
    return winsta, desktop


def choose_paths(mode):
    if sys.platform != "win32":
        raise RuntimeError("当前桌面选择器仅支持 Windows。")
    if mode not in ("files", "folder"):
        raise ValueError("不支持的选择方式")
    winsta, desktop = _get_desktop_identity()
    if (winsta and winsta.lower() != "winsta0") or (desktop and desktop.lower() != "default"):
        location = f"{winsta or '?'}\\{desktop or '?'}"
        raise RuntimeError(
            f"当前程序运行在非用户默认桌面（{location}），系统选择窗口无法显示到你的屏幕。"
            "请在已登录的本机 Windows PowerShell 中执行 "
            "`python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8513` "
            "重新启动后再试；若仅需临时扫描，也可使用旁边的「网页内浏览目录」或直接在下方「文件夹路径」手动输入目录。"
        )

    try:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
    except Exception:
        pass

    # 将宿主窗体定位在主屏可见工作区中央（不再使用 -32000,-32000 屏幕外隐藏坐标），
    # 并在任务栏可见，避免系统对话框被浏览器遮挡或置于屏幕外。
    setup = """$ErrorActionPreference = 'Stop'
$sw = [System.Diagnostics.Stopwatch]::StartNew()
function TraceStep($msg) { [Console]::Error.WriteLine(("[folder_dialog +" + $sw.Elapsed.TotalSeconds.ToString("0.000") + "s] " + $msg)) }
TraceStep "START"
Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class ScreenDpi { [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value); [DllImport("user32.dll")] public static extern bool SetProcessDPIAware(); }'
try {
    if (-not [ScreenDpi]::SetProcessDpiAwarenessContext([IntPtr](-4))) { [ScreenDpi]::SetProcessDPIAware() | Out-Null }
} catch { [ScreenDpi]::SetProcessDPIAware() | Out-Null }
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
TraceStep "AFTER_WINFORMS"
[System.Windows.Forms.Application]::EnableVisualStyles()
$work = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$cx = $work.Left + [int]($work.Width / 2)
$cy = $work.Top + [int]($work.Height / 2)
$owner = New-Object System.Windows.Forms.Form
$owner.Text = '选择要扫描的文件夹'
$owner.FormBorderStyle = 'None'
$owner.Size = New-Object System.Drawing.Size(1, 1)
$owner.Opacity = 0.01
$owner.TopMost = $true
$owner.ShowInTaskbar = $true
$owner.StartPosition = 'Manual'
$owner.Location = New-Object System.Drawing.Point($cx, $cy)
$owner.Show()
$owner.Activate()
TraceStep ("AFTER_OWNER_SHOW loc=" + $owner.Location.X + "," + $owner.Location.Y)
"""
    if mode == "files":
        picker = """$dialog = New-Object System.Windows.Forms.OpenFileDialog
$dialog.Title = '选择文件'
$dialog.Filter = '所有文件 (*.*)|*.*'
$dialog.Multiselect = $true
$selected = @()
TraceStep "BEFORE_SHOW"
if ($dialog.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { $selected = @($dialog.FileNames) }
TraceStep "AFTER_SHOW"
"""
    else:
        source = str(Path(__file__).with_name("windows_folder_picker.cs")).replace("'", "''")
        picker = f"""Add-Type -Path '{source}'
TraceStep "AFTER_CS_COMPILE"
$selected = @()
TraceStep "BEFORE_SHOW"
$chosen = [WindowsFolderPicker]::Choose($owner.Handle)
TraceStep "AFTER_SHOW"
if ($chosen) {{ $selected = @($chosen) }}
"""
    finish = """$json = ConvertTo-Json -InputObject @($selected) -Compress
$bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
$out = [Console]::OpenStandardOutput()
$out.Write($bytes, 0, $bytes.Length)
if ($dialog) { $dialog.Dispose() }
$owner.Dispose()
"""
    encoded = base64.b64encode((setup + picker + finish).encode("utf-16-le")).decode("ascii")
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-STA", "-EncodedCommand", encoded],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=300,
        )
    except subprocess.TimeoutExpired as exc:
        trace = ""
        if exc.stderr:
            trace = exc.stderr.decode("utf-8", errors="replace").strip().splitlines()[-1:]
            trace = f"（最后阶段：{trace[0]}）" if trace else ""
        raise RuntimeError(f"选择窗口未响应{trace}，请关闭弹窗后重试，或使用「网页内浏览目录」。") from exc
    if result.returncode:
        err_text = result.stderr.decode("utf-8", errors="replace").strip()
        tail = err_text.splitlines()[-1] if err_text else f"exit={result.returncode}"
        raise RuntimeError(f"无法打开系统选择窗口（{tail}），请使用「网页内浏览目录」或从本机桌面重启后重试。")
    try:
        selected = json.loads(result.stdout.decode("utf-8"))
        if not isinstance(selected, list) or not all(isinstance(path, str) for path in selected):
            raise ValueError("invalid picker result")
        return selected
    except (UnicodeError, ValueError) as exc:
        raise RuntimeError("无法读取系统选择结果。") from exc


def choose_folder():
    paths = choose_paths("folder")
    return paths[0] if paths else ""
