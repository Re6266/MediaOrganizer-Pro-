"""选片建议模块测试：不依赖数据库，人脸检测用替身。

真实人脸照片不适合进仓库，也不该让测试依赖 Haar 级联的检测结果，
因此 ``detect_faces`` 以「灰度图形状」区分样本，注入确定的检测框。
"""
import itertools
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from modules.selection_recommender import recommend_inputs

_id_seq = itertools.count(1)


def noise_pixels(width, height, seed):
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, (height, width, 3), dtype=np.uint8)


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def save(self, name, pixels):
        path = self.root / name
        Image.fromarray(pixels, 'RGB').save(path)
        return {
            'id': next(_id_seq),
            'file_name': name,
            'file_type': 'image',
            'file_path': str(path),
        }

    def test_base_prefers_sharp_and_high_resolution(self):
        sharp = self.save('sharp.png', noise_pixels(1600, 1200, 1))
        blurred = np.asarray(
            Image.fromarray(noise_pixels(800, 600, 2)).filter(ImageFilter.GaussianBlur(6))
        )
        soft = self.save('soft.png', blurred)

        result = recommend_inputs([sharp, soft], detect_faces=lambda gray: [])

        self.assertEqual(result['best']['base']['file_name'], 'sharp.png')
        rows = {photo['file_name']: photo for photo in result['photos']}
        self.assertGreater(rows['sharp.png']['fit']['base'], rows['soft.png']['fit']['base'])
        self.assertGreater(rows['sharp.png']['sharpness'], rows['soft.png']['sharpness'])

    def test_face_role_uses_detected_face(self):
        with_face = self.save('face.png', noise_pixels(800, 800, 3))
        without_face = self.save('plain.png', noise_pixels(640, 480, 4))

        def detector(gray):
            return [(300, 300, 200, 200)] if gray.shape[0] == gray.shape[1] else []

        result = recommend_inputs([with_face, without_face], detect_faces=detector)

        rows = {photo['file_name']: photo for photo in result['photos']}
        self.assertEqual(rows['face.png']['face_count'], 1)
        self.assertIsNone(rows['plain.png']['fit']['face'])
        self.assertEqual(result['best']['face']['file_name'], 'face.png')
        self.assertFalse(any('未检测到人脸' in note for note in result['notes']))

    def test_no_face_keeps_role_empty_and_reports_note(self):
        photo = self.save('only.png', noise_pixels(400, 400, 5))
        result = recommend_inputs([photo], detect_faces=lambda gray: [])

        self.assertIsNone(result['best']['face'])
        self.assertTrue(any('未检测到人脸' in note for note in result['notes']))
        self.assertTrue(any('只有一张' in note for note in result['notes']))

    def test_generated_and_video_are_skipped(self):
        image = self.save('keep.png', noise_pixels(400, 400, 6))
        generated = dict(image, id=next(_id_seq), file_name='合成.png', is_generated=True)
        video = {
            'id': next(_id_seq),
            'file_name': 'clip.mp4',
            'file_type': 'video',
            'file_path': str(self.root / 'clip.mp4'),
        }

        result = recommend_inputs([image, generated, video], detect_faces=lambda gray: [])

        self.assertEqual([photo['file_name'] for photo in result['photos']], ['keep.png'])

    def test_unreadable_file_is_reported_not_raised(self):
        broken = self.save('broken.png', noise_pixels(200, 200, 7))
        Path(broken['file_path']).write_bytes(b'not an image')

        result = recommend_inputs([broken], detect_faces=lambda gray: [])

        self.assertEqual(result['photos'], [])
        self.assertEqual(len(result['errors']), 1)
        self.assertTrue(any('没有可用于推荐' in note for note in result['notes']))


    def test_identical_content_is_deduplicated(self):
        first = self.save('a.png', noise_pixels(400, 400, 8))
        second = self.save('b.png', noise_pixels(400, 400, 8))
        first['file_hash'] = second['file_hash'] = 'same-content'

        result = recommend_inputs([first, second], detect_faces=lambda gray: [])

        self.assertEqual(len(result['photos']), 1)
        self.assertTrue(any('完全重复' in note for note in result['notes']))

    def test_same_photo_for_base_and_background_is_noted(self):
        sharp = self.save('sharp.png', noise_pixels(1200, 900, 9))
        blurred = np.asarray(
            Image.fromarray(noise_pixels(900, 700, 10)).filter(ImageFilter.GaussianBlur(4))
        )
        soft = self.save('soft.png', blurred)

        result = recommend_inputs([sharp, soft], detect_faces=lambda gray: [])

        self.assertIs(result['best']['base'], result['best']['background'])
        self.assertTrue(any('底图与背景推荐了同一张' in note for note in result['notes']))


if __name__ == '__main__':
    unittest.main()
