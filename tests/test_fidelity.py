"""照搬保真模式（fidelity）回归测试。

验证四件事：
1. 几何对齐好的两图 → 照搬启用，不走颜色对齐稀释。
2. 对齐差的两图 → 自动回退普通泊松，不硬贴错位补丁。
3. 同一个人换了站位/远近（构图不同）→ 归一化后仍允许照搬。
4. 人脸形状比例被改动（近似不同人）→ 判为不能照搬。
"""

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from modules.group_composition import (
    BLEND_MODES,
    FIDELITY_MIN_ALIGNMENT,
    MIN_FIDELITY_FACE_PX,
    _alignment_score,
    _identity_score,
    _mouth_openness,
    compose_group,
)
from modules.face_landmark import detect_face_region
from modules.local_blend import load_image

# 测试照片可能被用户整理/换组，这里按候选顺序找第一组完整存在的。
# 每项：(底图, 表情参考)，要求同时存在，否则整组跳过而不是报错。
_PHOTO_PAIRS = (
    (Path("C:/Users/RenXJ/Desktop/AI合成测试照片2"), "1_底图_正脸闭嘴.png", "2_表情参考_同人露齿笑.png"),
    (Path("C:/Users/RenXJ/Desktop/AI合成测试照片"), "1_底图_自然光平和.jpg", "2_表情参考_大笑.jpg"),
)


def _resolve_photos() -> tuple[Path, Path]:
    for folder, base_name, ref_name in _PHOTO_PAIRS:
        base, ref = folder / base_name, folder / ref_name
        if base.exists() and ref.exists():
            return base, ref
    return None, None


P1, P2 = _resolve_photos()


def shift_image(img: np.ndarray, dx: int, dy: int = 0, scale: float = 1.0) -> np.ndarray:
    """平移 + 缩放，模拟同一个人换站位/远近。"""
    h, w = img.shape[:2]
    matrix = np.float32([
        [scale, 0, (1 - scale) * w / 2 + dx],
        [0, scale, (1 - scale) * h / 2 + dy],
    ])
    return cv2.warpAffine(img, matrix, (w, h), borderMode=cv2.BORDER_REPLICATE)


def reshape_image(img: np.ndarray, sx: float, sy: float) -> np.ndarray:
    """非等比缩放，模拟另一个人更宽/更长的脸型比例。"""
    h, w = img.shape[:2]
    matrix = np.float32([
        [sx, 0, w / 2 * (1 - sx)],
        [0, sy, h / 2 * (1 - sy)],
    ])
    return cv2.warpAffine(img, matrix, (w, h), borderMode=cv2.BORDER_REPLICATE)


def write_png(path: Path, bgr: np.ndarray) -> None:
    ok, buf = cv2.imencode(".png", bgr)
    if not ok:
        raise RuntimeError("编码失败")
    buf.tofile(str(path))


