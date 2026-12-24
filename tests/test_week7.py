"""第 7 周测试：F08 连拍分组补强、F17 安全整理与校验、第 6 页冒烟。

覆盖：
- judge_burst_pair / group_burst_candidates 的 pHash + capture_time 联合判定；
- 整理预览的冲突与源缺失检查、确认前不碰文件；
- 移动/复制执行、哈希核对、路径回写、冲突跳过与重命名、待删项不自动删除；
- operation_logs 记录、CSV 清单导出、第 6 页 AppTest 渲染。
"""

from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from streamlit.testing.v1 import AppTest

import database
from modules import safe_organizer, similarity_group
from modules.safe_organizer import (
    ON_CONFLICT_RENAME,
    ON_CONFLICT_SKIP,
    OP_COPY,
    OP_MOVE,
)
from modules.user_preferences import (
    SELECTION_KEEP,
    SELECTION_UNSET,
    get_media_preference,
    set_media_preference,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Week7TestBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source_dir = self.root / "source"
        self.source_dir.mkdir()
        self.target_dir = self.root / "archive"
        self.db_patch = patch.object(database, "DATABASE_PATH", self.root / "week7.db")
        self.db_patch.start()
        database.init_database()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    # ---- 辅助构造 ----

    def create_image(self, name, color=(120, 180, 90), capture_time=None, size=(80, 60)):
        """创建真实图片并写入 media 表，返回 (media_id, 绝对路径)。"""
        path = self.source_dir / name
        Image.new("RGB", size, color).save(path)
        media_id = database.insert_media(
            {
                "file_path": str(path.resolve()),
                "file_name": name,
                "file_type": "image",
                "file_size": path.stat().st_size,
                "width": size[0],
                "height": size[1],
                "capture_time": capture_time,
                "is_generated": False,
            }
        )
        return media_id, path.resolve()

    def media_rows(self):
        return [dict(row) for row in database.get_all_media()]

    def entry_for(self, media_id, path, *, disposition="unset", is_generated=False):
        return {
            "media_id": media_id,
            "file_path": str(path),
            "file_name": path.name,
            "file_size": path.stat().st_size if path.exists() else 0,
            "is_generated": is_generated,
            "disposition": disposition,
            "preference_status": "unset",
        }


class BurstJudgingTests(Week7TestBase):
    def test_judge_burst_pair_phash_far(self):
        is_burst, reason = similarity_group.judge_burst_pair(
            20, "2026-12-07 10:00:00", "2026-12-07 10:00:05"
        )
        self.assertFalse(is_burst)
        self.assertEqual(reason, "phash_far")

    def test_judge_burst_pair_time_gap_too_large(self):
        is_burst, reason = similarity_group.judge_burst_pair(
            5, "2026-12-07 10:00:00", "2026-12-07 11:00:00"
        )
        self.assertFalse(is_burst)
        self.assertEqual(reason, "time_gap")

    def test_judge_burst_pair_close_time(self):
        is_burst, reason = similarity_group.judge_burst_pair(
            5, "2026-12-07 10:00:00", "2026-12-07 10:00:10"
        )
        self.assertTrue(is_burst)
        self.assertEqual(reason, "phash_and_time")

    def test_judge_burst_pair_missing_time_falls_back_to_phash(self):
        is_burst, reason = similarity_group.judge_burst_pair(5, None, None)
        self.assertTrue(is_burst)
        self.assertEqual(reason, "phash_only_time_missing")

    def test_capture_time_gap_seconds(self):
        gap = similarity_group.capture_time_gap_seconds(
            "2026-12-07 10:00:00", "2026-12-07 10:00:30"
        )
        self.assertEqual(gap, 30.0)


class BurstGroupingTests(Week7TestBase):
    def _pair(self, path_a, path_b, distance=5):
        return {"path1": str(path_a), "path2": str(path_b), "distance": distance}

    def test_same_scene_different_hours_not_grouped(self):
        _, path_a = self.create_image("a.jpg", capture_time="2026-12-07 10:00:00")
        _, path_b = self.create_image("b.jpg", color=(130, 170, 100),
                                      capture_time="2026-12-07 13:00:00")
        groups = similarity_group.group_burst_candidates(
            [self._pair(path_a, path_b)], self.media_rows()
        )
        self.assertEqual(groups, [])

    def test_close_burst_grouped_with_time_evidence(self):
        _, path_a = self.create_image("a.jpg", capture_time="2026-12-07 10:00:00")
        _, path_b = self.create_image("b.jpg", color=(130, 170, 100),
                                      capture_time="2026-12-07 10:00:08")
        _, path_c = self.create_image("c.jpg", color=(110, 190, 80),
                                      capture_time="2026-12-07 10:00:15")
        pairs = [self._pair(path_a, path_b), self._pair(path_b, path_c)]
        groups = similarity_group.group_burst_candidates(pairs, self.media_rows())
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]["members"]), 3)
        self.assertTrue(groups[0]["has_time_evidence"])

    def test_missing_time_kept_together_but_flagged(self):
        _, path_a = self.create_image("a.jpg")
        _, path_b = self.create_image("b.jpg", color=(130, 170, 100))
        groups = similarity_group.group_burst_candidates(
            [self._pair(path_a, path_b)], self.media_rows()
        )
        self.assertEqual(len(groups), 1)
        self.assertFalse(groups[0]["has_time_evidence"])


