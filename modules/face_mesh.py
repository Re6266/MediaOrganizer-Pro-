"""本地 MediaPipe FaceLandmarker 关键点检测（可选增强模块）。

能力说明：
- 使用本地 .task 模型检测 478 个人脸关键点，精确定位眼睛、嘴部、脸轮廓。
- 模型文件缺失或 MediaPipe 未安装时，detect_landmarks() 返回 None，
  由上层 face_landmark.py 自动回退到肤色启发式，保证功能不中断。
- 图片全程在本地处理，不上传、不联网。

依赖：mediapipe>=1.2（Tasks API）、models/face_landmarker.task
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "face_landmarker.task"

_LANDMARKER = None
_INIT_FAILED = False

# MediaPipe Face Mesh 关键点索引
LEFT_EYE = [33, 133, 159, 145, 158, 153]
RIGHT_EYE = [362, 263, 386, 374, 387, 380]
MOUTH = [0, 13, 14, 17, 61, 291, 78, 308, 62, 292]
FACE_OVAL = [10, 152, 234, 454, 323, 93, 351, 137, 345, 352]


def is_available() -> bool:
    """检查 MediaPipe 与模型文件是否可用。"""
    if not MODEL_PATH.exists():
        return False

    try:
        import mediapipe  # noqa: F401
        return True
    except Exception:
        return False


def _get_landmarker():
    """延迟初始化并缓存 landmarker（避免每次检测都重新加载模型）。"""
    global _LANDMARKER, _INIT_FAILED
    if _LANDMARKER is not None:
        return _LANDMARKER
    if _INIT_FAILED:
        return None
    if not is_available():
        _INIT_FAILED = True
        return None

    try:
        import mediapipe as mp
        from mediapipe.tasks import python as tasks_python
        from mediapipe.tasks.python import vision

        options = vision.FaceLandmarkerOptions(
            base_options=tasks_python.BaseOptions(
                model_asset_buffer=MODEL_PATH.read_bytes()
            ),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=1,
        )
        _LANDMARKER = vision.FaceLandmarker.create_from_options(options)
        return _LANDMARKER
    except Exception:
        _INIT_FAILED = True
        return None


def _box_from_indices(
    landmarks, indices: list[int], width: int, height: int,
    pad_x: float = 0.0, pad_y: float = 0.0,
) -> tuple[int, int, int, int]:
    """由一组关键点索引计算包围框，pad 按框尺寸比例外扩。"""
    xs = [landmarks[i].x * width for i in indices]
    ys = [landmarks[i].y * height for i in indices]
    x1, x2 = min(xs), max(xs)
    y1, y2 = min(ys), max(ys)
    pw, ph = x2 - x1, y2 - y1
    x1 -= pw * pad_x
    x2 += pw * pad_x
    y1 -= ph * pad_y
    y2 += ph * pad_y
    return (
        int(max(0, x1)), int(max(0, y1)),
        int(min(width, x2)), int(min(height, y2)),
    )


def detect_landmarks(image: np.ndarray) -> dict | None:
    """检测人脸关键点，返回结构化区域；不可用时返回 None。

    返回：
        {
          "source": "mediapipe",
          "count": 478,
          "points": [(x, y), ...],  # 像素坐标，长度 = count
          "face": (x1, y1, x2, y2),
          "eyes": (x1, y1, x2, y2),   # 双眼合并区域
          "mouth": (x1, y1, x2, y2),
        }
    """
    landmarker = _get_landmarker()
    if landmarker is None:
        return None

    try:
        import mediapipe as mp

        height, width = image.shape[:2]
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = landmarker.detect(mp_image)
    except Exception:
        return None

    if not result.face_landmarks:
        return None

    lm = result.face_landmarks[0]
    points = [(int(p.x * width), int(p.y * height)) for p in lm]

    return {
        "source": "mediapipe",
        "count": len(points),
        "points": points,
        "face": _box_from_indices(lm, FACE_OVAL, width, height, 0.10, 0.10),
        "eyes": _box_from_indices(
            lm, LEFT_EYE + RIGHT_EYE, width, height, 0.35, 0.55
        ),
        "mouth": _box_from_indices(lm, MOUTH, width, height, 0.25, 0.35),
    }