class TestFidelityMode(unittest.TestCase):
    def test_fidelity_is_registered_blend_mode(self):
        self.assertIn("fidelity", BLEND_MODES)

    def test_alignment_score_high_for_same_base_photos(self):
        """两张同一底图生成的照片，构图重合度应高于阈值。"""
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        b, r = detect_face_region(load_image(str(P1))), detect_face_region(load_image(str(P2)))
        score = _alignment_score(b, r)
        self.assertGreaterEqual(score, FIDELITY_MIN_ALIGNMENT, f"对齐度 {score} 应足以照搬")

    def test_alignment_score_low_for_shifted_face(self):
        """水平翻转（镜像）后不应判为同一张脸。

        注意：决策依据已从 _alignment_score（构图 IoU）换成 _identity_score
        （归一化后的结构残差），这里校验真正参与决策的那个指标。
        """
        if not P2.exists():
            self.skipTest("测试照片不存在，跳过")
        ref = load_image(str(P2))
        base_lm = detect_face_region(load_image(str(P1))).get("landmarks")
        flipped = detect_face_region(cv2.flip(ref, 1)).get("landmarks")
        score = _identity_score(base_lm, flipped)
        self.assertLess(score, FIDELITY_MIN_ALIGNMENT, f"同脸置信度 {score} 不该照搬")

    def test_identity_score_survives_shift_and_zoom(self):
        """同一张脸平移+缩放后，同脸置信度仍应达标（旧判据会误杀）。"""
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        base_lm = detect_face_region(load_image(str(P1))).get("landmarks")
        ref = load_image(str(P2))
        for dx, scale in ((90, 1.0), (0, 1.2), (60, 1.15)):
            moved = detect_face_region(shift_image(ref, dx, 0, scale)).get("landmarks")
            score = _identity_score(base_lm, moved)
            self.assertGreaterEqual(
                score, FIDELITY_MIN_ALIGNMENT,
                f"平移 {dx}px 缩放 {scale} 后同脸置信度 {score} 偏低，被误杀",
            )

    def test_identity_score_drops_for_different_face_shape(self):
        """脸型比例被明显改动时，应判为不同人、不允许照搬。"""
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        base_lm = detect_face_region(load_image(str(P1))).get("landmarks")
        ref = load_image(str(P2))
        reshaped = detect_face_region(reshape_image(ref, 1.28, 0.84)).get("landmarks")
        score = _identity_score(base_lm, reshaped)
        self.assertLess(score, FIDELITY_MIN_ALIGNMENT, f"形状差异大时不该照搬，得分 {score}")

    def test_fidelity_activates_and_skips_color_alignment(self):
        """对齐好时照搬启用，嘴部区域标记应为 fidelity- 开头。"""
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        result = compose_group(
            base_path=str(P1), expression_path=str(P2),
            blend_mode="fidelity", eye_strength=0.0, mouth_strength=1.0,
            expression_strength=1.0, auto_fix=False, save=False,
        )
        info = result.get("expression_info", {})
        self.assertTrue(info.get("fidelity_active"), info)
        self.assertGreaterEqual(info.get("alignment_score", 0), FIDELITY_MIN_ALIGNMENT)
        mouth_status = info.get("regions", {}).get("mouth", "")
        self.assertTrue(mouth_status.startswith("fidelity-"), mouth_status)
        # 眼睛不该照搬（避免伪影）
        eye_status = info.get("regions", {}).get("eyes", "")
        self.assertFalse(eye_status.startswith("fidelity-"), eye_status)

    def test_fidelity_keeps_aspect_ratio(self):
        """照搬必须等比缩放：参考嘴更高时，粘贴区域也要跟着变高。

        底图闭嘴、参考大笑时两者嘴框宽高比差很多，
        按框强制缩放会把张开的嘴压扁（牙齿变细条、下唇变厚）。
        """
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        base_lm = detect_face_region(load_image(str(P1))).get("landmarks")
        ref_lm = detect_face_region(load_image(str(P2))).get("landmarks")
        base_h = base_lm["mouth"][3] - base_lm["mouth"][1]
        ref_a = (ref_lm["mouth"][2] - ref_lm["mouth"][0]) / max(1, ref_lm["mouth"][3] - ref_lm["mouth"][1])
        base_a = (base_lm["mouth"][2] - base_lm["mouth"][0]) / max(1, base_h)
        if ref_a >= base_a - 0.05:
            self.skipTest("两张图嘴框比例接近，测不出压扁问题")

        result = compose_group(
            base_path=str(P1), expression_path=str(P2),
            blend_mode="fidelity", eye_strength=0.0, mouth_strength=1.0,
            expression_strength=1.0, auto_fix=False, save=False,
        )
        tag = result["expression_info"]["regions"]["mouth"]  # fidelity-<w>x<h>-blur<n>
        pw, ph = (int(v) for v in tag.split("-")[1].split("x"))
        # 等比缩放下高度应明显大于底图嘴框高度（被压扁时刚好等于底图高度）
        self.assertGreater(ph, base_h * 1.1, f"嘴部被压扁：粘贴高度 {ph}，底图嘴框 {base_h}")

    def test_mouth_strength_changes_fidelity_result(self):
        """照搬模式下嘴部强度必须真的起作用（曾经被完全忽略）。"""
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        base = load_image(str(P1))
        box = detect_face_region(base)["landmarks"]["mouth"]
        x1, y1, x2, y2 = box

        def mouth_region(strength: float) -> np.ndarray:
            r = compose_group(
                base_path=str(P1), expression_path=str(P2),
                blend_mode="fidelity", eye_strength=0.0, mouth_strength=strength,
                expression_strength=1.0, auto_fix=False, save=False,
            )
            # to_pil 返回 RGB，底图是 BGR，比较前统一转成 RGB
            rgb = cv2.cvtColor(np.asarray(r["image"]), cv2.COLOR_RGB2BGR)
            return rgb[y1:y2, x1:x2].astype(int)

        full = mouth_region(1.0)
        half = mouth_region(0.5)
        zero = mouth_region(0.0)
        self.assertGreater(
            float(np.abs(full - half).mean()), 1.0,
            "嘴部强度 1.0 与 0.5 的嘴部结果几乎相同，强度没生效",
        )
        self.assertGreater(
            float(np.abs(full - zero).mean()), float(np.abs(full - half).mean()),
            "强度 0 应比 0.5 更偏离原样",
        )
        base_rgb = base[y1:y2, x1:x2].astype(int)  # 上面已统一转成 BGR
        self.assertLess(
            float(np.abs(zero - base_rgb).mean()), 1.0,
            "嘴部强度 0 时应几乎完全保留底图原嘴",
        )

    def test_middle_strength_interpolates_mouth_shape(self):
        """中间强度必须是"唇形插值"，不是"半透明叠两层"。

        旧实现把贴好的参考唇按 50% 浓度叠回去，底图旧唇线以另一半浓度透出，
        结果画面出现两道唇线（用户实测 0.35~0.6 最明显）。
        现在唇点在半途插值，所以嘴的开合比应落在"原图"与"满强度"之间，
        而不是直接跳到满强度的形状、只降低浓度。
        """
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")

        def openness_of(strength: float) -> tuple[float, dict]:
            r = compose_group(
                base_path=str(P1), expression_path=str(P2),
                blend_mode="fidelity", eye_strength=0.0, mouth_strength=strength,
                expression_strength=1.0, auto_fix=False, save=False,
            )
            img = cv2.cvtColor(np.asarray(r["image"]), cv2.COLOR_RGB2BGR)
            lm = detect_face_region(img)["landmarks"]
            return _mouth_openness(lm), r["expression_info"]

        o0, _ = openness_of(0.0)
        o5, info5 = openness_of(0.5)
        o10, _ = openness_of(1.0)

        self.assertGreater(o5, o0 + 0.03, f"0.5 强度没张嘴：{o0} → {o5}")
        self.assertLess(o5, o10 - 0.03, f"0.5 强度等于满强度，没有插值：{o5} 对 {o10}")
        mid = (o0 + o10) / 2
        self.assertAlmostEqual(
            o5, mid, delta=max(0.05, (o10 - o0) * 0.45),
            msg=f"0.5 强度没落在中间态：原图 {o0}，半强度 {o5}，满强度 {o10}",
        )
        # 形变插值路径要能自证：结果标记里带 blend50，而不是 lip
        self.assertIn("blend50", info5.get("regions", {}).get("mouth", ""), info5)
        # 修复后不应再提示"会出现双层唇线"
        warnings = info5.get("warnings") or []
        self.assertFalse(
            any("双层唇线" in w for w in warnings), f"仍在提示双层唇线：{warnings}"
        )

    def test_tiny_face_falls_back_instead_of_hard_pasting(self):
        """96px 级小脸不放行照搬：唇缘只有十几个像素，照搬等于放大噪声。"""
        if not P1.exists() or not P2.exists():
            self.skipTest("测试照片不存在，跳过")
        base = load_image(str(P1))
        with tempfile.TemporaryDirectory() as tmp:
            small = cv2.resize(base, (base.shape[1] * 96 // base.shape[0], 96))
            small_path = Path(tmp) / "tiny.png"
            write_png(small_path, small)
            result = compose_group(
                base_path=str(small_path), expression_path=str(P2),
                blend_mode="fidelity", eye_strength=0.0, mouth_strength=1.0,
                auto_fix=False, save=False,
            )
            info = result["expression_info"]
            self.assertLess(info.get("face_short_side", 999), MIN_FIDELITY_FACE_PX, info)
            self.assertFalse(info.get("fidelity_active"), info)
            self.assertFalse(
                info.get("regions", {}).get("mouth", "").startswith("fidelity-"), info
            )
            warnings = info.get("warnings") or []
            self.assertTrue(any("人脸像素太小" in w for w in warnings), warnings)
            # 小脸是唯一原因，不能再说成"结构差异较大"误导用户
            self.assertFalse(any("结构差异较大" in w for w in warnings), warnings)

    def test_tiny_face_threshold_allows_normal_photo(self):
        """正常尺寸的人脸不应被门槛误伤。"""
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        result = compose_group(
            base_path=str(P1), expression_path=str(P2),
            blend_mode="fidelity", eye_strength=0.0, mouth_strength=1.0,
            auto_fix=False, save=False,
        )
        info = result["expression_info"]
        self.assertGreaterEqual(info.get("face_short_side", 0), MIN_FIDELITY_FACE_PX, info)
        self.assertTrue(info.get("fidelity_active"), info)

    def test_fidelity_keeps_reference_mouth_size(self):
        """照搬不能把参考的嘴缩进底图的嘴框里。

        底图闭嘴、参考大笑时，两者嘴宽差 20% 左右（实测 252px 对 208px）。
        旧实现按"底图嘴框宽度"缩放，笑开的嘴被压小一圈，用户看到的就是
        "这个嘴好奇怪"。现在按唇缘 1:1 贴，宽度应接近参考。
        """
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        result = compose_group(
            base_path=str(P1), expression_path=str(P2),
            blend_mode="auto", eye_strength=0.0, mouth_strength=1.0,
            expression_strength=0.6, auto_fix=False, save=False,
        )
        res = cv2.cvtColor(np.asarray(result["image"]), cv2.COLOR_RGB2BGR)
        ref_pts = detect_face_region(load_image(str(P2)))["landmarks"]["points"]
        res_pts = detect_face_region(res)["landmarks"]["points"]
        ref_w = abs(ref_pts[61][0] - ref_pts[291][0])
        res_w = abs(res_pts[61][0] - res_pts[291][0])
        ratio = res_w / max(1, ref_w)
        self.assertGreater(ratio, 0.93, f"嘴被横向压窄了：结果 {res_w}px，参考 {ref_w}px")
        self.assertLess(ratio, 1.08, f"嘴被横向拉宽了：结果 {res_w}px，参考 {ref_w}px")

    def test_command_strength_changes_mouth(self):
        """一句话里的"轻一点/强烈一点"必须真的改变嘴部。

        旧链路只改 expression_strength，而眼/嘴分区后嘴部强度默认 1.0，
        于是无论怎么改指令，嘴都一模一样 —— 用户反馈的"怎么变都一样"。
        """
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        from modules.command_parser import parse_command

        labels = ["底图.png", "表情.png"]
        soft = parse_command("用照片2的嘴，轻一点", labels)
        strong = parse_command("用照片2的嘴，强烈一点", labels)
        self.assertIsNotNone(soft.mouth_strength, "轻一点应落到嘴部强度")
        self.assertIsNotNone(strong.mouth_strength, "强烈一点应落到嘴部强度")
        self.assertLess(soft.mouth_strength, strong.mouth_strength)

        base = load_image(str(P1))
        box = detect_face_region(base)["landmarks"]["mouth"]
        x1, y1, x2, y2 = box

        def mouth_of(cmd) -> np.ndarray:
            r = compose_group(
                base_path=str(P1), expression_path=str(P2),
                blend_mode=cmd.blend_mode,
                eye_strength=cmd.eye_strength,
                mouth_strength=cmd.mouth_strength,
                expression_strength=cmd.expression_strength,
                auto_fix=False, save=False,
            )
            rgb = cv2.cvtColor(np.asarray(r["image"]), cv2.COLOR_RGB2BGR)
            return rgb[y1:y2, x1:x2].astype(int)

        diff = float(np.abs(mouth_of(soft) - mouth_of(strong)).mean())
        self.assertGreater(diff, 1.0, f"改强度后嘴部几乎没变（差异 {diff}）")

    def test_fidelity_activates_for_shifted_reference(self):
        """参考图整体移位后仍能照搬，并标记已做归一化。"""
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        with tempfile.TemporaryDirectory() as tmp:
            moved_path = Path(tmp) / "moved.png"
            write_png(moved_path, shift_image(load_image(str(P2)), 90, 0, 1.15))
            result = compose_group(
                base_path=str(P1), expression_path=str(moved_path),
                blend_mode="fidelity", eye_strength=0.0, mouth_strength=1.0,
                expression_strength=1.0, auto_fix=False, save=False,
            )
            info = result.get("expression_info", {})
            self.assertGreaterEqual(info.get("identity_score", 0), FIDELITY_MIN_ALIGNMENT, info)
            self.assertTrue(info.get("fidelity_active"), info)
            self.assertTrue(info.get("normalized_ref"), "移位后应走归一化路径")
            self.assertTrue(
                info.get("regions", {}).get("mouth", "").startswith("fidelity-"), info
            )

    def test_fidelity_falls_back_for_bad_alignment(self):
        """对齐差时回退：fidelity_active=False，且给出警告。"""
        if not P1.exists():
            self.skipTest("测试照片不存在，跳过")
        # 用纯色图当参考 → 检测不到关键点 → 同脸置信度 0 → 必回退
        # 临时目录用 ASCII 路径，避免 cv2.imwrite 的中文路径问题
        with tempfile.TemporaryDirectory() as tmp:
            flat_path = Path(tmp) / "flat.png"
            cv2.imwrite(str(flat_path), np.full((400, 400, 3), 180, np.uint8))
            result = compose_group(
                base_path=str(P1), expression_path=str(flat_path),
                blend_mode="fidelity", auto_fix=False, save=False,
            )
            info = result.get("expression_info", {})
            self.assertFalse(info.get("fidelity_active", True), info)
            self.assertTrue(info.get("warnings"), "回退时应给出提示")


class TestAutoMode(unittest.TestCase):
    """auto 模式：同一张脸自动照搬，不同脸自动退泊松，用户不用判断。"""

    def test_auto_is_registered_blend_mode(self):
        self.assertIn("auto", BLEND_MODES)

    def test_auto_picks_fidelity_for_same_face(self):
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        result = compose_group(
            base_path=str(P1), expression_path=str(P2),
            blend_mode="auto", eye_strength=0.0, mouth_strength=1.0,
            expression_strength=1.0, auto_fix=False, save=False,
        )
        info = result.get("expression_info", {})
        self.assertEqual(info.get("auto_decision"), "fidelity", info)
        self.assertTrue(info.get("fidelity_active"), info)
        self.assertEqual(info.get("resolved_blend_mode"), "fidelity")
        self.assertTrue(
            info.get("regions", {}).get("mouth", "").startswith("fidelity-"), info
        )

    def test_auto_picks_poisson_when_face_missing(self):
        if not P1.exists():
            self.skipTest("测试照片不存在，跳过")
        with tempfile.TemporaryDirectory() as tmp:
            flat_path = Path(tmp) / "flat.png"
            cv2.imwrite(str(flat_path), np.full((400, 400, 3), 180, np.uint8))
            result = compose_group(
                base_path=str(P1), expression_path=str(flat_path),
                blend_mode="auto", auto_fix=False, save=False,
            )
            info = result.get("expression_info", {})
            self.assertEqual(info.get("auto_decision"), "poisson", info)
            self.assertFalse(info.get("fidelity_active", True), info)
            self.assertFalse(
                info.get("regions", {}).get("mouth", "").startswith("fidelity-"), info
            )
            warnings = info.get("warnings") or []
            self.assertTrue(any("自动模式" in w for w in warnings), warnings)

    def test_cross_person_defaults_to_full_mouth_strength(self):
        """一句话合成没说强度时，跨人也必须是满强度。

        回归背景：旧实现"照搬走 1.0，否则跟 expression_strength（默认 0.6）"，
        同一句"用2的嘴"换成不同人的照片就自动淡了四成（牙齿亮度 L* 205→182）。
        """
        base = Path("C:/Users/RenXJ/Desktop/AI合成测试照片2/1_底图_正脸闭嘴.png")
        other = Path("C:/Users/RenXJ/Desktop/AI合成测试照片2/4_不同人_露齿笑.png")
        if not (base.exists() and other.exists()):
            self.skipTest("跨人测试照片不存在，跳过")

        def run(mouth):
            result = compose_group(
                base_path=str(base), expression_path=str(other),
                blend_mode="auto", eye_strength=0.0, mouth_strength=mouth,
                expression_strength=0.6, auto_fix=False, save=False,
            )
            info = result.get("expression_info", {})
            self.assertEqual(info.get("auto_decision"), "poisson", info)
            self.assertFalse(info.get("fidelity_active", True), info)
            return cv2.cvtColor(np.asarray(result["image"]), cv2.COLOR_RGB2BGR)

        default_img = run(None)
        full_img = run(1.0)
        weak_img = run(0.6)
        default_vs_full = float(np.abs(default_img.astype(np.float32) - full_img).mean())
        # 整图平均差会被稀释（嘴只占画面很小一块），改为数明显变化的像素
        weak_changed = int(
            (np.abs(default_img.astype(np.int16) - weak_img.astype(np.int16)).max(axis=2) > 8).sum()
        )
        self.assertLess(default_vs_full, 0.5, "没说强度时应等同于满强度")
        self.assertGreater(weak_changed, 1000, "不应再等同于 0.6 的稀释效果")

    def test_auto_picks_fidelity_for_shifted_reference(self):
        """自动模式对构图不同（移位+缩放）的同一个人也应判为照搬。"""
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        with tempfile.TemporaryDirectory() as tmp:
            moved_path = Path(tmp) / "moved.png"
            write_png(moved_path, shift_image(load_image(str(P2)), 90, 0, 1.15))
            result = compose_group(
                base_path=str(P1), expression_path=str(moved_path),
                blend_mode="auto", eye_strength=0.0, mouth_strength=1.0,
                expression_strength=1.0, auto_fix=False, save=False,
            )
            info = result.get("expression_info", {})
            self.assertEqual(info.get("auto_decision"), "fidelity", info)
            self.assertTrue(info.get("normalized_ref"), info)

    def test_auto_does_not_touch_other_modes(self):
        """auto 之外的既有模式行为不变：alpha 不写 auto_decision。"""
        if not (P1.exists() and P2.exists()):
            self.skipTest("测试照片不存在，跳过")
        result = compose_group(
            base_path=str(P1), expression_path=str(P2),
            blend_mode="alpha", auto_fix=False, save=False,
        )
        info = result.get("expression_info", {})
        self.assertNotIn("auto_decision", info)
        self.assertNotIn("resolved_blend_mode", info)
        self.assertEqual(info.get("blend_mode"), "alpha")


if __name__ == "__main__":
    unittest.main()