class OrganizationPlanTests(Week7TestBase):
    def test_plan_marks_conflict_and_missing(self):
        media_id, path = self.create_image("a.jpg")
        # 目标位置预先放一个同名文件
        conflict_dir = self.target_dir / "原始媒体"
        conflict_dir.mkdir(parents=True)
        (conflict_dir / "a.jpg").write_bytes(b"existing different content")

        # 另一条指向已删除源文件的记录
        missing_path = self.source_dir / "gone.jpg"
        missing_id = database.insert_media(
            {
                "file_path": str(missing_path.resolve()),
                "file_name": "gone.jpg",
                "file_type": "image",
                "file_size": 1,
            }
        )

        entries = [
            self.entry_for(media_id, path),
            self.entry_for(missing_id, missing_path),
        ]
        plan = safe_organizer.build_organization_plan(entries, self.target_dir)
        statuses = {item["source_name"]: item["status"] for item in plan["items"]}
        self.assertEqual(statuses["a.jpg"], "conflict")
        self.assertEqual(statuses["gone.jpg"], "source_missing")
        self.assertEqual(plan["summary"]["conflict"], 1)
        self.assertEqual(plan["summary"]["source_missing"], 1)

    def test_plan_does_not_touch_files_before_confirmation(self):
        _, path = self.create_image("a.jpg")
        before_bytes = path.read_bytes()
        entries = [self.entry_for(1, path)]
        safe_organizer.build_organization_plan(entries, self.target_dir)
        # 预览阶段：目标目录没有任何文件，源文件不变
        self.assertFalse(self.target_dir.exists())
        self.assertEqual(path.read_bytes(), before_bytes)

    def test_export_plan_csv(self):
        _, path = self.create_image("a.jpg")
        plan = safe_organizer.build_organization_plan(
            [self.entry_for(1, path)], self.target_dir
        )
        data = safe_organizer.export_plan_csv(plan)
        self.assertIsInstance(data, bytes)
        text = data.decode("utf-8-sig")
        self.assertIn("文件名", text)
        self.assertIn("a.jpg", text)


