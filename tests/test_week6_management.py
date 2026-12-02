"""第 6 周综合测试：结果管理、版本链、来源追踪、质量评分统一入口与用户偏好。"""

from contextlib import closing
import hashlib
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

import database
from modules import composition_manager, quality_scorer, user_preferences
from modules.composition_manager import (
    EngineNotReadyError,
    VersionConflictError,
    compare_versions,
    get_composition_detail,
    get_engine_status,
    get_version_chain,
    list_compositions,
    record_failed_composition,
    regenerate_composition,
    save_composition_result,
)
from modules.media_library import remove_group_member
from modules.quality_scorer import build_selection_view, score_group_photos
from modules.user_preferences import (
    SELECTION_IGNORE,
    SELECTION_KEEP,
    SELECTION_UNSET,
    clear_media_preference,
    get_global_preferences,
    get_media_preference,
    list_preferences,
    save_global_preferences,
    set_media_preference,
    set_selection_status,
    toggle_favorite,
)


def _png_bytes(color, size=(120, 90), noise_seed=None):
    if noise_seed is not None:
        rng = np.random.default_rng(noise_seed)
        arr = rng.integers(30, 225, (size[1], size[0], 3), dtype=np.uint8)
    else:
        arr = np.full((size[1], size[0], 3), color, dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, "RGB").save(buf, format="PNG")
    return buf.getvalue()


