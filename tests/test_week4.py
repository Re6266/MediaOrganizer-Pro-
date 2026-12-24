import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest import mock
import sys

import cv2
import numpy as np
from PIL import Image
from streamlit.testing.v1 import AppTest

import database
from modules import media_library
from modules.detection_storage import ensure_detection_tables, save_detection_results
from modules.duplicate_detector import find_duplicate_files
from modules.similarity_detector import find_similar_images
from modules.similarity_group import group_similar_images

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestMediaLibrary(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_path = database.DATABASE_PATH
        database.DATABASE_PATH = Path(self.temp.name) / "week4.db"
        database.init_database()
        with closing(database.get_connection()) as conn, conn:
            conn.executemany(
                "INSERT INTO media(file_path,file_name,file_type,file_size,capture_time) VALUES (?, ?, ?, ?, ?)",
                [("C:/photos/a.jpg", "a.jpg", "image", 10, "2026-11-01 10:00:00"),
                 ("C:/photos/b.jpg", "b.jpg", "image", 20, "2026-11-02 10:00:00"),
                 ("C:/videos/c.mp4", "c.mp4", "video", 30, "2026-11-03 10:00:00")],
            )

    def tearDown(self):
        database.DATABASE_PATH = self.old_path
        self.temp.cleanup()

    def test_filters_media_by_name_type_and_folder(self):
        self.assertEqual([item["file_name"] for item in media_library.list_media("a")], ["a.jpg"])
        self.assertEqual(len(media_library.list_media(file_type="image")), 2)
        self.assertEqual([item["file_name"] for item in media_library.list_media(folder="videos")], ["c.mp4"])

    def test_create_add_and_remove_manual_group(self):
        group_id = media_library.create_manual_group("旅行", [1, 2])
        self.assertEqual(len(media_library.list_manual_groups()[0]["members"]), 2)
        self.assertEqual(media_library.add_group_members(group_id, [3]), 1)
        self.assertEqual(media_library.remove_group_member(group_id, 2), 1)
        self.assertEqual({item["id"] for item in media_library.list_manual_groups()[0]["members"]}, {1, 3})

    def test_rejects_invalid_group_input(self):
        with self.assertRaises(ValueError):
            media_library.create_manual_group("", [1, 2])
        with self.assertRaises(ValueError):
            media_library.create_manual_group("只有一张", [1])

    def test_reads_saved_detection_candidates(self):
        ensure_detection_tables()
        with closing(database.get_connection()) as conn, conn:
            group_id = conn.execute("INSERT INTO similarity_groups DEFAULT VALUES").lastrowid
            conn.executemany(
                "INSERT INTO similarity_group_items(group_id, media_id, phash) VALUES (?, ?, ?)",
                [(group_id, 1, "aa"), (group_id, 2, "bb")],
            )
        groups = media_library.list_detected_groups()
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["kind"], "视觉相似")
        self.assertEqual({item["id"] for item in groups[0]["members"]}, {1, 2})

    def test_picker_helpers_filter_by_keyword_folder_and_exclusion(self):
        media = media_library.list_media()
        # 关键词不区分大小写，只匹配文件名
        self.assertEqual(
            [item["file_name"] for item in media_library.filter_picker_media(media, query="A.")],
            ["a.jpg"],
        )
        # 按所在文件夹名筛选，保持 list_media 的时间倒序
        self.assertEqual(
            [item["file_name"] for item in media_library.filter_picker_media(media, folder="photos")],
            ["b.jpg", "a.jpg"],
        )
        self.assertEqual(
            [item["file_name"] for item in media_library.filter_picker_media(media, folder="videos")],
            ["c.mp4"],
        )
        # 排除已选/组内成员
        self.assertEqual(
            [item["id"] for item in media_library.filter_picker_media(media, exclude_ids=[1, 3])],
            [2],
        )
        self.assertEqual(media_library.filter_picker_media(media, query="不存在"), [])
        self.assertEqual(media_library.media_folder_name("D:\\albums\\trip\\a.jpg"), "trip")
        self.assertEqual(media_library.media_folder_name("a.jpg"), "（根目录）")

    def test_picker_keyword_matches_folder_name_and_multiple_terms(self):
        media = media_library.list_media()
        # 文件夹名同样参与关键词匹配（如搜「photos」命中该目录下照片）
        self.assertEqual(
            [item["file_name"] for item in media_library.filter_picker_media(media, query="photos")],
            ["b.jpg", "a.jpg"],
        )
        self.assertEqual(
            [item["file_name"] for item in media_library.filter_picker_media(media, query="PHOTOS B")],
            ["b.jpg"],
        )
        # 空格分词后各词需同时命中（可一词命中文件夹、一词命中文件名）
        self.assertEqual(
            [item["file_name"] for item in media_library.filter_picker_media(media, query="videos c.mp4")],
            ["c.mp4"],
        )
        self.assertEqual(media_library.filter_picker_media(media, query="photos 不存在"), [])
        # 全角/连续空格按空白切分，不产生空词
        self.assertEqual(len(media_library.filter_picker_media(media, query="   ")), 3)

    def test_picker_helpers_format_capture_time_and_paginate(self):
        self.assertEqual(media_library.format_capture_time("2026-11-01 10:00:00"), "11-01 10:00")
        self.assertEqual(media_library.format_capture_time("2026-10-02T10:12:08"), "10-02 10:12")
        self.assertEqual(media_library.format_capture_time("2026-10-02"), "10-02")
        self.assertEqual(media_library.format_capture_time(None), "")
        self.assertEqual(media_library.format_capture_time("未知时间"), "")

        items = [{"id": index} for index in range(1, 26)]
        page_items, page, page_count = media_library.page_picker_media(items, 1, 12)
        self.assertEqual(([item["id"] for item in page_items], page, page_count), (list(range(1, 13)), 1, 3))
        page_items, page, page_count = media_library.page_picker_media(items, 3, 12)
        self.assertEqual(([item["id"] for item in page_items], page, page_count), ([25], 3, 3))
        page_items, page, _ = media_library.page_picker_media(items, 99, 24)
        self.assertEqual(([item["id"] for item in page_items], page), ([25], 2))
        self.assertEqual(media_library.page_picker_media([], 5, 12), ([], 1, 1))

    def _write_image(self, name, pixels):
        path = Path(self.temp.name) / name
        cv2.imwrite(str(path), pixels)
        return path

    def test_detection_pipeline_saves_candidates(self):
        base = np.full((48, 48, 3), (10, 120, 200), dtype=np.uint8)
        first = self._write_image("dup_a.jpg", base)
        second = self._write_image("dup_b.jpg", base)
        shifted = base.copy()
        shifted[12:36, 12:36] = (200, 60, 10)
        variant = self._write_image("variant.jpg", shifted)

        with closing(database.get_connection()) as conn, conn:
            conn.executemany(
                "INSERT INTO media(file_path,file_name,file_type,file_size) VALUES (?, ?, ?, ?)",
                [(str(first), first.name, "image", 100),
                 (str(second), second.name, "image", 100),
                 (str(variant), variant.name, "image", 100)],
            )

        paths = [str(first), str(second), str(variant)]
        duplicate_result = find_duplicate_files(paths)
        similarity_result = find_similar_images(paths, threshold=15)
        similar_groups = group_similar_images(similarity_result["pairs"])
        summary = save_detection_results(duplicate_result, similarity_result, similar_groups)

        self.assertEqual(summary["duplicate_groups"], 1)
        self.assertEqual(summary["duplicate_files"], 2)
        duplicate_groups = [
            group for group in media_library.list_detected_groups() if group["kind"] == "完全重复"
        ]
        self.assertEqual(len(duplicate_groups), 1)
        self.assertEqual(
            {member["file_name"] for member in duplicate_groups[0]["members"]},
            {"dup_a.jpg", "dup_b.jpg"},
        )