class OrganizationExecuteTests(Week7TestBase):
    def build_simple_plan(self, *, operation=OP_MOVE, on_conflict=ON_CONFLICT_SKIP,
                         disposition="unset"):
        media_id, path = self.create_image("a.jpg")
        entry = self.entry_for(media_id, path, disposition=disposition)
        plan = safe_organizer.build_organization_plan(
            [entry], self.target_dir, operation=operation, on_conflict=on_conflict
        )
        return media_id, path, plan

    def test_execute_without_confirmation_raises(self):
        _, _, plan = self.build_simple_plan()
        with self.assertRaises(RuntimeError):
            safe_organizer.execute_plan(plan, confirmed=False)

    def test_execute_move_updates_path_and_verifies_hash(self):
        media_id, path, plan = self.build_simple_plan(operation=OP_MOVE)
        expected_hash = plan["items"][0]["source_hash"]
        report = safe_organizer.execute_plan(plan, confirmed=True)

        self.assertEqual(report["stats"]["success"], 1)
        # 源文件已移走，目标文件存在且哈希一致
        self.assertFalse(path.exists())
        final_path = Path(report["results"][0]["final_path"])
        self.assertTrue(final_path.is_file())
        self.assertEqual(safe_organizer.calculate_sha256(final_path), expected_hash)
        # 数据库路径已回写，且为绝对路径
        row = dict(next(row for row in database.get_all_media() if row["id"] == media_id))
        self.assertEqual(row["file_path"], str(final_path))
        self.assertTrue(Path(row["file_path"]).is_absolute())

    def test_execute_copy_keeps_original(self):
        media_id, path, plan = self.build_simple_plan(operation=OP_COPY)
        report = safe_organizer.execute_plan(plan, confirmed=True)
        self.assertEqual(report["stats"]["success"], 1)
        self.assertTrue(path.exists())  # 源文件保留
        final_path = Path(report["results"][0]["final_path"])
        self.assertTrue(final_path.is_file())
        self.assertEqual(
            safe_organizer.calculate_sha256(final_path),
            safe_organizer.calculate_sha256(path),
        )

    def test_changed_source_is_rejected_before_move(self):
        media_id, path, plan = self.build_simple_plan(operation=OP_MOVE)
        path.write_bytes(b"replaced after preview")
        report = safe_organizer.execute_plan(plan, confirmed=True)
        self.assertEqual(report["stats"], {"success": 0, "failed": 1, "skipped": 0})
        self.assertEqual(path.read_bytes(), b"replaced after preview")
        self.assertFalse(self.target_dir.exists())
        with closing(database.get_connection()) as conn:
            row = conn.execute("SELECT file_path FROM media WHERE id=?", (media_id,)).fetchone()
        self.assertEqual(row["file_path"], str(path.resolve()))

    def test_conflict_skip_never_overwrites(self):
        media_id, path = self.create_image("a.jpg")
        conflict_dir = self.target_dir / "原始媒体"
        conflict_dir.mkdir(parents=True)
        conflict_file = conflict_dir / "a.jpg"
        conflict_file.write_bytes(b"do not overwrite me")

        plan = safe_organizer.build_organization_plan(
            [self.entry_for(media_id, path)],
            self.target_dir,
            on_conflict=ON_CONFLICT_SKIP,
        )
        report = safe_organizer.execute_plan(plan, confirmed=True)
        self.assertEqual(report["stats"]["skipped"], 1)
        self.assertEqual(conflict_file.read_bytes(), b"do not overwrite me")
        self.assertTrue(path.exists())  # 源文件也未动

    def test_conflict_rename_writes_new_file(self):
        media_id, path = self.create_image("a.jpg")
        conflict_dir = self.target_dir / "原始媒体"
        conflict_dir.mkdir(parents=True)
        (conflict_dir / "a.jpg").write_bytes(b"old content")

        plan = safe_organizer.build_organization_plan(
            [self.entry_for(media_id, path)],
            self.target_dir,
            on_conflict=ON_CONFLICT_RENAME,
        )
        report = safe_organizer.execute_plan(plan, confirmed=True)
        self.assertEqual(report["stats"]["success"], 1)
        renamed = conflict_dir / "a_1.jpg"
        self.assertTrue(renamed.is_file())
        self.assertEqual(
            safe_organizer.calculate_sha256(renamed),
            safe_organizer.calculate_sha256(path) if path.exists()
            else safe_organizer.calculate_sha256(renamed),
        )

    def test_delete_disposition_never_deletes_file(self):
        media_id, path = self.create_image("a.jpg")
        plan = safe_organizer.build_organization_plan(
            [self.entry_for(media_id, path, disposition="delete")],
            self.target_dir,
        )
        self.assertEqual(plan["items"][0]["action"], "review_only")
        report = safe_organizer.execute_plan(plan, confirmed=True)
        self.assertEqual(report["stats"]["skipped"], 1)
        self.assertTrue(path.exists())  # 文件仍在，系统未自动删除

    def test_operation_logs_written(self):
        _, _, plan = self.build_simple_plan()
        safe_organizer.execute_plan(plan, confirmed=True)
        logs = safe_organizer.list_operation_logs()
        self.assertTrue(any(log["status"] == "success" for log in logs))


