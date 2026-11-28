"""本地图像融合工具：羽化蒙版、椭圆区域、alpha 混合。

全部由 numpy / OpenCV 实现，不依赖外部模型，也不上传任何图片。
"""

from __future__ import annotations

import cv2
import numpy as np
from PIL import Image


def to_pil(image: np.ndarray) -> Image.Image:
    """OpenCV BGR ndarray 转 Pillow RGB。"""
    return Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))


def from_pil(image: Image.Image) -> np.ndarray:
    """Pillow RGB 转 OpenCV BGR ndarray。"""
    return cv2.cvtColor(np.asarray(image.convert("RGB")), cv2.COLOR_RGB2BGR)


def load_image(path) -> np.ndarray:
    """读取图片为 BGR ndarray；支持中文路径；失败时抛出 ValueError。

    Windows 下 cv2.imread 无法读取中文路径，改用 np.fromfile + imdecode。
    """
    image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"无法读取图片：{path}")
    return image


def resize_to_match(source: np.ndarray, target: np.ndarray) -> np.ndarray:
    """把 source 缩放到 target 的宽高。"""
    height, width = target.shape[:2]
    return cv2.resize(source, (width, height), interpolation=cv2.INTER_AREA)


def elliptical_mask(
    shape,
    center: tuple[float, float] | None = None,
    axes: tuple[float, float] | None = None,
    feather: int = 15,
) -> np.ndarray:
    """生成 0-255 椭圆羽化蒙版。

    shape: (h, w)
    center: (cx, cy)，默认图像中心
    axes: (ax, ay)，默认宽高的 1/3、1/4
    feather: 羽化半径，越大边缘越柔和
    """
    height, width = shape[:2]
    if center is None:
        center = (width / 2, height / 2)
    if axes is None:
        axes = (width / 3, height / 4)

    mask = np.zeros((height, width), dtype=np.uint8)
    cv2.ellipse(
        mask,
        (int(center[0]), int(center[1])),
        (max(1, int(axes[0])), max(1, int(axes[1]))),
        0, 0, 360, 255, -1,
    )
    if feather > 0:
        mask = cv2.GaussianBlur(mask, (0, 0), feather)
    return mask


def feather_mask(mask: np.ndarray, radius: int = 9) -> np.ndarray:
    """对已有蒙版做高斯羽化。"""
    if radius <= 0:
        return mask
    return cv2.GaussianBlur(mask, (0, 0), radius)


def alpha_blend(
    base: np.ndarray,
    overlay: np.ndarray,
    mask: np.ndarray,
    strength: float = 1.0,
) -> np.ndarray:
    """按蒙版把 overlay 融到 base 上。

    strength: 0.0 完全保留 base，1.0 完全按 mask 融合。
    """
    if base.shape[:2] != overlay.shape[:2]:
        overlay = resize_to_match(overlay, base)

    strength = float(np.clip(strength, 0.0, 1.0))
    alpha = mask.astype(np.float32) / 255.0 * strength
    alpha = np.clip(alpha, 0.0, 1.0)
    alpha = np.expand_dims(alpha, axis=2)

    blended = base.astype(np.float32) * (1.0 - alpha) + overlay.astype(np.float32) * alpha
    return np.clip(blended, 0, 255).astype(np.uint8)


def rect_mask(shape, box, feather: int = 9) -> np.ndarray:
    """根据 (x1, y1, x2, y2) 生成矩形羽化蒙版。"""
    height, width = shape[:2]
    mask = np.zeros((height, width), dtype=np.uint8)
    x1, y1, x2, y2 = [int(round(v)) for v in box]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(width, x2), min(height, y2)
    if x2 > x1 and y2 > y1:
        mask[y1:y2, x1:x2] = 255
    return feather_mask(mask, feather)
