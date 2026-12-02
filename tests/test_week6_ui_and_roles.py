"""第 6 周回归测试：角色推荐过滤/人工指定、控件状态同步与损坏图片容错。"""

from contextlib import closing
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from streamlit.testing.v1 import AppTest

PROJECT_ROOT = Path(__file__).resolve().parent.parent

import database
from modules import composition_manager
from modules.quality_scorer import build_selection_view, score_group_photos
from modules.user_preferences import (
    SELECTION_IGNORE,
    SELECTION_KEEP,
    SELECTION_UNSET,
    get_media_preference,
    set_media_preference,
    set_selection_status,
)


def _png_bytes(color, size=(120, 90)):
    arr = np.full((size[1], size[0], 3), color, dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, "RGB").save(buf, format="PNG")
    return buf.getvalue()


class RoleRecommendationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "roles.db"
        self.db_patch = patch.object(database, "DATABASE_PATH", self.db_path)
        self.db_patch.start()
        database.init_database()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    def _add_photo(self, name, width, height, seed):
        path = self.root / name
        rng = np.random.default_rng(seed)
        pixels = rng.integers(30, 225, (height, width, 3), dtype=np.uint8)
        Image.fromarray(pixels, "RGB").save(path)
        mid = database.insert_media(
            {
                "file_path": str(path),
                "file_name": name,
                "file_type": "image",
                "file_size": path.stat().st_size,
                "width": width,
                "height": height,
                "is_generated": False,
            }
        )
        return {"id": mid, "file_path": str(path), "file_name": name, "file_type": "image"}

    def test_all_ignored_returns_empty_role_candidates(self):
        p1 = self._add_photo("a.png", 1200, 900, 1)
        p2 = self._add_photo("b.png", 800, 600, 2)
        set_selection_status(p1["id"], SELECTION_IGNORE)
        set_selection_status(p2["id"], SELECTION_IGNORE)

        view = build_selection_view([p1, p2], include_roles=True, detect_faces=lambda g: [])
        rec = view["role_recommendations"]
        self.assertEqual(rec["photos"], [])
        self.assertIsNone(rec["best"]["base"])
        self.assertIsNone(rec["best"]["face"])
        self.assertIsNone(rec["best"]["background"])
        self.assertEqual(rec["excluded_ignored_count"], 2)
        self.assertTrue(any("全部设为「忽略」" in n for n in rec["notes"]))

    def test_partial_ignore_excludes_ignored_photo_from_auto_roles(self):
        high_res = self._add_photo("high.png", 1600, 1200, 3)
        smaller = self._add_photo("small.png", 640, 480, 4)
        set_selection_status(high_res["id"], SELECTION_IGNORE)

        view = build_selection_view([high_res, smaller], include_roles=True, detect_faces=lambda g: [])
        rec = view["role_recommendations"]
        self.assertEqual([p["file_name"] for p in rec["photos"]], ["small.png"])
        self.assertEqual(rec["best"]["base"]["file_name"], "small.png")
        self.assertEqual(rec["best"]["background"]["file_name"], "small.png")
        self.assertEqual(rec["excluded_ignored_count"], 1)

    def test_manual_preferred_role_overrides_and_distinguishes_from_auto(self):
        high_res = self._add_photo("high.png", 1600, 1200, 5)
        user_pick = self._add_photo("pick.png", 720, 540, 6)
        set_media_preference(user_pick["id"], preferred_role="base")

        view = build_selection_view([high_res, user_pick], include_roles=True, detect_faces=lambda g: [])
        rec = view["role_recommendations"]
        self.assertEqual(rec["best"]["base"]["file_name"], "pick.png")
        self.assertEqual(rec["auto_best"]["base"]["file_name"], "high.png")
        self.assertEqual(rec["role_sources"]["base"], "manual")
        self.assertEqual(rec["role_sources"]["background"], "auto")

    def test_unavailable_manual_role_reports_warning_without_silent_fallback(self):
        good = self._add_photo("good.png", 1200, 900, 7)
        broken_pick = self._add_photo("broken_pick.png", 800, 600, 8)
        ignored_pick = self._add_photo("ignored_pick.png", 800, 600, 9)

        Path(broken_pick["file_path"]).write_bytes(b"corrupt")
        set_media_preference(broken_pick["id"], preferred_role="base")
        set_media_preference(ignored_pick["id"], selection_status=SELECTION_IGNORE, preferred_role="background")

        view = build_selection_view(
            [good, broken_pick, ignored_pick],
            include_roles=True,
            detect_faces=lambda g: [],
        )
        rec = view["role_recommendations"]
        # 不得静默替换成 good.png
        self.assertIsNone(rec["best"]["base"])
        self.assertIsNone(rec["best"]["background"])
        self.assertEqual(rec["role_sources"]["base"], "manual_unavailable")
        self.assertEqual(rec["role_sources"]["background"], "manual_unavailable")
        # 算法可选参考仍然保留在 auto_best 中供区分展示
        self.assertEqual(rec["auto_best"]["base"]["file_name"], "good.png")
        self.assertEqual(len(rec["warnings"]), 2)
        self.assertTrue(any("未静默替换" in w for w in rec["warnings"]))


