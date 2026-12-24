"""多人合影表情融合回归测试。

覆盖：
1. 多脸检测结果按从左到右排序，主脸取面积最大者（兼容旧版单脸行为）。
2. 3 张人脸合影：底图与表情参考逐脸按位置匹配，每张脸都发生表情迁移。
3. 两边人脸数量不一致：按最近位置配对，未匹配人脸保持底图原样并给出提示。
4. 单脸路径：info 顶层字段保持旧结构。
"""

import unittest
from unittest import mock

import numpy as np

import modules.group_composition as gc
from modules.face_landmark import detect_face_region, detect_faces
from modules.face_mesh import _face_regions_from_landmarks, _primary_face


class _Point:
    def __init__(self, x, y):
        self.x = x
        self.y = y


def _fake_face_landmarks(cx, cy, w, h, count=478):
    """生成用于排序/主脸测试的假关键点列表（坐标归一化到 0-1）。"""
    points = []
    for i in range(count):
        fx = (i % 9) / 8.0
        fy = ((i // 9) % 7) / 6.0
        points.append(_Point(cx - w / 2 + w * fx, cy - h / 2 + h * fy))
    return points


def _box_area(box):
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


class MultiFaceDetectionTests(unittest.TestCase):
    def test_face_regions_sorted_left_to_right_and_primary_is_largest(self):
        left = _fake_face_landmarks(0.25, 0.5, 0.16, 0.26)
        right = _fake_face_landmarks(0.72, 0.5, 0.30, 0.36)
        regions = _face_regions_from_landmarks([right, left], 1000, 800)
        self.assertEqual(len(regions), 2)
        centers = [(r["face"][0] + r["face"][2]) / 2 for r in regions]
        self.assertLess(centers[0], centers[1])
        primary = _primary_face(regions)
        self.assertEqual(primary["face"], max(regions, key=lambda r: _box_area(r["face"]))["face"])

    def test_detect_faces_fallback_returns_single_face_list(self):
        blank = np.full((200, 200, 3), 128, dtype=np.uint8)
        faces = detect_faces(blank)
        self.assertGreaterEqual(len(faces), 1)
        face = faces[0]
        for key in ("box", "source", "confidence", "landmarks"):
            self.assertIn(key, face)
        self.assertEqual(len(face["box"]), 4)
        # 主脸接口仍可用，且与列表中的最大脸一致
        primary = detect_face_region(blank)
        self.assertIn(primary["source"], ("center", "skin", "yunet", "cascade", "mediapipe"))

    def test_detect_faces_never_empty_on_small_random_image(self):
        rng = np.random.default_rng(0)
        image = rng.integers(0, 255, size=(120, 160, 3), dtype=np.uint8)
        faces = detect_faces(image)
        self.assertGreaterEqual(len(faces), 1)


class MultiFaceExpressionTests(unittest.TestCase):
    def _make_case(self, base_faces, ref_faces, size=(260, 700)):
        height, width = size
        base = np.full((height, width, 3), 100, dtype=np.uint8)
        ref = np.full((height, width, 3), 100, dtype=np.uint8)
        for spec in ref_faces:
            x1, y1, x2, y2 = spec["box"]
            rw, rh = x2 - x1, y2 - y1
            # 在每张参考脸的特征窗内画亮块，保证特征窗融合能产生明显像素变化
            fx1 = int(x1 + 0.20 * rw)
            fx2 = int(x1 + 0.80 * rw)
            fy1 = int(y1 + 0.24 * rh)
            fy2 = int(y1 + 0.82 * rh)
            ref[fy1:fy2, fx1:fx2] = (235, 235, 235)
        return base, ref

    @staticmethod
    def _face(box, source="mediapipe"):
        return {"box": box, "source": source, "confidence": "high", "landmarks": None}

    @staticmethod
    def _diff_mask(base, result):
        return np.abs(base.astype(int) - result.astype(int)).sum(axis=2) > 12

    def test_three_faces_all_transferred(self):
        base_faces = [
            self._face((20, 40, 100, 160)),
            self._face((280, 30, 380, 170)),
            self._face((560, 50, 640, 170)),
        ]
        ref_faces = [
            self._face((30, 45, 115, 170)),
            self._face((290, 35, 395, 180)),
            self._face((570, 55, 650, 175)),
        ]
        base, ref = self._make_case(base_faces, ref_faces)
        with mock.patch.object(
            gc, "detect_faces", side_effect=lambda img: base_faces if img is base else ref_faces
        ):
            result, info = gc.apply_expression_transfer(
                base, ref, strength=1.0, feather=3,
                eye_strength=1.0, mouth_strength=1.0, blend_mode="alpha",
            )
        self.assertEqual(info["face_count"], {"base": 3, "ref": 3, "matched": 3})
        self.assertTrue(info["multi_face"])
        self.assertEqual(len(info["faces"]), 3)
        self.assertEqual([f["face_index"] for f in info["faces"]], [1, 2, 3])
        changed = self._diff_mask(base, result)
        for face in base_faces:
            x1, y1, x2, y2 = face["box"]
            self.assertGreater(int(changed[y1:y2, x1:x2].sum()), 0, f"人脸 {face['box']} 未发生改动")
        # 三张脸之间的空白区域不应被改到
        self.assertEqual(int(changed[60:150, 180:260].sum()), 0)
        # 顶层 boxes 取面积最大主脸（第二张 100×140 最大）
        primary_index = info["primary_face_index"]
        self.assertEqual(primary_index, 2)
        self.assertEqual(len(info["boxes"]), 1)
        self.assertEqual(info["boxes"], info["faces"][primary_index - 1]["boxes"])
        self.assertEqual(info["warnings"], [])

    def test_mismatched_face_counts_match_nearest_and_warn(self):
        base_faces = [
            self._face((20, 60, 110, 180)),      # 左侧人脸
            self._face((430, 50, 540, 190)),     # 右侧人脸（更大、位置靠近参考单脸）
        ]
        ref_faces = [self._face((420, 55, 520, 185))]
        base, ref = self._make_case(base_faces, ref_faces)
        with mock.patch.object(
            gc, "detect_faces", side_effect=lambda img: base_faces if img is base else ref_faces
        ):
            result, info = gc.apply_expression_transfer(
                base, ref, strength=1.0, feather=3,
                eye_strength=1.0, mouth_strength=1.0, blend_mode="alpha",
            )
        self.assertEqual(info["face_count"], {"base": 2, "ref": 1, "matched": 1})
        self.assertTrue(info["multi_face"])
        self.assertEqual(len(info["faces"]), 1)
        self.assertTrue(any("未匹配的人脸保持底图原样" in w for w in info["warnings"]), info["warnings"])
        changed = self._diff_mask(base, result)
        x1, y1, x2, y2 = base_faces[0]["box"]
        self.assertEqual(int(changed[y1:y2, x1:x2].sum()), 0, "未匹配的左侧人脸不应被改动")
        x1, y1, x2, y2 = base_faces[1]["box"]
        self.assertGreater(int(changed[y1:y2, x1:x2].sum()), 0, "最近匹配的右侧人脸应被迁移")
        self.assertEqual(info["faces"][0]["base_box"], base_faces[1]["box"])

    def test_single_face_info_keeps_legacy_fields(self):
        base_faces = [self._face((100, 40, 260, 220))]
        ref_faces = [self._face((110, 50, 270, 230))]
        base, ref = self._make_case(base_faces, ref_faces, size=(300, 400))
        with mock.patch.object(
            gc, "detect_faces", side_effect=lambda img: base_faces if img is base else ref_faces
        ):
            result, info = gc.apply_expression_transfer(
                base, ref, strength=1.0, feather=3,
                eye_strength=1.0, mouth_strength=1.0, blend_mode="alpha",
            )
        self.assertEqual(result.shape, base.shape)
        self.assertEqual(info["face_count"], {"base": 1, "ref": 1, "matched": 1})
        self.assertFalse(info["multi_face"])
        self.assertEqual(len(info["faces"]), 1)
        for key in ("base_face_source", "ref_face_source", "regions", "blend_mode", "boxes"):
            self.assertIn(key, info)
        self.assertIn("feature", info["regions"])
        self.assertEqual(len(info["boxes"]), 1)


if __name__ == "__main__":
    unittest.main()
