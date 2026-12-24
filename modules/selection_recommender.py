"""本地选片建议：为一组原始照片推荐「底图 / 人脸 / 背景」三种合成输入。

设计约束（第 6 周）：

- 只读取原始文件，不写数据库、不改动任何文件；
- 不依赖第 5 周的合成模块，输出是纯数据结构，由调用方决定怎么用；
- 人脸检测以参数注入，默认用 OpenCV 自带的 Haar 级联（不新增依赖），
  测试里可以换成替身，避免依赖真实人脸照片。

输出的 ``fit`` 是 0-100 的适配分，含义是"这张图适合承担该角色"，
不是照片本身的画质分（画质分见 ``modules/photo_quality``）。
"""

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from modules.photo_quality import analyze_gray, load_rgb

ROLE_BASE = "base"
ROLE_FACE = "face"
ROLE_BACKGROUND = "background"
ROLES = (ROLE_BASE, ROLE_FACE, ROLE_BACKGROUND)

ROLE_LABELS = {
    ROLE_BASE: "底图",
    ROLE_FACE: "人脸",
    ROLE_BACKGROUND: "背景",
}

# 底图分辨率按短边计算：480 以下不给分，1080 以上满分
RESOLUTION_FLOOR = 480
RESOLUTION_TARGET = 1080

# 人脸在画面中的理想占比区间
FACE_RATIO_MIN = 0.02
FACE_RATIO_GOOD = 0.06
FACE_RATIO_OVER = 0.30


def _default_detector():
    """默认人脸检测器：优先随仓库分发的 YuNet（ONNX），其次旧版 Haar 级联。

    OpenCV 5.x 移除了旧的 CascadeClassifier 接口；两种检测器都不可用时
    退化为"检测不到"，由调用方按"未检测到人脸"处理，不抛异常中断选片。
    """
    model_path = None
    for candidate in (
        Path(__file__).resolve().parent.parent / "models" / "face_detection_yunet_2023mar.onnx",
        Path("models/face_detection_yunet_2023mar.onnx"),
    ):
        if candidate.is_file():
            model_path = candidate
            break

    if hasattr(cv2, "FaceDetectorYN") and model_path is not None:
        try:
            yunet = cv2.FaceDetectorYN.create(str(model_path), "", (320, 320), 0.6, 0.3, 5000)
        except Exception:
            yunet = None
        if yunet is not None:
            def detect_yunet(gray):
                image = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR) if gray.ndim == 2 else gray
                height, width = image.shape[:2]
                if height < 20 or width < 20:
                    return []
                try:
                    yunet.setInputSize((width, height))
                    _, faces = yunet.detect(image)
                except Exception:
                    return []
                if faces is None:
                    return []
                return [
                    (int(row[0]), int(row[1]), int(row[2]), int(row[3]))
                    for row in faces
                ]

            return detect_yunet

    if not hasattr(cv2, "CascadeClassifier") or not hasattr(cv2, "data"):
        return lambda gray: []

    cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if not cascade_path.exists():
        return lambda gray: []

    cascade = cv2.CascadeClassifier(str(cascade_path))

    if cascade.empty():
        return lambda gray: []

    def detect(gray):
        found = cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(48, 48)
        )
        return [tuple(int(value) for value in box) for box in found]

    return detect


def _resolution_fit(width, height):
    short = min(width, height)
    span = RESOLUTION_TARGET - RESOLUTION_FLOOR
    return max(0.0, min(100.0, (short - RESOLUTION_FLOOR) / span * 100.0))


def _face_size_fit(ratio):
    if ratio < FACE_RATIO_MIN:
        return 40.0 * ratio / FACE_RATIO_MIN
    if ratio < FACE_RATIO_GOOD:
        return 40.0 + 60.0 * (ratio - FACE_RATIO_MIN) / (FACE_RATIO_GOOD - FACE_RATIO_MIN)
    if ratio <= FACE_RATIO_OVER:
        return 100.0
    return max(30.0, 100.0 - (ratio - FACE_RATIO_OVER) / 0.20 * 70.0)


def _crop(gray, box):
    x, y, width, height = box
    x0, y0 = max(0, x), max(0, y)
    x1 = min(gray.shape[1], x + width)
    y1 = min(gray.shape[0], y + height)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    return gray[y0:y1, x0:x1]


def _base_reasons(metrics, resolution_fit):
    reasons = []
    if resolution_fit >= 80:
        reasons.append("分辨率足够")
    elif resolution_fit < 40:
        reasons.append("分辨率偏低")
    reasons.append("清晰度较好" if metrics["sharpness"] >= 50 else "清晰度一般")
    reasons.append("曝光正常" if metrics["exposure"] >= 70 else "曝光欠佳")
    return reasons


def _face_reasons(ratio, face_metrics):
    reasons = [f"人脸占比 {ratio:.0%}"]
    reasons.append("人脸清晰" if face_metrics["sharpness"] >= 50 else "人脸细节偏少")
    reasons.append("人脸曝光正常" if face_metrics["exposure"] >= 70 else "人脸偏暗或偏亮")
    return reasons


