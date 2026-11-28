"""关键点驱动的局部网格变形（RBF 径向基函数）。

原理：
- 从参考图和底图各取一组嘴部关键点；
- 每个点的位移 = 底图点位置 - 参考图点位置；
- 用高斯径向基函数把这几个离散位移扩散成整块区域的连续位移场；
- 用 cv2.remap 按位移场采样，使参考图的嘴型"拉伸贴合"到底图。

这是几何变形，不生成新像素。失败时返回原图，保证功能不中断。
"""

from __future__ import annotations

import cv2
import numpy as np

# 嘴部变形使用的关键点索引（FaceMesh 标准编号）
MOUTH_WARP_INDICES = [0, 13, 14, 17, 61, 291, 78, 308, 62, 292, 81, 321]


def _collect_points(landmarks: dict, indices: list[int]) -> np.ndarray:
    """从关键点结果中收集指定索引的像素坐标。"""
    points = landmarks["points"]
    coords = []
    for idx in indices:
        if idx < len(points):
            x, y = points[idx]
            coords.append((float(x), float(y)))
    return np.array(coords, dtype=np.float32)


def _rbf_field(grid: np.ndarray, src_pts: np.ndarray, dst_pts: np.ndarray,
               sigma: float) -> tuple[np.ndarray, np.ndarray]:
    """高斯径向基位移场：把离散关键点位移平滑扩散到 grid 上每个点。"""
    disp_x = np.zeros(grid.shape[0], dtype=np.float32)
    disp_y = np.zeros(grid.shape[0], dtype=np.float32)
    weight_sum = np.zeros(grid.shape[0], dtype=np.float32)
    for src_p, dst_p in zip(src_pts, dst_pts):
        dist_sq = np.sum((grid - src_p) ** 2, axis=1)
        weight = np.exp(-dist_sq / (2.0 * sigma ** 2))
        disp_x += weight * (dst_p[0] - src_p[0])
        disp_y += weight * (dst_p[1] - src_p[1])
        weight_sum += weight
    eps = 1e-6
    return disp_x / (weight_sum + eps), disp_y / (weight_sum + eps)


def displace_points(
    points: list[tuple[float, float]],
    source_landmarks: dict,
    target_landmarks: dict,
    strength: float = 0.5,
    sigma: float = 60.0,
) -> list[tuple[float, float]]:
    """把任意一组点按同一套 RBF 位移场搬过去。

    嘴型变形改的是像素，如果蒙版还停留在变形前的位置，照搬就会错位。
    这个函数让蒙版轮廓和像素用同一个位移场，两者不会分家。
    """
    if strength <= 0 or not source_landmarks or not target_landmarks:
        return list(points)
    src_pts = _collect_points(source_landmarks, MOUTH_WARP_INDICES)
    dst_pts = _collect_points(target_landmarks, MOUTH_WARP_INDICES)
    if len(src_pts) < 4 or len(src_pts) != len(dst_pts):
        return list(points)
    grid = np.array(points, dtype=np.float32).reshape(-1, 2)
    disp_x, disp_y = _rbf_field(grid, src_pts, dst_pts, sigma)
    moved = grid + np.stack([disp_x, disp_y], axis=1) * strength
    return [(float(x), float(y)) for x, y in moved]


def warp_mouth_region(
    source: np.ndarray,
    source_landmarks: dict,
    target_landmarks: dict,
    strength: float = 0.5,
    sigma: float = 60.0,
) -> np.ndarray:
    """把 source 的嘴部区域按关键点位移场变形，贴合 target 的嘴型。

    strength: 变形强度 0~1，0 表示不变形，1 表示完全按关键点对齐。
    sigma:    高斯径向基的扩散半径，越大影响范围越广。
    """
    if strength <= 0 or not source_landmarks or not target_landmarks:
        return source

    src_pts = _collect_points(source_landmarks, MOUTH_WARP_INDICES)
    dst_pts = _collect_points(target_landmarks, MOUTH_WARP_INDICES)
    if len(src_pts) < 4 or len(src_pts) != len(dst_pts):
        return source

    height, width = source.shape[:2]
    # 只在嘴部包围盒的扩展区域内计算位移场，避免全图变形
    mx1, my1, mx2, my2 = source_landmarks["mouth"]
    pad = int(sigma * 1.5)
    ox1 = max(0, mx1 - pad)
    oy1 = max(0, my1 - pad)
    ox2 = min(width, mx2 + pad)
    oy2 = min(height, my2 + pad)
    if ox2 <= ox1 or oy2 <= oy1:
        return source

    roi_h, roi_w = oy2 - oy1, ox2 - ox1
    yy, xx = np.mgrid[oy1:oy2, ox1:ox2]
    grid = np.stack([xx.ravel(), yy.ravel()], axis=1).astype(np.float32)

    # 高斯径向基插值：把每个关键点的位移平滑扩散到整块 ROI
    disp_x, disp_y = _rbf_field(grid, src_pts, dst_pts, sigma)

    # remap 采样坐标 = 目标位置 - 位移（把参考图内容搬到目标位置）
    map_x = (xx - disp_x.reshape(roi_h, roi_w) * strength).astype(np.float32)
    map_y = (yy - disp_y.reshape(roi_h, roi_w) * strength).astype(np.float32)

    try:
        warped_roi = cv2.remap(source, map_x, map_y, cv2.INTER_LINEAR)
    except cv2.error:
        return source

    result = source.copy()
    result[oy1:oy2, ox1:ox2] = warped_roi
    return result
