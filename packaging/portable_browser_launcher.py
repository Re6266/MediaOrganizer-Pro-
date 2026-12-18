"""Offline Windows launcher: use the bundled interpreter and a local browser."""
from pathlib import Path
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser

root = Path(__file__).resolve().parent
app = root / "app"
python = root / "runtime" / "python" / "python.exe"
env = os.environ.copy()
env["MEDIA_ORGANIZER_PACKAGED"] = "1"
env["PYTHONUTF8"] = "1"
env.pop("PYTHONHOME", None)
env.pop("PYTHONPATH", None)
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
url = f"http://127.0.0.1:{port}"
data = Path(os.environ.get("MEDIA_ORGANIZER_DATA_DIR") or (Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MediaOrganizer-Pro"))
logs = data / "logs"
logs.mkdir(parents=True, exist_ok=True)
with (logs / "browser-launch.log").open("a", encoding="utf-8") as log:
    process = subprocess.Popen([str(python), "-m", "streamlit", "run", str(app / "app.py"),
        "--server.address=127.0.0.1", f"--server.port={port}", "--server.headless=true",
        "--browser.gatherUsageStats=false"], cwd=app, env=env, stdout=log, stderr=log)
    try:
        for _ in range(90):
            if process.poll() is not None:
                raise RuntimeError(f"Startup failed. See {logs / 'browser-launch.log'}")
            try:
                with urllib.request.urlopen(url + "/_stcore/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(1)
        else:
            raise RuntimeError("Startup timed out. Check browser-launch.log.")
        webbrowser.open(url)
        print("MediaOrganizer-Pro is running at", url)
        print("Keep this window open. Press Ctrl+C to stop the local service.")
        process.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=15)