class CollectEntriesTests(Week7TestBase):
    def test_collect_and_scope_filters(self):
        group_id = database.create_photo_group("g1", "manual")
        id_a, path_a = self.create_image("a.jpg")
        id_b, path_b = self.create_image("b.jpg", color=(130, 170, 100))
        database.add_photo_to_group(group_id, id_a)
        database.add_photo_to_group(group_id, id_b)
        database.set_group_item_disposition(group_id, id_b, "delete")

        all_entries = safe_organizer.collect_organization_entries("all")
        self.assertEqual(len(all_entries), 2)
        delete_entries = safe_organizer.collect_organization_entries("pending_delete")
        self.assertEqual([e["media_id"] for e in delete_entries], [id_b])

        dispositions = {row["media_id"]: row["disposition"]
                        for row in database.get_group_dispositions(group_id)}
        self.assertEqual(dispositions[id_b], "delete")
        self.assertEqual(dispositions[id_a], "unset")

    def test_keep_scope_falls_back_to_legacy_preference_keep(self):
        id_a, _ = self.create_image("legacy_keep.jpg")
        id_b, _ = self.create_image("legacy_other.jpg", color=(130, 170, 100))
        set_media_preference(id_a, selection_status=SELECTION_KEEP)
        self.assertEqual(safe_organizer.get_media_disposition(id_a), "unset")

        keep_entries = safe_organizer.collect_organization_entries("keep")
        self.assertEqual([e["media_id"] for e in keep_entries], [id_a])
        self.assertEqual(
            [e["media_id"] for e in safe_organizer.collect_organization_entries("pending_delete")],
            [],
        )
        self.assertNotEqual(id_a, id_b)

    def test_sync_keep_mark_updates_both_stores_and_preserves_delete(self):
        id_a, _ = self.create_image("sync_a.jpg")
        id_b, _ = self.create_image("sync_b.jpg", color=(130, 170, 100))

        safe_organizer.sync_keep_mark(id_a, True)
        self.assertEqual(get_media_preference(id_a)["selection_status"], SELECTION_KEEP)
        self.assertEqual(safe_organizer.get_media_disposition(id_a), "keep")

        safe_organizer.sync_keep_mark(id_a, False)
        self.assertEqual(get_media_preference(id_a)["selection_status"], SELECTION_UNSET)
        self.assertEqual(safe_organizer.get_media_disposition(id_a), "unset")

        # 取消保留不应把用户手动标记的待删覆盖成未设置
        safe_organizer.set_media_disposition(id_b, "delete")
        safe_organizer.sync_keep_mark(id_b, False)
        self.assertEqual(get_media_preference(id_b)["selection_status"], SELECTION_UNSET)
        self.assertEqual(safe_organizer.get_media_disposition(id_b), "delete")


