"""Quality ranking tests use generated fixtures and an isolated database."""
from contextlib import closing
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

import database
from modules.photo_quality import analyze_photo, saved_scores, score_photos


class PhotoQualityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_patch = patch.object(database, 'DATABASE_PATH', self.root / 'quality.db')
        self.db_patch.start()
        database.init_database()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def add_image(self, name, pixels):
        path = self.root / name
        Image.fromarray(pixels).save(path)
        with closing(database.get_connection()) as conn, conn:
            media_id = conn.execute(
                'INSERT INTO media(file_path,file_name,file_type,file_size) VALUES (?,?,?,?)',
                (str(path), name, 'image', path.stat().st_size)).lastrowid
        return {'id': media_id, 'file_path': str(path)}

    def test_blurred_copy_ranks_lower_and_original_is_unchanged(self):
        pixels = np.random.default_rng(42).integers(35, 220, (512, 512, 3), dtype=np.uint8)
        sharp = self.add_image('清晰.png', pixels)
        blur = self.add_image('模糊.png', cv2.GaussianBlur(pixels, (31, 31), 8))
        before = hashlib.sha256(Path(sharp['file_path']).read_bytes()).hexdigest()
        result = score_photos([blur, sharp])
        self.assertFalse(result['errors'])
        self.assertEqual(result['scores'][0]['id'], sharp['id'])
        self.assertGreater(result['scores'][0]['sharpness'], result['scores'][1]['sharpness'])
        self.assertEqual(hashlib.sha256(Path(sharp['file_path']).read_bytes()).hexdigest(), before)
        with closing(database.get_connection()) as conn:
            value = conn.execute('SELECT quality_score FROM media WHERE id=?', (sharp['id'],)).fetchone()[0]
        self.assertEqual(value, result['scores'][0]['score'])
        self.assertEqual(len(saved_scores([sharp, blur])), 2)

    def test_clipped_exposure_and_limits(self):
        normal = self.add_image('normal.png', np.full((64, 64, 3), 128, np.uint8))
        dark = self.add_image('dark.png', np.zeros((64, 64, 3), np.uint8))
        normal_result = analyze_photo(normal['file_path'])
        dark_result = analyze_photo(dark['file_path'])
        self.assertGreater(normal_result['exposure'], dark_result['exposure'])
        for result in (normal_result, dark_result):
            self.assertTrue(all(0 <= result[key] <= 100 for key in ('score', 'sharpness', 'exposure', 'resolution')))

    def test_missing_corrupt_and_generated_are_isolated(self):
        good = self.add_image('good.png', np.full((64, 64, 3), 120, np.uint8))
        broken = self.add_image('broken.png', np.zeros((64, 64, 3), np.uint8))
        missing = self.add_image('missing.png', np.zeros((64, 64, 3), np.uint8))
        generated = self.add_image('generated.png', np.zeros((64, 64, 3), np.uint8))
        Path(broken['file_path']).write_bytes(b'not an image')
        Path(missing['file_path']).unlink()
        with closing(database.get_connection()) as conn, conn:
            conn.execute('UPDATE media SET is_generated=1 WHERE id=?', (generated['id'],))
            video_id = conn.execute("INSERT INTO media(file_path,file_name,file_type) VALUES ('fake.mp4','fake.mp4','video')").lastrowid
        result = score_photos([good, broken, missing, generated, {'id': video_id}])
        self.assertEqual(len(result['scores']), 1)
        self.assertEqual(len(result['errors']), 2)
        self.assertEqual(result['skipped'], 2)

    def test_changed_file_invalidates_saved_score_and_refreshes(self):
        item = self.add_image('change.png', np.full((64, 64, 3), 120, np.uint8))
        score_photos([item])
        Image.new('RGB', (128, 96), 'white').save(item['file_path'])
        self.assertEqual(saved_scores([item]), [])
        result = score_photos([item])
        self.assertEqual(result['scores'][0]['width'], 128)
        with patch('modules.photo_quality.analyze_photo', side_effect=AssertionError('cache was not used')):
            self.assertEqual(len(score_photos([item])['scores']), 1)
        Path(item['file_path']).unlink()
        self.assertEqual(saved_scores([item]), [])


    def test_dark_frame_is_penalized_and_named(self):
        dark = self.root / 'dark.png'
        Image.new('RGB', (128, 128), (35, 35, 35)).save(dark)
        normal = self.root / 'normal.png'
        Image.new('RGB', (128, 128), (128, 128, 128)).save(normal)
        dark_result = analyze_photo(str(dark))
        normal_result = analyze_photo(str(normal))
        self.assertIn('整体偏暗', dark_result['reasons'])
        self.assertNotIn('亮度适中', dark_result['reasons'])
        self.assertLess(dark_result['exposure'], 50)
        self.assertLess(dark_result['score'], normal_result['score'])

    def test_transparent_png_is_composited_on_white(self):
        pixels = np.zeros((200, 200, 4), dtype=np.uint8)
        pixels[50:150, 50:150] = (120, 120, 120, 255)
        path = self.root / 'transparent.png'
        Image.fromarray(pixels, 'RGBA').save(path)
        result = analyze_photo(str(path))
        self.assertEqual(result['shadow_clip'], 0.0)
        self.assertGreater(result['mean_luma'], 150)

    def test_highlight_clip_is_reported_separately_from_brightness(self):
        path = self.root / 'bright.png'
        Image.new('RGB', (128, 128), (250, 250, 250)).save(path)
        result = analyze_photo(str(path))
        self.assertGreater(result['highlight_clip'], 0.9)
        self.assertIn('整体偏亮', result['reasons'])
        self.assertLess(result['exposure'], 10)


if __name__ == '__main__':
    unittest.main()
