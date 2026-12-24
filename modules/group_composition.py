"""组内照片融合引擎：从用户提交的一组照片中选取底图、表情参考、光线参考做局部融合。

能力边界（必须如实说明）：
- 只在用户指定的一组照片内部处理，不检索历史照片，不上传原图。
- 姿态以底图为准；表情参考只迁移眼/嘴局部区域；光线参考只做亮度与色温统计匹配。
- 不支持任意姿态精准换脸、任意表情精准迁移、头发丝级替换、自动重打光、姿态完全一致。
- 人脸区域优先用本地 MediaPipe 关键点，不可用时回退到启发式估计。

融合方式：
- alpha：椭圆羽化 + alpha 混合（默认，最稳）
- poisson：泊松梯度域融合，边缘更连续
- multiband：拉普拉斯金字塔多频段融合，低频保留底图光影
- fidelity：照搬保真 —— 参考图先做相似变换对齐，再沿外唇多边形把唇与牙齿
  1:1 原样贴上来，只有唇缘外一圈走泊松消除色块。
  仅当两图几何对齐良好时启用；对齐差时自动回退到普通泊松路径。
- auto：自动 —— 先判"是不是同一张脸"（人脸归一化后比结构残差），
  是则走照搬保真，否则走稳妥泊松。用户不必自己判断照片像不像。

全部由本地 numpy / OpenCV / MediaPipe 实现，固定参数下结果可复现。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from config import GENERATED_DIR
from modules.ai_analyzer import analyze_image
from modules.advanced_blend import multi_band_blend, poisson_blend
from modules.face_landmark import detect_faces, face_subregions
from modules.local_blend import alpha_blend, load_image, resize_to_match, to_pil
from modules.warp_utils import displace_points, warp_mouth_region


ENGINE_NAME = "local-group-fusion-v2"
BLEND_MODES = ("alpha", "poisson", "multiband", "fidelity", "auto")

# 照搬保真：两张图"是不是同一张脸"的置信度门槛（0-1，越高越严）。
# 注意这不是"构图是否一样" —— 参考图会先做一次人脸归一化（相似变换）
# 对齐到底图坐标系，再比较对齐后残留的结构偏差。低于阈值回退普通泊松。
FIDELITY_MIN_ALIGNMENT = 0.72

# 照搬保真的人脸尺寸下限（像素，人脸框短边）。
# 96px 级别的小图人脸上，唇缘只有十来个像素，关键点本身就有 2-3px 抖动，
# 照搬等于把噪声原样放大，贴出来比泊松还糊。低于这个尺寸直接走稳妥路径。
MIN_FIDELITY_FACE_PX = 112

# 判断"是否同一张脸"只用刚性区域的关键点：鼻梁鼻尖鼻翼、两侧颧骨与
# 脸颊轮廓、眉心。刻意排除嘴和眼睛 —— 表情不同时这两处天然位移很大，
# 而表情不同正是要迁移的目标，不能拿它当"脸不一样"的证据。
_IDENTITY_LANDMARKS = (
    168, 6, 197, 195, 5, 4, 1, 2, 9, 8,
    234, 127, 162, 21, 54, 103, 67,
    454, 356, 389, 251, 301, 284, 332,
)
# 与 face_mesh.py 一致的区域索引与外扩比例，用于变换后重算包围盒。
_LM_LEFT_EYE = (33, 133, 159, 145, 158, 153)
_LM_RIGHT_EYE = (362, 263, 386, 374, 387, 380)
_LM_MOUTH = (0, 13, 14, 17, 61, 291, 78, 308, 62, 292)
_LM_FACE = (10, 152, 234, 454, 323, 93, 351, 137, 345, 352)

# 外唇闭合环（上唇 61→291，下唇 291→61）。照搬时沿唇缘取蒙版，
# 而不是用一个矩形嘴框 —— 矩形框会连人中、下巴的皮肤一起搬过来，
# 而那张皮肤在参考图里带着笑出来的阴影，贴到底图平整的下巴上就是假阴影。
_LM_OUTER_LIP = (
    61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291,
    375, 321, 405, 314, 17, 84, 181, 91, 146,
)

# 内唇一圈，只在"中间强度做形变插值"时当控制点用。
# 张开度由它们决定：闭嘴时 13/14 几乎重合，大笑时相距 30px 以上，
# 光靠外唇轮廓压不住张开度（外唇包围盒高度几乎不随表情变）。
_LM_INNER_LIP = (13, 14, 78, 308, 82, 312, 87, 317)
_LM_LIP_WARP = _LM_OUTER_LIP + _LM_INNER_LIP


def _map_box(box, src_shape, dst_shape):
    """把人脸框按比例从 src 尺寸映射到 dst 尺寸。"""
    sx = dst_shape[1] / src_shape[1]
    sy = dst_shape[0] / src_shape[0]
    x1, y1, x2, y2 = box
    return (
        int(round(x1 * sx)), int(round(y1 * sy)),
        int(round(x2 * sx)), int(round(y2 * sy)),
    )


def _match_patch_color(
    patch: np.ndarray, target: np.ndarray, strength: float = 1.0
) -> np.ndarray:
    """把 patch 的 LAB 均值对齐到 target，消除贴片色差。

    strength=0 不做对齐，strength=1 完全对齐。
    """
    strength = float(np.clip(strength, 0.0, 1.0))
    if strength <= 0:
        return patch
    patch_lab = cv2.cvtColor(patch, cv2.COLOR_BGR2LAB).astype(np.float32)
    target_lab = cv2.cvtColor(target, cv2.COLOR_BGR2LAB).astype(np.float32)
    for channel in range(3):
        delta = target_lab[:, :, channel].mean() - patch_lab[:, :, channel].mean()
        patch_lab[:, :, channel] += delta * strength
    patch_lab = np.clip(patch_lab, 0, 255).astype(np.uint8)
    return cv2.cvtColor(patch_lab, cv2.COLOR_LAB2BGR)


def _alignment_score(base_face: dict, ref_face: dict) -> float:
    """评估两张图的人脸几何对齐度（0-1），用于决定是否允许照搬。

    照搬要求两张图的脸/嘴位置几乎重合；差异大时直接贴会错位出补丁。
    综合三个指标：脸框 IoU、嘴框中心偏移（按脸宽归一）、嘴框尺寸比。
    没有关键点（启发式检测）时返回 0，走稳妥路径。
    """
    base_lm, ref_lm = base_face.get("landmarks"), ref_face.get("landmarks")
    if not base_lm or not ref_lm:
        return 0.0

    def _iou(a, b) -> float:
        ax1, ay1, ax2, ay2 = a
        bx1, by1, bx2, by2 = b
        inter = max(0, min(ax2, bx2) - max(ax1, bx1)) * max(0, min(ay2, by2) - max(ay1, by1))
        area_a = max(1, (ax2 - ax1) * (ay2 - ay1))
        area_b = max(1, (bx2 - bx1) * (by2 - by1))
        return inter / max(1, area_a + area_b - inter)

    face_iou = _iou(base_face["box"], ref_face["box"])

    bm, rm = base_lm["mouth"], ref_lm["mouth"]
    bcx, bcy = (bm[0] + bm[2]) / 2, (bm[1] + bm[3]) / 2
    rcx, rcy = (rm[0] + rm[2]) / 2, (rm[1] + rm[3]) / 2
    face_w = max(1, base_face["box"][2] - base_face["box"][0])
    offset = ((bcx - rcx) ** 2 + (bcy - rcy) ** 2) ** 0.5 / face_w
    center_score = max(0.0, 1.0 - offset / 0.12)

    bw, bh = max(1, bm[2] - bm[0]), max(1, bm[3] - bm[1])
    rw, rh = max(1, rm[2] - rm[0]), max(1, rm[3] - rm[1])
    size_score = min(bw / rw, rw / bw, bh / rh, rh / bh)

    return round(0.5 * face_iou + 0.3 * center_score + 0.2 * size_score, 3)


def _fit_similarity(src_pts, dst_pts):
    """无镜像的相似变换最小二乘拟合（Umeyama 闭式解），返回 2x3 矩阵。

    特意不用 cv2.estimateAffinePartial2D：它内部走 RANSAC/LMEDS 鲁棒估计，
    会把"形状对不上"的关键点当成离群点剔除，残差被压到接近 0，结果任何
    两张脸都能拟合上，判别器就失效了。这里要求所有点都参与拟合，
    残差才真实反映两张脸的形状差异。
    """
    src = np.asarray(src_pts, dtype=np.float64)
    dst = np.asarray(dst_pts, dtype=np.float64)
    if len(src) < 3 or len(src) != len(dst):
        return None

    src_mean, dst_mean = src.mean(axis=0), dst.mean(axis=0)
    src_c, dst_c = src - src_mean, dst - dst_mean
    src_var = float((src_c ** 2).sum()) / len(src)
    if src_var < 1e-9:
        return None

    cov = src_c.T @ dst_c / len(src)
    u, singular, vt = np.linalg.svd(cov)
    # 只允许旋转、不允许镜像：行列式为负时翻转最小奇异值方向
    sign = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
    rotation = vt.T @ np.diag([1.0, sign]) @ u.T
    scale = float(singular @ np.array([1.0, sign])) / src_var
    shift = dst_mean - scale * (rotation @ src_mean)
    return np.hstack([scale * rotation, shift.reshape(2, 1)])


def _rigid_pairs(base_lm: dict, ref_lm: dict):
    """取出两图共有的刚性关键点对，用于拟合变换与评估残差。"""
    if not base_lm or not ref_lm:
        return None, None
    base_pts, ref_pts = base_lm.get("points"), ref_lm.get("points")
    if not base_pts or not ref_pts:
        return None, None
    limit = min(len(base_pts), len(ref_pts))
    indices = [i for i in _IDENTITY_LANDMARKS if i < limit]
    if len(indices) < 6:
        return None, None
    return [ref_pts[i] for i in indices], [base_pts[i] for i in indices]


def _identity_score(base_lm: dict | None, ref_lm: dict | None) -> float:
    """估计"这两张图是不是同一张脸"（0-1，越高越像）。

    做法：用刚性关键点拟合相似变换，再看对齐之后剩下的平均偏差，按脸宽
    归一化。同一个人换站位/远近/轻微转头，残差接近 0；换一个人，五官
    比例对不上，残差会明显变大。

    这跟 _alignment_score 的区别很关键：后者算的是两张原图里人脸框的
    绝对位置重合度，等价于"构图是否一样"，因此同一个人站偏一点就会被
    判成不能照搬。
    """
    src, dst = _rigid_pairs(base_lm, ref_lm)
    if not src:
        return 0.0
    matrix = _fit_similarity(src, dst)
    if matrix is None:
        return 0.0
    moved = np.asarray(src, np.float64) @ matrix[:, :2].T + matrix[:, 2]
    residual = float(np.linalg.norm(moved - np.asarray(dst, np.float64), axis=1).mean())
    face_w = max(1.0, float(base_lm["face"][2] - base_lm["face"][0]))
    ratio = residual / face_w
    # 实测标定：同一张脸做平移/缩放/旋转，残差约 0.6%~0.8% 脸宽；
    # 五官比例被改动 12% 以上时残差升到 2.4%，改 28% 时 4.6%。
    # 所以 0.5% 以内算完全同一张脸，3% 以上判为不同人；
    # 阈值 0.72 对应残差约 1.2% 脸宽 —— 只放行"形状真的没变"的情况。
    return round(float(np.clip(1.0 - (ratio - 0.005) / 0.025, 0.0, 1.0)), 3)


def _ref_to_base_matrix(base_lm: dict | None, ref_lm: dict | None):
    """拟合把参考图坐标映射到底图坐标系的相似变换矩阵。"""
    src, dst = _rigid_pairs(base_lm, ref_lm)
    if not src:
        return None
    return _fit_similarity(src, dst)


def _is_near_identity(matrix) -> bool:
    """矩阵是否接近单位变换 —— 是的话跳过重采样，避免无谓的插值模糊。"""
    if matrix is None:
        return False
    return (
        abs(matrix[0, 0] - 1) < 0.004 and abs(matrix[0, 1]) < 0.004
        and abs(matrix[1, 0]) < 0.004 and abs(matrix[1, 1] - 1) < 0.004
        and abs(matrix[0, 2]) < 2.0 and abs(matrix[1, 2]) < 2.0
    )


def _warp_to_base(image: np.ndarray, matrix, shape) -> np.ndarray:
    """按矩阵把参考图变换到底图坐标系，边缘复制填充避免引入黑边。"""
    height, width = shape[:2]
    return cv2.warpAffine(
        image, matrix, (width, height),
        flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE,
    )


def _transform_landmarks(landmarks: dict, matrix, shape) -> dict:
    """用矩阵变换关键点，并按变换后的点重算眼/嘴/脸包围盒。"""
    height, width = shape[:2]
    points = np.asarray(landmarks["points"], dtype=np.float64)
    moved = points @ matrix[:, :2].T + matrix[:, 2]
    pts = [
        (float(np.clip(x, 0, width - 1)), float(np.clip(y, 0, height - 1)))
        for x, y in moved
    ]

    def _box(indices, pad_x: float, pad_y: float):
        xs = [pts[i][0] for i in indices if i < len(pts)]
        ys = [pts[i][1] for i in indices if i < len(pts)]
        if not xs or not ys:
            return (0, 0, width, height)
        x1, x2, y1, y2 = min(xs), max(xs), min(ys), max(ys)
        pad_w, pad_h = (x2 - x1) * pad_x, (y2 - y1) * pad_y
        return (
            int(max(0, x1 - pad_w)), int(max(0, y1 - pad_h)),
            int(min(width, x2 + pad_w)), int(min(height, y2 + pad_h)),
        )

    return {
        "source": landmarks.get("source", "mediapipe"),
        "count": len(pts),
        "points": [(int(x), int(y)) for x, y in pts],
        "face": _box(_LM_FACE, 0.10, 0.10),
        "eyes": _box(_LM_LEFT_EYE + _LM_RIGHT_EYE, 0.35, 0.55),
        "mouth": _box(_LM_MOUTH, 0.25, 0.35),
    }


def _face_short_side(face: dict | None) -> int:
    """人脸框短边像素数，用来判断这张脸的细节够不够支撑照搬。"""
    if not face:
        return 0
    box = face.get("box")
    if not box and face.get("landmarks"):
        box = face["landmarks"].get("face")
    if not box:
        return 0
    return int(min(max(0, box[2] - box[0]), max(0, box[3] - box[1])))


def _mouth_openness(landmarks: dict | None) -> float:
    """嘴部开合比 = 上下内唇间距 / 嘴宽。

    闭嘴约 0.02~0.05，露齿大笑可到 0.3 以上。用来判断参考表情比底图
    夸张多少：差距过大时照搬会把牙齿面积放大，看起来像贴了张嘴，
    这种情况该提前提示，而不是等用户看到结果才发现不对。
    """
    if not landmarks:
        return 0.0
    points = landmarks.get("points")
    if not points or len(points) <= 291:
        return 0.0
    width = abs(points[61][0] - points[291][0]) or 1.0
    height = abs(points[13][1] - points[14][1])
    return round(float(height / width), 3)


def _face_feature_window(box) -> tuple[int, int, int, int]:
    """从人脸框取眼眉到嘴的区域，不覆盖下巴和脖子。"""
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    return (
        int(x1 + 0.16 * w), int(y1 + 0.20 * h),
        int(x1 + 0.84 * w), int(y1 + 0.86 * h),
    )


def _soft_region_mask(shape, box, blur_radius):
    x1, y1, x2, y2 = box
    mask = np.zeros(shape[:2], dtype=np.uint8)
    mask[y1:y2, x1:x2] = 255
    return cv2.GaussianBlur(mask, (0, 0), blur_radius)


def _lip_rect(lip_points, pad: int):
    """外唇多边形的包围盒，四周各留 pad 像素。"""
    xs = [p[0] for p in lip_points]
    ys = [p[1] for p in lip_points]
    return (
        int(min(xs)) - pad, int(min(ys)) - pad,
        int(max(xs)) + pad + 1, int(max(ys)) + pad + 1,
    )


def _lip_mask(lip_points, rect, dilate: int, feather: float) -> np.ndarray:
    """在 rect 局部坐标系里画外唇多边形蒙版（可膨胀、可羽化）。"""
    x0, y0, x1, y1 = rect
    width, height = max(1, x1 - x0), max(1, y1 - y0)
    pts = np.array(
        [[int(round(x - x0)), int(round(y - y0))] for x, y in lip_points], np.int32
    )
    mask = np.zeros((height, width), np.uint8)
    cv2.fillPoly(mask, [pts], 255)
    if dilate > 0:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (dilate * 2 + 1,) * 2)
        mask = cv2.dilate(mask, kernel)
    if feather > 0:
        mask = cv2.GaussianBlur(mask, (0, 0), feather)
    return mask


def _warp_lip_patch(patch: np.ndarray, src_pts, dst_pts, sigma: float = 25.0) -> np.ndarray:
    """按控制点把参考唇区形变到插值后的位置（精确 RBF 插值）。

    三条弯路都在这一个函数里踩过，记下来免得重走：
    1. 只给外唇 20 点不够 —— 外唇包围盒高度几乎不随表情变（实测参考 102px、
       闭嘴 73px），唇内张开度根本压不下来；
    2. 高斯加权平均不行 —— 上下唇位移方向相反，加权后在唇内互相抵消，
       0.25 强度的内唇张开度就已经等于满强度；
    3. 整块仿射缩放也不行 —— 外唇只需压 15%，内唇张开要压 100%，
       一个缩放比表达不了。
    正解是同时用外唇和内唇做控制点、解线性系统做精确插值：
    外唇点主导唇缘、内唇点主导张开度，中间平滑过渡。
    """
    if patch.size == 0 or len(src_pts) < 3 or len(src_pts) != len(dst_pts):
        return patch

    src = np.array(src_pts, dtype=np.float64)
    dst = np.array(dst_pts, dtype=np.float64)
    # 位移场必须定义在「目标位置」上：dst 处要往 src 取像素，
    # 所以 disp(dst) = dst - src，采样时 map = dst - disp = src。
    # 定义在 src 上会引入二阶误差，实测张开度只能压下一半。
    ctrl = dst
    disp_values = dst - src
    n = len(ctrl)
    sigma = max(8.0, float(sigma))

    diff = ctrl[:, None, :] - ctrl[None, :, :]
    dist_sq = np.sum(diff ** 2, axis=2)
    kern = np.exp(-dist_sq / (2.0 * sigma * sigma))
    poly = np.column_stack([np.ones(n), ctrl[:, 0], ctrl[:, 1]])

    system = np.zeros((n + 3, n + 3), dtype=np.float64)
    system[:n, :n] = kern
    system[:n, n:] = poly
    system[n:, :n] = poly.T

    h, w = patch.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    query = np.stack([xx.ravel(), yy.ravel()], axis=1).astype(np.float64)
    q_dist = np.sum((query[:, None, :] - ctrl[None, :, :]) ** 2, axis=2)
    q_kern = np.exp(-q_dist / (2.0 * sigma * sigma))

    sampled = []
    for axis in (0, 1):
        rhs = np.zeros(n + 3, dtype=np.float64)
        rhs[:n] = disp_values[:, axis]
        try:
            solved = np.linalg.solve(system, rhs)
        except np.linalg.LinAlgError:
            solved = np.linalg.lstsq(system, rhs, rcond=None)[0]
        weights, affine = solved[:n], solved[n:]
        disp = q_kern @ weights + affine[0] + query @ affine[1:]
        sampled.append(query[:, axis] - disp)

    # 位移越界时钳到 patch 内，避免 remap 采到边界外的空白
    map_x = np.clip(sampled[0], 0, w - 1).reshape(h, w).astype(np.float32)
    map_y = np.clip(sampled[1], 0, h - 1).reshape(h, w).astype(np.float32)
    try:
        return cv2.remap(patch, map_x, map_y, cv2.INTER_LINEAR)
    except cv2.error:
        return patch


def _ring_color_offset(patch: np.ndarray, target: np.ndarray, core, ring) -> tuple:
    """只用「唇外那一圈皮肤」估 LAB 三通道偏移。

    唇内不能参与：参考图张着嘴，牙齿高光会把整块嘴唇拉亮，结果是牙齿过曝。
    唇外一圈两图都是皮肤，比较才有意义。
    只做平移不做缩放：保留参考的上唇阴影和牙齿层次，不抹平结构。
    只修 L 不够 —— 参考图与底图的唇周肤色 a/b 差一点，泊松就会把它变成
    一道可见的色块（实测低强度时下唇下方出现月牙形浅印）。
    """
    band = (ring > 96) & (core < 64)
    if int(band.sum()) < 50:
        return (0.0, 0.0, 0.0)
    patch_lab = cv2.cvtColor(patch, cv2.COLOR_BGR2LAB).astype(np.float32)
    target_lab = cv2.cvtColor(target, cv2.COLOR_BGR2LAB).astype(np.float32)
    return tuple(
        float(target_lab[band, c].mean() - patch_lab[band, c].mean())
        for c in range(3)
    )


def _shift_lab(patch: np.ndarray, offsets, gain: float = 0.8) -> np.ndarray:
    """在 LAB 空间按偏移平移色度与亮度，保留全部纹理与梯度。"""
    lab = cv2.cvtColor(patch, cv2.COLOR_BGR2LAB).astype(np.float32)
    for channel, offset in enumerate(offsets):
        if abs(offset) > 0.5:
            lab[:, :, channel] = np.clip(lab[:, :, channel] + offset * gain, 0, 255)
    return cv2.cvtColor(lab.astype(np.uint8), cv2.COLOR_LAB2BGR)


def _blend_lips(
    result: np.ndarray,
    expression_ref: np.ndarray,
    lip_points,
    strength: float,
    color_strength: float,
    lip_ctrl=None,
) -> tuple[np.ndarray, str]:
    """照搬保真的正解：唇与牙齿 1:1 原样贴，只有唇缘外一圈走泊松。

    旧做法是把参考图的嘴框整体缩放进"底图的嘴框"。底图闭嘴、参考大笑时
    两者嘴框差很多（实测 252x41 对 208x31），缩放后等于把笑开的嘴塞进
    闭嘴的框里，整张嘴角小一圈、牙齿变细，观感就是"嘴很怪"。
    现在改三件事：
    1. 不缩放 —— 参考图已经做过相似变换对齐，唇形大小本来就该保留参考的；
    2. 蒙版沿外唇多边形走，不碰人中和下巴，不会把笑出的假阴影一起搬过来；
    3. 唇体不做亮度重解，保留参考的上唇阴影和牙齿层次（泊松会把它抹平）。

    中间强度（0 < strength < 1）过去的做法是把贴好的整块按浓度半透明叠回去，
    于是底图旧唇线与参考新唇线各占一半浓度同时可见 —— 用户看到的是"两道唇线"。
    现在改成形变插值：外唇和内唇控制点都按 strength 在"底图"与"参考"之间
    线性取值，patch 用精确 RBF 搬过去，核心区始终 100% 覆盖。强度于是表达为
    "唇形变了多少"，而不是"盖了多厚"，不会再出现重影。

    lip_ctrl: (参考侧控制点, 底图侧控制点)，外唇在前、内唇在后，点数相同。
    """
    height, width = result.shape[:2]
    s = float(np.clip(strength, 0.0, 1.0))

    interpolating = (
        lip_ctrl is not None
        and s < 0.999
        and len(lip_ctrl[0]) == len(lip_ctrl[1])
        and len(lip_ctrl[0]) >= len(lip_points)
    )
    if interpolating and s < 0.12:
        # 强度低到几乎看不出变化时，硬贴只会把参考唇色抹上来，不如不动。
        return result, "skipped-too-weak"

    ref_all, base_all = lip_ctrl if interpolating else (None, None)
    mixed_all = None
    mixed_points = list(lip_points)
    if interpolating:
        mixed_all = [
            (p[0] * s + q[0] * (1 - s), p[1] * s + q[1] * (1 - s))
            for p, q in zip(ref_all, base_all)
        ]
        mixed_points = mixed_all[: len(lip_points)]

    # 外接框要同时容得下参考唇与插值后的唇。只按插值唇取框会把参考唇
    # 裁掉一块，形变基准随之错位（实测压缩完全失效）。
    def _span(pts):
        return max(p[0] for p in pts) - min(p[0] for p in pts)

    lip_w = max(1.0, _span(lip_points), _span(mixed_points))
    pad = int(max(14, lip_w * 0.10))
    frame_points = list(lip_points) + list(mixed_points) + list(ref_all or [])
    x0, y0, x1, y1 = _lip_rect(frame_points, pad)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(width, x1), min(height, y1)
    if x1 - x0 < 8 or y1 - y0 < 6:
        return result, "skipped-out-of-bounds"

    rect = (x0, y0, x1, y1)
    patch = expression_ref[y0:y1, x0:x1]
    target = result[y0:y1, x0:x1]
    if patch.shape != target.shape:
        return result, "skipped-shape-mismatch"

    if interpolating:
        src_local = [(p[0] - x0, p[1] - y0) for p in ref_all]
        dst_local = [(p[0] - x0, p[1] - y0) for p in mixed_all]
        # sigma 必须压得很小（唇宽 3.5%，实测 8px 左右）。RBF 精确插值
        # 虽然保证控制点到位，但影响范围一大，唇外面的位移就失控 ——
        # 实测 sigma>=27 时唇下方被拉进来一组"重复的牙齿"，
        # sigma=8 才只剩一条自然的窄牙缝。
        sigma = max(6.0, min(10.0, lip_w * 0.035))
        warped = _warp_lip_patch(patch, src_local, dst_local, sigma)
        # 形变只作用在唇上。整块 patch 一起缩放会把唇外皮肤也压进去，
        # 泊松过渡区拿压缩过的皮肤做梯度参考，唇下会留下一道浅色月牙印。
        zone = _lip_mask(
            mixed_points, rect,
            dilate=int(max(4, lip_w * 0.04)),
            feather=max(3.0, lip_w * 0.025),
        ).astype(np.float32)[..., None] / 255.0
        patch = (
            warped.astype(np.float32) * zone
            + patch.astype(np.float32) * (1 - zone)
        ).astype(np.uint8)

    core = _lip_mask(mixed_points, rect, dilate=3, feather=2)
    ring_px = int(max(6, lip_w * 0.05))
    ring = _lip_mask(mixed_points, rect, dilate=ring_px, feather=max(2.0, ring_px / 2))

    patch = patch.copy()
    offsets = _ring_color_offset(patch, target, core, ring)
    if color_strength > 0:
        patch = _shift_lab(patch, offsets, gain=0.8 * min(1.0, color_strength))

    pw, ph = patch.shape[1], patch.shape[0]
    blended = poisson_blend(result, patch, ring, (x0 + pw // 2, y0 + ph // 2))
    alpha = (core.astype(np.float32) / 255.0)[..., None]
    region = blended[y0:y1, x0:x1].astype(np.float32)
    blended[y0:y1, x0:x1] = (
        patch.astype(np.float32) * alpha + region * (1 - alpha)
    ).astype(np.uint8)

    # 走到这里说明没有底图唇点可用（旧调用），退回浓度混合；
    # 有底图唇点时强度已经通过形变表达，不再二次稀释。
    if s < 0.999 and not interpolating:
        blended = alpha_blend(
            result, blended,
            _soft_region_mask(result.shape, rect, max(2, ring_px // 2)),
            s,
        )
    tag = "lip" if not interpolating else f"blend{int(round(s * 100))}"
    return blended, f"fidelity-{pw}x{ph}-{tag}"


def _blend_one_region(
    result: np.ndarray,
    expression_ref: np.ndarray,
    ref_window,
    base_window,
    strength: float,
    feather: int,
    color_strength: float,
    blend_mode: str,
    fidelity: bool = False,
    lip_points=None,
    lip_ctrl=None,
) -> tuple[np.ndarray, str]:
    """把一个参考区域融合到结果图的对应区域。

    fidelity=True 时走照搬保真：参考图已对齐，沿唇缘 1:1 贴，
    只有唇缘外一圈泊松过渡（见 _blend_lips）。
    没给唇缘轮廓时退回等比缩放 + 泊松，仍然不会把嘴压扁。
    lip_ctrl 给的是唇部控制点对，用于中间强度做形变插值。
    """
    if fidelity and lip_points:
        return _blend_lips(
            result, expression_ref, lip_points, strength, color_strength,
            lip_ctrl=lip_ctrl,
        )

    rx1, ry1, rx2, ry2 = ref_window
    patch = expression_ref[max(0, ry1):ry2, max(0, rx1):rx2]
    if patch.size == 0:
        return result, "skipped-empty-patch"

    dx1, dy1, dx2, dy2 = base_window
    dst_w, dst_h = max(1, dx2 - dx1), max(1, dy2 - dy1)
    # 等比缩放：只按宽度定比例，高度跟着长。
    # 按框强制缩放会把"张开的嘴"塞进"闭嘴的框"，垂直压扁三成。
    ratio = dst_w / patch.shape[1]
    new_w = dst_w
    new_h = max(1, int(round(patch.shape[0] * ratio)))
    patch = cv2.resize(patch, (new_w, new_h), interpolation=cv2.INTER_AREA)
    center_x = (dx1 + dx2) / 2
    center_y = (dy1 + dy2) / 2
    oy1 = int(round(center_y - new_h / 2))
    ox1 = int(round(center_x - new_w / 2))
    # 越界部分裁掉 patch 对应边，再夹到画布内
    top, left = max(0, -oy1), max(0, -ox1)
    oy1, ox1 = max(0, oy1), max(0, ox1)
    oy2 = min(result.shape[0], oy1 + new_h - top)
    ox2 = min(result.shape[1], ox1 + new_w - left)
    patch = patch[top:top + (oy2 - oy1), left:left + (ox2 - ox1)]
    ph, pw = oy2 - oy1, ox2 - ox1
    if ph <= 0 or pw <= 0:
        return result, "skipped-out-of-bounds"

    patch = patch[:ph, :pw]
    target = result[oy1:oy2, ox1:ox2]
    if not fidelity:
        patch = _match_patch_color(patch, target, color_strength)

    # 椭圆蒙版 + 羽化：半径必须按「区域尺寸」而非整图尺寸计算。
    # 早期版本用整图短边 * 3% = 30px，对 83px 高的嘴部区域过大，
    # 高斯模糊扩散到矩形外，patch 边缘 mask 值偏高，留下直线接缝。
    max_blur = max(2, int(min(pw, ph) * 0.08))
    blur_radius = max(1, min(feather, max_blur))
    margin = blur_radius * 3
    axis_w = max(2, pw / 2 - margin)
    axis_h = max(2, ph / 2 - margin)
    center = ((ox1 + ox2) / 2, (oy1 + oy2) / 2)
    region_mask = np.zeros((ph, pw), dtype=np.uint8)
    cv2.ellipse(
        region_mask,
        (pw // 2, ph // 2),
        (int(axis_w), int(axis_h)),
        0, 0, 360, 255, -1,
    )
    region_mask = cv2.GaussianBlur(region_mask, (0, 0), blur_radius)
    # 强制边缘淡出：patch 最外圈若干像素的 mask 归零，
    # 保证即使 warp 后内容错位也不会有硬切边界。
    edge = max(1, blur_radius)
    region_mask[:edge, :] = 0
    region_mask[-edge:, :] = 0
    region_mask[:, :edge] = 0
    region_mask[:, -edge:] = 0

    if blend_mode == "poisson" or fidelity:
        blended = poisson_blend(result, patch, region_mask, (int(center[0]), int(center[1])))
    elif blend_mode == "multiband":
        blended = multi_band_blend(result, patch, region_mask, (int(center[0]), int(center[1])))
    else:
        full_mask = np.zeros(result.shape[:2], dtype=np.uint8)
        full_mask[oy1:oy2, ox1:ox2] = region_mask
        overlay = result.copy()
        overlay[oy1:oy2, ox1:ox2] = patch
        blended = alpha_blend(result, overlay, full_mask, strength)

    if blend_mode != "alpha" and not fidelity:
        # 泊松/多频段本身没有强度控制，用结果与原图再混一次实现强度。
        blended = alpha_blend(
            result, blended,
            _soft_region_mask(result.shape, (ox1, oy1, ox2, oy2), blur_radius),
            strength,
        )
    elif fidelity and strength < 0.999:
        # 照搬也要让"嘴部强度"有意义：1.0 = 原样拷贝，0.6 = 六成参考嘴 + 四成底图。
        # 只在强度小于 1 时才混，避免默认路径被二次混合削弱（那是老问题）。
        blended = alpha_blend(
            result, blended,
            _soft_region_mask(result.shape, (ox1, oy1, ox2, oy2), blur_radius),
            strength,
        )

    tag = "fidelity" if fidelity else blend_mode
    return blended, f"{tag}-{pw}x{ph}-blur{blur_radius}"


def _transfer_one_face(
    result: np.ndarray,
    expression_ref: np.ndarray,
    base_face: dict,
    ref_face: dict,
    strength: float = 0.6,
    feather: int = 9,
    color_strength: float = 1.0,
    eye_strength: float | None = None,
    mouth_strength: float | None = None,
    blend_mode: str = "alpha",
    warp_strength: float = 0.0,
) -> tuple[np.ndarray, dict]:
    """把参考图中一张脸的表情（眼/嘴）迁移到结果图对应位置的人脸。

    有关键点时：眼/嘴分区融合，嘴部可选 RBF 变形贴合底图。
    无关键点时：回退到整块面部特征窗。
    """
    info = {
        "base_face_source": base_face["source"],
        "ref_face_source": ref_face["source"],
        "regions": {},
        "blend_mode": blend_mode,
    }

    if blend_mode not in BLEND_MODES:
        blend_mode = "alpha"

    base_lm = base_face.get("landmarks")
    ref_lm = ref_face.get("landmarks")

    # 照搬保真：先把参考图做一次人脸归一化（相似变换对齐到底图坐标系），
    # 再用对齐后的结构残差判断"是不是同一张脸"。
    # 这样同一个人换了站位/远近/轻微转头不再被误判成"不能照搬"，
    # 而根本不是同一个人时仍然会被拦下，回退稳妥路径。
    # auto 模式复用同一套判定，只是把"是同一张脸就照搬、不是就走泊松"
    # 的取舍交给程序，省得用户自己判断照片像不像。
    fidelity_active = False
    auto_mode = blend_mode == "auto"
    if blend_mode in ("fidelity", "auto"):
        info["alignment_score"] = _alignment_score(base_face, ref_face)
        info["mouth_openness"] = {
            "base": _mouth_openness(base_lm),
            "ref": _mouth_openness(ref_lm),
        }
        identity = _identity_score(base_lm, ref_lm)
        info["identity_score"] = identity

        # 小脸门槛：唇缘只有十来个像素时，关键点抖动和照搬误差是同一量级，
        # 照搬会把噪声原样放大，结果比泊松更糊。这里直接不放行。
        face_side = min(_face_short_side(base_face), _face_short_side(ref_face))
        info["face_short_side"] = face_side
        too_small = 0 < face_side < MIN_FIDELITY_FACE_PX

        matrix = (
            _ref_to_base_matrix(base_lm, ref_lm)
            if identity > 0 and not too_small
            else None
        )
        if matrix is not None and identity >= FIDELITY_MIN_ALIGNMENT:
            if not _is_near_identity(matrix):
                # 构图本来就有差异：先归一化，再照搬，patch 几乎不用二次缩放
                expression_ref = _warp_to_base(expression_ref, matrix, result.shape)
                ref_lm = _transform_landmarks(ref_lm, matrix, result.shape)
                ref_face = {
                    "box": ref_lm["face"],
                    "source": ref_lm["source"],
                    "confidence": "high",
                    "landmarks": ref_lm,
                }
                info["normalized_ref"] = True
            fidelity_active = True
        info["fidelity_active"] = fidelity_active
        info["resolved_blend_mode"] = "fidelity" if fidelity_active else "poisson"
        if fidelity_active:
            # 照搬的几何方式：参考图已对齐，沿唇缘 1:1 贴，不做缩放
            info["fidelity_geometry"] = "lip-1to1"
        if auto_mode:
            info["auto_decision"] = info["resolved_blend_mode"]
        if not fidelity_active:
            messages = []
            if too_small:
                # 小脸是唯一原因时不要再叠一句"结构差异较大"，那是另一码事，
                # 会让用户以为照片不是同一个人（实测 0.842 的同脸置信度本可照搬）。
                messages.append(
                    f"人脸像素太小（短边约 {face_side}px，低于 {MIN_FIDELITY_FACE_PX}px），"
                    "唇部细节不足以照搬，已改用稳妥泊松融合"
                )
            elif auto_mode:
                messages.append(
                    f"自动模式：两张照片的人脸结构差异较大（同脸置信度 {identity}），"
                    "已选用稳妥泊松融合，避免照搬贴歪"
                )
            else:
                messages.append(
                    f"两张图的人脸结构差异较大（同脸置信度 {identity}），"
                    "已回退普通泊松融合，硬照搬会贴歪"
                )
            info["warnings"] = messages
        else:
            openness = info["mouth_openness"]
            gap = openness["ref"] - openness["base"]
            # 0.15 左右是正常大笑（底图闭嘴、参考开口笑），属于想要的效果，
            # 不报警；到 0.20 以上才是"血盆大口"量级，照搬会明显不协调。
            if gap > 0.20:
                info["warnings"] = [
                    f"参考图张嘴幅度明显大于底图（开合比 {openness['ref']} 对 "
                    f"{openness['base']}），照搬后牙齿占位会偏大，"
                    "可降低嘴部强度或开启嘴型变形来收窄"
                ]
            # 中间强度已改为形变插值（唇点在半途、核心区 100% 覆盖），
            # 不会再出现"两道唇线"，所以这里只说明语义，不再报风险。
            if 0.05 < (mouth_strength or 1.0) < 0.95:
                info.setdefault("warnings", []).append(
                    f"嘴部强度 {mouth_strength}：唇形在底图与参考之间插值，"
                    "表情改变幅度约为满强度的 "
                    f"{int(round((mouth_strength or 1.0) * 100))}%。"
                )
        blend_mode = "poisson"

    if eye_strength is None:
        eye_strength = strength
    if mouth_strength is None:
        # 没显式给强度时，嘴部一律默认 1.0 —— 同人与跨人必须一致。
        # 曾经写成"照搬走 1.0，否则跟 expression_strength（默认 0.6）"，
        # 结果同一句"用2的嘴"换成不同人的照片就自动淡了四成
        # （实测牙齿亮度 L* 205 → 182），被当成"像素融合的物理上限"记了很久。
        # "淡"是强度 0.6 稀释出来的，不是融合算法压的。
        mouth_strength = 1.0

    lip_polygon = None
    lip_ctrl = None
    if base_lm and ref_lm:
        # 嘴部可选关键点变形：先变形参考图，再取区域
        if warp_strength > 0:
            expression_ref = warp_mouth_region(
                expression_ref, ref_lm, base_lm, strength=warp_strength
            )
            info["mouth_warped"] = True
        if fidelity_active:
            polygon = [ref_lm["points"][i] for i in _LM_OUTER_LIP if i < len(ref_lm["points"])]
            if warp_strength > 0 and len(polygon) == len(_LM_OUTER_LIP):
                # 蒙版必须跟着嘴型一起变形，否则像素变形了、蒙版还停在原位，
                # 贴出来的就是一个错位的嘴。
                polygon = displace_points(polygon, ref_lm, base_lm, strength=warp_strength)
            if len(polygon) >= 8:
                lip_polygon = polygon
                # 中间强度的形变插值需要"参考侧 ↔ 底图侧"成对的控制点：
                # 外唇定唇缘、内唇定张开度。开了嘴型变形后参考唇已经被拉到
                # 与底图唇重合，两者插值没有意义，所以只在未开变形时提供。
                ref_pts = ref_lm["points"]
                base_pts = base_lm["points"]
                if (
                    warp_strength <= 0
                    and all(i < len(ref_pts) and i < len(base_pts) for i in _LM_LIP_WARP)
                ):
                    lip_ctrl = (
                        [ref_pts[i] for i in _LM_LIP_WARP],
                        [base_pts[i] for i in _LM_LIP_WARP],
                    )
        region_pairs = [
            ("eyes", ref_lm["eyes"], base_lm["eyes"], eye_strength),
            ("mouth", ref_lm["mouth"], base_lm["mouth"], mouth_strength),
        ]
    else:
        region_pairs = [
            ("feature", _face_feature_window(ref_face["box"]),
             _face_feature_window(base_face["box"]), strength),
        ]

    info["boxes"] = []
    for name, ref_window, base_window, region_strength in region_pairs:
        # 照搬只对嘴部启用：眼睛照搬容易带入参考图的眼部伪影，
        # 且嘴型是表情迁移的核心，眼睛仍走普通泊松。
        region_fidelity = fidelity_active and name == "mouth"
        result, status = _blend_one_region(
            result, expression_ref, ref_window, base_window,
            region_strength, feather, color_strength, blend_mode,
            fidelity=region_fidelity,
            lip_points=lip_polygon if region_fidelity else None,
            lip_ctrl=lip_ctrl if region_fidelity else None,
        )
        info["regions"][name] = status
        info["boxes"].append(tuple(int(v) for v in base_window))

    return result, info


def _box_center(face: dict) -> tuple[float, float]:
    """人脸框中心点坐标。"""
    x1, y1, x2, y2 = face["box"]
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0


def _match_expression_faces(base_faces, ref_faces, base_shape, ref_shape):
    """按位置匹配底图与表情参考中的人脸，支持 2 张及以上多人合影。

    两边数量相同时按从左到右一一对应（左→左、右→右）；
    数量不同时按归一化画面坐标的最近中心贪心配对，未匹配的人脸保持原样。
    返回 (pairs, unmatched_base, unmatched_ref)。
    """
    base_faces = sorted(base_faces, key=lambda f: _box_center(f)[0])
    ref_faces = sorted(ref_faces, key=lambda f: _box_center(f)[0])
    if not base_faces or not ref_faces:
        return [], len(base_faces), len(ref_faces)
    if len(base_faces) == len(ref_faces):
        return list(zip(base_faces, ref_faces)), 0, 0

    def _norm_center(face, shape):
        cx, cy = _box_center(face)
        height, width = shape[:2]
        return cx / max(1.0, float(width)), cy / max(1.0, float(height))

    base_centers = [_norm_center(face, base_shape) for face in base_faces]
    ref_centers = [_norm_center(face, ref_shape) for face in ref_faces]
    pairs = []
    used: set[int] = set()
    if len(base_faces) <= len(ref_faces):
        for bi, base_face in enumerate(base_faces):
            bx, by = base_centers[bi]
            candidates = [
                ((bx - ref_centers[ri][0]) ** 2 + (by - ref_centers[ri][1]) ** 2, ri)
                for ri in range(len(ref_faces))
                if ri not in used
            ]
            if not candidates:
                continue
            _, ri = min(candidates)
            used.add(ri)
            pairs.append((base_face, ref_faces[ri]))
    else:
        for ri, ref_face in enumerate(ref_faces):
            rx, ry = ref_centers[ri]
            candidates = [
                ((base_centers[bi][0] - rx) ** 2 + (base_centers[bi][1] - ry) ** 2, bi)
                for bi in range(len(base_faces))
                if bi not in used
            ]
            if not candidates:
                continue
            _, bi = min(candidates)
            used.add(bi)
            pairs.append((base_faces[bi], ref_face))
        pairs.sort(key=lambda pair: _box_center(pair[0])[0])
    return (
        pairs,
        len(base_faces) - len(pairs),
        len(ref_faces) - len(pairs),
    )


def apply_expression_transfer(
    base: np.ndarray,
    expression_ref: np.ndarray,
    strength: float = 0.6,
    feather: int = 9,
    color_strength: float = 1.0,
    eye_strength: float | None = None,
    mouth_strength: float | None = None,
    blend_mode: str = "alpha",
    warp_strength: float = 0.0,
) -> tuple[np.ndarray, dict]:
    """把表情参考的面部特征区域融到底图上。

    支持多人合影：检测底图与表情参考中的全部人脸，按位置匹配后逐张迁移
    （左对左、右对右；数量不同时按最近位置配对，未匹配的人脸保持底图原样）。
    单脸照片行为与旧版完全一致；顶层 info 字段取面积最大主脸的结果，
    ``faces`` 保存每一张人脸的明细，``face_count`` / ``multi_face`` 标记匹配情况。
    """
    base_faces = detect_faces(base)
    ref_faces = detect_faces(expression_ref)
    pairs, unmatched_base, unmatched_ref = _match_expression_faces(
        base_faces, ref_faces, base.shape, expression_ref.shape
    )

    result = base.copy()
    face_infos = []
    for index, (base_face, ref_face) in enumerate(pairs, start=1):
        result, face_info = _transfer_one_face(
            result, expression_ref, base_face, ref_face,
            strength, feather, color_strength, eye_strength, mouth_strength,
            blend_mode, warp_strength,
        )
        face_info["face_index"] = index
        face_info["base_box"] = tuple(int(v) for v in base_face["box"])
        face_info["ref_box"] = tuple(int(v) for v in ref_face["box"])
        face_infos.append(face_info)

    base_count, ref_count = len(base_faces), len(ref_faces)
    multi_face = base_count > 1 or ref_count > 1
    matched = len(face_infos)
    if not face_infos:
        return result, {
            "base_face_source": base_faces[0]["source"] if base_faces else "center",
            "ref_face_source": ref_faces[0]["source"] if ref_faces else "center",
            "regions": {},
            "boxes": [],
            "blend_mode": blend_mode,
            "face_count": {"base": base_count, "ref": ref_count, "matched": 0},
            "multi_face": multi_face,
            "faces": [],
        }

    def _area(face_info):
        x1, y1, x2, y2 = face_info["base_box"]
        return max(0, x2 - x1) * max(0, y2 - y1)

    primary = max(face_infos, key=_area)
    info = dict(primary)
    info["regions"] = dict(primary.get("regions") or {})
    info["boxes"] = list(primary.get("boxes") or [])
    info["face_count"] = {"base": base_count, "ref": ref_count, "matched": matched}
    info["multi_face"] = multi_face
    info["primary_face_index"] = primary["face_index"]
    info["faces"] = [dict(face_info) for face_info in face_infos]

    if multi_face:
        warnings = []
        if unmatched_base or unmatched_ref:
            warnings.append(
                f"底图检测到 {base_count} 张人脸、表情参考检测到 {ref_count} 张人脸，"
                f"已按位置匹配其中最接近的 {matched} 张，未匹配的人脸保持底图原样"
            )
        for face_info in face_infos:
            for message in face_info.get("warnings") or []:
                tagged = f"人脸{face_info['face_index']}：{message}"
                if tagged not in warnings:
                    warnings.append(tagged)
        info["warnings"] = warnings

    return result, info


def apply_lighting_transfer(
    base: np.ndarray,
    lighting_ref: np.ndarray,
    strength: float = 0.6,
) -> np.ndarray:
    """把光线参考的亮度与色温统计迁移到底图。

    在 LAB 空间匹配均值与标准差，属于统计级近似，不是物理重打光。
    """
    ref = resize_to_match(lighting_ref, base)
    base_lab = cv2.cvtColor(base, cv2.COLOR_BGR2LAB).astype(np.float32)
    ref_lab = cv2.cvtColor(ref, cv2.COLOR_BGR2LAB).astype(np.float32)

    strength = float(np.clip(strength, 0.0, 1.0))
    result = base_lab.copy()

    for channel in range(3):
        src_mean, src_std = base_lab[:, :, channel].mean(), base_lab[:, :, channel].std()
        ref_mean, ref_std = ref_lab[:, :, channel].mean(), ref_lab[:, :, channel].std()
        target_mean = src_mean + (ref_mean - src_mean) * strength
        target_std = src_std + (ref_std - src_std) * strength
        if src_std < 1e-3:
            result[:, :, channel] = target_mean
            continue
        result[:, :, channel] = np.clip(
            (base_lab[:, :, channel] - src_mean) / src_std * target_std + target_mean,
            0, 255,
        )

    result_lab = np.clip(result, 0, 255).astype(np.uint8)
    return cv2.cvtColor(result_lab, cv2.COLOR_LAB2BGR)


def compose_group(
    base_path,
    expression_path=None,
    lighting_path=None,
    output_dir=None,
    expression_strength: float = 0.6,
    lighting_strength: float = 0.6,
    feather: int = 9,
    color_strength: float = 1.0,
    eye_strength: float | None = None,
    mouth_strength: float | None = None,
    blend_mode: str = "alpha",
    warp_strength: float = 0.0,
    auto_fix: bool = False,
    save: bool = True,
) -> dict:
    """执行组内融合，返回结果路径与来源说明。

    auto_fix=True 时，生成后用质检模块评估；不达标则自动调整参数
    重新生成，最多 2 轮，并在 results 中记录修正过程。
    """
    base = load_image(base_path)

    details = {
        "engine": ENGINE_NAME,
        "base_path": str(Path(base_path).resolve()),
        "expression_path": None,
        "lighting_path": None,
        "local_only": True,
        "warnings": [],
        "quality": None,
        "fix_log": [],
    }

    expression_ref = load_image(expression_path) if expression_path else None
    lighting_ref = load_image(lighting_path) if lighting_path else None

    # 当前一轮使用的参数（自动修正会调整这些）
    params = {
        "expression_strength": expression_strength,
        "lighting_strength": lighting_strength,
        "color_strength": color_strength,
        "eye_strength": eye_strength,
        "mouth_strength": mouth_strength,
        "blend_mode": blend_mode,
        "warp_strength": warp_strength,
    }

    def _run_once(p: dict) -> tuple[np.ndarray, dict]:
        img = base.copy()
        expr_info = {}
        if expression_ref is not None:
            img, expr_info = apply_expression_transfer(
                img, expression_ref,
                p["expression_strength"], feather, p["color_strength"],
                p["eye_strength"], p["mouth_strength"],
                p["blend_mode"], p["warp_strength"],
            )
        if lighting_ref is not None:
            img = apply_lighting_transfer(img, lighting_ref, p["lighting_strength"])
        return img, expr_info

    result, expression_info = _run_once(params)
    details["expression_path"] = str(Path(expression_path).resolve()) if expression_path else None
    details["lighting_path"] = str(Path(lighting_path).resolve()) if lighting_path else None

    # 质检 + 自动修正
    if auto_fix and expression_ref is not None:
        from modules.quality_check import check_result

        for attempt in range(2):
            quality = check_result(
                base, result, expression_info=expression_info,
                boxes=expression_info.get("boxes"),
            )
            details["quality"] = quality
            if quality["passed"]:
                break

            issues = quality["issues"]
            change = None
            # 按最突出问题选择修正动作
            if any("接缝" in s for s in issues) and params["blend_mode"] != "multiband":
                params["blend_mode"] = "multiband"
                change = "接缝过高 → 切换多频段融合"
            elif any("肤色差异" in s for s in issues):
                params["color_strength"] = min(1.0, params["color_strength"] + 0.3)
                change = "色差过大 → 提高颜色对齐强度"
            elif any("偏移" in s for s in issues) and params["warp_strength"] > 0:
                params["warp_strength"] = max(0.0, params["warp_strength"] - 0.3)
                change = "五官偏移 → 降低嘴型变形强度"
            elif any("表情不协调" in s for s in issues):
                detail = quality.get("expression_detail") or {}
                res_open = float(detail.get("mouth_open", 1.0) or 0.0)
                cur_mouth = params["mouth_strength"]
                cur_val = 1.0 if cur_mouth is None else float(cur_mouth)
                if res_open < 0.12 and params["warp_strength"] > 0:
                    params["warp_strength"] = round(
                        max(0.0, params["warp_strength"] - 0.3), 2
                    )
                    change = (
                        f"嘴部张开不足 → 嘴型变形强度降到 {params['warp_strength']}"
                    )
                elif res_open < 0.12 and cur_val < 0.95:
                    params["mouth_strength"] = round(min(1.0, cur_val + 0.25), 2)
                    change = (
                        f"表情不协调 → 嘴部强度提高到 {params['mouth_strength']}"
                        "（避免牙齿压成暗缝）"
                    )
                elif params["color_strength"] < 0.999:
                    params["color_strength"] = round(
                        min(1.0, params["color_strength"] + 0.3), 2
                    )
                    change = "嘴部偏暗 → 提高颜色对齐强度"
                elif params["lighting_strength"] > 0.3:
                    params["lighting_strength"] = round(
                        max(0.0, params["lighting_strength"] - 0.2), 2
                    )
                    change = f"嘴部偏暗 → 光照强度降到 {params['lighting_strength']}"
                else:
                    params["mouth_strength"] = round(max(0.2, cur_val - 0.2), 2)
                    change = f"表情不协调 → 嘴部强度降到 {params['mouth_strength']}"
            else:
                # 眼/嘴分区之后，"总强度"只影响眼睛，降它画面几乎不变。
                # 真正决定表情像不像的是嘴部强度，自动修正必须动这个参数。
                current = params["mouth_strength"]
                if current is None:
                    current = 1.0
                params["mouth_strength"] = round(max(0.2, current - 0.2), 2)
                params["expression_strength"] = max(0.2, params["expression_strength"] - 0.2)
                change = f"综合质量偏低 → 嘴部强度降到 {params['mouth_strength']}"

            details["fix_log"].append(f"第{attempt + 1}轮：{change}（修正前 {quality['overall']} 分）")
            result, expression_info = _run_once(params)

        # 记录最终质检
        details["quality"] = check_result(
            base, result, expression_info=expression_info,
            boxes=expression_info.get("boxes"),
        )
        details["expression_info"] = expression_info

        # 两轮修正后仍未通过：先退回保守参数再试一次，仍不通过则保留底图。
        # 目的：宁可不做迁移，也不输出嘴部发暗/牙齿压成缝的怪图；页面会同步给出提示。
        if not details["quality"]["passed"]:
            prev_overall = details["quality"]["overall"]
            safe_params = dict(params)
            safe_params.update(
                mouth_strength=0.25,
                warp_strength=0.0,
                color_strength=1.0,
                lighting_strength=min(0.3, float(params["lighting_strength"])),
                blend_mode="alpha",
            )
            safe_result, safe_info = _run_once(safe_params)
            safe_quality = check_result(
                base, safe_result, expression_info=safe_info,
                boxes=safe_info.get("boxes"),
            )
            if safe_quality["passed"]:
                result, expression_info, params = safe_result, safe_info, safe_params
                details["quality"] = safe_quality
                details["expression_info"] = expression_info
                details["fix_log"].append(
                    f"第3轮：质检仍未通过 → 退回保守融合（嘴部 0.25 / 光照 ≤0.3）"
                    f"（修正前 {prev_overall} 分）"
                )
                details["warnings"].append(
                    "两张照片的嘴型差异较大，已自动退回保守融合；若效果仍不满意，建议换一张表情更接近的参考图。"
                )
            else:
                result = base.copy()
                expression_info = {
                    "change": "none",
                    "fallback": "kept_base",
                }
                base_quality = check_result(base, result)
                details["quality"] = base_quality
                details["expression_info"] = expression_info
                details["fix_log"].append(
                    "第3轮：质检仍未通过 → 保留底图，不做迁移"
                )
                details["warnings"].append(
                    "两张照片的嘴型差异过大，本次未执行表情迁移，已保留底图；请换一张表情更接近的参考图再试。"
                )

    if not auto_fix:
        details["expression_info"] = expression_info

    # 表情融合阶段的提示（照搬回退、张嘴幅度过大等）一并汇总到顶层，
    # 页面和调用方只读 details["warnings"] 就不会漏掉。
    for message in (expression_info or {}).get("warnings") or []:
        if message not in details["warnings"]:
            details["warnings"].append(message)

    if (expression_info.get("base_face_source") == "center"
            or expression_info.get("ref_face_source") == "center"):
        details["warnings"].append("未检测到清晰人脸，使用中心区域估计，表情融合效果有限")

    out_dir = Path(output_dir) if output_dir else GENERATED_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    output_path = None
    if save:
        filename = f"composition_{Path(base_path).stem}.png"
        output_path = out_dir / filename
        success, encoded = cv2.imencode(".png", result)
        if not success:
            raise ValueError("结果图编码失败")
        encoded.tofile(str(output_path))
        details["output_path"] = str(output_path.resolve())
    else:
        details["output_path"] = None

    details["image"] = to_pil(result)
    return details
