"""Create isolated demo inputs, then print the launch environment."""
from pathlib import Path
from shutil import copy2
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import cv2
    import numpy as np

    source_dir = ROOT / "data" / "week8-demo" / "samples"
    source_dir.mkdir(parents=True, exist_ok=True)
    for item in (ROOT / "demo-media").glob("*/*"):
        if item.is_file() and item.suffix.lower() in {".jpeg", ".jpg", ".png", ".webp"}:
            dest = source_dir / (item.parent.name + "_" + item.name)
            if not dest.exists():
                copy2(item, dest)
    video = source_dir / "样例首帧.avi"
    if not video.exists():
        writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10, (160, 120))
        if not writer.isOpened():
            raise RuntimeError("当前 OpenCV 无法创建 AVI 测试样本")
        try:
            for step in range(20):
                frame = np.full((120, 160, 3), (50, 94, 35), np.uint8)
                cv2.circle(frame, (22 + 5 * step, 60), 12, (210, 239, 180), -1)
                writer.write(frame)
        finally:
            writer.release()
    os.environ["MEDIA_ORGANIZER_DATA_DIR"] = str(source_dir.parent)
    from import_week6_demo import main as import_selection_demo

    import_selection_demo()
    print("扫描输入目录：", source_dir)
    print("启动前设置 MEDIA_ORGANIZER_DATA_DIR：", source_dir.parent)


if __name__ == "__main__":
    main()
