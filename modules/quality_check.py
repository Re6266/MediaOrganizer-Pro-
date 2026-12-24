"""融合结果自动质检：接缝、颜色一致性、关键点位移、表情协调度。

这是可量化的启发式质检，不是审美判断模型：
- 接缝强度：检测融合区域边界内外的像素梯度突变，直线接缝会得高分（差）。
- 颜色一致性：比较融合区域与周边皮肤的 LAB 均值差。
- 关键点位移：融合后重新检测人脸关键点，统计五官相对底图的偏移量。
- 表情协调度：看「嘴角拉伸 / 口腔张开 / 牙齿亮度」是否互相匹配。
  底图闭嘴、把参考图的张嘴 1:1 贴上去，或低强度形变把牙齿压成一条暗缝时，
  嘴部内侧明显比周边皮肤暗（正常露齿笑牙齿应比皮肤亮），会给出高分（差）。
  眼睛联动只记录在明细里做参考，不单独计分（工具栏默认只迁嘴部，眼睛不动是
  用户明确选择的模式，不能因此一律判不合格）。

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


def _detect_landmarks_safe(image: np.ndarray) -> dict | None:
    """检测主脸关键点；模型缺失或失败时返回 None，质检按不惩罚处理。"""
    try:
        from modules.face_mesh import detect_landmarks
        return detect_landmarks(image)
    except Exception:
        return None


_LM_INNER_LIP = (
    78, 191, 80, 81, 82, 13, 312, 311, 310, 415,
    308, 324, 318, 402, 317, 14, 87, 178, 88, 95,
)
_LM_OUTER_LIP = (
    61, 185, 40, 39, 37, 0, 267, 269, 270, 409,
    291, 375, 321, 405, 314, 17, 84, 181, 91, 146,
)


def _mouth_open_ratio(points) -> float | None:
    if not points or len(points) <= 291:
        return None
    width = abs(points[61][0] - points[291][0])
    height = abs(points[13][1] - points[14][1])
    return float(height / max(1.0, width))


def _eye_open_ratio(points) -> float | None:
    if not points or len(points) <= 386:
        return None
    left = abs(points[159][1] - points[145][1]) / max(1.0, abs(points[33][0] - points[133][0]))
    right = abs(points[386][1] - points[374][1]) / max(1.0, abs(points[362][0] - points[263][0]))
    return float((left + right) / 2.0)


def _smile_width_ratio(points) -> float | None:
    if not points or len(points) <= 454:
        return None
    smile = abs(points[61][0] - points[291][0])
    face = abs(points[234][0] - points[454][0])
    return float(smile / max(1.0, face))


def _mouth_surface_metrics(image: np.ndarray, points) -> dict | None:
    """量嘴部内侧（牙齿/口腔）亮度与嘴周皮肤亮度，返回比值所需数据。

    正常露齿：牙齿亮度明显高于周边皮肤（实测白牙 p80 / 皮肤 L 约 1.35~1.5）；
    牙齿被压成暗缝或带暗色时，比值贴近 1.0 甚至更低。
    """
    if not points or len(points) <= 415:
        return None
    height, width = image.shape[:2]
    inner = np.array([[points[i][0], points[i][1]] for i in _LM_INNER_LIP], dtype=np.int32)
    outer = np.array([[points[i][0], points[i][1]] for i in _LM_OUTER_LIP], dtype=np.int32)
    lip_width = float(outer[:, 0].max() - outer[:, 0].min())
    if lip_width < 10:
        return None

    inner_mask = np.zeros((height, width), dtype=np.uint8)
    outer_mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(inner_mask, [inner], 255)
    cv2.fillPoly(outer_mask, [outer], 255)

    xs, ys = outer[:, 0], outer[:, 1]
    lip_height = float(ys.max() - ys.min())
    pad = int(max(lip_width * 0.35, lip_height * 0.5))
    x1 = max(0, int(xs.min()) - pad)
    x2 = min(width, int(xs.max()) + pad)
    y1 = max(0, int(ys.min()) - pad)
    y2 = min(height, int(ys.max() + pad + max(lip_height * 0.8, lip_width * 0.25)))
    ring = np.zeros((height, width), dtype=np.uint8)
    ring[y1:y2, x1:x2] = 255
    ring[outer_mask > 0] = 0
    ring[inner_mask > 0] = 0

    lightness = cv2.cvtColor(image, cv2.COLOR_BGR2LAB).astype(np.float32)[:, :, 0]
    inner_vals = lightness[inner_mask > 0]
    skin_vals = lightness[ring > 0]
    if inner_vals.size == 0 or skin_vals.size == 0:
        return None
    return {
        "inner_p80": float(np.percentile(inner_vals, 80)),
        "inner_mean": float(inner_vals.mean()),
        "inner_area": int(inner_vals.size),
        "skin": float(skin_vals.mean()),
    }


def _expression_coordination_score(
    base: np.ndarray,
    result: np.ndarray,
    base_lm: dict | None = None,
    result_lm: dict | None = None,
) -> tuple[float, dict]:
    """表情协调度：0=协调，100=明显不协调（只量嘴部表现是否自洽）。

    触发条件：嘴部确实被改过（张嘴幅度或嘴角宽度有变化）。
    主要看两件事：
    1. 牙齿/口腔亮度相对嘴周皮肤：露齿笑应明显更亮；若口腔暗成一条缝，
       亮度比会跌到 ~1.0 附近，判为不协调；
    2. 嘴角被拉宽但口腔张开不足：低强度形变插值把牙齿压扁时最容易出现，
       表现为嘴变宽了、嘴内面积却几乎没变大。
    """
    if base_lm is None:
        base_lm = _detect_landmarks_safe(base)
    if result_lm is None:
        result_lm = _detect_landmarks_safe(result)
    if not base_lm or not result_lm:
        return 0.0, {}

    b_pts = base_lm.get("points")
    r_pts = result_lm.get("points")
    b_open = _mouth_open_ratio(b_pts)
    r_open = _mouth_open_ratio(r_pts)
    b_smile = _smile_width_ratio(b_pts)
    r_smile = _smile_width_ratio(r_pts)
    if None in (b_open, r_open, b_smile, r_smile):
        return 0.0, {}

    d_open = r_open - b_open
    d_smile = r_smile - b_smile
    if d_open < 0.035 and d_smile < 0.02:
        return 0.0, {"change": "none"}
    # 结果嘴基本还是闭着的（例如侧脸参考只带来轻微嘴角变化）：
    # 没有张嘴就没有「牙齿压成暗缝/口腔发暗」的问题，不按露齿笑标准打分。
    if r_open < 0.03:
        return 0.0, {
            "change": "closed",
            "mouth_open": round(r_open, 3),
            "mouth_open_delta": round(d_open, 3),
            "smile_width_delta": round(d_smile, 3),
        }

    visuals = _mouth_surface_metrics(result, r_pts)
    teeth_ratio = None
    bright_bad = 0.0
    if visuals and visuals["skin"] > 1.0:
        teeth_ratio = visuals["inner_p80"] / visuals["skin"]
        # 正常白牙 p80/皮肤 约 1.35~1.50；降到 1.30 以下开始扣分，0.90 及以下满分
        bright_bad = float(np.clip((1.30 - teeth_ratio) / 0.40, 0.0, 1.0))

    open_bad = 0.0
    if d_smile >= 0.012:
        # 嘴角已经拉宽，但张开幅度不足 0.105 时，牙齿容易被压成暗缝
        open_bad = float(np.clip((0.105 - d_open) / 0.10, 0.0, 1.0))

    eye_shift = None
    b_eye = _eye_open_ratio(b_pts)
    r_eye = _eye_open_ratio(r_pts)
    if b_eye and r_eye is not None:
        eye_shift = round(float((b_eye - r_eye) / max(1e-3, b_eye)), 3)

    score = float(np.clip(max(bright_bad, open_bad) * 100.0, 0.0, 100.0))
    detail = {
        "mouth_open": round(r_open, 3),
        "base_mouth_open": round(b_open, 3),
        "mouth_open_delta": round(d_open, 3),
        "smile_width_delta": round(d_smile, 3),
        "teeth_ratio": round(teeth_ratio, 2) if teeth_ratio is not None else None,
        "bright_bad": round(bright_bad, 2),
        "open_bad": round(open_bad, 2),
        "eye_shift": eye_shift,
    }
    return round(score, 1), detail


def _landmark_score(
    base: np.ndarray,
    result: np.ndarray,
    boxes: list[tuple[int, int, int, int]],
    result_lm: dict | None = None,
) -> float:
    """关键点位移：0=五官未偏移，100=严重错位。

    对融合图重新检测关键点，比较眼/嘴区域中心与融合框中心的偏差。
    无法检测时返回 0（不惩罚，但不加分）。
    """
    if result_lm is None:
        result_lm = _detect_landmarks_safe(result)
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
          "expression": 0-100, "expression_detail": {...},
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
    result_lm = _detect_landmarks_safe(result)
    base_lm = _detect_landmarks_safe(base)
    landmark = _landmark_score(base, result, region_boxes, result_lm=result_lm)
    expression, expression_detail = _expression_coordination_score(
        base, result, base_lm=base_lm, result_lm=result_lm
    )

    # 加权：接缝与颜色为主，位移、表情协调各占小头（都是启发式信号，不单独定生死）
    overall = 100.0 - (
        seam * 0.35 + color * 0.25 + landmark * 0.15 + expression * 0.25
    )
    overall = float(np.clip(overall, 0, 100))

    issues = []
    if seam > 35:
        issues.append("检测到明显接缝，建议降低融合强度或更换融合算法")
    if color > 40:
        issues.append("融合区域与周边肤色差异较大，建议提高颜色对齐强度")
    if landmark > 30:
        issues.append("五官位置偏移较大，建议降低嘴型变形强度")
    if expression >= 40:
        if float(expression_detail.get("bright_bad", 0)) >= float(expression_detail.get("open_bad", 0)):
            issues.append(
                "表情不协调：嘴部内侧偏暗、牙齿不显亮，建议调高嘴部强度或边缘羽化、颜色对齐"
            )
        else:
            issues.append(
                "表情不协调：嘴角被拉宽但口腔张开不足（牙齿压成暗缝），建议调高嘴部强度或关闭嘴型变形"
            )

    return {
        "seam": round(seam, 1),
        "color": round(color, 1),
        "landmark": round(landmark, 1),
        "expression": round(expression, 1),
        "expression_detail": expression_detail,
        "overall": round(overall, 1),
        "passed": overall >= 70 and not issues,
        "issues": issues,
    }
