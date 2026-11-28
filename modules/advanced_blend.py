"""语义级融合算法：泊松融合 + 拉普拉斯金字塔多频段融合。

这些是传统图像处理的进阶方法，不依赖 AI 模型，全部本地运行。
- 泊松融合：在梯度域求解，让贴片边缘与背景梯度连续，消除接缝。
- 多频段融合：把图像分成多个尺度，低频用底图、高频用参考图，
  在每一层分别混合后重建，比单层 alpha 混合更自然。

能力边界：仍属于图像级融合，不生成新内容，不保证光影/姿态完全一致。
"""

from __future__ import annotations

import cv2
import numpy as np


def _to_float(image: np.ndarray) -> np.ndarray:
    return image.astype(np.float32) / 255.0


def _to_uint8(image: np.ndarray) -> np.ndarray:
    return np.clip(image * 255.0, 0, 255).astype(np.uint8)


def poisson_blend(
    base: np.ndarray,
    patch: np.ndarray,
    mask: np.ndarray,
    center: tuple[int, int],
    mode: str = "normal",
) -> np.ndarray:
    """泊松融合：把 patch 按 mask 融到 base 的 center 位置。

    先将 patch 与 mask 放到与 base 同尺寸的画布上，再调用
    cv2.seamlessClone 在梯度域求解，使边缘过渡自然。
    失败时自动回退到普通 alpha 混合。
    """
    height, width = base.shape[:2]
    ph, pw = patch.shape[:2]
    cx, cy = center

    # patch 在 base 上的左上角
    x1 = int(np.clip(cx - pw / 2, 0, width - pw))
    y1 = int(np.clip(cy - ph / 2, 0, height - ph))

    # 构造与 base 同尺寸的源图和 mask
    src = base.copy()
    src[y1:y1 + ph, x1:x1 + pw] = patch
    full_mask = np.zeros((height, width), dtype=np.uint8)
    full_mask[y1:y1 + ph, x1:x1 + pw] = mask[:ph, :pw]

    flags = cv2.MIXED_CLONE if mode == "mixed" else cv2.NORMAL_CLONE
    try:
        result = cv2.seamlessClone(src, base, full_mask, (cx, cy), flags)
        return result
    except cv2.error:
        # 梯度求解失败（如 mask 全空）时回退
        overlay = base.copy()
        overlay[y1:y1 + ph, x1:x1 + pw] = patch
        alpha = full_mask.astype(np.float32) / 255.0
        return _to_uint8(
            _to_float(base) * (1 - alpha[..., None])
            + _to_float(overlay) * alpha[..., None]
        )


def _gaussian_pyramid(image: np.ndarray, levels: int) -> list[np.ndarray]:
    pyramid = [image.copy()]
    for _ in range(levels):
        pyramid.append(cv2.pyrDown(pyramid[-1]))
    return pyramid


def _laplacian_pyramid(image: np.ndarray, levels: int) -> list[np.ndarray]:
    gaussian = _gaussian_pyramid(image, levels)
    laplacian = []
    for i in range(levels):
        up = cv2.pyrUp(
            gaussian[i + 1],
            dstsize=(gaussian[i].shape[1], gaussian[i].shape[0]),
        )
        laplacian.append(gaussian[i] - up)
    laplacian.append(gaussian[-1])
    return laplacian


def multi_band_blend(
    base: np.ndarray,
    patch: np.ndarray,
    mask: np.ndarray,
    center: tuple[int, int],
    levels: int = 4,
    low_freq_source: str = "base",
) -> np.ndarray:
    """拉普拉斯金字塔多频段融合。

    把参考 patch 放到 base 对应位置，构造融合图 source。
    对 base 与 source 分别做拉普拉斯金字塔，在每层用高斯金字塔的
    mask 混合，最后重建。低频默认取底图（保留底图光影与姿态），
    高频取参考图（保留表情细节）。
    """
    height, width = base.shape[:2]
    ph, pw = patch.shape[:2]
    cx, cy = center
    x1 = int(np.clip(cx - pw / 2, 0, width - pw))
    y1 = int(np.clip(cy - ph / 2, 0, height - ph))

    source = base.copy()
    source[y1:y1 + ph, x1:x1 + pw] = patch
    full_mask = np.zeros((height, width), dtype=np.float32)
    full_mask[y1:y1 + ph, x1:x1 + pw] = mask[:ph, :pw] / 255.0
    full_mask = cv2.GaussianBlur(full_mask, (0, 0), 3)

    base_f = _to_float(base)
    source_f = _to_float(source)

    # 金字塔层数不能超过图像可下采样的极限
    min_side = min(height, width)
    max_levels = max(1, int(np.log2(max(min_side, 16))) - 2)
    levels = max(1, min(levels, max_levels))

    b_lap = _laplacian_pyramid(base_f, levels)
    s_lap = _laplacian_pyramid(source_f, levels)
    m_gauss = _gaussian_pyramid(full_mask, levels)

    blended = []
    for i in range(levels + 1):
        m = m_gauss[i][..., None]
        if low_freq_source == "base" and i == levels:
            # 最高层（低频）完全保留底图，确保光影/姿态不被改变
            blended.append(b_lap[i])
        else:
            blended.append(s_lap[i] * m + b_lap[i] * (1 - m))

    result = blended[-1]
    for i in range(levels - 1, -1, -1):
        result = cv2.pyrUp(
            result, dstsize=(blended[i].shape[1], blended[i].shape[0])
        )
        result = result + blended[i]

    return _to_uint8(result)
