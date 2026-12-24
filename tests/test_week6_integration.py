"""第 5–6 周正式集成测试：真实 compose_group、媒体库/上传输入、结构化参数与第 4/5 页 AppTest。"""

from contextlib import closing
import hashlib
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from streamlit.testing.v1 import AppTest

PROJECT_ROOT = Path(__file__).resolve().parent.parent

import database
from modules import composition_manager, week5_adapter
from modules.composition_manager import (
    EngineNotReadyError,
    compare_versions,
    get_composition_detail,
    get_version_chain,
    list_compositions,
    record_failed_composition,
    regenerate_composition,
    save_composition_result,
)
from modules.user_preferences import SELECTION_IGNORE, SELECTION_KEEP, get_media_preference, set_selection_status
from modules.week5_adapter import (
    SourceUnavailableError,
    ensure_manual_group_from_detected,
    find_existing_manual_group,
    get_capabilities_status,
    register_uploaded_batch,
    validate_group_media_items,
)


def _synthetic_face_png_bytes(seed=1, color=(130, 140, 150)):
    rng = np.random.default_rng(seed)
    arr = np.full((180, 180, 3), color, dtype=np.uint8)
    noise = rng.integers(-15, 16, (180, 180, 3), dtype=np.int16)
    arr = np.clip(arr.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, "RGB").save(buf, format="PNG")
    return buf.getvalue()


