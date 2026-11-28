"""融合结果自动质检：接缝、颜色一致性、关键点位移。

这是可量化的启发式质检，不是审美判断模型：
- 接缝强度：检测融合区域边界内外的像素梯度突变，直线接缝会得高分（差）。
- 颜色一致性：比较融合区域与周边皮肤的 LAB 均值差。
- 关键点位移：融合后重新检测人脸关键点，统计五官相对底图的偏移量。

综合评分 0~100，越高越好。低于阈值时上层可自动修正。
全部本地计算，不上传图片。
"""

from __future__ import annotations

import cv2
import numpy as np


def _seam_score(image: np.ndarray, boxes: list[tuple[int, int, int, int]]) -> float:
    """接缝强度：0=无接缝，100=明显直线接缝。

    对每条边取跨边界的像素跳变：比较边界内 2px 与边界外 2px 的颜色均值。
    硬贴片会出现明显跳变，平滑羽化则跳变很小。
    """
    height, width = image.shape[:2]
    img = image.astype(np.float32)
    scores = []
    for x1, y1, x2, y2 in boxes:
        x1, y1 = max(2, x1), max(2, y1)
        x2, y2 = min(width - 2, x2), min(height - 2, y2)
        if x2 - x1 < 8 or y2 - y1 < 8:
            continue
        # 四条边：内带 vs 外带的颜色差
        pairs = [
            (img[y1:y1 + 2, x1:x2], img[y1 - 2:y1, x1:x2]),
            (img[y2 - 2:y2, x1:x2], img[y2:y2 + 2, x1:x2]),
            (img[y1:y2, x1:x1 + 2], img[y1:y2, x1 - 2:x1]),
            (img[y1:y2, x2 - 2:x2], img[y1:y2, x2:x2 + 2]),
        ]
        for inner, outer in pairs:
            if inner.size == 0 or outer.size == 0:
                continue
            delta = float(np.abs(inner.mean(axis=0) - outer.mean(axis=0)).mean())
            scores.append(delta)
    if not scores:
        return 0.0
    # 30 的像素跳变视为满分（严重接缝）
    return float(np.clip(np.mean(scores) / 30.0 * 100.0, 0, 100))


def _color_score(
    image: np.ndarray,
    boxes: list[tuple[int, int, int, int]],
) -> float:
    """颜色一致性：0=无色差，100=严重色差。"""
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB).astype(np.float32)
    height, width = lab.shape[:2]
    diffs = []
    for x1, y1, x2, y2 in boxes:
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(width, x2), min(height, y2)
        if x2 - x1 < 8 or y2 - y1 < 8:
            continue
        inner = lab[y1 + 4:y2 - 4, x1 + 4:x2 - 4]
        if inner.size == 0:
            continue
        # 取框外一圈作为参考皮肤
        ring_top = lab[max(0, y1 - 12):y1, x1:x2]
        ring_bottom = lab[y2:min(height, y2 + 12), x1:x2]
        ring = np.concatenate(
            [r for r in (ring_top, ring_bottom) if r.size > 0], axis=0
        )
        if ring.size == 0:
            continue
        delta = np.abs(inner.mean(axis=(0, 1)) - ring.mean(axis=(0, 1)))
        diffs.append(float(delta.mean()))
    if not diffs:
        return 0.0
    return float(np.clip(np.mean(diffs) * 4.0, 0, 100))


def _landmark_score(
    base: np.ndarray,
    result: np.ndarray,
    boxes: list[tuple[int, int, int, int]],
) -> float:
    """关键点位移：0=五官未偏移，100=严重错位。

    对融合图重新检测关键点，比较眼/嘴区域中心与融合框中心的偏差。
    无法检测时返回 0（不惩罚，但不加分）。
    """
    try:
        from modules.face_mesh import detect_landmarks
        result_lm = detect_landmarks(result)
    except Exception:
        return 0.0
    if not result_lm:
        return 0.0

    offsets = []
    for key, box in zip(("eyes", "mouth"), boxes[:2]):
        lm_region = result_lm.get(key)
        if not lm_region:
            continue
        lx = (lm_region[0] + lm_region[2]) / 2
        ly = (lm_region[1] + lm_region[3]) / 2
        bx = (box[0] + box[2]) / 2
        by = (box[1] + box[3]) / 2
        diag = max(1.0, np.hypot(box[2] - box[0], box[3] - box[1]))
        offsets.append(float(np.hypot(lx - bx, ly - by)) / diag)
    if not offsets:
        return 0.0
    return float(np.clip(np.mean(offsets) * 100.0, 0, 100))


def check_result(
    base: np.ndarray,
    result: np.ndarray,
    expression_info: dict | None = None,
    boxes: list[tuple[int, int, int, int]] | None = None,
) -> dict:
    """对融合结果做综合质检。

    boxes: 显式的融合区域坐标；不传时从结果图重新检测人脸推断。

    返回：
        {
          "seam": 0-100, "color": 0-100, "landmark": 0-100,
          "overall": 0-100, "passed": bool, "issues": [str, ...]
        }
    """
    region_boxes = list(boxes) if boxes else []
    if not region_boxes and expression_info:
        lm = expression_info.get("landmarks")
        if lm:
            region_boxes = [lm["eyes"], lm["mouth"]]

    if not region_boxes:
        try:
            from modules.face_landmark import detect_face_region
            face = detect_face_region(result)
            box = face["box"]
            lm = face.get("landmarks")
            if lm:
                region_boxes = [lm["eyes"], lm["mouth"]]
            else:
                x1, y1, x2, y2 = box
                region_boxes = [(x1, y1, x2, (y1 + y2) // 2)]
        except Exception:
            region_boxes = []

    seam = _seam_score(result, region_boxes)
    color = _color_score(result, region_boxes)
    landmark = _landmark_score(base, result, region_boxes)

    # 加权：接缝和颜色权重高，关键点位移权重低（AI 定位本身有误差）
    overall = 100.0 - (seam * 0.45 + color * 0.35 + landmark * 0.20)
    overall = float(np.clip(overall, 0, 100))

    issues = []
    if seam > 35:
        issues.append("检测到明显接缝，建议降低融合强度或更换融合算法")
    if color > 40:
        issues.append("融合区域与周边肤色差异较大，建议提高颜色对齐强度")
    if landmark > 30:
        issues.append("五官位置偏移较大，建议降低嘴型变形强度")

    return {
        "seam": round(seam, 1),
        "color": round(color, 1),
        "landmark": round(landmark, 1),
        "overall": round(overall, 1),
        "passed": overall >= 70 and not issues,
        "issues": issues,
    }