class PhotoPickerAppTests(unittest.TestCase):
    """第 3 页照片选择器弹窗的 AppTest 流程：打开、勾选、确认回填、创建、组内添加、取消不覆盖。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.old_path = database.DATABASE_PATH
        database.DATABASE_PATH = self.root / "picker.db"
        database.init_database()
        album = self.root / "album"
        album.mkdir()
        self.media_ids = []
        for name, color in (
            ("sunrise.jpg", (220, 120, 60)),
            ("beach.jpg", (60, 160, 220)),
            ("night.jpg", (30, 30, 70)),
        ):
            path = album / name
            Image.new("RGB", (64, 48), color).save(path)
            self.media_ids.append(
                database.insert_media(
                    {
                        "file_path": str(path.resolve()),
                        "file_name": name,
                        "file_type": "image",
                        "file_size": path.stat().st_size,
                        "width": 64,
                        "height": 48,
                        "capture_time": None,
                        "is_generated": False,
                    }
                )
            )

    def tearDown(self):
        database.DATABASE_PATH = self.old_path
        self.temp.cleanup()

    def _open_group_view(self):
        at = AppTest.from_file(
            str(PROJECT_ROOT / "pages" / "3_媒体浏览与照片组.py"), default_timeout=20
        ).run()
        self.assertFalse(at.exception)
        at.radio(key="p3_view").set_value("照片组").run()
        self.assertFalse(at.exception)
        return at

    def test_picker_flow_creates_group_and_adds_member(self):
        first, second, third = self.media_ids
        at = self._open_group_view()

        # 1. 打开选择器：3 张候选缩略图卡片，未选时确认按钮禁用
        at.button(key="p3_open_create_picker").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["p3_picker_target"], "create")
        toggle_keys = {b.key for b in at.button if (b.key or "").startswith("p3_pick_toggle_")}
        self.assertEqual(toggle_keys, {f"p3_pick_toggle_{mid}" for mid in self.media_ids})
        confirm = [b for b in at.button if b.key == "p3_picker_confirm"][0]
        self.assertTrue(confirm.disabled)

        # 2. 勾选两张后确认回填
        at.button(key=f"p3_pick_toggle_{first}").click().run()
        at.button(key=f"p3_pick_toggle_{second}").click().run()
        self.assertEqual(at.session_state["p3_picker_working"], [first, second])
        confirm = [b for b in at.button if b.key == "p3_picker_confirm"][0]
        self.assertFalse(confirm.disabled)
        self.assertEqual(confirm.label, "确认选择（2）")
        confirm.click().run()
        self.assertFalse(at.exception)
        self.assertIsNone(at.session_state["p3_picker_target"])
        self.assertEqual(at.session_state["p3_create_selected"], [first, second])
        self.assertFalse([b for b in at.button if b.key == "p3_create_group_submit"][0].disabled)

        # 3. 填写名称创建照片组
        at.text_input(key="p3_new_group_name").set_value("旅行精选").run()
        at.button(key="p3_create_group_submit").click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any("已创建照片组" in s.value for s in at.success))
        groups = media_library.list_manual_groups()
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["group_name"], "旅行精选")
        self.assertEqual({item["id"] for item in groups[0]["members"]}, {first, second})
        self.assertEqual(at.session_state["p3_create_selected"], [])

        # 4. 打开照片组，用同一选择器添加剩余照片（组内成员自动隐藏）
        gid = groups[0]["group_id"]
        at.button(key=f"open_p3_album_manual__{gid}").click().run()
        at.button(key=f"p3_add_pick_{gid}").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["p3_picker_target"], f"add:{gid}")
        add_toggles = {b.key for b in at.button if (b.key or "").startswith("p3_pick_toggle_")}
        self.assertEqual(add_toggles, {f"p3_pick_toggle_{third}"})
        at.button(key=f"p3_pick_toggle_{third}").click().run()
        at.button(key="p3_picker_confirm").click().run()
        self.assertEqual(at.session_state[f"p3_add_selected_{gid}"], [third])
        at.button(key=f"add_button_{gid}").click().run()
        self.assertFalse(at.exception)
        members = media_library.list_manual_groups()[0]["members"]
        self.assertEqual({item["id"] for item in members}, {first, second, third})

    def test_picker_cancel_keeps_previous_selection(self):
        first, second, _ = self.media_ids
        at = self._open_group_view()
        at.button(key="p3_open_create_picker").click().run()
        at.button(key=f"p3_pick_toggle_{first}").click().run()
        at.button(key=f"p3_pick_toggle_{second}").click().run()
        at.button(key="p3_picker_confirm").click().run()
        self.assertEqual(at.session_state["p3_create_selected"], [first, second])

        # 再次打开后随意改动并取消，草稿不应覆盖已回填结果
        at.button(key="p3_open_create_picker").click().run()
        at.button(key=f"p3_pick_toggle_{first}").click().run()
        self.assertEqual(at.session_state["p3_picker_working"], [second])
        at.button(key="p3_picker_cancel").click().run()
        self.assertFalse(at.exception)
        self.assertIsNone(at.session_state["p3_picker_target"])
        self.assertEqual(at.session_state["p3_create_selected"], [first, second])


class PhotoPickerPagingAppTests(unittest.TestCase):
    """选择器分页、每页数量、批量选择与底栏已选缩略图移除的 AppTest 流程。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.old_path = database.DATABASE_PATH
        database.DATABASE_PATH = self.root / "picker_paging.db"
        database.init_database()
        album = self.root / "trip"
        album.mkdir()
        for index in range(1, 26):
            name = f"photo_{index:02d}.jpg"
            path = album / name
            Image.new("RGB", (32, 24), ((index * 9) % 255, (index * 17) % 255, 120)).save(path)
            database.insert_media(
                {
                    "file_path": str(path.resolve()),
                    "file_name": name,
                    "file_type": "image",
                    "file_size": path.stat().st_size,
                    "width": 32,
                    "height": 24,
                    "capture_time": f"2026-12-{index:02d} 10:{index:02d}:00",
                    "is_generated": False,
                }
            )

    def tearDown(self):
        database.DATABASE_PATH = self.old_path
        self.temp.cleanup()

    def _open_picker(self):
        at = AppTest.from_file(
            str(PROJECT_ROOT / "pages" / "3_媒体浏览与照片组.py"), default_timeout=30
        ).run()
        self.assertFalse(at.exception)
        at.radio(key="p3_view").set_value("照片组").run()
        at.button(key="p3_open_create_picker").click().run()
        self.assertFalse(at.exception)
        return at

    def _toggle_keys(self, at):
        return [b.key for b in at.button if (b.key or "").startswith("p3_pick_toggle_")]

    def test_picker_paging_and_page_size_switch(self):
        at = self._open_picker()
        ordered = [int(item["id"]) for item in media_library.list_media()]
        # 4 列布局的按钮树顺序按列分组，这里聚合比较本页成员
        self.assertEqual(
            set(self._toggle_keys(at)), {f"p3_pick_toggle_{mid}" for mid in ordered[:12]}
        )
        self.assertEqual(at.session_state["p3_picker_page"], 1)
        self.assertTrue([b for b in at.button if b.key == "p3_picker_prev_page"][0].disabled)
        self.assertFalse([b for b in at.button if b.key == "p3_picker_next_page"][0].disabled)

        # 下一页展示第 13-24 张，上一页按钮可用
        at.button(key="p3_picker_next_page").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["p3_picker_page"], 2)
        self.assertEqual(
            set(self._toggle_keys(at)), {f"p3_pick_toggle_{mid}" for mid in ordered[12:24]}
        )
        self.assertFalse([b for b in at.button if b.key == "p3_picker_prev_page"][0].disabled)

        # 最后一页只有 1 张，下一页按钮禁用
        at.button(key="p3_picker_next_page").click().run()
        self.assertEqual(at.session_state["p3_picker_page"], 3)
        self.assertEqual(set(self._toggle_keys(at)), {f"p3_pick_toggle_{ordered[24]}"})
        self.assertTrue([b for b in at.button if b.key == "p3_picker_next_page"][0].disabled)

        # 切换每页 24 张后回到第 1 页，共 24 张卡片
        at.selectbox(key="p3_picker_page_size").set_value(24).run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["p3_picker_page"], 1)
        self.assertEqual(len(self._toggle_keys(at)), 24)

    def test_picker_batch_actions_and_selected_chip_removal(self):
        at = self._open_picker()
        ordered = [int(item["id"]) for item in media_library.list_media()]

        # 本页全选：加入第 1 页 12 张；再取消本页：全部移除
        at.button(key="p3_picker_select_page").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["p3_picker_working"], ordered[:12])
        # 底栏已选缩略图条为已选照片提供 × 移除按钮
        unpick_keys = {b.key for b in at.button if (b.key or "").startswith("p3_picker_unpick_")}
        self.assertEqual(unpick_keys, {f"p3_picker_unpick_{mid}" for mid in ordered[:12]})
        at.button(key=f"p3_picker_unpick_{ordered[0]}").click().run()
        self.assertEqual(at.session_state["p3_picker_working"], ordered[1:12])
        at.button(key="p3_picker_unselect_page").click().run()
        self.assertEqual(at.session_state["p3_picker_working"], [])

        # 全选筛选结果：筛选出 25 张全部加入，并保持顺序
        at.button(key="p3_picker_select_filtered").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["p3_picker_working"], ordered)
        confirm = [b for b in at.button if b.key == "p3_picker_confirm"][0]
        self.assertEqual(confirm.label, "确认选择（25）")
        self.assertTrue([b for b in at.button if b.key == "p3_picker_select_filtered"][0].disabled)


