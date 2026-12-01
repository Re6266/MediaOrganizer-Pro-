"""Local, explainable photo ranking; no training or source-file modification.

Version 3 splits the two signals that v2 merged into one "exposure" number:

- clipping: the share of pixels pinned at the shadow or highlight end;
- overall brightness: mean luminance away from the mid-tone window.

The split matters because a uniformly dark frame contains no clipped pixels, so
v2 scored it as "exposure 99" while its reason text said "few dark or bright
areas" — the opposite of what the image looks like. v3 scores such a frame low
and names the actual problem.

Scores describe technical properties only: focus, exposure, resolution. They do
not measure aesthetics, facial expression or fitness for multi-photo synthesis.
"""
from contextlib import closing
from datetime import datetime, timezone
import json
import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

from database import get_connection, init_database

ALGORITHM_VERSION = "technical-v3"

# 像素被压到该灰度以下/以上即视为裁切（信息已丢失）
SHADOW_CLIP_LEVEL = 12
HIGHLIGHT_CLIP_LEVEL = 245

# 裁切像素占比达到该比例时，裁切项扣满
CLIP_FULL_SHARE = 0.25

# 亮度适宜区间；越界线性衰减
BRIGHTNESS_WINDOW = (80.0, 180.0)

# 理由文案用的亮度分界
DARK_MEAN = 70.0
BRIGHT_MEAN = 200.0

# 清晰度分档：用于区分“失焦”与“清晰”，不是绝对画质评级
SHARP_GOOD = 50.0
SHARP_FAIR = 30.0


def load_rgb(path):
    """读取图片为灰度图，并把透明区域铺白底。

    返回 ``(原图宽, 原图高, 缩放后的灰度图)``。灰度图最长边不超过 1024，
    因此拉普拉斯方差与图片原始分辨率无关，便于横向比较。

    直接 ``convert("RGB")`` 会把 PNG 的透明像素按存储值（通常是 0）合成，
    于是整块透明区域被当成阴影裁切，评分被无故拉低。这里先合成到白底。
    代价是透明面积很大的 PNG 会被判为"整体偏亮"，这是有意为之的口径。
    """
    with Image.open(path) as original:
        image = ImageOps.exif_transpose(original)

        if image.mode in ("RGBA", "LA", "P"):
            rgba = image.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, (255, 255, 255))
            canvas.paste(rgba, mask=rgba.getchannel("A"))
            image = canvas
        else:
            image = image.convert("RGB")

        width, height = image.size
        image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        gray = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2GRAY)

    return width, height, gray


def _exposure(gray):
    """返回 (阴影裁切占比, 高光裁切占比, 平均亮度, 曝光得分)。"""
    shadow = float(np.mean(gray <= SHADOW_CLIP_LEVEL))
    highlight = float(np.mean(gray >= HIGHLIGHT_CLIP_LEVEL))
    mean = float(gray.mean())

    clip = min(1.0, (shadow + highlight) / CLIP_FULL_SHARE)

    low, high = BRIGHTNESS_WINDOW
    if mean < low:
        brightness = mean / low
    elif mean > high:
        brightness = max(0.0, (255.0 - mean) / (255.0 - high))
    else:
        brightness = 1.0

    score = 100.0 * brightness * (1.0 - 0.7 * clip)
    return shadow, highlight, mean, score


def _reasons(sharpness, shadow, highlight, mean):
    """把各项指标翻译成互不矛盾的中文判断。"""
    if sharpness >= SHARP_GOOD:
        reasons = ["清晰度较好"]
    elif sharpness >= SHARP_FAIR:
        reasons = ["清晰度一般"]
    else:
        reasons = ["细节较少，可能对焦不实或画面过平"]

    if highlight >= 0.02:
        reasons.append(f"高光裁切 {highlight:.0%}")
    if shadow >= 0.02:
        reasons.append(f"阴影裁切 {shadow:.0%}")

    if mean < DARK_MEAN:
        reasons.append("整体偏暗")
    elif mean > BRIGHT_MEAN:
        reasons.append("整体偏亮")
    elif highlight < 0.02 and shadow < 0.02:
        reasons.append("亮度适中")

    return reasons