class Week6PageAppTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "ui.db"
        self.gen_dir = self.root / "generated"
        self.gen_dir.mkdir(parents=True, exist_ok=True)
        self.db_patch = patch.object(database, "DATABASE_PATH", self.db_path)
        self.gen_patch = patch.object(composition_manager, "GENERATED_DIR", self.gen_dir)
        self.db_patch.start()
        self.gen_patch.start()
        database.init_database()

    def tearDown(self):
        self.gen_patch.stop()
        self.db_patch.stop()
        self.temp.cleanup()

    def _create_image_row(self, name, seed=1):
        path = self.root / name
        rng = np.random.default_rng(seed)
        Image.fromarray(rng.integers(30, 220, (160, 160, 3), dtype=np.uint8), "RGB").save(path)
        mid = database.insert_media(
            {
                "file_path": str(path),
                "file_name": name,
                "file_type": "image",
                "file_size": path.stat().st_size,
                "width": 160,
                "height": 160,
                "is_generated": False,
            }
        )
        return mid, path

    def test_reset_preference_syncs_widgets_and_does_not_write_back_on_rerun(self):
        mid, path = self._create_image_row("a.png", seed=10)
        gid = database.create_photo_group("同步测试组", "burst")
        database.add_photo_to_group(gid, mid)
        score_group_photos([{"id": mid, "file_path": str(path), "file_name": "a.png", "file_type": "image"}])

        at = AppTest.from_file(str(PROJECT_ROOT / "pages/5_结果管理与选片.py"), default_timeout=10).run()
        self.assertFalse(at.exception)

        # 1. 在组内把选片状态设为 keep
        group_radio = [r for r in at.radio if (r.key or "").endswith(f"_status_{mid}")][0]
        group_radio.set_value(SELECTION_KEEP).run()
        self.assertFalse(at.exception)
        self.assertEqual(get_media_preference(mid)["selection_status"], SELECTION_KEEP)

        # 同时保存角色与备注
        role_box = [s for s in at.selectbox if (s.key or "").endswith(f"_role_{mid}")][0]
        note_input = [t for t in at.text_input if (t.key or "").endswith(f"_note_{mid}")][0]
        role_box.set_value("face")
        note_input.set_value("清晰正脸")
        save_btns = [b for b in at.button if b.label == "保存偏好设置"]
        save_btns[0].click().run()
        self.assertEqual(get_media_preference(mid)["preferred_role"], "face")
        self.assertEqual(get_media_preference(mid)["preference_note"], "清晰正脸")

        # 2. 点击“重置偏好”
        reset_btns = [b for b in at.button if (b.key or "").endswith(f"_clear_{mid}") and "pref_tab" not in (b.key or "")]
        self.assertTrue(reset_btns)
        reset_btns[0].click().run()
        self.assertFalse(at.exception)
        self.assertEqual(get_media_preference(mid)["selection_status"], SELECTION_UNSET)
        self.assertEqual(get_media_preference(mid)["preferred_role"], "")
        self.assertEqual(get_media_preference(mid)["preference_note"], "")

        # 3. 再次 rerun，验证旧状态绝不写回数据库，且控件保持默认值
        at.run()
        self.assertFalse(at.exception)
        self.assertEqual(get_media_preference(mid)["selection_status"], SELECTION_UNSET)
        new_radio = [r for r in at.radio if (r.key or "").endswith(f"_status_{mid}")][0]
        new_role = [s for s in at.selectbox if (s.key or "").endswith(f"_role_{mid}")][0]
        new_note = [t for t in at.text_input if (t.key or "").endswith(f"_note_{mid}")][0]
        self.assertEqual(new_radio.value, SELECTION_UNSET)
        self.assertEqual(new_role.value, "")
        self.assertEqual(new_note.value, "")

    def test_clear_from_preferences_tab_syncs_group_tab_widgets(self):
        mid, _ = self._create_image_row("b.png", seed=11)
        gid = database.create_photo_group("跨入口测试组", "burst")
        database.add_photo_to_group(gid, mid)

        at = AppTest.from_file(str(PROJECT_ROOT / "pages/5_结果管理与选片.py"), default_timeout=10).run()
        group_radio = [r for r in at.radio if (r.key or "").endswith(f"_status_{mid}")][0]
        group_radio.set_value(SELECTION_KEEP).run()
        self.assertEqual(get_media_preference(mid)["selection_status"], SELECTION_KEEP)

        # 从“个人偏好与保留清单”标签页点击“清除标记”
        tab_clear_btns = [b for b in at.button if (b.key or "") == f"pref_tab_clear_{mid}"]
        self.assertEqual(len(tab_clear_btns), 1)
        tab_clear_btns[0].click().run()
        self.assertFalse(at.exception)
        self.assertEqual(get_media_preference(mid)["selection_status"], SELECTION_UNSET)

        # 再次 rerun 后，Tab 2 的 radio 也同步回未设置，且数据库保持未设置
        at.run()
        self.assertFalse(at.exception)
        self.assertEqual(get_media_preference(mid)["selection_status"], SELECTION_UNSET)
        synced_radio = [r for r in at.radio if (r.key or "").endswith(f"_status_{mid}")][0]
        self.assertEqual(synced_radio.value, SELECTION_UNSET)

    def test_corrupt_original_thumbnail_and_output_do_not_crash_page(self):
        valid_id, valid_path = self._create_image_row("valid.png", seed=20)
        corrupt_id, corrupt_path = self._create_image_row("corrupt.png", seed=21)
        thumb_bad_id, thumb_bad_orig = self._create_image_row("thumb_bad.png", seed=22)

        # 构造缩略图索引表，写入一个损坏的缩略图（原图正常）
        corrupt_thumb = self.root / "bad_thumb.jpg"
        corrupt_thumb.write_bytes(b"corrupted thumbnail bytes")
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS media_thumbnails (
                    media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE,
                    thumbnail_path TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO media_thumbnails(media_id, thumbnail_path) VALUES (?, ?)",
                (thumb_bad_id, str(corrupt_thumb)),
            )

        gid = database.create_photo_group("容错测试组", "burst")
        for mid in (valid_id, corrupt_id, thumb_bad_id):
            database.add_photo_to_group(gid, mid)

        # 先保存一次有效合成，再把生成结果文件和其中一张原图破坏成无法解码的数据
        comp = composition_manager.save_composition_result(
            group_id=gid,
            mode="automatic",
            prompt="corrupt resilience",
            model_name="mock",
            sources=[(corrupt_id, "base"), (thumb_bad_id, "face"), (valid_id, "background")],
            image_bytes=_png_bytes((100, 120, 140)),
        )
        Path(corrupt_path).write_bytes(b"not an image")
        Path(comp["output_path"]).write_bytes(b"broken output image")

        # 给有效图片设置偏好，确保偏好清单页也会触及损坏缩略图回退逻辑
        set_selection_status(thumb_bad_id, SELECTION_KEEP)
        set_selection_status(corrupt_id, SELECTION_KEEP)

        at = AppTest.from_file(str(PROJECT_ROOT / "pages/5_结果管理与选片.py"), default_timeout=10).run()
        self.assertFalse(at.exception)

        warnings = [w.value for w in at.warning]
        captions = [c.value for c in at.caption]
        self.assertTrue(any("无法解码" in w or "损坏" in w for w in warnings))
        self.assertTrue(any("已回退显示原图" in c for c in captions))

        # 验证单张失败不阻断其他正常照片的偏好操作
        valid_radio = [r for r in at.radio if (r.key or "").endswith(f"_status_{valid_id}")][0]
        valid_radio.set_value(SELECTION_KEEP).run()
        self.assertFalse(at.exception)
        self.assertEqual(get_media_preference(valid_id)["selection_status"], SELECTION_KEEP)

    def test_deleted_after_check_during_render_shows_warning_not_exception(self):
        mid, path = self._create_image_row("vanishing.png", seed=23)
        gid = database.create_photo_group("竞态删除测试组", "burst")
        database.add_photo_to_group(gid, mid)

        real_open = Image.open

        def vanish_on_target(fp, *args, **kwargs):
            if str(fp) == str(path):
                raise FileNotFoundError(f"deleted after check: {fp}")
            return real_open(fp, *args, **kwargs)

        with patch("PIL.Image.open", side_effect=vanish_on_target):
            at = AppTest.from_file(str(PROJECT_ROOT / "pages/5_结果管理与选片.py"), default_timeout=10).run()
        self.assertFalse(at.exception)
        warnings = [w.value for w in at.warning]
        self.assertTrue(any("不存在或已被删除" in w for w in warnings))

    def test_duplicate_named_groups_same_count_both_selectable_and_no_multi_keep_toggle(self):
        m1, _ = self._create_image_row("dup_a1.png", seed=30)
        m2, _ = self._create_image_row("dup_a2.png", seed=31)
        m3, _ = self._create_image_row("dup_b1.png", seed=32)
        m4, _ = self._create_image_row("dup_b2.png", seed=33)

        gid1 = database.create_photo_group("同名演示组", "manual")
        database.add_photo_to_group(gid1, m1)
        database.add_photo_to_group(gid1, m2)

        gid2 = database.create_photo_group("同名演示组", "manual")
        database.add_photo_to_group(gid2, m3)
        database.add_photo_to_group(gid2, m4)

        at = AppTest.from_file(str(PROJECT_ROOT / "pages/5_结果管理与选片.py"), default_timeout=10).run()
        self.assertFalse(at.exception)

        group_sel = [s for s in at.selectbox if (s.key or "") == "week6_group_select"][0]
        label1 = f"同名演示组 · 组#{gid1}（2 张）"
        label2 = f"同名演示组 · 组#{gid2}（2 张）"
        self.assertEqual(set(group_sel.options), {label1, label2})

        # 确认“允许同时保留多张”无效开关已从页面移除，且默认支持多张保留
        self.assertFalse(any(cb.label == "允许同时保留多张" for cb in at.checkbox))

        # 切换到另一个同名照片组，能独立加载对应组的照片且控件 key 绑定唯一组身份
        group_sel.set_value(f"manual_{gid1}").run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["week6_group_select"], f"manual_{gid1}")
        self.assertTrue(any((r.key or "") == f"group_manual_{gid1}_status_{m1}" for r in at.radio))


if __name__ == "__main__":
    unittest.main()