class Week5Week6IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "integrated.db"
        self.gen_dir = self.root / "generated"
        self.upload_dir = self.root / "uploads"
        self.gen_dir.mkdir(parents=True, exist_ok=True)
        self.upload_dir.mkdir(parents=True, exist_ok=True)

        self.db_patch = patch.object(database, "DATABASE_PATH", self.db_path)
        self.gen_patch = patch.object(composition_manager, "GENERATED_DIR", self.gen_dir)
        self.db_patch.start()
        self.gen_patch.start()
        database.init_database()

    def tearDown(self):
        self.gen_patch.stop()
        self.db_patch.stop()
        self.temp.cleanup()

    def _add_image_file(self, rel_path: str, raw_bytes: bytes, file_name: str | None = None):
        target = self.root / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw_bytes)
        with Image.open(target) as img:
            w, h = img.size
        mid = database.insert_media(
            {
                "file_path": str(target),
                "file_name": file_name or target.name,
                "file_type": "image",
                "file_size": len(raw_bytes),
                "width": w,
                "height": h,
                "is_generated": False,
            }
        )
        return {"id": mid, "file_path": str(target), "file_name": file_name or target.name, "file_type": "image"}

    def test_layered_capabilities_status(self):
        caps = get_capabilities_status()
        self.assertTrue(caps["basic_fusion"]["available"])
        self.assertEqual(caps["basic_fusion"]["engine"], "local-group-fusion-v2")
        self.assertIn("face_landmarks", caps)
        self.assertIn("generative_redraw", caps)

    def test_real_compose_group_save_and_real_regeneration_chain(self):
        # 含中文路径与同名文件
        base = self._add_image_file("中文目录/同名照片.png", _synthetic_face_png_bytes(1, (110, 120, 130)))
        expr = self._add_image_file("第二组/同名照片.png", _synthetic_face_png_bytes(2, (140, 135, 130)))
        light = self._add_image_file("中文目录/光线参考.png", _synthetic_face_png_bytes(3, (190, 170, 140)))

        base_sha = hashlib.sha256(Path(base["file_path"]).read_bytes()).hexdigest()
        gid = database.create_photo_group("真实融合测试组", "manual")
        for item in (base, expr, light):
            database.add_photo_to_group(gid, item["id"], "manual")

        # 第 1 次真实调用 compose_group 路径（通过 week5_adapter）并保存 v1
        req_params = {
            "blend_mode": "alpha",
            "expression_strength": 0.6,
            "lighting_strength": 0.5,
            "feather": 9,
            "color_strength": 1.0,
            "eye_strength": 0.0,
            "mouth_strength": 0.6,
            "warp_strength": 0.0,
            "auto_fix": True,
            "used_llm": False,
        }
        v1_out = week5_adapter.execute_week5_task(
            {
                "composition_id": None,
                "group_id": gid,
                "mode": "manual",
                "operation_type": "fusion",
                "user_instruction": "",
                "params": req_params,
                "prompt": "",
                "model_name": "",
                "sources": [
                    {"media_id": base["id"], "feature_type": "base", "is_selected": True},
                    {"media_id": expr["id"], "feature_type": "expression", "is_selected": True},
                    {"media_id": light["id"], "feature_type": "lighting", "is_selected": True},
                ],
            }
        )
        v1 = save_composition_result(
            group_id=gid,
            mode="manual",
            operation_type="fusion",
            user_instruction="",
            params=v1_out["params"],
            prompt="",
            model_name="",
            sources=[
                {"media_id": base["id"], "feature_type": "base", "is_selected": True},
                {"media_id": expr["id"], "feature_type": "expression", "is_selected": True},
                {"media_id": light["id"], "feature_type": "lighting", "is_selected": True},
            ],
            image_bytes=v1_out["image_bytes"],
        )
        self.assertEqual(v1["version_no"], 1)
        self.assertEqual(v1["engine"], "local-group-fusion-v2")
        self.assertFalse(v1["used_llm"])
        self.assertEqual(v1["model_name"], "")
        self.assertTrue(Path(v1["output_path"]).is_file())

        # 同底图再次保存（独立任务）不覆盖旧输出文件
        v1_other = save_composition_result(
            group_id=gid,
            mode="manual",
            operation_type="fusion",
            params=v1_out["params"],
            sources=[{"media_id": base["id"], "feature_type": "base", "is_selected": True}],
            image_bytes=v1_out["image_bytes"],
        )
        self.assertNotEqual(v1["output_path"], v1_other["output_path"])
        self.assertTrue(Path(v1["output_path"]).is_file())

        # 不注入 mock，直接走真实第 5 周 compose_group 重新生成 v2（修改参数）
        regen = regenerate_composition(
            v1["composition_id"],
            mode="manual",
            user_instruction="提高光照强度并改用泊松融合",
            params={"blend_mode": "poisson", "lighting_strength": 0.9, "mouth_strength": 0.8},
        )
        self.assertTrue(regen["ok"])
        v2 = regen["composition"]
        self.assertEqual(v2["version_no"], 2)
        self.assertEqual(v2["parent_composition_id"], v1["composition_id"])
        self.assertNotEqual(v1["output_path"], v2["output_path"])
        self.assertTrue(Path(v1["output_path"]).is_file())
        self.assertTrue(Path(v2["output_path"]).is_file())
        self.assertEqual(v2["params"]["blend_mode"], "poisson")
        self.assertEqual(v2["params"]["lighting_strength"], 0.9)
        self.assertEqual(v2["user_instruction"], "提高光照强度并改用泊松融合")

        # 参数继承：未修改的 feather / color_strength 继承自 v1
        self.assertEqual(v2["params"]["feather"], 9)
        self.assertEqual(v2["params"]["color_strength"], 1.0)

        # 版本链与版本对照
        chain = get_version_chain(v1["composition_id"])
        self.assertEqual([c["version_no"] for c in chain], [1, 2])
        cmp_res = compare_versions(v1["composition_id"], v2["composition_id"])
        self.assertIn("blend_mode", cmp_res["param_diffs"])
        self.assertIn("lighting_strength", cmp_res["param_diffs"])
        self.assertTrue(cmp_res["instruction_changed"])

        # 迟到错误绝不把已完成且登记 media 的任务回退成 failed
        after_late = record_failed_composition(composition_id=v2["composition_id"], error_message="late error")
        self.assertEqual(after_late["status"], "completed")
        self.assertIsNotNone(after_late["media_id"])

        # 原图哈希未变化
        self.assertEqual(hashlib.sha256(Path(base["file_path"]).read_bytes()).hexdigest(), base_sha)

    def test_missing_source_blocks_real_regeneration_without_silent_replacement(self):
        base = self._add_image_file("b.png", _synthetic_face_png_bytes(4))
        expr = self._add_image_file("e.png", _synthetic_face_png_bytes(5))
        gid = database.create_photo_group("来源缺失阻止测试", "manual")
        database.add_photo_to_group(gid, base["id"])
        database.add_photo_to_group(gid, expr["id"])

        v1 = save_composition_result(
            group_id=gid,
            mode="manual",
            operation_type="fusion",
            params={"blend_mode": "alpha", "lighting_strength": 0.5, "feather": 9, "color_strength": 1.0, "warp_strength": 0.0, "auto_fix": False},
            sources=[(base["id"], "base"), (expr["id"], "expression")],
            image_bytes=_synthetic_face_png_bytes(6),
        )
        # 删除表情参考图，重生成必须明确报错阻止，不静默替换
        Path(expr["file_path"]).unlink()
        with self.assertRaises(SourceUnavailableError):
            regenerate_composition(v1["composition_id"])
        # 旧版依然保持 completed，未产生污染记录
        self.assertEqual(len(get_version_chain(v1["composition_id"])), 1)

    def test_upload_batch_persistence_isolated_between_batches(self):
        b1 = register_uploaded_batch(
            [("合照.png", _synthetic_face_png_bytes(10)), ("合照.png", _synthetic_face_png_bytes(11))],
            upload_dir=self.upload_dir,
        )
        b2 = register_uploaded_batch(
            [("合照.png", _synthetic_face_png_bytes(12)), ("光线.png", _synthetic_face_png_bytes(13))],
            upload_dir=self.upload_dir,
        )
        self.assertNotEqual(b1["group_id"], b2["group_id"])
        self.assertNotEqual(b1["batch_dir"], b2["batch_dir"])
        # 同名文件各自拥有独立磁盘路径与唯一 media_id
        self.assertNotEqual(b1["items"][0]["id"], b1["items"][1]["id"])
        self.assertNotEqual(b1["items"][0]["file_path"], b1["items"][1]["file_path"])

        # 用第 1 批保存合成结果，再验证第 2 批上传绝不覆盖第 1 批的历史来源文件
        comp = save_composition_result(
            group_id=b1["group_id"],
            mode="automatic",
            operation_type="quick_compose",
            sources=[(b1["items"][0]["id"], "base"), (b1["items"][1]["id"], "expression")],
            image_bytes=_synthetic_face_png_bytes(14),
        )
        detail = get_composition_detail(comp["composition_id"])
        self.assertEqual(detail["missing_source_count"], 0)
        self.assertEqual([s["media_id"] for s in detail["sources"]], [b1["items"][0]["id"], b1["items"][1]["id"]])

    def test_detected_group_conversion_and_validation(self):
        good1 = self._add_image_file("g1.png", _synthetic_face_png_bytes(20))
        good2 = self._add_image_file("g2.png", _synthetic_face_png_bytes(21))
        bad = self._add_image_file("bad.png", _synthetic_face_png_bytes(22))
        Path(bad["file_path"]).write_bytes(b"corrupt")

        valid, invalid = validate_group_media_items([good1, good2, bad])
        self.assertEqual(len(valid), 2)
        self.assertEqual(len(invalid), 1)

        new_gid = ensure_manual_group_from_detected(
            {"kind": "视觉相似", "group_id": 999, "members": [good1, good2, bad]}
        )
        self.assertNotEqual(new_gid, 999)
        items = database.get_photo_group_items(new_gid)
        self.assertEqual(len(items), 2)

    def test_detected_group_conversion_reuses_existing_group(self):
        good1 = self._add_image_file("r1.png", _synthetic_face_png_bytes(40))
        good2 = self._add_image_file("r2.png", _synthetic_face_png_bytes(41))
        good3 = self._add_image_file("r3.png", _synthetic_face_png_bytes(42))
        candidate = {"kind": "视觉相似", "group_id": 11, "members": [good1, good2]}

        first_gid = ensure_manual_group_from_detected(candidate)
        # 同一候选组再次转换（即使候选组 ID 变化）复用已有组，不新增记录
        again_gid = ensure_manual_group_from_detected(
            {"kind": "视觉相似", "group_id": 12, "members": [good1, good2]}
        )
        self.assertEqual(again_gid, first_gid)
        self.assertEqual(find_existing_manual_group(candidate), first_gid)
        with closing(database.get_connection()) as conn:
            review_count = conn.execute(
                "SELECT COUNT(*) FROM photo_groups WHERE group_type='review'"
            ).fetchone()[0]
        self.assertEqual(review_count, 1)

        # 成员集合变化则视为不同候选，创建新组
        expanded_gid = ensure_manual_group_from_detected(
            {"kind": "视觉相似", "group_id": 11, "members": [good1, good2, good3]}
        )
        self.assertNotEqual(expanded_gid, first_gid)

        # 原组解散后再次转换同一候选，会新建而不是复用已解散组
        with closing(database.get_connection()) as conn, conn:
            conn.execute("DELETE FROM photo_group_items WHERE group_id=?", (first_gid,))
            conn.execute(
                "UPDATE photo_groups SET group_type='dissolved' WHERE group_id=?", (first_gid,)
            )
        recreated_gid = ensure_manual_group_from_detected(candidate)
        self.assertNotEqual(recreated_gid, first_gid)

    def test_page4_to_page5_full_apptest_flow_and_old_pages(self):
        # 准备一个媒体库人工照片组（含中文文件名）
        p1 = self._add_image_file("客厅_底图.png", _synthetic_face_png_bytes(30, (110, 120, 130)))
        p2 = self._add_image_file("客厅_笑脸.png", _synthetic_face_png_bytes(31, (145, 135, 125)))
        gid = database.create_photo_group("周末聚会", "manual")
        database.add_photo_to_group(gid, p1["id"])
        database.add_photo_to_group(gid, p2["id"])

        # 1. 在第 4 页选媒体库照片组 → 精细融合生成预览 → 正式保存
        at4 = AppTest.from_file(str(PROJECT_ROOT / "pages/4_AI合成.py"), default_timeout=15).run()
        self.assertFalse(at4.exception)
        btn_gen = [b for b in at4.button if b.label == "生成本地融合结果预览"][0]
        btn_gen.click().run()
        self.assertFalse(at4.exception)
        # 尚未点正式保存时，数据库仍为空
        self.assertEqual(list_compositions(), [])

        btn_save = [b for b in at4.button if b.label == "正式保存到合成结果库"][0]
        btn_save.click().run()
        self.assertFalse(at4.exception)
        comps = list_compositions()
        self.assertEqual(len(comps), 1)
        v1 = comps[0]
        self.assertEqual(v1["version_no"], 1)
        self.assertEqual(v1["source_count"], 1)  # 默认第2个下拉是"不使用"

        # 2. 进入第 5 页：先在画廊看到作品 → 点“查看作品”进入详情 → 真实重生成 v2 → 收藏/保留偏好
        at5 = AppTest.from_file(str(PROJECT_ROOT / "pages/5_结果管理与选片.py"), default_timeout=15).run()
        self.assertFalse(at5.exception)
        open_btn = [b for b in at5.button if b.label in ("查看作品", "查看作品与失败记录")][0]
        open_btn.click().run()
        self.assertFalse(at5.exception)
        regen_btn = [b for b in at5.button if b.label == "创建新版本并重新生成"][0]
        regen_btn.click().run()
        self.assertFalse(at5.exception)
        comps_after = list_compositions()
        self.assertEqual(len(comps_after), 2)
        self.assertEqual(sorted(c["version_no"] for c in comps_after), [1, 2])

        # 标记 v2 生成图为保留并验证“我的收藏与保留”里的“作品详情”能直接跳转至详情页
        v2_comp = max(comps_after, key=lambda c: c["version_no"])
        v2_media_id = v2_comp["media_id"]
        set_selection_status(v2_media_id, SELECTION_KEEP)
        self.assertEqual(get_media_preference(v2_media_id)["selection_status"], SELECTION_KEEP)
        at5_jump = AppTest.from_file(str(PROJECT_ROOT / "pages/5_结果管理与选片.py"), default_timeout=15).run()
        detail_btns = [b for b in at5_jump.button if (b.key or "") == f"pref_detail_{v2_media_id}"]
        self.assertEqual(len(detail_btns), 1)
        detail_btns[0].click().run()
        self.assertFalse(at5_jump.exception)
        self.assertEqual(at5_jump.session_state["week6_nav_tab"], "合成作品")
        self.assertTrue(at5_jump.session_state["work_gallery_open"])
        self.assertEqual(at5_jump.session_state["selected_comp_id"], v2_comp["composition_id"])

        # 3. 受影响旧页面渲染检查
        for page_path in ("app.py", "pages/1_本地媒体扫描.py", "pages/2_重复检测.py", "pages/3_媒体浏览与照片组.py"):
            sub = AppTest.from_file(str(PROJECT_ROOT / page_path), default_timeout=10).run()
            self.assertFalse(sub.exception, f"{page_path} raised: {sub.exception}")

    def test_recolor_regeneration_handles_none_missing_and_zero_strength(self):
        base = self._add_image_file("rc_base.png", _synthetic_face_png_bytes(40, (90, 90, 120)))
        hair_ref = self._add_image_file("rc_hair.png", _synthetic_face_png_bytes(41, (180, 110, 80)))
        gid = database.create_photo_group("纯改色重生成组", "automatic")
        database.add_photo_to_group(gid, base["id"])
        database.add_photo_to_group(gid, hair_ref["id"])

        # 1) 显式 hair_strength=None 保存并重生成：不应抛出 TypeError 或卡在 processing
        v1_none = save_composition_result(
            group_id=gid,
            mode="automatic",
            operation_type="recolor",
            user_instruction="把第1张的头发改成第2张的颜色",
            params={"hair_strength": None, "clothes_strength": None},
            sources=[(base["id"], "base"), (hair_ref["id"], "hair_color")],
            image_bytes=_synthetic_face_png_bytes(42),
        )
        regen_none = regenerate_composition(v1_none["composition_id"])
        self.assertTrue(regen_none["ok"])
        v2 = regen_none["composition"]
        self.assertEqual(v2["status"], "completed")
        self.assertEqual(v2["params"]["hair_strength"], 0.75)
        self.assertIsNone(v2["params"]["requested_hair_strength"])

        # 2) 字段完全缺失与显式 0.0：0.0 必须严格保留而不能被默认值覆盖
        norm_missing = week5_adapter.normalize_execution_params("recolor", {})
        self.assertEqual(norm_missing["hair_strength"], 0.75)
        norm_zero = week5_adapter.normalize_execution_params("recolor", {"hair_strength": 0.0})
        self.assertEqual(norm_zero["hair_strength"], 0.0)

        regen_zero = regenerate_composition(v2["composition_id"], params={"hair_strength": 0.0})
        self.assertTrue(regen_zero["ok"])
        self.assertEqual(regen_zero["composition"]["params"]["hair_strength"], 0.0)

    def test_ordinary_execution_exception_marks_failed_and_allows_retry(self):
        base = self._add_image_file("ex_base.png", _synthetic_face_png_bytes(45))
        gid = database.create_photo_group("异常状态恢复组", "manual")
        database.add_photo_to_group(gid, base["id"])
        v1 = save_composition_result(
            group_id=gid,
            mode="manual",
            operation_type="recolor",
            params={"hair_strength": 0.5},
            sources=[(base["id"], "base")],
            image_bytes=_synthetic_face_png_bytes(46),
        )

        def type_error_engine(req):
            raise TypeError("模拟参数类型异常")

        res_fail = regenerate_composition(v1["composition_id"], engine_fn=type_error_engine)
        self.assertFalse(res_fail["ok"])
        self.assertEqual(res_fail["composition"]["status"], "failed")
        self.assertIn("参数类型异常", res_fail["composition"]["error_message"])
        # 旧版依然保持 completed
        self.assertEqual(get_composition_detail(v1["composition_id"])["status"], "completed")

        # 失败后允许继续基于 v1 重试，绝不会因卡在 processing 而被拦截
        res_retry = regenerate_composition(
            v1["composition_id"],
            engine_fn=lambda req: _synthetic_face_png_bytes(47),
        )
        self.assertTrue(res_retry["ok"])
        self.assertEqual(res_retry["composition"]["version_no"], 3)

    def test_upload_batch_rollback_on_corrupt_disk_and_db_failures(self):
        # 预先写入一条已有媒体与文件，确认回滚绝不会伤及既有数据
        existing = self._add_image_file("existing_keep.png", _synthetic_face_png_bytes(50))
        with closing(database.get_connection()) as conn:
            before_media_cnt = conn.execute("SELECT COUNT(*) FROM media").fetchone()[0]
            before_group_cnt = conn.execute("SELECT COUNT(*) FROM photo_groups").fetchone()[0]

        # 场景 1：第二张图片损坏
        with self.assertRaises(ValueError):
            register_uploaded_batch(
                [("good.png", _synthetic_face_png_bytes(51)), ("bad.png", b"corrupt bytes")],
                upload_dir=self.upload_dir,
            )
        self.assertEqual(list(self.upload_dir.iterdir()), [])
        with closing(database.get_connection()) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM media").fetchone()[0], before_media_cnt)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM photo_groups").fetchone()[0], before_group_cnt)

        # 场景 2：第 2 张写盘失败
        real_write_bytes = Path.write_bytes
        write_calls = {"n": 0}

        def fail_second_write(self_path, data):
            if str(self_path).startswith(str(self.upload_dir)):
                write_calls["n"] += 1
                if write_calls["n"] == 2:
                    raise OSError("模拟磁盘写满")
            return real_write_bytes(self_path, data)

        with patch.object(Path, "write_bytes", autospec=True, side_effect=fail_second_write):
            with self.assertRaises(OSError):
                register_uploaded_batch(
                    [("ok1.png", _synthetic_face_png_bytes(52)), ("fail2.png", _synthetic_face_png_bytes(53))],
                    upload_dir=self.upload_dir,
                )
        self.assertEqual(list(self.upload_dir.iterdir()), [])
        with closing(database.get_connection()) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM media").fetchone()[0], before_media_cnt)

        # 场景 3：photo_groups 创建失败 -> media 回滚 + 磁盘清理
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                "CREATE TRIGGER fail_group_insert BEFORE INSERT ON photo_groups BEGIN SELECT RAISE(ABORT, 'group fail'); END;"
            )
        with self.assertRaises(sqlite3.DatabaseError):
            register_uploaded_batch(
                [("g1.png", _synthetic_face_png_bytes(54)), ("g2.png", _synthetic_face_png_bytes(55))],
                upload_dir=self.upload_dir,
            )
        self.assertEqual(list(self.upload_dir.iterdir()), [])
        with closing(database.get_connection()) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM media").fetchone()[0], before_media_cnt)
            conn.execute("DROP TRIGGER fail_group_insert")

        # 场景 4：photo_group_items 关联写入失败，且文件清理失败不掩盖原始错误
        with closing(database.get_connection()) as conn, conn:
            conn.execute(
                "CREATE TRIGGER fail_item_insert BEFORE INSERT ON photo_group_items BEGIN SELECT RAISE(ABORT, 'item fail'); END;"
            )
        with patch.object(Path, "unlink", side_effect=OSError("模拟清理权限不足")):
            with self.assertRaises(RuntimeError) as ctx:
                register_uploaded_batch(
                    [("i1.png", _synthetic_face_png_bytes(56)), ("i2.png", _synthetic_face_png_bytes(57))],
                    upload_dir=self.upload_dir,
                )
            self.assertIsInstance(ctx.exception.__cause__, sqlite3.DatabaseError)
            self.assertIn("item fail", str(ctx.exception))
        # 清理本场景模拟失败残留目录，避免影响后续重试测试
        for leftover in self.upload_dir.glob("batch_*"):
            for f in leftover.iterdir():
                f.unlink(missing_ok=True)
            leftover.rmdir()
        with closing(database.get_connection()) as conn, conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM media").fetchone()[0], before_media_cnt)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM photo_groups").fetchone()[0], before_group_cnt)
            conn.execute("DROP TRIGGER fail_item_insert")

        # 验证原有文件仍在且重试正常导入
        self.assertTrue(Path(existing["file_path"]).is_file())
        ok_batch = register_uploaded_batch(
            [("retry1.png", _synthetic_face_png_bytes(58)), ("retry2.png", _synthetic_face_png_bytes(59))],
            upload_dir=self.upload_dir,
        )
        self.assertEqual(len(ok_batch["items"]), 2)

    def test_takeover_existing_tasks_preserves_operation_type_and_metadata(self):
        base = self._add_image_file("tk_base.png", _synthetic_face_png_bytes(60, (100, 120, 130)))
        ref = self._add_image_file("tk_ref.png", _synthetic_face_png_bytes(61, (160, 130, 110)))
        gid = database.create_photo_group("接管任务测试组", "manual")
        database.add_photo_to_group(gid, base["id"])
        database.add_photo_to_group(gid, ref["id"])

        for op_type, source_role, expected_model in (
            ("fusion", "expression", ""),
            ("recolor", "hair_color", ""),
            ("region_edit", "hair_color", ""),
            ("generative_variant", "style_ref", "local-sd15-inpaint-v1"),
        ):
            tid = database.create_ai_composition(
                group_id=gid,
                mode="manual",
                prompt="orig prompt" if op_type == "generative_variant" else "",
                model_name=expected_model,
                operation_type=op_type,
                user_instruction=f"指令-{op_type}",
                params_json='{"hair_strength": 0.45, "blend_mode": "poisson"}',
            )
            database.add_composition_source(tid, base["id"], "base", True)
            database.add_composition_source(tid, ref["id"], source_role, True)

            # 仅传 composition_id 与输出图像，不得覆盖原任务 operation_type 或元数据
            saved = save_composition_result(
                composition_id=tid,
                image_bytes=_synthetic_face_png_bytes(62),
            )
            self.assertEqual(saved["operation_type"], op_type)
            self.assertEqual(saved["mode"], "manual")
            self.assertEqual(saved["user_instruction"], f"指令-{op_type}")
            self.assertEqual(saved["model_name"], expected_model)
            self.assertEqual(saved["params"]["hair_strength"], 0.45)

            # 重复保存保持幂等
            again = save_composition_result(
                composition_id=tid,
                image_bytes=_synthetic_face_png_bytes(62),
            )
            self.assertTrue(again["already_saved"])

            # 验证重生成进入正确的分支
            if op_type in ("recolor", "region_edit"):
                regen = regenerate_composition(tid)
                self.assertTrue(regen["ok"])
                self.assertEqual(regen["composition"]["operation_type"], op_type)
                self.assertEqual(regen["composition"]["engine"], "region-transfer")
            elif op_type == "generative_variant":
                # 固定模拟本机未配置生成式环境，避免开发机安装可选模型后测试结果随环境漂移
                with patch.object(week5_adapter, "generative_available", return_value=(False, "测试隔离：未配置生成式重绘环境")):
                    with self.assertRaises(EngineNotReadyError):
                        regenerate_composition(tid)

    def test_compare_versions_includes_recolor_diffs_and_demo_samples_reproducible(self):
        base = self._add_image_file("cmp_base.png", _synthetic_face_png_bytes(70, (120, 140, 160)))
        hair = self._add_image_file("cmp_hair.png", _synthetic_face_png_bytes(71, (190, 120, 90)))
        gid = database.create_photo_group("版本差异核对组", "automatic")
        database.add_photo_to_group(gid, base["id"])
        database.add_photo_to_group(gid, hair["id"])

        v1 = save_composition_result(
            group_id=gid,
            mode="automatic",
            operation_type="recolor",
            params={"hair_strength": 0.75},
            sources=[(base["id"], "base"), (hair["id"], "hair_color")],
            image_bytes=_synthetic_face_png_bytes(72),
        )
        v2 = regenerate_composition(v1["composition_id"], params={"hair_strength": 0.4})["composition"]
        v3 = regenerate_composition(v2["composition_id"], params={"hair_strength": 0.0})["composition"]
        self.assertEqual([v1["version_no"], v2["version_no"], v3["version_no"]], [1, 2, 3])
        self.assertEqual(v2["parent_composition_id"], v1["composition_id"])
        self.assertEqual(v3["parent_composition_id"], v2["composition_id"])

        cmp_res = compare_versions(v1["composition_id"], v3["composition_id"])
        self.assertEqual(cmp_res["param_diffs"]["hair_strength"], (0.75, 0.0))

        from tools.import_week6_demo import ensure_controlled_same_scene_samples

        demo_out = self.root / "controlled_demo"
        samples = ensure_controlled_same_scene_samples(Path(base["file_path"]), demo_out, force=True)
        self.assertEqual(
            [s["file_name"] for s in samples],
            ["01_清晰原图.jpg", "02_对焦模糊.jpg", "03_整体偏暗.jpg"],
        )
        self.assertTrue(all(Path(s["file_path"]).is_file() for s in samples))


if __name__ == "__main__":
    unittest.main()