def _background_reasons(metrics, ratio):
    reasons = ["曝光正常" if metrics["exposure"] >= 70 else "曝光欠佳"]
    reasons.append("画面细节丰富" if metrics["sharpness"] >= 50 else "画面偏平")
    reasons.append("无明显人脸" if ratio < FACE_RATIO_MIN else f"人脸占 {ratio:.0%}")
    return reasons


def recommend_inputs(members, *, detect_faces=None):
    """对一组照片给出各角色的适配分与推荐。

    ``members`` 为媒体记录（至少含 ``id`` / ``file_path`` / ``file_type``）。
    ``detect_faces(gray) -> [(x, y, w, h), ...]`` 可替换检测器。

    返回 ``photos``（逐张明细）、``best``（每角色最佳）、``notes``、``errors``。
    生成图与视频不参与推荐。
    """
    detector = detect_faces if detect_faces is not None else _default_detector()

    photos, errors, notes = [], [], []
    seen_hashes = set()
    duplicate_count = 0

    for item in members:
        if item.get("file_type") != "image" or item.get("is_generated"):
            continue

        # 内容完全重复的文件只保留一张：推荐里出现两张一模一样的图没有意义
        file_hash = item.get("file_hash")
        if file_hash:
            if file_hash in seen_hashes:
                duplicate_count += 1
                continue
            seen_hashes.add(file_hash)

        path = item["file_path"]

        try:
            width, height, gray = load_rgb(path)
            metrics = analyze_gray(width, height, gray)
            faces = list(detector(gray) or [])
        except (OSError, ValueError, Image.DecompressionBombError, cv2.error) as exc:
            errors.append(f"{item.get('file_name', path)}：{exc}")
            continue

        image_area = float(gray.shape[0] * gray.shape[1])
        face_area, largest = 0.0, None
        for box in faces:
            _, _, box_w, box_h = box
            face_area += max(0, box_w) * max(0, box_h)
            if largest is None or box_w * box_h > largest[2] * largest[3]:
                largest = box

        ratio = min(1.0, face_area / image_area) if image_area else 0.0

        resolution_fit = _resolution_fit(width, height)
        base_fit = 0.45 * metrics["sharpness"] + 0.30 * metrics["exposure"] + 0.25 * resolution_fit
        background_fit = (
            0.40 * metrics["exposure"]
            + 0.35 * metrics["sharpness"]
            + 0.25 * 100.0 * (1.0 - min(1.0, ratio / 0.25))
        )

        face_fit, face_reasons = None, ["未检测到人脸"]
        if largest is not None:
            crop = _crop(gray, largest)
            if crop is None:
                face_reasons = ["人脸区域过小，无法评估"]
            else:
                face_metrics = analyze_gray(crop.shape[1], crop.shape[0], crop)
                face_fit = (
                    0.40 * face_metrics["sharpness"]
                    + 0.30 * face_metrics["exposure"]
                    + 0.30 * _face_size_fit(ratio)
                )
                face_reasons = _face_reasons(ratio, face_metrics)

        photos.append({
            "media_id": item.get("id"),
            "file_name": item.get("file_name") or Path(path).name,
            "file_path": path,
            "score": metrics["score"],
            "sharpness": metrics["sharpness"],
            "exposure": metrics["exposure"],
            "width": width,
            "height": height,
            "face_count": len(faces),
            "face_ratio": round(ratio, 4),
            "fit": {
                ROLE_BASE: round(base_fit, 1),
                ROLE_FACE: None if face_fit is None else round(face_fit, 1),
                ROLE_BACKGROUND: round(background_fit, 1),
            },
            "reasons": {
                ROLE_BASE: _base_reasons(metrics, resolution_fit),
                ROLE_FACE: face_reasons,
                ROLE_BACKGROUND: _background_reasons(metrics, ratio),
            },
        })

    best = {}
    for role in ROLES:
        eligible = [photo for photo in photos if photo["fit"][role] is not None]
        best[role] = max(eligible, key=lambda photo: photo["fit"][role]) if eligible else None

    if not photos:
        notes.append("没有可用于推荐的原始图片。")
    elif len(photos) < 2:
        notes.append("只有一张可用照片，无法做组内比较。")

    if photos and best[ROLE_FACE] is None:
        notes.append("本组未检测到人脸，人脸来源留空；合成时可只取底图与背景。")

    if duplicate_count:
        notes.append(f"已跳过 {duplicate_count} 张内容完全重复的照片。")

    if len(photos) > 1 and best[ROLE_BASE] is best[ROLE_BACKGROUND]:
        notes.append("底图与背景推荐了同一张照片，可按需从候选中另选。")

    return {
        "photos": sorted(photos, key=lambda photo: -photo["fit"][ROLE_BASE]),
        "best": best,
        "notes": notes,
        "errors": errors,
        "version": "selection-v1",
    }
