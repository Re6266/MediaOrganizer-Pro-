# -*- coding: utf-8 -*-
"""生成式重绘模块的离线测试。

不触发真实推理（那要 GPU + 20 秒模型加载），只测：
词表映射、mask 外扩、可用性检查的降级路径。
"""
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from modules import generative_edit as ge


class TestPromptMapping(unittest.TestCase):
    def test_hair_word_maps_to_english(self):
        prompt, _ = ge.describe_to_prompt("换成长卷发")
        self.assertIn("long wavy curly hair", prompt)

    def test_longer_word_wins(self):
        """「高领毛衣」不能被「毛衣」抢走。"""
        prompt, _ = ge.describe_to_prompt("穿一件高领毛衣")
        self.assertIn("turtleneck", prompt)
        self.assertNotIn("knit sweater,", prompt)

    def test_clothes_word(self):
        prompt, _ = ge.describe_to_prompt("套个牛仔外套")
        self.assertIn("denim jacket", prompt)

    def test_empty_returns_empty(self):
        self.assertEqual(ge.describe_to_prompt(""), ("", ""))

    def test_plain_english_passes_through(self):
        prompt, _ = ge.describe_to_prompt("long braided hair")
        self.assertEqual(prompt, "long braided hair")

    def test_unknown_chinese_returns_empty_prompt(self):
        """不认识的中文不能瞎猜，交给调用方报错。"""
        prompt, note = ge.describe_to_prompt("弄成很酷的样子")
        self.assertEqual(prompt, "")
        self.assertEqual(note, "弄成很酷的样子")

    def test_color_word_kept_in_prompt(self):
        """颜色不能被词表吞掉：说黑色就该是 black，否则模型自由发挥成米色。"""
        prompt, _ = ge.describe_to_prompt("黑色高领毛衣", "clothes")
        self.assertIn("black", prompt)
        self.assertIn("turtleneck", prompt)
        # 冠词位置要对：wearing a black ...，不能写成 a black wearing ...
        self.assertTrue(prompt.startswith("wearing a black "), prompt)

    def test_longer_color_wins(self):
        prompt, _ = ge.describe_to_prompt("深蓝色卫衣", "clothes")
        self.assertIn("navy blue", prompt)
        self.assertNotIn(" blue blue", prompt)

    def test_color_only_without_garment_is_not_a_hit(self):
        """只有颜色没有款式时不能硬凑一个 prompt。"""
        prompt, _ = ge.describe_to_prompt("黑色", "clothes")
        self.assertEqual(prompt, "")

    def test_hair_color_hint_for_dark_hair(self):
        """只换发型时要能估出原发色，用来钉住不漂白。"""
        img = np.full((64, 64, 3), 30, np.uint8)  # 近黑
        fake = {"hair": np.ones((64, 64), np.float32)}
        with mock.patch("modules.region_transfer.segment_masks", return_value=fake):
            self.assertEqual(ge._describe_hair_color(img), "black")


class TestExpandMask(unittest.TestCase):
    def setUp(self):
        self.mask = np.zeros((200, 200), np.float32)
        self.mask[60:110, 70:130] = 1.0

    def test_expands_coverage(self):
        grown = ge.expand_mask(self.mask, "hair", grow=0.18)
        self.assertGreater((grown > 127).sum(), (self.mask > 0.5).sum())

    def test_stays_in_bounds(self):
        edge = np.zeros((120, 120), np.float32)
        edge[0:20, 0:120] = 1.0
        grown = ge.expand_mask(edge, "hair", grow=0.30)
        self.assertEqual(grown.shape, (120, 120))
        self.assertTrue(np.isfinite(grown).all())

    def test_empty_mask_is_safe(self):
        empty = np.zeros((50, 50), np.float32)
        grown = ge.expand_mask(empty, "clothes", grow=0.2)
        self.assertEqual(int(grown.max()), 0)

    def test_clothes_does_not_shift_down(self):
        """头发会向下延长，衣服不该有这种位移。"""
        hair = ge.expand_mask(self.mask, "hair", grow=0.20)
        cloth = ge.expand_mask(self.mask, "clothes", grow=0.20)
        self.assertGreater(int((hair > 127).sum()), int((cloth > 127).sum()))


class TestAvailability(unittest.TestCase):
    def test_reports_missing_python(self):
        with mock.patch.object(ge, "GEN_PYTHON", Path(r"Z:\nope\python.exe")):
            ok, msg = ge.is_available(refresh=True)
        self.assertFalse(ok)
        self.assertIn("未找到生成式环境", msg)

    def test_reports_missing_controlnet(self):
        with mock.patch.object(ge, "GEN_PYTHON", Path(__file__)), \
             mock.patch.object(ge, "MODELS", Path(r"Z:\nope")):
            ok, msg = ge.is_available(refresh=True)
        self.assertFalse(ok)
        self.assertTrue("控制网" in msg or "底模" in msg)

    def test_redraw_raises_when_unavailable(self):
        with mock.patch.object(ge, "is_available", return_value=(False, "测试")):
            with self.assertRaises(RuntimeError):
                ge.redraw(np.zeros((64, 64, 3), np.uint8), np.zeros((64, 64), np.uint8), "hair", "长卷发")


if __name__ == "__main__":
    unittest.main()