class Week6ManagementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "week6_mgmt.db"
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

    def _add_original(self, name, pixels):
        path = self.root / name
        Image.fromarray(pixels, "RGB").save(path)
        media_id = database.insert_media(
            {
                "file_path": str(path),
                "file_name": name,
                "file_type": "image",
                "file_size": path.stat().st_size,
                "width": pixels.shape[1],
                "height": pixels.shape[0],
                "is_generated": False,
            }
        )
        return {"id": media_id, "file_path": str(path), "file_name": name, "file_type": "image"}

    def _create_group_with_photos(self):
        rng = np.random.default_rng(7)
        sharp_px = rng.integers(35, 220, (320, 320, 3), dtype=np.uint8)
        blur_px = cv2.GaussianBlur(sharp_px, (25, 25), 6)
        mid_px = rng.integers(60, 190, (320, 320, 3), dtype=np.uint8)

        p1 = self._add_original("sharp_a.png", sharp_px)
        p2 = self._add_original("blur_b.png", blur_px)
        p3 = self._add_original("mid_c.png", mid_px)
        group_id = database.create_photo_group("连拍测试组", "burst")
        for p in (p1, p2, p3):
            database.add_photo_to_group(group_id, p["id"], "burst")
        return group_id, [p1, p2, p3]

    def test_01_legacy_db_migration_is_idempotent_and_preserves_rows(self):
        legacy_db = self.root / "legacy.db"
        with closing(sqlite3.connect(str(legacy_db))) as conn, conn:
            conn.execute(
                """
                CREATE TABLE media (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_path TEXT NOT NULL UNIQUE,
                    file_name TEXT NOT NULL,
                    file_type TEXT NOT NULL,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    width INTEGER, height INTEGER, duration REAL,
                    capture_time TEXT, file_hash TEXT, similarity_group TEXT,
                    quality_score REAL, created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE photo_groups (
                    group_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_name TEXT NOT NULL,
                    group_type TEXT NOT NULL DEFAULT 'burst',
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE ai_compositions (
                    composition_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id INTEGER NOT NULL,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    output_path TEXT,
                    prompt TEXT,
                    model_name TEXT,
                    error_message TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute("INSERT INTO photo_groups(group_name, group_type) VALUES ('旧组', 'burst')")
            conn.execute(
                "INSERT INTO ai_compositions(group_id, mode, status, prompt) VALUES (1, 'automatic', 'completed', 'old prompt')"
            )

        with patch.object(database, "DATABASE_PATH", legacy_db):
            database.init_database()
            database.init_database()  # 重复迁移应幂等
            with closing(database.get_connection()) as conn:
                cols = {r["name"] for r in conn.execute("PRAGMA table_info(ai_compositions)").fetchall()}
                self.assertIn("version_no", cols)
                self.assertIn("parent_composition_id", cols)
                row = conn.execute("SELECT * FROM ai_compositions WHERE composition_id=1").fetchone()
                self.assertEqual(row["prompt"], "old prompt")
                self.assertEqual(row["version_no"], 1)
                self.assertIsNone(row["parent_composition_id"])
                tables = {
                    r["name"]
                    for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                self.assertIn("user_preferences", tables)
                self.assertIn("photo_quality_details", tables)

    def test_02_save_result_compatible_with_week5_task_and_idempotent(self):
        group_id, photos = self._create_group_with_photos()
        orig_sha = hashlib.sha256(Path(photos[0]["file_path"]).read_bytes()).hexdigest()

        # 模拟第 5 周先建任务并写来源
        task_id = database.create_ai_composition(
            group_id=group_id,
            mode="manual",
            prompt="使用第1张清晰构图与第3张表情",
            model_name="mock-week5-v1",
        )
        database.add_composition_source(task_id, photos[0]["id"], "base", True)
        database.add_composition_source(task_id, photos[2]["id"], "face", True)

        # 禁止直接把原图路径登记为输出
        with self.assertRaises(ValueError):
            save_composition_result(
                composition_id=task_id,
                source_image_path=photos[0]["file_path"],
            )

        temp_out = self.root / "engine_raw_output.png"
        temp_out.write_bytes(_png_bytes((40, 120, 90)))
        saved = save_composition_result(composition_id=task_id, source_image_path=str(temp_out))
        self.assertFalse(saved["already_saved"])
        self.assertEqual(saved["version_no"], 1)
        self.assertTrue(Path(saved["output_path"]).is_file())
        self.assertEqual(Path(saved["output_path"]).parent, self.gen_dir.resolve())

        # 重复保存应幂等，不重复写入 media
        saved_again = save_composition_result(composition_id=task_id, source_image_path=str(temp_out))
        self.assertTrue(saved_again["already_saved"])
        with closing(database.get_connection()) as conn:
            gen_rows = conn.execute(
                "SELECT * FROM media WHERE source_composition_id=? AND is_generated=1",
                (task_id,),
            ).fetchall()
            self.assertEqual(len(gen_rows), 1)

        # 校验原图未被改动
        self.assertEqual(
            hashlib.sha256(Path(photos[0]["file_path"]).read_bytes()).hexdigest(),
            orig_sha,
        )

    def test_03_linear_regeneration_preserves_old_version_and_blocks_conflict(self):
        group_id, photos = self._create_group_with_photos()
        v1 = save_composition_result(
            group_id=group_id,
            mode="automatic",
            prompt="v1 prompt",
            model_name="engine-v1",
            sources=[
                {"media_id": photos[0]["id"], "feature_type": "base", "is_selected": True},
                {"media_id": photos[1]["id"], "feature_type": "background", "is_selected": True},
            ],
            image_bytes=_png_bytes((100, 150, 200)),
        )

        # 第 5 周基础融合已就绪；可选生成式重绘在本机未安装时应如实抛出 EngineNotReadyError
        status = get_engine_status()
        self.assertTrue(status["ready"])
        if not status["capabilities"]["generative_redraw"]["available"]:
            v_gen = save_composition_result(
                group_id=group_id,
                mode="manual",
                operation_type="generative_redraw",
                prompt="short hair",
                model_name="local-sd15-inpaint-v1",
                sources=[{"media_id": photos[0]["id"], "feature_type": "base", "is_selected": True}],
                image_bytes=_png_bytes((90, 100, 110)),
            )
            with self.assertRaises(EngineNotReadyError):
                regenerate_composition(v_gen["composition_id"], prompt="should fail when optional env missing")

        # 注入模拟生成器完成 v2 -> v3
        def fake_engine(req):
            out = Path(req["output_path"])
            out.write_bytes(_png_bytes((120, 180, 140), noise_seed=req["composition_id"]))
            return {"status": "completed", "output_path": str(out)}

        res_v2 = regenerate_composition(
            v1["composition_id"],
            prompt="v2 brighter face",
            model_name="engine-v2",
            engine_fn=fake_engine,
        )
        self.assertTrue(res_v2["ok"])
        v2 = res_v2["composition"]
        self.assertEqual(v2["version_no"], 2)
        self.assertEqual(v2["parent_composition_id"], v1["composition_id"])
        self.assertNotEqual(v1["output_path"], v2["output_path"])
        self.assertTrue(Path(v1["output_path"]).is_file())
        self.assertTrue(Path(v2["output_path"]).is_file())

        # 对已有后续版本的 v1 再次重生成（模拟并发/非最新版本点击），必须报错拦截
        with self.assertRaises(VersionConflictError):
            regenerate_composition(v1["composition_id"], prompt="branch attempt", engine_fn=fake_engine)

        res_v3 = regenerate_composition(
            v2["composition_id"],
            mode="manual",
            prompt="v3 manual polish",
            engine_fn=fake_engine,
        )
        self.assertTrue(res_v3["ok"])
        chain = get_version_chain(v1["composition_id"])
        self.assertEqual([c["version_no"] for c in chain], [1, 2, 3])

        cmp_info = compare_versions(v1["composition_id"], res_v3["composition"]["composition_id"])
        self.assertTrue(cmp_info["mode_changed"])
        self.assertTrue(cmp_info["prompt_changed"])
        self.assertTrue(cmp_info["model_changed"])

    def test_04_historical_sources_isolated_from_current_group_changes(self):
        group_id, photos = self._create_group_with_photos()
        v1 = save_composition_result(
            group_id=group_id,
            mode="manual",
            prompt="snapshot test",
            model_name="m1",
            sources=[
                (photos[0]["id"], "base"),
                (photos[1]["id"], "face"),
            ],
            image_bytes=_png_bytes((50, 90, 130)),
        )

        # 修改当前照片组成员（移除 photos[1]）
        remove_group_member(group_id, photos[1]["id"])
        detail = get_composition_detail(v1["composition_id"])
        source_ids = [s["media_id"] for s in detail["sources"]]
        self.assertEqual(source_ids, [photos[0]["id"], photos[1]["id"]])

    def test_05_failed_generation_missing_output_and_missing_source(self):
        group_id, photos = self._create_group_with_photos()
        v1 = save_composition_result(
            group_id=group_id,
            mode="automatic",
            prompt="base",
            model_name="m1",
            sources=[(photos[0]["id"], "base"), (photos[2]["id"], "background")],
            image_bytes=_png_bytes((111, 111, 111)),
        )

        # 引擎失败时记录 failed，不破坏旧版，且后续重生成版本号严格递增
        def broken_engine(req):
            raise RuntimeError("模拟推理超时")

        failed_res = regenerate_composition(v1["composition_id"], engine_fn=broken_engine)
        self.assertFalse(failed_res["ok"])
        self.assertEqual(failed_res["composition"]["status"], "failed")
        self.assertIn("超时", failed_res["composition"]["error_message"])
        self.assertTrue(Path(v1["output_path"]).is_file())

        def ok_engine(req):
            return _png_bytes((200, 180, 160))

        retry_res = regenerate_composition(v1["composition_id"], engine_fn=ok_engine)
        self.assertTrue(retry_res["ok"])
        self.assertEqual(retry_res["composition"]["version_no"], 3)

        # 删除磁盘上的结果文件与其中一个来源原图文件，查询不应崩溃且应标识缺失
        Path(v1["output_path"]).unlink()
        Path(photos[2]["file_path"]).unlink()
        detail = get_composition_detail(v1["composition_id"])
        self.assertFalse(detail["output_exists"])
        self.assertEqual(detail["missing_source_count"], 1)

        # 显式记录失败任务也不产生 media 记录
        explicit_fail = record_failed_composition(
            group_id=group_id,
            mode="manual",
            error_message="输出文件损坏",
            sources=[(photos[0]["id"], "base")],
        )
        self.assertEqual(explicit_fail["status"], "failed")
        self.assertIsNone(explicit_fail["media_id"])

    def test_06_db_rollback_cleans_new_output_file_without_touching_originals(self):
        group_id, photos = self._create_group_with_photos()
        orig_sha = hashlib.sha256(Path(photos[0]["file_path"]).read_bytes()).hexdigest()

        # 人为让 media 插入触发约束失败（传入非法 source 之后，或者模拟触发器异常）
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                """
                CREATE TRIGGER fail_generated_media_insert
                BEFORE INSERT ON media
                WHEN NEW.is_generated = 1
                BEGIN
                    SELECT RAISE(ABORT, 'simulated db error');
                END;
                """
            )

        before_files = set(self.gen_dir.iterdir())
        with self.assertRaises(sqlite3.DatabaseError):
            save_composition_result(
                group_id=group_id,
                mode="automatic",
                prompt="rollback test",
                sources=[(photos[0]["id"], "base")],
                image_bytes=_png_bytes((80, 90, 100)),
            )

        # 新文件被补偿清理，原图完好无损
        self.assertEqual(set(self.gen_dir.iterdir()), before_files)
        self.assertEqual(list_compositions(), [])
        self.assertEqual(
            hashlib.sha256(Path(photos[0]["file_path"]).read_bytes()).hexdigest(),
            orig_sha,
        )

    def test_07_08_09_quality_scorer_preferences_multi_keep_and_rescore_safety(self):
        group_id, photos = self._create_group_with_photos()
        orig_hashes = {
            p["id"]: hashlib.sha256(Path(p["file_path"]).read_bytes()).hexdigest()
            for p in photos
        }

        # 加入损坏图，验证异常隔离
        broken = self.root / "corrupt.png"
        broken.write_bytes(b"corrupt")
        broken_id = database.insert_media(
            {"file_path": str(broken), "file_name": "corrupt.png", "file_type": "image", "file_size": 7}
        )
        members = photos + [{"id": broken_id, "file_path": str(broken), "file_name": "corrupt.png", "file_type": "image"}]

        summary = score_group_photos(members, force=True)
        self.assertEqual(len(summary["scores"]), 3)
        self.assertEqual(len(summary["errors"]), 1)

        # 多张保留 + 收藏共存 + 保留/忽略互斥 + 幂等更新
        p_blur = photos[1]
        p_mid = photos[2]
        p_sharp = photos[0]

        toggle_favorite(p_blur["id"])
        set_selection_status(p_blur["id"], SELECTION_KEEP)
        set_selection_status(p_mid["id"], SELECTION_KEEP)
        set_media_preference(p_blur["id"], preferred_role="face", preference_note="表情最好")
        # 重复设置不应产生多行
        set_media_preference(p_blur["id"], preference_note="表情最好，优先留用")
        set_selection_status(p_sharp["id"], SELECTION_IGNORE)
        # 再次设为 keep 应互斥覆盖 ignore，同时保留收藏状态
        toggle_favorite(p_sharp["id"])
        set_selection_status(p_sharp["id"], SELECTION_KEEP)
        pref_sharp = get_media_preference(p_sharp["id"])
        self.assertTrue(pref_sharp["is_favorite"])
        self.assertEqual(pref_sharp["selection_status"], SELECTION_KEEP)

        # 把 p_sharp 再切回 ignore，测试全局优先与重新评分不覆盖人工选择
        set_selection_status(p_sharp["id"], SELECTION_IGNORE)
        save_global_preferences(score_priority="sharpness", allow_multi_keep=True, default_note="保留多张清晰图")
        self.assertEqual(get_global_preferences()["score_priority"], "sharpness")

        # 强制重新评分，人工偏好绝不被覆盖
        score_group_photos(members, force=True)
        self.assertEqual(get_media_preference(p_blur["id"])["selection_status"], SELECTION_KEEP)
        self.assertTrue(get_media_preference(p_blur["id"])["is_favorite"])
        self.assertEqual(get_media_preference(p_blur["id"])["preference_note"], "表情最好，优先留用")
        self.assertEqual(get_media_preference(p_sharp["id"])["selection_status"], SELECTION_IGNORE)
        # 忽略不会删除原图
        self.assertTrue(Path(p_sharp["file_path"]).is_file())

        # 人工保留排在最前，允许多张保留，人工忽略排最后
        view = build_selection_view(members, include_roles=True)
        self.assertEqual(view["kept_count"], 2)
        self.assertEqual(view["ignored_count"], 1)
        self.assertEqual(view["items"][0]["selection_status"], SELECTION_KEEP)
        self.assertEqual(view["items"][1]["selection_status"], SELECTION_KEEP)
        self.assertEqual(view["items"][-1]["id"], p_sharp["id"])
        self.assertIsNotNone(view["role_recommendations"])

        # 清除后数据库同步删除
        clear_media_preference(p_sharp["id"])
        self.assertEqual(get_media_preference(p_sharp["id"])["selection_status"], SELECTION_UNSET)
        self.assertFalse(get_media_preference(p_sharp["id"])["is_favorite"])
        with closing(database.get_connection()) as conn:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM user_preferences WHERE media_id=?",
                (p_sharp["id"],),
            ).fetchone()[0]
            self.assertEqual(cnt, 0)

        self.assertEqual(len(list_preferences("keep")), 2)
        # 原图哈希全程不变
        for p in photos:
            self.assertEqual(
                hashlib.sha256(Path(p["file_path"]).read_bytes()).hexdigest(),
                orig_hashes[p["id"]],
            )

    def test_preview_regeneration_does_not_persist_or_pollute_versions(self):
        gid, photos = self._create_group_with_photos()
        buf1 = io.BytesIO()
        Image.new("RGB", (64, 64), (120, 130, 140)).save(buf1, format="PNG")
        buf2 = io.BytesIO()
        Image.new("RGB", (64, 64), (200, 180, 160)).save(buf2, format="PNG")
        v1 = composition_manager.save_composition_result(
            group_id=gid,
            mode="manual",
            prompt="base v1",
            model_name="local-group-fusion-v2",
            sources=[(photos[0]["id"], "base"), (photos[1]["id"], "expression")],
            image_bytes=buf1.getvalue(),
        )
        before_count = len(composition_manager.list_compositions())
        preview_bytes = buf2.getvalue()

        outcome = composition_manager.preview_regeneration(
            v1["composition_id"],
            mode="manual",
            user_instruction="试看高强度效果",
            params={"mouth_strength": 0.95},
            engine_fn=lambda req: {
                "image_bytes": preview_bytes,
                "params": req["params"],
                "prompt": req["prompt"],
                "model_name": req["model_name"],
            },
        )
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["image_bytes"], preview_bytes)
        self.assertAlmostEqual(outcome["params"]["mouth_strength"], 0.95)
        # 预览绝不写入新版本记录，版本链保持不变
        self.assertEqual(len(composition_manager.list_compositions()), before_count)
        self.assertEqual(len(composition_manager.get_version_chain(v1["composition_id"])), 1)


if __name__ == "__main__":
    unittest.main()
