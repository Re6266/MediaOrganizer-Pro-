"""Assemble a relocatable Windows x64 browser edition from provisioned runtimes."""
from pathlib import Path
import argparse
import shutil
import subprocess

parser = argparse.ArgumentParser()
parser.add_argument("--python", type=Path, required=True)
parser.add_argument("--core-packages", type=Path, required=True)
parser.add_argument("--redraw-packages", type=Path, required=True)
parser.add_argument("--redraw-models", type=Path, required=True)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--resume", action="store_true")
args = parser.parse_args()
source = Path(__file__).resolve().parents[1]
dest = args.output.resolve()
if dest.exists() and not args.resume:
    raise SystemExit("Output already exists; choose a new directory.")
ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".cache", ".env_ok")
def copy_tree(src, dst):
    if shutil.which("robocopy"):
        result = subprocess.run(["robocopy", str(src), str(dst), "/E", "/MT:8", "/R:1", "/W:1",
            "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/XD", "__pycache__", ".cache", "/XF", "*.pyc", ".env_ok"], capture_output=True)
        if result.returncode >= 8:
            raise RuntimeError(result.stdout.decode(errors="replace"))
    else:
        shutil.copytree(src, dst, dirs_exist_ok=True, ignore=ignore)
for name, packages in [("runtime/python", args.core_packages), ("redraw/runtime", args.redraw_packages)]:
    runtime = dest / name
    copy_tree(args.python, runtime)
    copy_tree(packages, runtime / "Lib/site-packages")
    print("Runtime ready:", name, flush=True)
app = dest / "app"
app.mkdir(exist_ok=True)
for name in ["app.py", "config.py", "database.py", "models.py", "requirements.txt", ".env.example"]:
    if (source / name).is_file():
        shutil.copy2(source / name, app / name)
for name in ["pages", "ui", "modules", "static", "models", ".streamlit"]:
    copy_tree(source / name, app / name)
(app / ".desktop_packaged").touch()
copy_tree(args.redraw_models, dest / "redraw/models")
shutil.copy2(source / "packaging/portable_browser_launcher.py", dest / "launch.py")
(dest / "Start.cmd").write_text('@echo off\ncd /d "%~dp0"\nset PYTHONHOME=\nset PYTHONPATH=\n"%~dp0runtime\\python\\python.exe" -I "%~dp0launch.py"\nif errorlevel 1 pause\n', encoding="ascii")
shutil.copy2(source / "packaging/README-Offline.txt", dest / "README.txt")
print("Ready:", dest, flush=True)
