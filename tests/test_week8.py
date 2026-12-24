import json
import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import database
from modules import scanner


class IncrementalScanTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp) / "原图"
        self.root.mkdir()
        self.enterContext(patch.object(database, "DATABASE_PATH", Path(temp) / "test.db"))
        self.enterContext(patch.object(scanner, "THUMBNAIL_DIR", Path(temp) / "thumbs"))
        self.photo = self.root / "样张.png"
        Image.new("RGB", (40, 30), "red").save(self.photo)

    def scan(self):
        return scanner.scan_folder(self.root, incremental=True)

    def test_repeated_scan_reuses_completed_work_without_decoding_or_hashing(self):
        original = self.photo.read_bytes()
        self.assertEqual(self.scan()["new"], 1)
        with patch.object(scanner, "extract_metadata", side_effect=AssertionError), \
             patch.object(scanner, "calculate_file_hash", side_effect=AssertionError):
            result = self.scan()
        self.assertEqual((result["success"], result["skipped"]), (0, 1))
        summary = json.loads(scanner.list_scan_runs(1)[0]["summary"])
        self.assertEqual(summary["unchanged_paths"], [str(self.photo.resolve())])
        self.assertEqual(self.photo.read_bytes(), original)

    def test_modified_and_new_files_refresh_hash_and_preserve_id(self):
        self.scan()
        old = dict(database.get_all_media()[0])
        Image.new("RGB", (72, 24), "blue").save(self.photo)
        os.utime(self.photo, ns=(1_700_000_000_000_000_000,) * 2)
        Image.new("RGB", (15, 10)).save(self.root / "new.png")
        result = self.scan()
        self.assertEqual((result["new"], result["updated"], result["skipped"]), (1, 1, 0))
        photo = next(row for row in database.get_all_media() if row["file_name"] == self.photo.name)
        self.assertEqual((photo["id"], photo["width"]), (old["id"], 72))
        self.assertNotEqual(photo["file_hash"], old["file_hash"])

    def test_bad_file_is_logged_and_retried_and_missing_thumbnail_is_rebuilt(self):
        bad = self.root / "损坏.png"
        bad.write_bytes(b"broken")
        self.assertEqual(self.scan()["failed"], 1)
        self.assertEqual(scanner.list_scan_runs(1)[0]["status"], "completed_with_errors")
        with closing(database.get_connection()) as conn:
            thumb = Path(conn.execute("SELECT thumbnail_path FROM media_thumbnails").fetchone()[0])
        thumb.unlink()
        Image.new("RGB", (20, 20)).save(bad)
        result = self.scan()
        self.assertEqual((result["new"], result["updated"], result["failed"]), (1, 1, 0))
        self.assertTrue(thumb.is_file())

    def test_restarts_after_interrupt_using_committed_file_state(self):
        Image.new("RGB", (20, 20)).save(self.root / "另一个.png")
        extract = scanner.extract_metadata
        with patch.object(scanner, "extract_metadata", side_effect=[extract(self.photo, "image"), KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                scanner.scan_files([self.photo, self.root / "另一个.png"], incremental=True)
        self.assertEqual(scanner.list_scan_runs(1)[0]["status"], "running")
        result = self.scan()
        self.assertEqual((result["success"], result["skipped"]), (1, 1))
        runs = scanner.list_scan_runs(2)
        self.assertEqual(runs[0]["status"], "completed")
        self.assertEqual(runs[1]["status"], "aborted")
        self.assertTrue(json.loads(runs[1]["summary"])["aborted"])

    def test_legacy_scan_and_forced_refresh_keep_existing_behavior(self):
        self.assertEqual(scanner.scan_folder(self.root)["success"], 1)
        self.assertEqual(self.scan()["updated"], 1)
        self.assertEqual(scanner.scan_folder(self.root, record_history=True)["updated"], 1)
        self.assertEqual(scanner.list_scan_runs(1)[0]["mode"], "full")


if __name__ == "__main__":
    unittest.main()
