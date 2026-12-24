"""第5周测试：本地 AI 分析与组内照片融合。"""

import math
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from modules.ai_analyzer import analyze_image, analyze_group, suggest_roles
from modules.advanced_blend import multi_band_blend, poisson_blend
from modules.face_landmark import detect_face_region, face_subregions
from modules.face_mesh import detect_landmarks, is_available as ai_model_available
from modules.group_composition import apply_lighting_transfer, compose_group
from modules.local_blend import alpha_blend, elliptical_mask, load_image
from modules.quality_check import _expression_coordination_score, check_result
from modules.warp_utils import warp_mouth_region


class TestWeek5Composition(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.temp_dir = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _write_image(self, name, color, size=(120, 120)):
        image = np.full((size[1], size[0], 3), color, dtype=np.uint8)
        path = self.temp_dir / name
        cv2.imwrite(str(path), image)
        return path

    def test_analyze_image_returns_structured_features(self):
        path = self._write_image("bright.jpg", (220, 220, 220))
        result = analyze_image(path)
        self.assertIn("brightness", result)
        self.assertIn("temperature", result)
        self.assertIn("face_box", result)
        self.assertGreater(result["brightness"], 180)

    def test_analyze_group_handles_bad_file(self):
        good = self._write_image("good.jpg", (100, 100, 100))
        bad = self.temp_dir / "bad.jpg"
        bad.write_bytes(b"not an image")
        results = analyze_group([good, bad])
        self.assertEqual(len(results), 2)
        self.assertIn("error", results[1])

    def test_suggest_roles_returns_paths(self):
        first = self._write_image("a.jpg", (100, 100, 100))
        second = self._write_image("b.jpg", (200, 150, 120))
        analyses = analyze_group([first, second])
        roles = suggest_roles(analyses)
        self.assertIsNotNone(roles["base"])
        self.assertIsNotNone(roles["expression"])
        self.assertIsNotNone(roles["lighting"])

    def test_face_region_and_subregions(self):
        image = np.full((200, 200, 3), 255, dtype=np.uint8)
        face = detect_face_region(image)
        # 纯色图检测不到人脸时，允许 center 或 mediapipe 未命中的降级结果
        self.assertIn(face["source"], ("center", "skin", "yunet", "mediapipe"))
        regions = face_subregions(face["box"])
        self.assertIn("eyes", regions)
        self.assertIn("mouth", regions)

    def test_landmarks_available_returns_structure(self):
        """模型可用时，关键点输出必须含 eyes/mouth/face 三个区域。"""
        if not ai_model_available():
            self.skipTest("本地视觉模型未安装")
        # 纯色图检测不到脸，结果为 None 也属正常；这里只校验结构契约
        blank = np.full((200, 200, 3), 128, dtype=np.uint8)
        result = detect_landmarks(blank)
        if result is not None:
            self.assertEqual(result["source"], "mediapipe")
            for key in ("face", "eyes", "mouth"):
                self.assertEqual(len(result[key]), 4)
            self.assertGreater(result["count"], 0)

    def test_elliptical_mask_and_alpha_blend(self):
        base = self._write_image("base.png", (0, 0, 0))
        base_img = load_image(base)
        mask = elliptical_mask(base_img.shape)
        overlay = np.full_like(base_img, 255)
        blended = alpha_blend(base_img, overlay, mask, 1.0)
        self.assertGreater(int(blended[60, 60].mean()), 200)

    def test_poisson_and_multiband_blend_shapes(self):
        base = np.full((80, 80, 3), 120, dtype=np.uint8)
        patch = np.full((30, 30, 3), 200, dtype=np.uint8)
        mask = np.zeros((30, 30), dtype=np.uint8)
        cv2.circle(mask, (15, 15), 12, 255, -1)
        for blended in (
            poisson_blend(base, patch, mask, (40, 40)),
            multi_band_blend(base, patch, mask, (40, 40)),
        ):
            self.assertEqual(blended.shape, base.shape)
            self.assertEqual(blended.dtype, np.uint8)

    def test_warp_mouth_noop_without_landmarks(self):
        image = np.full((80, 80, 3), 100, dtype=np.uint8)
        result = warp_mouth_region(image, None, None, strength=0.5)
        self.assertTrue(np.array_equal(image, result))

    def test_compose_group_blend_modes(self):
        base = self._write_image("base.jpg", (120, 120, 120))
        expression = self._write_image("expr.jpg", (150, 130, 110))
        for mode in ("alpha", "poisson", "multiband"):
            result = compose_group(
                base_path=base,
                expression_path=expression,
                output_dir=self.temp_dir / "out",
                blend_mode=mode,
                warp_strength=0.0,
                save=False,
            )
            self.assertIsNotNone(result["image"])
            self.assertEqual(result["expression_info"]["blend_mode"], mode)

    def test_quality_check_detects_hard_seam(self):
        base = np.full((120, 120, 3), 120, dtype=np.uint8)
        good = base.copy()
        bad = base.copy()
        bad[40:80, 40:80] = 220
        box = [(40, 40, 80, 80)]
        good_q = check_result(base, good, boxes=box)
        bad_q = check_result(base, bad, boxes=box)
        self.assertGreater(bad_q["seam"], good_q["seam"])
        self.assertGreater(bad_q["overall"], 0)
        self.assertIn("seam", bad_q)
        self.assertIn("passed", bad_q)
        self.assertIn("expression", bad_q)
        self.assertIn("expression_detail", bad_q)

    def test_compose_group_auto_fix(self):
        base = self._write_image("base.jpg", (120, 120, 120))
        expression = self._write_image("expr.jpg", (150, 130, 110))
        result = compose_group(
            base_path=base,
            expression_path=expression,
            output_dir=self.temp_dir / "out",
            auto_fix=True,
            save=False,
        )
        self.assertIn("quality", result)
        self.assertIsInstance(result["fix_log"], list)


    @staticmethod
    def _mouth_points(openness, width, eye_height=4.0):
        """构造只用于表情协调度单测的合成关键点（478 点结构同 MediaPipe）。"""
        points = [(150.0, 150.0)] * 478
        points[234] = (80.0, 150.0)
        points[454] = (220.0, 150.0)
        points[33], points[133] = (110.0, 120.0), (140.0, 120.0)
        points[159] = (125.0, 120.0 - eye_height / 2)
        points[145] = (125.0, 120.0 + eye_height / 2)
        points[362], points[263] = (160.0, 120.0), (190.0, 120.0)
        points[386] = (175.0, 120.0 - eye_height / 2)
        points[374] = (175.0, 120.0 + eye_height / 2)
        inner = (78, 191, 80, 81, 82, 13, 312, 311, 310, 415,
                 308, 324, 318, 402, 317, 14, 87, 178, 88, 95)
        outer = (61, 185, 40, 39, 37, 0, 267, 269, 270, 409,
                 291, 375, 321, 405, 314, 17, 84, 181, 91, 146)
        cx, cy = 150.0, 175.0
        rx_in = width * 0.39
        ry_in = max(0.2, openness * width / 2.0)
        rx_out = width * 0.5
        ry_out = max(4.0, ry_in + 4.0)
        for k, idx in enumerate(inner):
            angle = math.pi + 2 * math.pi * k / len(inner)
            points[idx] = (cx + rx_in * math.cos(angle), cy + ry_in * math.sin(angle))
        for k, idx in enumerate(outer):
            angle = math.pi + 2 * math.pi * k / len(outer)
            points[idx] = (cx + rx_out * math.cos(angle), cy + ry_out * math.sin(angle))
        return points

    def test_expression_coordination_rejects_dark_squeezed_mouth(self):
        base = np.full((300, 300, 3), (140, 160, 190), dtype=np.uint8)
        base_pts = self._mouth_points(0.0, 60)
        bad = base.copy()
        bad_pts = self._mouth_points(0.06, 66)
        inner = np.array([bad_pts[i] for i in (
            78, 191, 80, 81, 82, 13, 312, 311, 310, 415,
            308, 324, 318, 402, 317, 14, 87, 178, 88, 95,
        )], dtype=np.int32)
        cv2.fillPoly(bad, [inner], (45, 50, 55))
        score, detail = _expression_coordination_score(
            base, bad, base_lm={"points": base_pts}, result_lm={"points": bad_pts}
        )
        self.assertGreaterEqual(score, 40)
        self.assertLess(detail["teeth_ratio"], 1.2)

    def test_expression_coordination_accepts_bright_open_smile(self):
        base = np.full((300, 300, 3), (140, 160, 190), dtype=np.uint8)
        base_pts = self._mouth_points(0.0, 60)
        good = base.copy()
        good_pts = self._mouth_points(0.14, 72)
        inner = np.array([good_pts[i] for i in (
            78, 191, 80, 81, 82, 13, 312, 311, 310, 415,
            308, 324, 318, 402, 317, 14, 87, 178, 88, 95,
        )], dtype=np.int32)
        cv2.fillPoly(good, [inner], (238, 242, 246))
        score, detail = _expression_coordination_score(
            base, good, base_lm={"points": base_pts}, result_lm={"points": good_pts}
        )
        self.assertLess(score, 20)
        self.assertGreater(detail["teeth_ratio"], 1.3)

    def test_lighting_transfer_changes_brightness(self):
        dark = np.full((60, 60, 3), 40, dtype=np.uint8)
        bright = np.full((60, 60, 3), 220, dtype=np.uint8)
        result = apply_lighting_transfer(dark, bright, 1.0)
        self.assertGreater(float(result.mean()), float(dark.mean()))

    def test_compose_group_saves_result(self):
        base = self._write_image("base.jpg", (120, 120, 120))
        expression = self._write_image("expr.jpg", (150, 130, 110))
        lighting = self._write_image("light.jpg", (200, 180, 150))
        result = compose_group(
            base_path=base,
            expression_path=expression,
            lighting_path=lighting,
            output_dir=self.temp_dir / "out",
        )
        self.assertTrue(Path(result["output_path"]).is_file())
        self.assertTrue(result["local_only"])
        self.assertIsInstance(result["warnings"], list)

    def test_compose_group_without_reference(self):
        base = self._write_image("only.jpg", (100, 100, 100))
        result = compose_group(base_path=base, output_dir=self.temp_dir / "out")
        self.assertIsNone(result["expression_path"])
        self.assertIsNone(result["lighting_path"])
        self.assertTrue(Path(result["output_path"]).is_file())

    def test_compose_group_is_deterministic(self):
        base = self._write_image("base.jpg", (120, 120, 120))
        lighting = self._write_image("light.jpg", (200, 180, 150))
        first = compose_group(base, lighting_path=lighting, save=False)
        second = compose_group(base, lighting_path=lighting, save=False)
        self.assertTrue(np.array_equal(
            np.asarray(first["image"]), np.asarray(second["image"])
        ))


if __name__ == "__main__":
    unittest.main()
