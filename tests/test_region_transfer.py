"""局部改色 / 换背景 / 色调滤镜的回归测试。

验证四件事：
1. 分割模型能在本机跑出头发、衣服、背景三类区域，比例合理。
2. 改色只动目标区域，脸和背景不被误染；强度 0 必须返回原图。
3. 换背景只动背景，人像原样保留。
4. 色调滤镜行为符合预期（黑白三通道相等、暖调偏黄）。
"""

import unittest
from pathlib import Path

import cv2
import numpy as np

from modules.local_blend import load_image
from modules.region_transfer import (
    TONE_PRESETS,
    apply_all,
    apply_tone,
    is_available,
    recolor_from_sources,
    replace_background,
    segment_masks,
    transfer_region_color,
)

_PHOTO_CANDIDATES = (
    (Path("C:/Users/RenXJ/Desktop/AI合成测试照片2"),
     "1_底图_正脸闭嘴.png", "3_光线参考_暖光.png", "4_不同人_露齿笑.png"),
    (Path("C:/Users/RenXJ/Desktop/AI合成测试照片"),
     "1_底图_自然光平和.jpg", "3_光线参考_暖光.jpg", "2_表情参考_大笑.jpg"),
)


def _resolve():
    for folder, base_name, ref_name, other_name in _PHOTO_CANDIDATES:
        base, ref, other = folder / base_name, folder / ref_name, folder / other_name
        if base.exists() and ref.exists() and other.exists():
            return base, ref, other
    return None, None, None


P_BASE, P_REF, P_OTHER = _resolve()
_CACHE: dict = {}


def load(name: str):
    """按名字取图，并缓存分割蒙版（每张图只分割一次，测试才跑得快）。"""
    path = {"base": P_BASE, "ref": P_REF, "other": P_OTHER}[name]
    if name not in _CACHE:
        image = load_image(str(path))
        _CACHE[name] = (image, segment_masks(image))
    return _CACHE[name]


def region_diff(a: np.ndarray, b: np.ndarray, mask: np.ndarray, thresh: float = 0.8) -> float:
    """只在蒙版覆盖到的像素上算平均绝对差。"""
    sel = mask > thresh
    if not sel.any():
        return 0.0
    d = np.abs(a[sel].astype(np.int16) - b[sel].astype(np.int16))
    return float(d.mean())


