"""人脸区域估计：优先使用 MediaPipe 关键点，备用 YuNet 检测器，缺失时自动降级。

重要边界：
本模块提供的是「人脸大致区域」估计，用于组内照片的局部对齐，
不是 3D 人脸重建，也不保证任意姿态、任意表情的精准迁移。
若无外部模型文件，使用肤色启发式 + 中心区域降级，结果可复现但不宣称精准。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np


_YUNET_CACHE: dict[str, object] = {}


def _try_yunet(image: np.ndarray) -> tuple[int, int, int, int] | None:
    """用 OpenCV 内置的 YuNet（ONNX 模型）检测人脸。

    OpenCV 5.x 移除了 CascadeClassifier，YuNet 作为 MediaPipe 不可用或未检出
    人脸时的备用人脸检测；模型缺失或接口不可用时返回 None，继续走肤色/中心降级。
    """
    if not hasattr(cv2, "FaceDetectorYN"):
        return None
    model_path = None
    for candidate in (
        Path(__file__).resolve().parent.parent / "models" / "face_detection_yunet_2023mar.onnx",
        Path("models/face_detection_yunet_2023mar.onnx"),
    ):
        if candidate.is_file():
            model_path = candidate
            break
    if model_path is None:
        return None
    height, width = image.shape[:2]
    if height < 20 or width < 20:
        return None
    key = str(model_path)
    try:
        detector = _YUNET_CACHE.get(key)
        if detector is None:
            detector = cv2.FaceDetectorYN.create(key, "", (width, height), 0.6, 0.3, 5000)
            _YUNET_CACHE[key] = detector
        detector.setInputSize((width, height))
        _, faces = detector.detect(image)
    except Exception:
        return None
    if faces is None or len(faces) == 0:
        return None
    best = max(faces, key=lambda row: float(row[2]) * float(row[3]))
    x, y, bw, bh = (int(v) for v in best[:4])
    return (max(0, x), max(0, y), min(width, x + bw), min(height, y + bh))


def _try_cascade(image: np.ndarray) -> tuple[int, int, int, int] | None:
    """尝试用 OpenCV 级联模型检测人脸；没有模型文件或运行环境不支持则返回 None。

    仅作为旧版 OpenCV 的附加备用；OpenCV 5.x 移除了 CascadeClassifier 接口，
    此时返回 None，由 _try_yunet 与肤色启发式接替。
    """
    if not hasattr(cv2, "CascadeClassifier"):
        return None

    cascade_paths = []
    data_dir = getattr(cv2.data, "haarcascades", "")
    if data_dir:
        cascade_paths.append(Path(data_dir) / "haarcascade_frontalface_default.xml")
    cascade_paths.extend([
        Path(__file__).resolve().parent.parent / "models" / "haarcascade_frontalface_default.xml",
        Path("models/haarcascade_frontalface_default.xml"),
        Path("haarcascade_frontalface_default.xml"),
    ])

    for path in cascade_paths:
        if not path.exists():
            continue
        cascade = cv2.CascadeClassifier(str(path))
        if cascade.empty():
            continue
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        faces = cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(40, 40)
        )
        if len(faces):
            x, y, w, h = max(faces, key=lambda rect: rect[2] * rect[3])
            return int(x), int(y), int(x + w), int(y + h)
    return None


def _skin_region(image: np.ndarray) -> tuple[int, int, int, int] | None:
    """YCrCb 肤色启发式 + 位置/面积/形状打分。

    单靠肤色阈值会把浅色衣服误判为脸，因此加入人像先验：
    - 脸位于画面上半部且水平居中；
    - 脸的面积不应过大（衣服区域通常远大于脸）；
    - 脸的宽高比接近 0.6~1.3。
    综合打分选最像脸的区域，而不是简单取最大连通块。
    """
    ycrcb = cv2.cvtColor(image, cv2.COLOR_BGR2YCrCb)
    lower = np.array([0, 133, 77], dtype=np.uint8)
    upper = np.array([255, 173, 127], dtype=np.uint8)
    mask = cv2.inRange(ycrcb, lower, upper)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))

    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    height, width = image.shape[:2]
    frame_area = width * height
    candidates = []
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        area = w * h
        ratio = w / max(h, 1)
        cx, cy = x + w / 2, y + h / 2

        # 形状：脸通常略窄于高
        if not (0.55 <= ratio <= 1.30):
            continue
        # 面积：排除过小的噪点和过大的衣服区域
        if not (0.006 * frame_area <= area <= 0.30 * frame_area):
            continue
        # 位置：半身照的人脸中心在上半部、水平居中
        if not (0.10 * height <= cy <= 0.62 * height):
            continue
        if not (0.12 * width <= cx <= 0.88 * width):
            continue

        pos_score = 1.0 - abs(cy - 0.32 * height) / height
        center_score = 1.0 - abs(cx - 0.5 * width) / width
        ideal_area = 0.10 * frame_area
        area_score = 1.0 - min(1.0, abs(area - ideal_area) / ideal_area)
        score = pos_score + center_score + area_score
        candidates.append((score, (x, y, x + w, y + h)))

    if not candidates:
        return None
    candidates.sort(reverse=True, key=lambda item: item[0])
    return candidates[0][1]


def _center_region(image: np.ndarray) -> tuple[int, int, int, int]:
    """最终降级：返回画面中心偏上的矩形区域。"""
    height, width = image.shape[:2]
    w = int(width * 0.35)
    h = int(height * 0.42)
    cx = width // 2
    cy = int(height * 0.42)
    return (
        max(0, cx - w // 2),
        max(0, cy - h // 2),
        min(width, cx + w // 2),
        min(height, cy + h // 2),
    )


def _fallback_face_region(image: np.ndarray) -> dict:
    """MediaPipe 不可用或未检出人脸时的单脸降级：YuNet → 级联 → 肤色 → 中心。"""
    box = _try_yunet(image)
    if box:
        return {"box": box, "source": "yunet", "confidence": "medium", "landmarks": None}

    box = _try_cascade(image)
    if box:
        return {"box": box, "source": "cascade", "confidence": "medium", "landmarks": None}

    box = _skin_region(image)
    if box:
        return {"box": box, "source": "skin", "confidence": "low", "landmarks": None}

    return {
        "box": _center_region(image),
        "source": "center",
        "confidence": "low",
        "landmarks": None,
    }


def detect_faces(image: np.ndarray) -> list[dict]:
    """检测照片中的人脸列表，按从左到右排序；至少返回一个降级结果。

    优先返回 MediaPipe 检测到的全部人脸（最多 MAX_FACES 张），
    用于合影场景下按位置逐人迁移表情；MediaPipe 不可用或未检出时
    回退到旧的单脸估计（YuNet / 级联 / 肤色 / 中心），保证调用方总能拿到一张脸。
    """
    try:
        from modules.face_mesh import detect_face_landmarks
        regions = detect_face_landmarks(image)
        if regions:
            return [
                {
                    "box": region["face"],
                    "source": "mediapipe",
                    "confidence": "high",
                    "landmarks": region,
                }
                for region in regions
            ]
    except Exception:
        pass
    return [_fallback_face_region(image)]


def _box_area(face: dict) -> int:
    x1, y1, x2, y2 = face["box"]
    return max(0, x2 - x1) * max(0, y2 - y1)


def detect_face_region(image: np.ndarray) -> dict:
    """估计主脸区域，返回 box 与来源标记（多人合影时取面积最大的一张）。

    优先级：MediaPipe 关键点（真 AI）→ YuNet 检测器 → 级联（旧版 OpenCV）→ 肤色启发式 → 中心降级。
    任一环节不可用都会自动回退，保证功能不中断。
    需要全部人脸时请使用 detect_faces()。

    返回：
        {
          "box": (x1, y1, x2, y2),
          "source": "mediapipe" | "yunet" | "cascade" | "skin" | "center",
          "confidence": "high" | "medium" | "low",
          "landmarks": dict | None   # 仅 mediapipe 来源时非空
        }
    """
    faces = detect_faces(image)
    return max(faces, key=_box_area)


def face_subregions(box: tuple[int, int, int, int]) -> dict:
    """从人脸框推导眼部与嘴部区域，用于组内表情区域融合。"""
    x1, y1, x2, y2 = box
    w = x2 - x1
    h = y2 - y1
    # 区域收紧，避免贴入脖子/衣服导致方块；只覆盖面部特征本身
    eyes = (
        int(x1 + 0.22 * w), int(y1 + 0.28 * h),
        int(x1 + 0.78 * w), int(y1 + 0.50 * h),
    )
    mouth = (
        int(x1 + 0.30 * w), int(y1 + 0.58 * h),
        int(x1 + 0.70 * w), int(y1 + 0.82 * h),
    )
    return {"eyes": eyes, "mouth": mouth, "face": box}
