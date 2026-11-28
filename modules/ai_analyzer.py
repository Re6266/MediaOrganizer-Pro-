"""本地图像内容分析：亮度、色温、对比度、人脸区域与角色建议。

用于「组内照片融合」的输入分析阶段：用户在提交的一组照片里指定
底图、表情参考、光线参考。本模块只做统计分析与启发式建议，
不上传原图，不调用外部大模型，结果可复现。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from modules.face_landmark import detect_face_region
from modules.local_blend import load_image


def analyze_image(path) -> dict:
    """分析单张图片，返回结构化特征。"""
    image = load_image(path)
    height, width = image.shape[:2]

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    brightness = float(gray.mean())
    contrast = float(gray.std())

    # 色温：红蓝通道均值差，正偏暖，负偏冷
    blue, green, red = [float(channel.mean()) for channel in cv2.split(image)]
    warmth = red - blue
    if warmth > 12:
        temperature = "warm"
    elif warmth < -12:
        temperature = "cool"
    else:
        temperature = "neutral"

    # 清晰度：拉普拉斯方差
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())

    face = detect_face_region(image)

    return {
        "path": str(Path(path).resolve()),
        "file_name": Path(path).name,
        "width": int(width),
        "height": int(height),
        "brightness": round(brightness, 2),
        "contrast": round(contrast, 2),
        "sharpness": round(sharpness, 2),
        "warmth": round(warmth, 2),
        "temperature": temperature,
        "face_box": face["box"],
        "face_source": face["source"],
        "face_confidence": face["confidence"],
    }


def analyze_group(paths) -> list[dict]:
    """批量分析一组照片。"""
    results = []
    for path in paths:
        try:
            results.append(analyze_image(path))
        except (OSError, ValueError) as exc:
            results.append({
                "path": str(Path(path).resolve()),
                "file_name": Path(path).name,
                "error": str(exc),
            })
    return results


def suggest_roles(analyses: list[dict]) -> dict:
    """根据分析结果给出底图/表情/光线参考的角色建议。

    规则可解释、可复现：
    - 底图：清晰度最高且有人脸区域
    - 表情参考：人脸区域置信度较高
    - 光线参考：色温或亮度最有特点
    """
    valid = [item for item in analyses if "error" not in item]
    if not valid:
        return {"base": None, "expression": None, "lighting": None}

    base = max(valid, key=lambda item: item["sharpness"])
    expression = max(
        valid,
        key=lambda item: (1 if item["face_source"] != "center" else 0,
                          item["sharpness"]),
    )
    lighting = max(
        valid,
        key=lambda item: max(abs(item["warmth"]), abs(item["brightness"] - 128)),
    )

    return {
        "base": base["path"],
        "expression": expression["path"],
        "lighting": lighting["path"],
    }
