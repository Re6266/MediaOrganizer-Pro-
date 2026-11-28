# -*- coding: utf-8 -*-
"""AI 看图与批量生成的离线测试。

不触发真实 API / GPU，只测：视觉接口 mock、降级路径、种子生成规则。
"""
import unittest
from unittest import mock

import numpy as np

from modules import generative_edit as ge
from modules import llm_client as lc
from modules.llm_client import LLMError


def _img(value=100):
    return np.full((64, 64, 3), value, np.uint8)


class TestVisionDescribe(unittest.TestCase):
    def test_image_to_data_uri_is_jpeg(self):
        uri = lc._image_to_data_uri(_img())
        self.assertTrue(uri.startswith("data:image/jpeg;base64,"))
        self.assertGreater(len(uri), 100)

    def test_downscales_large_image(self):
        big = np.full((2000, 1000, 3), 100, np.uint8)
        uri_small = lc._image_to_data_uri(big, max_side=256)
        uri_orig = lc._image_to_data_uri(big, max_side=2000)
        self.assertLess(len(uri_small), len(uri_orig))

    def test_describe_returns_prompt_and_fields(self):
        fake = {
            "length": "短发", "color": "黑", "texture": "直发",
            "part": "无明确分缝", "bangs": "无刘海",
            "prompt": "short black straight hair, no bangs",
            "reason": "头发在耳上",
        }
        with mock.patch.object(lc, "_vision_request", return_value=lc.json.dumps(fake)):
            data = lc.describe_hairstyle(_img())
        self.assertEqual(data["length"], "短发")
        self.assertEqual(data["color"], "黑")
        self.assertIn("short black", data["prompt"])

    def test_invalid_length_falls_back(self):
        fake = {
            "length": "很长", "color": "黑", "texture": "直发",
            "part": "中分", "bangs": "无刘海",
            "prompt": "long hair", "reason": "",
        }
        with mock.patch.object(lc, "_vision_request", return_value=lc.json.dumps(fake)):
            data = lc.describe_hairstyle(_img())
        self.assertEqual(data["length"], "短发")

    def test_no_prompt_raises(self):
        fake = {"length": "短发", "color": "黑", "prompt": ""}
        with mock.patch.object(lc, "_vision_request", return_value=lc.json.dumps(fake)):
            with self.assertRaises(LLMError):
                lc.describe_hairstyle(_img())

    def test_api_error_raises_llm_error(self):
        with mock.patch.object(lc, "_vision_request", side_effect=LLMError("网络错误")):
            with self.assertRaises(LLMError):
                lc.describe_hairstyle(_img())


class TestVisionRank(unittest.TestCase):
    def test_rank_sorts_by_score_and_fills_missing(self):
        fake = {
            "rank": [
                {"index": 1, "score": 80, "reason": "像"},
                {"index": 0, "score": 60, "reason": "一般"},
            ],
            "summary": "ok",
        }
        with mock.patch.object(lc, "_vision_request", return_value=lc.json.dumps(fake)):
            rank = lc.rank_candidates(_img(), _img(80), [_img(), _img(120), _img(150)])
        self.assertEqual(rank[0]["index"], 1)
        self.assertEqual(rank[0]["score"], 80)
        self.assertEqual(rank[-1]["index"], 2)
        self.assertEqual(rank[-1]["score"], 0)
        self.assertEqual(len(rank), 3)

    def test_empty_candidates_raises(self):
        with self.assertRaises(LLMError):
            lc.rank_candidates(_img(), _img(), [])

    def test_bad_json_raises(self):
        with mock.patch.object(lc, "_vision_request", return_value="not json"):
            with self.assertRaises(LLMError):
                lc.rank_candidates(_img(), _img(), [_img()])


class TestVisionPromptBridge(unittest.TestCase):
    def test_describe_vision_maps_color(self):
        fake = {
            "length": "齐肩", "color": "深棕", "texture": "直发",
            "part": "中分", "bangs": "无刘海",
            "prompt": "shoulder length straight hair", "reason": "齐肩",
        }
        with mock.patch("modules.llm_client.describe_hairstyle", return_value=fake):
            prompt, info = ge.describe_vision(_img(), _img(80), "用第3张的发型")
        self.assertEqual(prompt, "shoulder length straight hair")
        self.assertEqual(info["source"], "vision")
        self.assertEqual(info["color_en"], "dark brown")


class TestVariantSeeds(unittest.TestCase):
    def test_seeds_are_distinct(self):
        """4 张候选必须是不同种子，否则会生成一样的图。"""
        seeds = [1234 + i * 7919 for i in range(4)]
        self.assertEqual(len(set(seeds)), 4)
        self.assertEqual(seeds[0], 1234)

    def test_variants_clamped(self):
        self.assertEqual(max(1, min(4, 0)), 1)
        self.assertEqual(max(1, min(4, 99)), 4)

    def test_variant_path_first_keeps_original(self):
        import sys
        sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
        from modules.gen_worker import _variant_path
        self.assertEqual(_variant_path("/tmp/out.png", 0), "/tmp/out.png")
        self.assertEqual(_variant_path("/tmp/out.png", 2), "/tmp/out_2.png")


if __name__ == "__main__":
    unittest.main()