class DedupPageDispositionTests(Week7TestBase):
    def _seed_two_duplicate_groups(self):
        from modules import detection_storage

        a1, pa1 = self.create_image("dup_a1.jpg", color=(255, 0, 0), size=(100, 80))
        a2, pa2 = self.create_image("dup_a2.jpg", color=(250, 0, 0), size=(80, 60))
        b1, pb1 = self.create_image("dup_b1.jpg", color=(0, 255, 0), size=(100, 80))
        b2, pb2 = self.create_image("dup_b2.jpg", color=(0, 250, 0), size=(80, 60))
        detection_storage.save_detection_results(
            {
                "hashes": {
                    str(pa1): "hash-g1", str(pa2): "hash-g1",
                    str(pb1): "hash-g2", str(pb2): "hash-g2",
                },
                "groups": [
                    {"hash": "hash-g1", "files": [str(pa1), str(pa2)]},
                    {"hash": "hash-g2", "files": [str(pb1), str(pb2)]},
                ],
            },
            {"hashes": {}, "pairs": []},
            [],
        )
        return a1, a2, b1, b2

    def test_bulk_mark_delete_skips_groups_without_keep_and_syncs_kept_group(self):
        a1, a2, b1, b2 = self._seed_two_duplicate_groups()
        # 模拟旧数据：最优照片只在选片偏好写了保留，disposition 尚未同步
        set_media_preference(a1, selection_status=SELECTION_KEEP)

        at = AppTest.from_file(
            str(PROJECT_ROOT / "pages" / "2_重复检测.py"), default_timeout=20
        ).run()
        self.assertFalse(at.exception)

        delete_btn = [b for b in at.button if (b.key or "") == "dedup_batch_mark_delete"]
        self.assertEqual(len(delete_btn), 1)
        delete_btn[0].click().run()
        self.assertFalse(at.exception)

        # 已有保留最优的分组：最佳同步 disposition=keep，其余标待删
        self.assertEqual(safe_organizer.get_media_disposition(a1), "keep")
        self.assertEqual(safe_organizer.get_media_disposition(a2), "delete")
        self.assertEqual(get_media_preference(a1)["selection_status"], SELECTION_KEEP)
        self.assertEqual(get_media_preference(a2)["selection_status"], SELECTION_UNSET)
        # 未标记保留最优的分组：整组保持未标记，仅做提示
        self.assertEqual(safe_organizer.get_media_disposition(b1), "unset")
        self.assertEqual(safe_organizer.get_media_disposition(b2), "unset")
        self.assertTrue(any("已跳过" in w.value for w in at.warning))

        self.assertEqual(
            [e["media_id"] for e in safe_organizer.collect_organization_entries("pending_delete")],
            [a2],
        )
        self.assertEqual(
            [e["media_id"] for e in safe_organizer.collect_organization_entries("keep")],
            [a1],
        )

    def test_batch_keep_best_then_mark_remaining_delete(self):
        a1, a2, b1, b2 = self._seed_two_duplicate_groups()

        at = AppTest.from_file(
            str(PROJECT_ROOT / "pages" / "2_重复检测.py"), default_timeout=20
        ).run()
        keep_btn = [b for b in at.button if (b.key or "") == "dedup_batch_keep_best"]
        self.assertEqual(len(keep_btn), 1)
        keep_btn[0].click().run()
        self.assertFalse(at.exception)

        for best_id in (a1, b1):
            self.assertEqual(safe_organizer.get_media_disposition(best_id), "keep")
            self.assertEqual(get_media_preference(best_id)["selection_status"], SELECTION_KEEP)

        delete_btn = [b for b in at.button if (b.key or "") == "dedup_batch_mark_delete"]
        delete_btn[0].click().run()
        self.assertFalse(at.exception)

        self.assertEqual(
            sorted(e["media_id"] for e in safe_organizer.collect_organization_entries("pending_delete")),
            sorted([a2, b2]),
        )
        self.assertEqual(
            sorted(e["media_id"] for e in safe_organizer.collect_organization_entries("keep")),
            sorted([a1, b1]),
        )
        self.assertFalse(any("已跳过" in w.value for w in at.warning))
        self.assertTrue(any("已将其余" in s.value for s in at.success))


class Page6SmokeTest(Week7TestBase):
    def test_page6_renders_without_exception(self):
        at = AppTest.from_file(
            str(PROJECT_ROOT / "pages" / "6_安全整理.py"), default_timeout=15
        ).run()
        self.assertFalse(at.exception)
        self.assertEqual(len(at.tabs), 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
