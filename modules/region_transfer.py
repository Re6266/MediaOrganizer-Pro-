"""局部改色与背景替换：头发、衣服、背景、整体色调。

能力边界（如实说明）：
- 这是「染色 / 换背景 / 调色」，不是「换发型、换衣服款式、换人」。
  换款式需要生成式模型（GAN/扩散）重新画像素，本机 CPU 上不现实。
- 头发与衣服只改变色相与饱和度，保留原有的发丝走向、布料褶皱与明暗，
  所以效果像"染了色"，不是"换了一件"。
- 区域来自本地 MediaPipe 多类人像分割（背景/头发/身体皮肤/面部皮肤/衣服/配件），
  模型权重在 models/selfie_multiclass_256x256.tflite，图片不上传。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

MODEL_PATH = Path(__file__).resolve().parent.parent / "models" / "selfie_multiclass_256x256.tflite"

# MediaPipe selfie_multiclass 的类别顺序（0-5）
CLASS_BACKGROUND = 0
CLASS_HAIR = 1
CLASS_BODY_SKIN = 2
CLASS_FACE_SKIN = 3
CLASS_CLOTHES = 4
CLASS_ACCESSORIES = 5
CLASS_NAMES = ("背景", "头发", "身体皮肤", "面部皮肤", "衣服", "其他配件")

REGION_CLASS = {"hair": CLASS_HAIR, "clothes": CLASS_CLOTHES, "background": CLASS_BACKGROUND}

TONE_PRESETS = {
    "warm": "暖调",
    "cool": "冷调",
    "vintage": "复古",
    "mono": "黑白",
}

_BG_MODES = ("none", "blur", "color", "reference")

_segmenter = None
_segmenter_failed = False


def is_available() -> bool:
    """分割模型是否就位。"""
    return MODEL_PATH.exists()


def _get_segmenter():
    """惰性创建分割器；失败一次后不再重试，避免每帧都卡在导入上。"""
    global _segmenter, _segmenter_failed
    if _segmenter is not None or _segmenter_failed:
        return _segmenter
    if not MODEL_PATH.exists():
        _segmenter_failed = True
        return None
    try:
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        options = vision.ImageSegmenterOptions(
            base_options=mp_python.BaseOptions(model_asset_buffer=MODEL_PATH.read_bytes()),
            running_mode=vision.RunningMode.IMAGE,
            output_category_mask=False,
            output_confidence_masks=True,
        )
        _segmenter = vision.ImageSegmenter.create_from_options(options)
    except Exception:
        _segmenter_failed = True
        _segmenter = None
    return _segmenter


def segment_masks(image: np.ndarray) -> dict[str, np.ndarray] | None:
    """返回各区域的 0~1 软蒙版（与图同尺寸）。模型不可用时返回 None。

    用 confidence mask 而不是硬分类掩码：边缘是渐变的，
    直接硬切会在头发丝和衣服边缘切出锯齿。
    """
    segmenter = _get_segmenter()
    if segmenter is None:
        return None

    import mediapipe as mp

    height, width = image.shape[:2]
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    mp_image = mp.Image(
        image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb)
    )
    try:
        result = segmenter.segment(mp_image)
    except Exception:
        return None

    raw = []
    for mask in result.confidence_masks:
        arr = mask.numpy_view()
        if arr.ndim == 3:
            arr = arr[:, :, 0]
        if arr.shape[:2] != (height, width):
            arr = cv2.resize(arr, (width, height), interpolation=cv2.INTER_LINEAR)
        raw.append(np.clip(arr.astype(np.float32), 0.0, 1.0))

    if len(raw) < 6:
        return None

    masks = {
        "background": raw[CLASS_BACKGROUND],
        "hair": raw[CLASS_HAIR],
        "body_skin": raw[CLASS_BODY_SKIN],
        "face_skin": raw[CLASS_FACE_SKIN],
        "clothes": raw[CLASS_CLOTHES],
        "accessories": raw[CLASS_ACCESSORIES],
    }
    masks["person"] = np.clip(1.0 - masks["background"], 0.0, 1.0)
    # 轻微羽化，避免改色边界出现硬线
    for key in ("hair", "clothes", "background", "person"):
        masks[key] = cv2.GaussianBlur(masks[key], (0, 0), 2.0)
    return masks


def _region_lab_stats(image: np.ndarray, mask: np.ndarray) -> list[tuple[float, float]]:
    """按蒙版加权求 LAB 三通道的均值与标准差。"""
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB).astype(np.float32)
    weight = mask.astype(np.float32)
    total = max(1e-3, float(weight.sum()))
    stats: list[tuple[float, float]] = []
    for channel in range(3):
        values = lab[:, :, channel]
        mean = float((values * weight).sum() / total)
        std = float(np.sqrt(((values - mean) ** 2 * weight).sum() / total))
        stats.append((mean, std))
    return stats


# 头发与衣服的默认力度：头发本身很深，色度变化要克制；衣服需要更实的颜色，
# 否则白衬衫只会在表面蒙一层淡淡的色雾，看起来像没改。
_REGION_TUNING = {
    "hair": {"luma": 0.30, "gain": 1.15},
    "clothes": {"luma": 0.35, "gain": 1.50},
}


def transfer_region_color(
    base: np.ndarray,
    reference: np.ndarray,
    region: str = "hair",
    strength: float = 0.7,
    luma_weight: float | None = None,
    chroma_gain: float | None = None,
    ref_masks: dict | None = None,
    base_masks: dict | None = None,
) -> tuple[np.ndarray, dict]:
    """把参考图某区域的"颜色"染到底图同一区域。

    做法是 LAB 空间里的色度迁移 + 明度乘性迁移，不是简单调色相：
    - a/b 通道按参考的均值搬移、按参考的离散度缩放 → 拿到参考的颜色倾向；
    - L 通道只做一次乘性缩放（默认 0.3 权重）→ 保住发丝明暗、布料褶皱，
      同时让染出来的颜色有"实色"而不是一层雾。
    早先用 HSV 色相迁移，头发这种接近中性的深色区域色相极不稳定，
    会染出绿色发丝，已经废弃。
    """
    info: dict = {"region": region, "strength": round(float(strength), 2)}
    if region not in ("hair", "clothes"):
        raise ValueError(f"不支持的改色区域：{region}")

    base_masks = base_masks if base_masks is not None else segment_masks(base)
    ref_masks = ref_masks if ref_masks is not None else segment_masks(reference)
    if not base_masks or not ref_masks:
        info["error"] = "分割模型不可用"
        return base, info

    strength = float(np.clip(strength, 0.0, 1.0))
    if strength <= 0:
        return base, info

    tuning = _REGION_TUNING[region]
    luma_w = tuning["luma"] if luma_weight is None else float(np.clip(luma_weight, 0, 1))
    gain = tuning["gain"] if chroma_gain is None else float(chroma_gain)

    base_mask = base_masks[region]
    ref_mask = ref_masks[region]
    if float(base_mask.max()) < 0.05:
        info["error"] = f"底图没有检测到{'头发' if region == 'hair' else '衣服'}区域"
        return base, info
    if float(ref_mask.max()) < 0.05:
        info["error"] = f"参考图没有检测到{'头发' if region == 'hair' else '衣服'}区域"
        return base, info

    base_stats = _region_lab_stats(base, base_mask)
    ref_stats = _region_lab_stats(reference, ref_mask)
    info.update({
        "base_lab": [round(m, 1) for m, _ in base_stats],
        "ref_lab": [round(m, 1) for m, _ in ref_stats],
        "coverage": round(float((base_mask > 0.5).mean()), 3),
    })
    # 色度变化小于 3 时基本看不出差别，提前告诉用户，别让他以为坏了
    chroma_delta = max(
        abs(ref_stats[1][0] - base_stats[1][0]), abs(ref_stats[2][0] - base_stats[2][0])
    )
    if chroma_delta < 3:
        info["note"] = "参考区域与底图颜色很接近，改色效果会很弱"

    lab = cv2.cvtColor(base, cv2.COLOR_BGR2LAB).astype(np.float32)
    for channel in (1, 2):
        base_mean, base_std = base_stats[channel]
        ref_mean, ref_std = ref_stats[channel]
        # 离散度对齐：参考色更"浓"时把底图的色度拉开，反之收拢
        scale = float(np.clip(ref_std / max(base_std, 1.5), 0.6, 2.0))
        moved = (lab[:, :, channel] - base_mean) * scale + ref_mean
        lab[:, :, channel] = np.clip((moved - 128.0) * gain + 128.0, 0, 255)
    if luma_w > 0:
        ratio = (max(ref_stats[0][0], 1.0) / max(base_stats[0][0], 1.0)) ** luma_w
        lab[:, :, 0] = np.clip(lab[:, :, 0] * ratio, 0, 255)

    tinted = cv2.cvtColor(np.clip(lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
    alpha = (base_mask * strength)[..., None]
    out = tinted.astype(np.float32) * alpha + base.astype(np.float32) * (1 - alpha)
    return np.clip(out, 0, 255).astype(np.uint8), info


def recolor_from_sources(
    base: np.ndarray,
    requests: list[tuple[str, np.ndarray, float]],
    base_masks: dict | None = None,
    ref_masks: list[dict | None] | None = None,
) -> tuple[np.ndarray, list[dict]]:
    """按一句话里的改色请求依次染色（先头发后衣服由调用方排好序）。

    requests 每项是 (区域, 颜色来源图, 强度)。某一区域失败（没检测到头发、
    分割模型不可用）不影响其他区域：该区域保持原样，失败原因写进返回的报告里，
    由页面如实提示用户，不静默吞掉。
    """
    out = base
    reports: list[dict] = []
    # 改色不移动像素，整张底图只分割一次，各区域共用同一份蒙版
    masks = base_masks if base_masks is not None else segment_masks(base)
    for index, (region, reference, strength) in enumerate(requests):
        ref_mask = ref_masks[index] if ref_masks else None
        out, info = transfer_region_color(
            out, reference, region, strength,
            base_masks=masks, ref_masks=ref_mask,
        )
        reports.append(info)
    return out, reports


def replace_background(
    base: np.ndarray,
    mode: str = "blur",
    color: tuple[int, int, int] = (235, 235, 235),
    reference: np.ndarray | None = None,
    blur_strength: int = 41,
    masks: dict | None = None,
) -> tuple[np.ndarray, dict]:
    """背景虚化 / 纯色 / 换成参考图的背景。

    mode: none / blur / color / reference。人像区域原样保留。
    """
    info: dict = {"mode": mode}
    if mode not in _BG_MODES or mode == "none":
        return base, info
    masks = masks if masks is not None else segment_masks(base)
    if not masks:
        info["error"] = "分割模型不可用"
        return base, info

    # 清除高置信背景中残留的微量人像权重，避免纯色背景混入原底色。
    # 中间区域仍保留软过渡，头发边缘不会被硬切。
    person = np.clip((masks["person"] - 0.08) / 0.84, 0.0, 1.0)
    bg_alpha = (1.0 - person)[..., None]

    if mode == "blur":
        k = int(max(3, blur_strength) | 1)
        backdrop = cv2.GaussianBlur(base, (k, k), 0)
        info["blur"] = k
    elif mode == "color":
        backdrop = np.zeros_like(base)
        backdrop[:, :] = color
        info["color"] = tuple(int(v) for v in color)
    else:
        if reference is None:
            info["error"] = "选择了参考背景但没有给参考图"
            return base, info
        backdrop = cv2.resize(reference, (base.shape[1], base.shape[0]),
                              interpolation=cv2.INTER_AREA)
        info["reference"] = True

    out = backdrop.astype(np.float32) * bg_alpha + base.astype(np.float32) * (1 - bg_alpha)
    info["person_ratio"] = round(float((person > 0.5).mean()), 3)
    return np.clip(out, 0, 255).astype(np.uint8), info


def apply_tone(image: np.ndarray, preset: str, strength: float = 0.6) -> tuple[np.ndarray, dict]:
    """整体色调：暖 / 冷 / 复古 / 黑白。纯像素运算，可复现。"""
    info: dict = {"preset": preset, "strength": round(float(strength), 2)}
    if preset not in TONE_PRESETS or strength <= 0:
        return image, info
    strength = float(np.clip(strength, 0.0, 1.0))

    if preset == "mono":
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        toned = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
    else:
        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB).astype(np.float32)
        if preset == "warm":
            lab[:, :, 1] = np.clip(lab[:, :, 1] + 9, 0, 255)   # 偏红
            lab[:, :, 2] = np.clip(lab[:, :, 2] + 14, 0, 255)  # 偏黄
            lab[:, :, 0] = np.clip(lab[:, :, 0] + 3, 0, 255)
        elif preset == "cool":
            lab[:, :, 1] = np.clip(lab[:, :, 1] - 5, 0, 255)
            lab[:, :, 2] = np.clip(lab[:, :, 2] - 14, 0, 255)  # 减黄=偏蓝
            lab[:, :, 0] = np.clip(lab[:, :, 0] - 2, 0, 255)
        else:  # vintage：压对比、降饱和、暗角
            lab[:, :, 0] = np.clip((lab[:, :, 0] - 128) * 0.88 + 132, 0, 255)
            lab[:, :, 1] = (lab[:, :, 1] - 128) * 0.82 + 132
            lab[:, :, 2] = (lab[:, :, 2] - 128) * 0.70 + 138
        toned = cv2.cvtColor(np.clip(lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR)
        if preset == "vintage":
            h, w = toned.shape[:2]
            yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
            cx, cy = w / 2, h / 2
            dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / max(1.0, np.hypot(cx, cy))
            vignette = np.clip(1.0 - 0.35 * dist ** 2, 0.0, 1.0)[..., None]
            toned = np.clip(toned.astype(np.float32) * vignette, 0, 255).astype(np.uint8)

    if strength >= 0.999:
        return toned, info
    out = image.astype(np.float32) * (1 - strength) + toned.astype(np.float32) * strength
    return np.clip(out, 0, 255).astype(np.uint8), info


def apply_all(
    base: np.ndarray,
    hair_reference: np.ndarray | None = None,
    clothes_reference: np.ndarray | None = None,
    hair_strength: float = 0.7,
    clothes_strength: float = 0.7,
    background_mode: str = "none",
    background_color: tuple[int, int, int] = (235, 235, 235),
    background_reference: np.ndarray | None = None,
    blur_strength: int = 41,
    tone: str = "",
    tone_strength: float = 0.6,
) -> tuple[np.ndarray, dict]:
    """按需依次执行：头发改色 → 衣服改色 → 背景 → 整体色调。

    顺序有讲究：先改色再换背景，最后调色，这样色调会统一作用到
    换过的背景上，不会出现"人暖背景冷"的割裂感。
    """
    details: dict = {"steps": []}
    result = base.copy()
    masks = segment_masks(result)
    if masks is None:
        details["error"] = "分割模型不可用（缺少 models/selfie_multiclass_256x256.tflite）"
        return result, details
    details["class_ratio"] = {
        name: round(float((masks[key] > 0.5).mean()), 3)
        for key, name in (("hair", "头发"), ("clothes", "衣服"), ("background", "背景"))
    }

    if hair_reference is not None and hair_strength > 0:
        result, info = transfer_region_color(
            result, hair_reference, "hair", hair_strength, base_masks=masks
        )
        details["steps"].append({"hair": info})

    if clothes_reference is not None and clothes_strength > 0:
        result, info = transfer_region_color(
            result, clothes_reference, "clothes", clothes_strength, base_masks=masks
        )
        details["steps"].append({"clothes": info})

    if background_mode and background_mode != "none":
        result, info = replace_background(
            result, background_mode, background_color, background_reference,
            blur_strength, masks=segment_masks(result),
        )
        details["steps"].append({"background": info})

    if tone:
        result, info = apply_tone(result, tone, tone_strength)
        details["steps"].append({"tone": info})

    if not details["steps"]:
        details["note"] = "没有任何区域被勾选，返回原图"
    return result, details
