"""人脸检测降级链（YuNet）回归测试。

OpenCV 5.x 移除了 CascadeClassifier，项目改用随仓库分发的 YuNet ONNX 模型
作为 MediaPipe 不可用时的备用检测器；这里验证模型可用且回退链走到 YuNet。
"""

from pathlib import Path
import unittest

import cv2

from modules.face_landmark import _fallback_face_region, _try_yunet
from modules.selection_recommender import _default_detector

FIXTURE = Path(__file__).parent / "fixtures" / "fidelity" / "base.png"


class YuNetFallbackTests(unittest.TestCase):
    def _load(self):
        image = cv2.imread(str(FIXTURE))
        self.assertIsNotNone(image, "缺少 tests/fixtures/fidelity/base.png")
        return image

    def test_yunet_model_bundled_and_detects_face(self):
        box = _try_yunet(self._load())
        self.assertIsNotNone(box, "YuNet 未检出人脸")
        x1, y1, x2, y2 = box
        self.assertGreater(x2 - x1, 40)
        self.assertGreater(y2 - y1, 40)

    def test_fallback_face_region_prefers_yunet(self):
        face = _fallback_face_region(self._load())
        self.assertEqual(face["source"], "yunet")
        self.assertEqual(face["confidence"], "medium")
        self.assertIsNone(face["landmarks"])
        self.assertEqual(len(face["box"]), 4)

    def test_selection_default_detector_finds_face(self):
        image = self._load()
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        boxes = _default_detector()(gray)
        self.assertGreaterEqual(len(boxes), 1)
        x, y, w, h = boxes[0]
        self.assertGreater(w, 40)
        self.assertGreater(h, 40)


if __name__ == "__main__":
    unittest.main()