class PhotoGroupBatchDeleteTests(unittest.TestCase):
    """照片组批量解散 / 批量移入回收站：数据层行为与页面 AppTest 流程。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.old_path = database.DATABASE_PATH
        database.DATABASE_PATH = self.root / "batch.db"
        database.init_database()
        album = self.root / "album"
        album.mkdir()
        self.media_ids = []
        for name, color in (
            ("a.jpg", (200, 80, 60)),
            ("b.jpg", (60, 160, 90)),
            ("c.jpg", (60, 90, 200)),
            ("d.jpg", (190, 140, 40)),
            ("e.jpg", (140, 60, 180)),
        ):
            path = album / name
            Image.new("RGB", (48, 36), color).save(path)
            self.media_ids.append(
                database.insert_media(
                    {
                        "file_path": str(path.resolve()),
                        "file_name": name,
                        "file_type": "image",
                        "file_size": path.stat().st_size,
                        "width": 48,
                        "height": 36,
                        "capture_time": None,
                        "is_generated": False,
                    }
                )
            )

    def tearDown(self):
        database.DATABASE_PATH = self.old_path
        self.temp.cleanup()

    def _make_groups(self):
        a, b, c, d, e = self.media_ids
        g1 = media_library.create_manual_group("同名组", [a, b])
        g2 = media_library.create_manual_group("同名组", [b, c])
        g3 = media_library.create_manual_group("含来源组", [d, e])
        return g1, g2, g3

    def _mark_as_source(self, group_id, media_id):
        with closing(database.get_connection()) as conn, conn:
            comp_id = conn.execute(
                "INSERT INTO ai_compositions(group_id, mode) VALUES (?, 'fusion')",
                (group_id,),
            ).lastrowid
            conn.execute(
                "INSERT INTO composition_sources(composition_id, media_id, feature_type) "
                "VALUES (?, ?, 'face')",
                (comp_id, media_id),
            )

    def _fake_send2trash(self, moved):
        """注入 send2trash 假模块：记录并删除文件，避免测试依赖本机回收站。"""
        def fake_trash(path):
            moved.append(Path(path).name)
            Path(path).unlink()

        module = mock.Mock()
        module.send2trash = fake_trash
        return mock.patch.dict(sys.modules, {"send2trash": module})

    def test_batch_dissolve_keeps_media_and_files(self):
        g1, g2, g3 = self._make_groups()
        self.assertEqual(media_library.batch_dissolve_groups([g1, g2, 99999]), 2)
        remaining = media_library.list_manual_groups()
        self.assertEqual([g["group_id"] for g in remaining], [g3])
        self.assertEqual(len(media_library.list_media()), 5)
        self.assertTrue(all(path.is_file() for path in (self.root / "album").iterdir()))
        # 已解散的组重复调用不计数
        self.assertEqual(media_library.batch_dissolve_groups([g1, g2]), 0)

    def test_batch_recycle_skips_source_groups_and_handles_shared_photos(self):
        g1, g2, g3 = self._make_groups()
        self._mark_as_source(g3, self.media_ids[3])
        moved = []

        with self._fake_send2trash(moved):
            result = media_library.batch_recycle_groups([g1, g2, g3])
        self.assertEqual(result["recycled"], [g1, g2])
        self.assertEqual([item["group_id"] for item in result["skipped"]], [g3])
        self.assertEqual(result["failures"], [])
        self.assertEqual(sorted(moved), ["a.jpg", "b.jpg", "c.jpg"])
        remaining = media_library.list_manual_groups()
        self.assertEqual([g["group_id"] for g in remaining], [g3])
        self.assertEqual(
            {member["file_name"] for member in remaining[0]["members"]}, {"d.jpg", "e.jpg"}
        )
        self.assertEqual(
            {item["file_name"] for item in media_library.list_media()}, {"d.jpg", "e.jpg"}
        )

        # 空组（0 张成员）批量回收时只解散，不触发文件回收
        _, _, _, d, e = self.media_ids
        empty = media_library.create_manual_group("空组", [d, e])
        media_library.remove_group_member(empty, d)
        media_library.remove_group_member(empty, e)
        with self._fake_send2trash(moved):
            empty_result = media_library.batch_recycle_groups([empty])
        self.assertEqual(empty_result["dissolved"], [empty])
        self.assertEqual(empty_result["recycled"], [])
        self.assertNotIn(empty, [g["group_id"] for g in media_library.list_manual_groups()])

    def _open_group_view(self):
        at = AppTest.from_file(
            str(PROJECT_ROOT / "pages" / "3_媒体浏览与照片组.py"), default_timeout=30
        ).run()
        self.assertFalse(at.exception)
        at.radio(key="p3_view").set_value("照片组").run()
        self.assertFalse(at.exception)
        return at

    def test_batch_mode_toolbar_and_dissolve_flow(self):
        a, b, c, _, _ = self.media_ids
        g1 = media_library.create_manual_group("同名组", [a, b])
        g2 = media_library.create_manual_group("同名组", [b, c])
        g3 = media_library.create_manual_group("保留组", [a, c])
        at = self._open_group_view()

        # 默认非批量模式：显示批量管理入口，卡片仍是打开照片组
        self.assertFalse([btn for btn in at.button if (btn.key or "").startswith("p3_batch_pick_")])
        self.assertTrue([btn for btn in at.button if btn.key == "p3_batch_toggle_mode"])
        at.button(key="p3_batch_toggle_mode").click().run()
        self.assertFalse(at.exception)
        self.assertTrue(at.session_state["p3_batch_mode"])
        pick_keys = {btn.key for btn in at.button if (btn.key or "").startswith("p3_batch_pick_")}
        self.assertEqual(pick_keys, {f"p3_batch_pick_manual__{gid}" for gid in (g1, g2, g3)})
        self.assertTrue([btn for btn in at.button if btn.key == "p3_batch_delete"][0].disabled)

        # 勾选两组 → 计数与删除按钮更新
        at.button(key=f"p3_batch_pick_manual__{g1}").click().run()
        at.button(key=f"p3_batch_pick_manual__{g2}").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(set(at.session_state["p3_batch_selected_manual"]), {g1, g2})
        self.assertEqual(
            [btn for btn in at.button if btn.key == "p3_batch_delete"][0].label,
            "批量删除所选（2）",
        )
        self.assertEqual(
            [btn for btn in at.button if btn.key == "p3_batch_select_page"][0].label, "全选本页"
        )
        # 全选本页 → 变为取消本页 → 再次点击清空本页选择
        at.button(key="p3_batch_select_page").click().run()
        self.assertEqual(set(at.session_state["p3_batch_selected_manual"]), {g1, g2, g3})
        self.assertEqual(
            [btn for btn in at.button if btn.key == "p3_batch_select_page"][0].label, "取消本页"
        )
        at.button(key="p3_batch_select_page").click().run()
        self.assertEqual(at.session_state["p3_batch_selected_manual"], [])

        # 全选筛选结果
        at.button(key="p3_batch_select_filtered").click().run()
        self.assertEqual(set(at.session_state["p3_batch_selected_manual"]), {g1, g2, g3})
        at.button(key="p3_batch_clear").click().run()
        self.assertEqual(at.session_state["p3_batch_selected_manual"], [])

        # 勾选两组 → 打开弹窗 → 默认仅解散 → 确认
        at.button(key=f"p3_batch_pick_manual__{g1}").click().run()
        at.button(key=f"p3_batch_pick_manual__{g2}").click().run()
        at.button(key="p3_batch_delete").click().run()
        self.assertFalse(at.exception)
        self.assertTrue(at.session_state["p3_show_batch_delete"])
        self.assertEqual(sorted(at.session_state["p3_batch_delete_ids"]), sorted([g1, g2]))
        confirm = [btn for btn in at.button if btn.key == "p3_batch_confirm_dissolve"][0]
        self.assertEqual(confirm.label, "确认解散（2 组）")
        confirm.click().run()
        self.assertFalse(at.exception)
        self.assertFalse(at.session_state["p3_show_batch_delete"])
        self.assertEqual(at.session_state["p3_batch_selected_manual"], [])
        self.assertEqual(
            [g["group_id"] for g in media_library.list_manual_groups()], [g3]
        )
        self.assertEqual(len(media_library.list_media()), 5)
        self.assertTrue(any("已解散 2 个照片组" in item.value for item in at.success))

        # 退出批量管理后卡片恢复「打开照片组」
        at.button(key="p3_batch_exit").click().run()
        self.assertFalse(at.exception)
        self.assertFalse(at.session_state["p3_batch_mode"])
        self.assertTrue(
            any((btn.key or "").startswith("open_p3_album_manual_") for btn in at.button)
        )

    def test_batch_recycle_dialog_blocks_source_group_and_recycles_others(self):
        a, b, c, d, e = self.media_ids
        g1 = media_library.create_manual_group("普通组", [a, b])
        g2 = media_library.create_manual_group("来源组", [d, e])
        self._mark_as_source(g2, d)
        at = self._open_group_view()
        at.button(key="p3_batch_toggle_mode").click().run()
        at.button(key=f"p3_batch_pick_manual__{g1}").click().run()
        at.button(key=f"p3_batch_pick_manual__{g2}").click().run()
        at.button(key="p3_batch_delete").click().run()
        self.assertFalse(at.exception)

        # 切到「删除照片组及本地照片」：含来源照片的组阻止整批操作
        at.radio(key="p3_batch_delete_mode").set_value("删除照片组及本地照片").run()
        self.assertFalse(at.exception)
        recycle_btn = [btn for btn in at.button if btn.key == "p3_batch_confirm_recycle"][0]
        self.assertTrue(recycle_btn.disabled)
        self.assertTrue(any("含已用于 AI 合成的来源照片" in item.value for item in at.warning))

        # 取消勾选来源组后，仅剩普通组可回收
        at.button(key="p3_batch_cancel").click().run()
        self.assertFalse(at.exception)
        at.button(key=f"p3_batch_pick_manual__{g2}").click().run()
        at.button(key="p3_batch_delete").click().run()
        at.radio(key="p3_batch_delete_mode").set_value("删除照片组及本地照片").run()
        recycle_btn = [btn for btn in at.button if btn.key == "p3_batch_confirm_recycle"][0]
        self.assertTrue(recycle_btn.disabled)  # 尚未勾选确认框
        at.checkbox(key="p3_batch_confirm_check").check().run()
        recycle_btn = [btn for btn in at.button if btn.key == "p3_batch_confirm_recycle"][0]
        self.assertFalse(recycle_btn.disabled)

        moved = []

        with self._fake_send2trash(moved):
            recycle_btn.click().run()
        self.assertFalse(at.exception)
        self.assertEqual(sorted(moved), ["a.jpg", "b.jpg"])
        self.assertEqual(
            [g["group_id"] for g in media_library.list_manual_groups()], [g2]
        )
        self.assertFalse(at.session_state["p3_show_batch_delete"])
        self.assertTrue(any("移入系统回收站" in item.value for item in at.success))


if __name__ == "__main__":
    unittest.main()