def analyze_gray(width, height, gray):
    """对已解码的灰度图打分，供逐图分析与批量推荐共用。"""
    variance = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    sharpness = min(100.0, math.log1p(variance) / math.log1p(1000.0) * 100)

    shadow, highlight, mean, exposure = _exposure(gray)
    resolution = min(100.0, width * height / 4_000_000 * 100)

    score = .65 * sharpness + .25 * exposure + .10 * resolution

    return {
        "score": round(score, 1),
        "sharpness": round(sharpness, 1),
        "exposure": round(exposure, 1),
        "resolution": round(resolution, 1),
        "shadow_clip": round(shadow, 4),
        "highlight_clip": round(highlight, 4),
        "mean_luma": round(mean, 1),
        "width": width,
        "height": height,
        "reasons": _reasons(sharpness, shadow, highlight, mean),
        "algorithm": ALGORITHM_VERSION,
    }


def analyze_photo(path):
    """Read the original image and return scores in [0, 100]."""
    width, height, gray = load_rgb(path)
    return analyze_gray(width, height, gray)


def _ensure_storage():
    init_database()
    with closing(get_connection()) as conn, conn:
        conn.execute('''CREATE TABLE IF NOT EXISTS photo_quality_details (
            media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE,
            source_size INTEGER NOT NULL, source_mtime_ns INTEGER NOT NULL,
            algorithm TEXT NOT NULL, details TEXT NOT NULL, analyzed_at TEXT NOT NULL
        )''')


def _current_media(members):
    ids = list(dict.fromkeys(int(item['id']) for item in members))
    with closing(get_connection()) as conn:
        return [dict(row) for media_id in ids for row in conn.execute(
            'SELECT * FROM media WHERE id=?', (media_id,))]


def _signature(path):
    stat = Path(path).stat()
    return stat.st_size, stat.st_mtime_ns


def _read_saved(item):
    with closing(get_connection()) as conn:
        row = conn.execute('SELECT * FROM photo_quality_details WHERE media_id=?', (item['id'],)).fetchone()
    if not row or row['algorithm'] != ALGORITHM_VERSION:
        return None
    if _signature(item['file_path']) != (row['source_size'], row['source_mtime_ns']):
        return None
    return dict(item, **json.loads(row['details']), analyzed_at=row['analyzed_at'])


def saved_scores(members):
    """Return only current, non-generated image scores for the selected group."""
    _ensure_storage()
    results = []
    for item in _current_media(members):
        if item['file_type'] != 'image' or item.get('is_generated'):
            continue
        try:
            saved = _read_saved(item)
            if saved:
                results.append(saved)
        except (OSError, ValueError):
            continue
    return sorted(results, key=lambda x: (-x['score'], x['id']))


def score_photos(members, force=False):
    """Analyze original photos sequentially; isolate failures and persist results."""
    _ensure_storage()
    results, errors, skipped = [], [], 0
    for item in _current_media(members):
        if item['file_type'] != 'image' or item.get('is_generated'):
            skipped += 1
            continue
        try:
            path = item['file_path']
            before = _signature(path)
            saved = None if force else _read_saved(item)
            if saved:
                results.append(saved)
                continue
            details = analyze_photo(path)
            if before != _signature(path):
                raise ValueError('分析期间文件发生变化，请重新分析')
            analyzed_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
            with closing(get_connection()) as conn, conn:
                conn.execute('''INSERT OR REPLACE INTO photo_quality_details
                    (media_id, source_size, source_mtime_ns, algorithm, details, analyzed_at)
                    VALUES (?, ?, ?, ?, ?, ?)''',
                    (item['id'], *before, ALGORITHM_VERSION, json.dumps(details, ensure_ascii=False), analyzed_at))
                conn.execute('UPDATE media SET quality_score=? WHERE id=?', (details['score'], item['id']))
            results.append(dict(item, **details, analyzed_at=analyzed_at))
        except (OSError, ValueError, Image.DecompressionBombError, cv2.error) as exc:
            errors.append(f"{item['file_name']}：{exc}")
    return {'scores': sorted(results, key=lambda x: (-x['score'], x['id'])),
            'errors': errors, 'skipped': skipped}
