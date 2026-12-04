
import os
from pathlib import Path

# 应用名称与版本
APP_NAME = "MediaOrganizer-Pro"
APP_VERSION = "0.6.0-beta.1"

# 项目根目录
BASE_DIR = Path(__file__).resolve().parent


def is_packaged_mode() -> bool:
    """是否为桌面打包运行态（ZIP 免安装版或 Setup 安装版）。"""
    return (
        os.environ.get("MEDIA_ORGANIZER_PACKAGED") == "1"
        or (BASE_DIR / ".desktop_packaged").exists()
    )


def _resolve_data_dir() -> Path:
    """解析运行数据目录：开发版保持 BASE_DIR/data，打包版默认 %LOCALAPPDATA%\\MediaOrganizer-Pro。"""
    override = os.environ.get("MEDIA_ORGANIZER_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    if is_packaged_mode():
        local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
        if local_appdata:
            return Path(local_appdata) / APP_NAME
        return Path.home() / "AppData" / "Local" / APP_NAME
    return BASE_DIR / "data"


# 数据目录
DATA_DIR = _resolve_data_dir()

# 数据库文件
DATABASE_PATH = DATA_DIR / "organizer.db"

# 缩略图目录
THUMBNAIL_DIR = DATA_DIR / "thumbnails"

# AI 合成照片保存目录
GENERATED_DIR = DATA_DIR / "generated"

# 日志目录
LOGS_DIR = DATA_DIR / "logs"

# 支持的文件格式
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp", ".bmp"
}

VIDEO_EXTENSIONS = {
    ".mp4", ".mov", ".avi", ".mkv"
}

# 自动创建必要目录
DATA_DIR.mkdir(parents=True, exist_ok=True)
THUMBNAIL_DIR.mkdir(parents=True, exist_ok=True)
GENERATED_DIR.mkdir(parents=True, exist_ok=True)