class TestSegmentation(unittest.TestCase):
    def test_model_present(self):
        self.assertTrue(is_available(), "缺少 models/selfie_multiclass_256x256.tflite")

    def test_regions_are_plausible(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        image, masks = load("base")
        self.assertIsNotNone(masks, "分割失败")
        hair = float((masks["hair"] > 0.5).mean())
        clothes = float((masks["clothes"] > 0.5).mean())
        background = float((masks["background"] > 0.5).mean())
        self.assertGreater(hair, 0.02, f"头发占比 {hair} 太小，分割可能没生效")
        self.assertLess(hair, 0.30, f"头发占比 {hair} 太大，可能把背景算进头发")
        self.assertGreater(clothes, 0.08, f"衣服占比 {clothes} 太小")
        self.assertGreater(background, 0.10, f"背景占比 {background} 太小")
        # 背景 + 人像应占满画面
        self.assertAlmostEqual(
            float((masks["background"] + masks["person"]).mean()), 1.0, places=1
        )


class TestColorTransfer(unittest.TestCase):
    def test_hair_changes_hair_only(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base, masks = load("base")
        ref_image = load("ref")[0]
        out, info = transfer_region_color(base, ref_image, "hair", 0.8)
        self.assertFalse(info.get("error"), info)
        hair_diff = region_diff(out, base, masks["hair"])
        face_diff = region_diff(out, base, masks["face_skin"])
        bg_diff = region_diff(out, base, masks["background"], 0.5)
        self.assertGreater(hair_diff, 3.0, f"头发几乎没变（差异 {hair_diff}）")
        self.assertLess(face_diff, 1.0, f"脸被误染（差异 {face_diff}）")
        self.assertLess(bg_diff, 1.0, f"背景被误染（差异 {bg_diff}）")

    def test_clothes_changes_clothes_only(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base, masks = load("base")
        ref_image = load("other")[0]
        out, info = transfer_region_color(base, ref_image, "clothes", 0.8)
        self.assertFalse(info.get("error"), info)
        clothes_diff = region_diff(out, base, masks["clothes"])
        face_diff = region_diff(out, base, masks["face_skin"])
        self.assertGreater(clothes_diff, 5.0, f"衣服几乎没变（差异 {clothes_diff}）")
        # 分割边界会在下巴/脖子交界处漏一点点（实测 1.1/255，肉眼看不见），
        # 所以用「远小于衣服变化」来判定，而不是要求绝对的 0。
        self.assertLess(face_diff, 2.0, f"脸被误染（差异 {face_diff}）")
        self.assertLess(
            face_diff, clothes_diff * 0.25,
            f"脸部变化 {face_diff} 相对衣服 {clothes_diff} 太大，改色溢出了",
        )

    def test_zero_strength_keeps_original(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base = load("base")[0]
        out, _ = transfer_region_color(base, load("ref")[0], "hair", 0.0)
        self.assertLess(float(np.abs(out.astype(int) - base.astype(int)).mean()), 0.01)

    def test_unknown_region_rejected(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        with self.assertRaises(ValueError):
            transfer_region_color(load("base")[0], load("ref")[0], "background", 0.5)


class TestBackground(unittest.TestCase):
    def test_blur_keeps_person(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base, masks = load("base")
        out, info = replace_background(base, "blur", blur_strength=45)
        self.assertFalse(info.get("error"), info)
        bg_diff = region_diff(out, base, masks["background"], 0.9)
        face_diff = region_diff(out, base, masks["face_skin"])
        self.assertGreater(bg_diff, 1.0, f"背景没被虚化（差异 {bg_diff}）")
        self.assertLess(face_diff, 1.0, f"人脸被虚化（差异 {face_diff}）")

    def test_solid_color_fills_background(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base, masks = load("base")
        out, _ = replace_background(base, "color", (30, 120, 220))
        corner = out[5:15, 5:15].reshape(-1, 3).mean(axis=0)
        self.assertTrue(
            np.allclose(corner, [30, 120, 220], atol=12),
            f"纯色背景不符：{corner}",
        )

    def test_none_mode_is_noop(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base = load("base")[0]
        out, _ = replace_background(base, "none")
        self.assertIs(out, base)


class TestTone(unittest.TestCase):
    def test_all_presets_registered(self):
        self.assertEqual(set(TONE_PRESETS), {"warm", "cool", "vintage", "mono"})

    def test_mono_is_grayscale(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base = load("base")[0]
        out, _ = apply_tone(base, "mono", 1.0)
        spread = float(np.abs(out.astype(int) - out.mean(axis=2, keepdims=True)).mean())
        self.assertLess(spread, 1.5, f"黑白滤镜三通道差异 {spread}，没有真正去色")

    def test_warm_shifts_toward_yellow(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base = load("base")[0]
        warm, _ = apply_tone(base, "warm", 1.0)
        lab_before = cv2.cvtColor(base, cv2.COLOR_BGR2LAB)[:, :, 2].mean()
        lab_after = cv2.cvtColor(warm, cv2.COLOR_BGR2LAB)[:, :, 2].mean()
        self.assertGreater(lab_after, lab_before + 5, "暖调没有让画面偏黄")


class TestApplyAll(unittest.TestCase):
    def test_pipeline_runs_each_step(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base = load("base")[0]
        out, info = apply_all(
            base,
            hair_reference=load("ref")[0], hair_strength=0.7,
            clothes_reference=load("other")[0], clothes_strength=0.7,
            background_mode="blur", blur_strength=31,
            tone="cool", tone_strength=0.5,
        )
        names = [next(iter(step)) for step in info["steps"]]
        self.assertEqual(names, ["hair", "clothes", "background", "tone"], names)
        self.assertFalse(info.get("error"))
        self.assertGreater(
            float(np.abs(out.astype(int) - base.astype(int)).mean()), 1.0,
            "整条流水线跑完图几乎没变",
        )

    def test_empty_request_returns_copy(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base = load("base")[0]
        out, info = apply_all(base)
        self.assertEqual(info["steps"], [])
        self.assertLess(float(np.abs(out.astype(int) - base.astype(int)).mean()), 0.01)


class TestRecolorFromSources(unittest.TestCase):
    """一句话改色的执行入口：按请求依次染色，单个区域失败不影响其他区域。"""

    def _synthetic(self):
        base = np.full((64, 64, 3), (150, 170, 200), np.uint8)  # 肤色
        base[0:20, :] = (40, 40, 40)                              # 头发（近黑）
        ref = base.copy()
        ref[0:20, :] = (30, 30, 200)                              # 红发
        hair = np.zeros((64, 64), np.float32)
        hair[0:20, :] = 1
        return base, ref, hair

    def test_only_target_region_changes(self):
        base, ref, hair = self._synthetic()
        out, reports = recolor_from_sources(
            base, [("hair", ref, 1.0)],
            base_masks={"hair": hair}, ref_masks=[{"hair": hair}],
        )
        self.assertFalse(reports[0].get("error"), reports[0])
        # 头发区被染红：红通道明显升高
        self.assertGreater(int(out[0:20, :, 2].mean()), 120, "头发区没有被染成参考的红色")
        # 头发区以外一个像素都不能动
        self.assertEqual(float(np.abs(out[20:].astype(int) - base[20:].astype(int)).max()), 0.0)

    def test_one_failing_region_does_not_block_others(self):
        base, ref, hair = self._synthetic()
        no_clothes = np.zeros((64, 64), np.float32)
        out, reports = recolor_from_sources(
            base, [("hair", ref, 1.0), ("clothes", ref, 1.0)],
            base_masks={"hair": hair, "clothes": no_clothes},
            ref_masks=[{"hair": hair}, {"hair": hair, "clothes": no_clothes}],
        )
        self.assertFalse(reports[0].get("error"), reports[0])
        self.assertIn("衣服", reports[1].get("error", ""), "失败原因要如实写进报告")
        # 第一步的染发结果要保住，不能因为第二步失败而丢掉
        self.assertGreater(int(out[0:20, :, 2].mean()), 120)

    def test_empty_requests_returns_same_pixels(self):
        base, _, _ = self._synthetic()
        out, reports = recolor_from_sources(base, [], base_masks={"hair": np.zeros((64, 64), np.float32)})
        self.assertEqual(reports, [])
        self.assertEqual(float(np.abs(out.astype(int) - base.astype(int)).max()), 0.0)

    def test_parser_output_feeds_the_request_list(self):
        """解析结果直接能变成改色请求：区域、来源、默认强度三者对得上。"""
        from modules.command_parser import parse_command
        labels = ["1_底图.jpg", "2_红发.jpg", "3_暖光.jpg"]
        cmd = parse_command("照片1做底图，头发用照片2的颜色，淡一点", labels)
        requests = [
            (region, source, 0.75 if strength is None else strength)
            for region, source, strength in (
                ("hair", cmd.hair_source, cmd.hair_strength),
                ("clothes", cmd.clothes_source, cmd.clothes_strength),
            )
            if source
        ]
        self.assertEqual(requests, [("hair", "2_红发.jpg", 0.35)])

    def test_real_photo_hair_recolor_leaves_face_alone(self):
        if P_BASE is None:
            self.skipTest("测试照片不存在，跳过")
        base, base_masks = load("base")
        ref, ref_masks = load("ref")
        out, reports = recolor_from_sources(
            base, [("hair", ref, 0.75)],
            base_masks=base_masks, ref_masks=[ref_masks],
        )
        self.assertFalse(reports[0].get("error"), reports[0])
        self.assertGreater(region_diff(base, out, base_masks["hair"]), 1.0, "头发区没有变化")
        self.assertLess(region_diff(base, out, base_masks["face_skin"]), 2.0, "脸被误染")


if __name__ == "__main__":
    unittest.main()
