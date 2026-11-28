"""本地规则解析层回归测试。

这些用例是「训练语料」：覆盖真实用户可能说出的各种口语说法。
修改 command_parser.py 后跑一遍，确保没有解析退化。
运行：.venv/Scripts/python.exe -m unittest tests.test_command_parser -v
"""

import unittest

from modules.command_parser import ComposeCommand, need_llm, parse_command

LABELS = [
    "1_底图_自然光平和.jpg",
    "2_表情参考_大笑.jpg",
    "3_光线参考_暖光.jpg",
]


def idx(name):
    if name is None:
        return None
    return LABELS.index(name) + 1 if name in LABELS else "??"


# 格式：(指令, 底图序号, 表情序号, 光线序号, 路由, 表情强度或None)
# 语料按类别分组，方便定位哪类说法解析能力弱。
CASES = [
    # ── A. 三角色组合 ──────────────────────────────
    ("照片1打底，照片2取嘴，照片3取光", 1, 2, 3, "local", None),
    ("底图用1，表情用2，光线用3", 1, 2, 3, "local", None),
    ("1做底，2的笑，3的光", 1, 2, 3, "local", None),
    ("以第1张为底，第2张的笑容，第3张的光线", 1, 2, 3, "local", None),
    ("底1，笑2，光3", 1, 2, 3, "local", None),
    ("图1底图，图2嘴，图3光", 1, 2, 3, "local", None),
    ("第1张做底图，第2张的嘴，第3张的光", 1, 2, 3, "local", None),
    ("用照片1做底图，取照片3的笑容，光线用照片2的暖光", 1, 3, 2, "local", None),
    ("照片1打底，照片3取嘴，照片2取光", 1, 3, 2, "local", None),
    ("底图用1，表情用3，光线用2", 1, 3, 2, "local", None),
    ("1做底，3的笑，2的光", 1, 3, 2, "local", None),
    ("以第1张为底，第3张的笑容，第2张的光线", 1, 3, 2, "local", None),
    ("底1，笑3，光2", 1, 3, 2, "local", None),
    ("图1底图，图3嘴，图2光", 1, 3, 2, "local", None),
    ("第1张做底图，第3张的嘴，第2张的光", 1, 3, 2, "local", None),
    ("用照片2做底图，取照片1的笑容，光线用照片3的暖光", 2, 1, 3, "local", None),
    ("照片2打底，照片1取嘴，照片3取光", 2, 1, 3, "local", None),
    ("底图用2，表情用1，光线用3", 2, 1, 3, "local", None),
    ("2做底，1的笑，3的光", 2, 1, 3, "local", None),
    ("以第2张为底，第1张的笑容，第3张的光线", 2, 1, 3, "local", None),
    ("底2，笑1，光3", 2, 1, 3, "local", None),
    ("图2底图，图1嘴，图3光", 2, 1, 3, "local", None),
    ("第2张做底图，第1张的嘴，第3张的光", 2, 1, 3, "local", None),
    ("用照片2做底图，取照片3的笑容，光线用照片1的暖光", 2, 3, 1, "local", None),
    ("照片2打底，照片3取嘴，照片1取光", 2, 3, 1, "local", None),
    ("底图用2，表情用3，光线用1", 2, 3, 1, "local", None),
    ("2做底，3的笑，1的光", 2, 3, 1, "local", None),
    ("以第2张为底，第3张的笑容，第1张的光线", 2, 3, 1, "local", None),
    ("底2，笑3，光1", 2, 3, 1, "local", None),
    ("图2底图，图3嘴，图1光", 2, 3, 1, "local", None),
    ("第2张做底图，第3张的嘴，第1张的光", 2, 3, 1, "local", None),
    ("用照片3做底图，取照片1的笑容，光线用照片2的暖光", 3, 1, 2, "local", None),
    ("照片3打底，照片1取嘴，照片2取光", 3, 1, 2, "local", None),
    ("底图用3，表情用1，光线用2", 3, 1, 2, "local", None),
    ("3做底，1的笑，2的光", 3, 1, 2, "local", None),
    ("以第3张为底，第1张的笑容，第2张的光线", 3, 1, 2, "local", None),
    ("底3，笑1，光2", 3, 1, 2, "local", None),
    ("图3底图，图1嘴，图2光", 3, 1, 2, "local", None),
    ("第3张做底图，第1张的嘴，第2张的光", 3, 1, 2, "local", None),
    ("用照片3做底图，取照片2的笑容，光线用照片1的暖光", 3, 2, 1, "local", None),
    ("照片3打底，照片2取嘴，照片1取光", 3, 2, 1, "local", None),
    ("底图用3，表情用2，光线用1", 3, 2, 1, "local", None),
    ("3做底，2的笑，1的光", 3, 2, 1, "local", None),
    ("以第3张为底，第2张的笑容，第1张的光线", 3, 2, 1, "local", None),
    ("底3，笑2，光1", 3, 2, 1, "local", None),
    ("图3底图，图2嘴，图1光", 3, 2, 1, "local", None),
    ("第3张做底图，第2张的嘴，第1张的光", 3, 2, 1, "local", None),
    # ── B. 表情词 × 句式 ──────────────────────────────
    ("取2的嘴", None, 2, None, "local", None),
    ("要2的嘴", None, 2, None, "local", None),
    ("拿2的嘴", None, 2, None, "local", None),
    ("嘴用2", None, 2, None, "local", None),
    ("嘴2", None, 2, None, "local", None),
    ("照片2的嘴", None, 2, None, "local", None),
    ("第2张的嘴", None, 2, None, "local", None),
    ("用2的嘴部", None, 2, None, "local", None),
    ("取2的嘴部", None, 2, None, "local", None),
    ("要2的嘴部", None, 2, None, "local", None),
    ("拿2的嘴部", None, 2, None, "local", None),
    ("嘴部用2", None, 2, None, "local", None),
    ("嘴部2", None, 2, None, "local", None),
    ("照片2的嘴部", None, 2, None, "local", None),
    ("第2张的嘴部", None, 2, None, "local", None),
    ("用2的嘴巴", None, 2, None, "local", None),
    ("取2的嘴巴", None, 2, None, "local", None),
    ("要2的嘴巴", None, 2, None, "local", None),
    ("拿2的嘴巴", None, 2, None, "local", None),
    ("嘴巴用2", None, 2, None, "local", None),
    ("嘴巴2", None, 2, None, "local", None),
    ("照片2的嘴巴", None, 2, None, "local", None),
    ("第2张的嘴巴", None, 2, None, "local", None),
    ("用2的唇", None, 2, None, "local", None),
    ("取2的唇", None, 2, None, "local", None),
    ("要2的唇", None, 2, None, "local", None),
    ("拿2的唇", None, 2, None, "local", None),
    ("唇用2", None, 2, None, "local", None),
    ("唇2", None, 2, None, "local", None),
    ("照片2的唇", None, 2, None, "local", None),
    ("第2张的唇", None, 2, None, "local", None),
    ("用2的笑容", None, 2, None, "local", None),
    ("取2的笑容", None, 2, None, "local", None),
    ("要2的笑容", None, 2, None, "local", None),
    ("拿2的笑容", None, 2, None, "local", None),
    ("笑容用2", None, 2, None, "local", None),
    ("笑容2", None, 2, None, "local", None),
    ("照片2的笑容", None, 2, None, "local", None),
    ("第2张的笑容", None, 2, None, "local", None),
    ("用2的笑脸", None, 2, None, "local", None),
    ("取2的笑脸", None, 2, None, "local", None),
    ("要2的笑脸", None, 2, None, "local", None),
    ("拿2的笑脸", None, 2, None, "local", None),
    ("笑脸用2", None, 2, None, "local", None),
    ("笑脸2", None, 2, None, "local", None),
    ("照片2的笑脸", None, 2, None, "local", None),
    ("第2张的笑脸", None, 2, None, "local", None),
    ("用2的大笑", None, 2, None, "local", None),
    ("取2的大笑", None, 2, None, "local", None),
    ("要2的大笑", None, 2, None, "local", None),
    ("拿2的大笑", None, 2, None, "local", None),
    ("大笑用2", None, 2, None, "local", None),
    ("大笑2", None, 2, None, "local", None),
    ("照片2的大笑", None, 2, None, "local", None),
    ("第2张的大笑", None, 2, None, "local", None),
    ("用2的微笑", None, 2, None, "local", None),
    ("取2的微笑", None, 2, None, "local", None),
    ("要2的微笑", None, 2, None, "local", None),
    ("拿2的微笑", None, 2, None, "local", None),
    ("微笑用2", None, 2, None, "local", None),
    ("微笑2", None, 2, None, "local", None),
    ("照片2的微笑", None, 2, None, "local", None),
    ("第2张的微笑", None, 2, None, "local", None),
    ("用2的笑", None, 2, None, "local", None),
    ("取2的笑", None, 2, None, "local", None),
    ("要2的笑", None, 2, None, "local", None),
    ("拿2的笑", None, 2, None, "local", None),
    ("笑用2", None, 2, None, "local", None),
    ("笑2", None, 2, None, "local", None),
    ("照片2的笑", None, 2, None, "local", None),
    ("第2张的笑", None, 2, None, "local", None),
    ("用2的表情", None, 2, None, "local", None),
    ("取2的表情", None, 2, None, "local", None),
    ("要2的表情", None, 2, None, "local", None),
    ("拿2的表情", None, 2, None, "local", None),
    ("表情用2", None, 2, None, "local", None),
    ("表情2", None, 2, None, "local", None),
    ("照片2的表情", None, 2, None, "local", None),
    ("第2张的表情", None, 2, None, "local", None),
    ("用2的眼睛", None, 2, None, "local", None),
    ("取2的眼睛", None, 2, None, "local", None),
    ("要2的眼睛", None, 2, None, "local", None),
    ("拿2的眼睛", None, 2, None, "local", None),
    ("眼睛用2", None, 2, None, "local", None),
    ("眼睛2", None, 2, None, "local", None),
    ("照片2的眼睛", None, 2, None, "local", None),
    ("第2张的眼睛", None, 2, None, "local", None),
    ("用2的眼神", None, 2, None, "local", None),
    ("取2的眼神", None, 2, None, "local", None),
    ("要2的眼神", None, 2, None, "local", None),
    ("拿2的眼神", None, 2, None, "local", None),
    ("眼神用2", None, 2, None, "local", None),
    ("眼神2", None, 2, None, "local", None),
    ("照片2的眼神", None, 2, None, "local", None),
    ("第2张的眼神", None, 2, None, "local", None),
    # ── C. 光线词 × 句式 ──────────────────────────────
    ("用3的光线", None, None, 3, "local", None),
    ("取3的光线", None, None, 3, "local", None),
    ("要3的光线", None, None, 3, "local", None),
    ("拿3的光线", None, None, 3, "local", None),
    ("光线用3", None, None, 3, "local", None),
    ("光线3", None, None, 3, "local", None),
    ("照片3的光线", None, None, 3, "local", None),
    ("第3张的光线", None, None, 3, "local", None),
    ("用3的光照", None, None, 3, "local", None),
    ("取3的光照", None, None, 3, "local", None),
    ("要3的光照", None, None, 3, "local", None),
    ("拿3的光照", None, None, 3, "local", None),
    ("光照用3", None, None, 3, "local", None),
    ("光照3", None, None, 3, "local", None),
    ("照片3的光照", None, None, 3, "local", None),
    ("第3张的光照", None, None, 3, "local", None),
    ("用3的亮度", None, None, 3, "local", None),
    ("取3的亮度", None, None, 3, "local", None),
    ("要3的亮度", None, None, 3, "local", None),
    ("拿3的亮度", None, None, 3, "local", None),
    ("亮度用3", None, None, 3, "local", None),
    ("亮度3", None, None, 3, "local", None),
    ("照片3的亮度", None, None, 3, "local", None),
    ("第3张的亮度", None, None, 3, "local", None),
    ("用3的色调", None, None, 3, "local", None),
    ("取3的色调", None, None, 3, "local", None),
    ("要3的色调", None, None, 3, "local", None),
    ("拿3的色调", None, None, 3, "local", None),
    ("色调用3", None, None, 3, "local", None),
    ("色调3", None, None, 3, "local", None),
    ("照片3的色调", None, None, 3, "local", None),
    ("第3张的色调", None, None, 3, "local", None),
    ("用3的暖光", None, None, 3, "local", None),
    ("取3的暖光", None, None, 3, "local", None),
    ("要3的暖光", None, None, 3, "local", None),
    ("拿3的暖光", None, None, 3, "local", None),
    ("暖光用3", None, None, 3, "local", None),
    ("暖光3", None, None, 3, "local", None),
    ("照片3的暖光", None, None, 3, "local", None),
    ("第3张的暖光", None, None, 3, "local", None),
    ("用3的冷光", None, None, 3, "local", None),
    ("取3的冷光", None, None, 3, "local", None),
    ("要3的冷光", None, None, 3, "local", None),
    ("拿3的冷光", None, None, 3, "local", None),
    ("冷光用3", None, None, 3, "local", None),
    ("冷光3", None, None, 3, "local", None),
    ("照片3的冷光", None, None, 3, "local", None),
    ("第3张的冷光", None, None, 3, "local", None),
    ("用3的光", None, None, 3, "local", None),
    ("取3的光", None, None, 3, "local", None),
    ("要3的光", None, None, 3, "local", None),
    ("拿3的光", None, None, 3, "local", None),
    ("光用3", None, None, 3, "local", None),
    ("光3", None, None, 3, "local", None),
    ("照片3的光", None, None, 3, "local", None),
    ("第3张的光", None, None, 3, "local", None),
    # ── D. 底图词 × 句式 ──────────────────────────────
    ("用1的底图", 1, None, None, "local", None),
    ("取1的底图", 1, None, None, "local", None),
    ("要1的底图", 1, None, None, "local", None),
    ("拿1的底图", 1, None, None, "local", None),
    ("底图用1", 1, None, None, "local", None),
    ("底图1", 1, None, None, "local", None),
    ("照片1的底图", 1, None, None, "local", None),
    ("第1张的底图", 1, None, None, "local", None),
    ("用1的打底", 1, None, None, "local", None),
    ("取1的打底", 1, None, None, "local", None),
    ("要1的打底", 1, None, None, "local", None),
    ("拿1的打底", 1, None, None, "local", None),
    ("打底用1", 1, None, None, "local", None),
    ("打底1", 1, None, None, "local", None),
    ("照片1的打底", 1, None, None, "local", None),
    ("第1张的打底", 1, None, None, "local", None),
    ("用1的做底", 1, None, None, "local", None),
    ("取1的做底", 1, None, None, "local", None),
    ("要1的做底", 1, None, None, "local", None),
    ("拿1的做底", 1, None, None, "local", None),
    ("做底用1", 1, None, None, "local", None),
    ("做底1", 1, None, None, "local", None),
    ("照片1的做底", 1, None, None, "local", None),
    ("第1张的做底", 1, None, None, "local", None),
    ("用1的当底", 1, None, None, "local", None),
    ("取1的当底", 1, None, None, "local", None),
    ("要1的当底", 1, None, None, "local", None),
    ("拿1的当底", 1, None, None, "local", None),
    ("当底用1", 1, None, None, "local", None),
    ("当底1", 1, None, None, "local", None),
    ("照片1的当底", 1, None, None, "local", None),
    ("第1张的当底", 1, None, None, "local", None),
    ("用1的背景", 1, None, None, "local", None),
    ("取1的背景", 1, None, None, "local", None),
    ("要1的背景", 1, None, None, "local", None),
    ("拿1的背景", 1, None, None, "local", None),
    ("背景用1", 1, None, None, "local", None),
    ("背景1", 1, None, None, "local", None),
    ("照片1的背景", 1, None, None, "local", None),
    ("第1张的背景", 1, None, None, "local", None),
    ("用1的脸", 1, None, None, "local", None),
    ("取1的脸", 1, None, None, "local", None),
    ("要1的脸", 1, None, None, "local", None),
    ("拿1的脸", 1, None, None, "local", None),
    ("脸用1", 1, None, None, "local", None),
    ("脸1", 1, None, None, "local", None),
    ("照片1的脸", 1, None, None, "local", None),
    ("第1张的脸", 1, None, None, "local", None),
    # ── E. 强度表达 ──────────────────────────────
    ("用2的嘴，强度80%", None, 2, None, "local", 0.8),
    ("取第2张的笑容，强度80%", None, 2, None, "local", 0.8),
    ("表情用2，强度80%", None, 2, None, "local", 0.8),
    ("用2的嘴，强度100%", None, 2, None, "local", 1.0),
    ("取第2张的笑容，强度100%", None, 2, None, "local", 1.0),
    ("表情用2，强度100%", None, 2, None, "local", 1.0),
    ("用2的嘴，强度50%", None, 2, None, "local", 0.5),
    ("取第2张的笑容，强度50%", None, 2, None, "local", 0.5),
    ("表情用2，强度50%", None, 2, None, "local", 0.5),
    ("用2的嘴，轻一点", None, 2, None, "local", 0.35),
    ("取第2张的笑容，轻一点", None, 2, None, "local", 0.35),
    ("表情用2，轻一点", None, 2, None, "local", 0.35),
    ("用2的嘴，轻一些", None, 2, None, "local", 0.35),
    ("取第2张的笑容，轻一些", None, 2, None, "local", 0.35),
    ("表情用2，轻一些", None, 2, None, "local", 0.35),
    ("用2的嘴，稍微自然些", None, 2, None, "local", 0.35),
    ("取第2张的笑容，稍微自然些", None, 2, None, "local", 0.35),
    ("表情用2，稍微自然些", None, 2, None, "local", 0.35),
    ("用2的嘴，很轻微", None, 2, None, "local", 0.35),
    ("取第2张的笑容，很轻微", None, 2, None, "local", 0.35),
    ("表情用2，很轻微", None, 2, None, "local", 0.35),
    ("用2的嘴，柔和一点", None, 2, None, "local", 0.35),
    ("取第2张的笑容，柔和一点", None, 2, None, "local", 0.35),
    ("表情用2，柔和一点", None, 2, None, "local", 0.35),
    ("用2的嘴，夸张一点", None, 2, None, "local", 0.85),
    ("取第2张的笑容，夸张一点", None, 2, None, "local", 0.85),
    ("表情用2，夸张一点", None, 2, None, "local", 0.85),
    ("用2的嘴，强烈一点", None, 2, None, "local", 0.85),
    ("取第2张的笑容，强烈一点", None, 2, None, "local", 0.85),
    ("表情用2，强烈一点", None, 2, None, "local", 0.85),
    ("用2的嘴，明显一些", None, 2, None, "local", 0.85),
    ("取第2张的笑容，明显一些", None, 2, None, "local", 0.85),
    ("表情用2，明显一些", None, 2, None, "local", 0.85),
    # ── F. 算法与变形 ──────────────────────────────
    ("图1底图，图2嘴，泊松融合", 1, 2, None, "local", None),
    ("图1底图，图2嘴，平滑过渡", 1, 2, None, "local", None),
    ("图1底图，图2嘴，无缝融合", 1, 2, None, "local", None),
    ("图1底图，图2嘴，边缘连续", 1, 2, None, "local", None),
    ("图1底图，图2嘴，多频段", 1, 2, None, "local", None),
    ("图1底图，图2嘴，多尺度", 1, 2, None, "local", None),
    ("图1底图，图2嘴，保留光影", 1, 2, None, "local", None),
    ("图1底图，图2嘴，金字塔融合", 1, 2, None, "local", None),
    ("图1底图，图2嘴，贴合嘴型", 1, 2, None, "local", None),
    ("图1底图，图2嘴，嘴型对齐", 1, 2, None, "local", None),
    ("图1底图，图2嘴，嘴型变形", 1, 2, None, "local", None),
    ("图1底图，图2嘴，变形贴合", 1, 2, None, "local", None),
    ("图1底图，图2嘴，不要自动修正", 1, 2, None, "local", None),
    ("图1底图，图2嘴，关闭质检", 1, 2, None, "local", None),
    ("图1底图，图2嘴，不质检", 1, 2, None, "local", None),
    ("图1底图，图2嘴，不要修正", 1, 2, None, "local", None),
    # ── G. 文件名称呼 ──────────────────────────────
    ("1_底图_自然光平和.jpg做底，2_表情参考_大笑.jpg取笑", 1, 2, None, "local", None),
    ("用2_表情参考_大笑.jpg的嘴", None, 2, None, "local", None),
    ("用3_光线参考_暖光.jpg的光", None, None, 3, "local", None),
    ("1_底图_自然光平和.jpg打底，3_光线参考_暖光.jpg的光", 1, None, 3, "local", None),
    ("底图1_底图_自然光平和.jpg，表情2_表情参考_大笑.jpg", 1, 2, None, "local", None),
    ("2_表情参考_大笑.jpg的笑容放到1_底图_自然光平和.jpg上", 1, 2, None, "local", None),
    ("取3_光线参考_暖光.jpg的色调，1_底图_自然光平和.jpg做底", 1, None, 3, "local", None),
    ("1_底图_自然光平和.jpg做底图，2_表情参考_大笑.jpg的大笑，3_光线参考_暖光.jpg的暖光", 1, 2, 3, "local", None),
    ("2_表情参考_大笑.jpg取嘴，1_底图_自然光平和.jpg打底", 1, 2, None, "local", None),
    ("拿3_光线参考_暖光.jpg的光线，1_底图_自然光平和.jpg为底", 1, None, 3, "local", None),
    ("用2_表情参考_大笑.jpg.jpg的笑容", None, 2, None, "local", None),
    ("照片2_表情参考_大笑.jpg的表情", None, 2, None, "local", None),
    # ── H. 模糊口语 → LLM ──────────────────────────────
    ("笑得自然一点，光线暖一点", None, None, None, "llm", None),
    ("帮我弄一张大家都笑得自然、光线暖一点的", None, None, None, "llm", None),
    ("我要好看的照片", None, None, None, "llm", None),
    ("这张太严肃了，改开心点", None, None, None, "llm", None),
    ("随便选一张", None, None, None, "llm", None),
    ("把最笑的那张和最好看的合一下", None, None, None, "llm", None),
    ("帮我挑一张笑得最开心的当底", None, None, None, "llm", None),
    ("想要暖暖的感觉，人看着精神点", None, None, None, "llm", None),
    ("有没有那种阳光一点的效果", None, None, None, "llm", None),
    ("太暗了，弄得亮堂些", None, None, None, "llm", None),
    ("表情别太僵，自然点就好", None, None, None, "llm", None),
    ("给我一张能发朋友圈的", None, None, None, "llm", None),
    ("大家笑得太假了，调真实一点", None, None, None, "llm", None),
    ("光线冷冰冰的，想要柔和些", None, None, None, "llm", None),
    ("这张脸太臭了，让它高兴点", None, None, None, "llm", None),
    ("我想要那种午后阳光的感觉", None, None, None, "llm", None),
    ("选笑得最好看的作为主图", None, None, None, "llm", None),
    ("把大家的优点合在一起", None, None, None, "llm", None),
    ("看起来要开心，颜色要暖", None, None, None, "llm", None),
    ("帮我修得精神一点", None, None, None, "llm", None),
    ("笑容再灿烂些，光别太硬", None, None, None, "llm", None),
    ("谁能笑得自然就用谁的", None, None, None, "llm", None),
    ("想要那种温柔的笑容", None, None, None, "llm", None),
    ("脸太疲了，弄喜庆点", None, None, None, "llm", None),
    ("光线太差了，救一下", None, None, None, "llm", None),
    ("这张看着不开心，换一个", None, None, None, "llm", None),
    ("帮我选最upper的那张", None, None, None, "llm", None),
    ("要那种清新自然的感觉", None, None, None, "llm", None),
    ("笑得太大了，收一点", None, None, None, "llm", None),
    ("脸色不好，调亮一点", None, None, None, "llm", None),
    ("想要大家都露齿笑的效果", None, None, None, "llm", None),
    ("用最好看的那张的脸", None, None, None, "llm", None),
    ("把笑容 brightest 的那张找出来", None, None, None, "llm", None),
    ("图不行，重新弄一张好看的", None, None, None, "llm", None),
    ("要那种暖色调的氛围", None, None, None, "llm", None),
    ("眼睛没神，弄亮一点", None, None, None, "llm", None),
    ("能不能让我看起来瘦点", None, None, None, "llm", None),
    ("整体感觉太丧了，积极一点", None, None, None, "llm", None),
    ("帮我合成一张最完美的", None, None, None, "llm", None),
    ("笑起来好看的那张，光也要好", None, None, None, "llm", None),
    ("这张光源不对，换个感觉", None, None, None, "llm", None),
    # ── I. 原有精选用例 ──────────────────────────────
    ("用照片1做底图，取照片2的笑容，光线用照片3的暖光", 1, 2, 3, "local", 0.6),
    ("以照片1为底，嘴用照片2，光用照片3", 1, 2, 3, "local", None),
    ("照片2的嘴，照片1的脸，光线参考照片3", 1, 2, 3, "local", None),
    ("笑容用2，光线用3，底图1", 1, 2, 3, "local", None),
    ("用第2张的嘴", None, 2, None, "local", None),
    ("拿2号照片的笑", None, 2, None, "local", None),
    ("选第3张的光线", None, None, 3, "local", None),
    ("要3号的光", None, None, 3, "local", None),
    ("第一张做底图", 1, None, None, "local", None),
    ("第二张当底", 2, None, None, "local", None),
    ("用图2的表情", None, 2, None, "local", None),
    ("取照片3的色调", None, None, 3, "local", None),
    ("用3号照片的光，2号照片的笑", None, 2, 3, "local", None),
    ("用2的嘴", None, 2, None, "local", 0.6),
    ("用照片2的嘴", None, 2, None, "local", 0.6),
    ("要第二张的大笑", None, 2, None, "local", None),
    ("第一张当底图，第二张的眼睛和嘴巴", 1, 2, None, "local", None),
    ("拿第3张的光，第1张打底", 1, None, 3, "local", None),
    ("用照片3的光线", None, None, 3, "local", None),
    ("图2的笑容放到图1上", 1, 2, None, "local", None),
    ("照片1做底图，照片2的嘴", 1, 2, None, "local", 0.6),
    ("底图1，表情2，光线3", 1, 2, 3, "local", None),
    ("嘴2，光3，底1", 1, 2, 3, "local", None),
    ("3的光，2的笑，1的底", 1, 2, 3, "local", None),
    ("2的嘴，1做底", 1, 2, None, "local", None),
    ("底图用第1张，表情取第2张，强度80%", 1, 2, None, "local", 0.8),
    ("用照片2的嘴，轻一点", None, 2, None, "local", 0.35),
    ("取2的笑脸，稍微自然些", None, 2, None, "local", 0.35),
    ("用照片3的光线，强度90%", None, None, 3, "local", None),
    ("底图第1张，表情第2张，强度100%", 1, 2, None, "local", 1.0),
    ("底图第1张，表情第2张，泊松融合", 1, 2, None, "local", None),
    ("用2的嘴，贴合嘴型", None, 2, None, "local", None),
    ("用2的嘴，不要自动修正", None, 2, None, "local", None),
]


class TestCommandParser(unittest.TestCase):
    def test_corpus(self):
        """381 条真实语料的解析回归。"""
        for text, base, expr, light, route, strength in CASES:
            with self.subTest(text=text):
                cmd = parse_command(text, LABELS)
                actual_route = "local" if not need_llm(cmd) else "llm"
                self.assertEqual(idx(cmd.base), base, f"{text}: 底图")
                self.assertEqual(idx(cmd.expression), expr, f"{text}: 表情")
                self.assertEqual(idx(cmd.lighting), light, f"{text}: 光线")
                self.assertEqual(actual_route, route, f"{text}: 路由 conf={cmd.confidence}")
                if strength is not None:
                    self.assertAlmostEqual(
                        cmd.expression_strength, strength, places=2,
                        msg=f"{text}: 表情强度",
                    )

    def test_suspicion_detection(self):
        """规则层自检：识别「可能解错」的情况，让上层转 LLM 兜底。"""
        # 明确指令不应可疑
        for text in (
            "用2的嘴", "照片1做底图，照片2的嘴", "图1底图，图2嘴，多频段",
            "用照片1做底图，取照片2的笑容，光线用照片3的暖光",
        ):
            with self.subTest(clear=text):
                self.assertFalse(parse_command(text, LABELS).suspicious, text)

        # 模糊/缺漏指令应可疑 → 触发 LLM 兜底
        for text in (
            "笑得自然一点，光线暖一点",
            "我要好看的照片",
            "这张太严肃了，改开心点",
        ):
            with self.subTest(vague=text):
                cmd = parse_command(text, LABELS)
                self.assertTrue(cmd.suspicious, text)
                self.assertTrue(need_llm(cmd, "auto"), text)

    def test_suspicion_routes_to_llm_even_if_confidence_high(self):
        """即使置信度虚高，只要自检可疑就必须转 LLM。"""
        cmd = parse_command("笑得自然一点，光线暖一点", LABELS)
        self.assertLess(cmd.confidence, 0.6)
        self.assertTrue(cmd.suspicious)

    def test_output_is_compose_command(self):
        cmd = parse_command("用2的嘴", LABELS)
        self.assertIsInstance(cmd, ComposeCommand)
        self.assertEqual(cmd.source, "rule")
        self.assertIsInstance(cmd.to_dict(), dict)
        self.assertGreaterEqual(cmd.confidence, 0)
        self.assertLessEqual(cmd.confidence, 1)

    def test_modes(self):
        cmd = parse_command("用2的嘴", LABELS)
        self.assertTrue(need_llm(cmd, "llm"))
        self.assertFalse(need_llm(cmd, "rule"))
        self.assertFalse(need_llm(cmd, "auto"))

    def test_algorithm_keywords(self):
        self.assertEqual(
            parse_command("图1底图，图2嘴，泊松融合", LABELS).blend_mode, "poisson"
        )
        self.assertEqual(
            parse_command("图1底图，图2嘴，多频段", LABELS).blend_mode, "multiband"
        )
        # 没指定算法时默认 auto：自动判断能否照搬，避免被 alpha 稀释
        self.assertEqual(parse_command("图1底图，图2嘴", LABELS).blend_mode, "auto")

    def test_auto_fix_disable(self):
        self.assertFalse(parse_command("用2的嘴，不要自动修正", LABELS).auto_fix)
        self.assertTrue(parse_command("用2的嘴", LABELS).auto_fix)


class PhrasingRegressionTest(unittest.TestCase):
    """2026-11-28 用 AI 生成照片自测时暴露的 5 类说法，逐条钉死。"""

    def test_negation_does_not_become_strong(self):
        """“别太夸张”是收着点，不能因为出现“夸张”就判 0.85。"""
        for text in ("用2的嘴，别太夸张", "用2的嘴，不要这么夸张"):
            cmd = parse_command(text, LABELS)
            self.assertEqual(cmd.mouth_strength, 0.35, text)

    def test_explicit_eye_request_really_moves_eyes(self):
        """明确说“眼睛用2的”时不能被“默认不动眼睛”吃掉。"""
        cmd = parse_command("第一张为底色，眼睛用2的，嘴巴也用2的", LABELS)
        self.assertEqual(cmd.eye_strength, 0.6)
        # 没提眼睛时仍然保持 0，避免带入参考图眼部伪影
        self.assertEqual(parse_command("用2的嘴", LABELS).eye_strength, 0.0)

    def test_target_to_pattern_sets_base(self):
        """“照搬2的嘴到1上 / 把第4张的表情安到第1张上 / 以1为底”。"""
        cases = {
            "照搬2的嘴到1上": (1, 2),
            "把第3张的表情安到第1张上": (1, 3),
            "把2的嘴放到1上，强度60%": (1, 2),
            "以1为底，嘴唇照2，光线参考3，自然些": (1, 2),
            "底片用1，表情借2，光线借3": (1, 2),
        }
        for text, (base, expr) in cases.items():
            cmd = parse_command(text, LABELS)
            self.assertEqual(idx(cmd.base), base, text)
            self.assertEqual(idx(cmd.expression), expr, text)
        # 三角色的那句顺带检查光线也对了
        cmd = parse_command("以1为底，嘴唇照2，光线参考3，自然些", LABELS)
        self.assertEqual(idx(cmd.lighting), 3)

    def test_follow_pattern_assigns_lighting(self):
        """“光线跟3走”不能静默错配到表情那张。"""
        self.assertEqual(idx(parse_command("光线跟3走", LABELS).lighting), 3)
        cmd = parse_command("用2的嘴，笑得自然一点，光线跟3走", LABELS)
        self.assertEqual(idx(cmd.expression), 2)
        self.assertEqual(idx(cmd.lighting), 3)
        self.assertEqual(cmd.mouth_strength, 0.35)

    def test_pair_pattern_first_is_base(self):
        """“就用1和2合一下”里前者是底图，不是表情。"""
        cmd = parse_command("就用1和2合一下，笑一点", LABELS)
        self.assertEqual(idx(cmd.base), 1)
        self.assertEqual(idx(cmd.expression), 2)

    def test_weak_word_maps_to_low_strength(self):
        """“弱一点 / 淡一点”也要能落到嘴部强度上。"""
        for text in ("用2的微笑，弱一点", "用2的嘴，淡一点"):
            self.assertEqual(parse_command(text, LABELS).mouth_strength, 0.35, text)


class RegionRoleTest(unittest.TestCase):
    """区域改色角色：一句话说“头发/衣服用某张的颜色”也能解析出来。

    只管颜色来源，不管造型——“换个发型”属于生成式重绘，不能被当成改色。
    """

    # (指令, 底图, 表情, 光线, 发色来源, 衣色来源)
    CASES = (
        ("照片1做底图，头发用照片2的颜色", 1, None, None, 2, None),
        ("头发颜色跟照片2一样，底图用1", 1, None, None, 2, None),
        ("以第1张为底，衣服的颜色参考第2张", 1, None, None, None, 2),
        ("发色2，衣服3，底图1", 1, None, None, 2, 3),
        ("2的发色，1做底", 1, None, None, 2, None),
        ("照片2的发色，照片1做底图", 1, None, None, 2, None),
        ("照片1做底图，头发染成照片2的颜色", 1, None, None, 2, None),
        ("照片1的头发颜色改成照片2的", 1, None, None, 2, None),
        ("头发和衣服都用照片2的颜色，底图1", 1, None, None, 2, 2),
        ("第1张当底图，上衣颜色取第3张", 1, None, None, None, 3),
        # 一句话里同时有表情与区域改色，三者不能互相抢编号
        ("照片1做底图，用照片3的嘴，头发用照片2的颜色", 1, 3, None, 2, None),
        # “把 A 的 X 改成 B 的 Y”：来源在动词后，被改的 A 才是底图
        ("把第1张的头发改成第2张的发色，衣服参考第3张，嘴用第2张的", 1, 2, None, 2, 3),
        # “给 A 的 X 换个颜色”：编号属于被改的那张，来源在后面的小句
        ("给第1张的衣服换个颜色，参考第3张", 1, None, None, None, 3),
        # “让 A 的 X 跟 B 一样”：来源在“跟”后面，被改的 A 才是底图
        ("让第1张的头发跟第2张一个颜色", 1, None, None, 2, None),
        ("让照片1的头发跟照片2一样", 1, None, None, 2, None),
        # 没说底图也要能本地解析（底图由页面按分析结果推荐）
        ("头发用照片2的颜色", None, None, None, 2, None),
    )

    def test_region_sources_are_parsed(self):
        for text, base, expr, light, hair, clothes in self.CASES:
            with self.subTest(text=text):
                cmd = parse_command(text, LABELS)
                self.assertEqual(idx(cmd.base), base, f"{text}: 底图")
                self.assertEqual(idx(cmd.expression), expr, f"{text}: 表情")
                self.assertEqual(idx(cmd.lighting), light, f"{text}: 光线")
                self.assertEqual(idx(cmd.hair_source), hair, f"{text}: 发色来源")
                self.assertEqual(idx(cmd.clothes_source), clothes, f"{text}: 衣色来源")
                # 配对成功就不该被判定为可疑，否则会被白白送去大模型
                self.assertFalse(cmd.suspicious, f"{text}: {cmd.suspicion_reason}")
                self.assertFalse(need_llm(cmd, "auto"), f"{text}: 路由 conf={cmd.confidence}")

    def test_region_strength_words(self):
        cmd = parse_command("头发用照片2的颜色，淡一点", LABELS)
        self.assertEqual(idx(cmd.hair_source), 2)
        self.assertEqual(cmd.hair_strength, 0.35)
        self.assertIsNone(cmd.clothes_strength)

        cmd = parse_command("衣服颜色用2的，强烈一点", LABELS)
        self.assertEqual(idx(cmd.clothes_source), 2)
        self.assertEqual(cmd.clothes_strength, 0.85)

        # 没说强度就不落值，交给页面默认值
        cmd = parse_command("照片1做底图，头发用照片2的颜色", LABELS)
        self.assertIsNone(cmd.hair_strength)
        self.assertIsNone(cmd.clothes_strength)

    def test_region_words_do_not_steal_expression_strength(self):
        """表情小句的强度归嘴部，改色小句的强度归区域，各归各的。"""
        cmd = parse_command("照片1做底图，用2的嘴，轻一点，头发颜色用3的", LABELS)
        self.assertEqual(idx(cmd.expression), 2)
        self.assertEqual(idx(cmd.hair_source), 3)
        self.assertEqual(cmd.mouth_strength, 0.35)
        self.assertIsNone(cmd.hair_strength)

    def test_hairstyle_is_not_treated_as_hair_color(self):
        """“换个发型”是生成式重绘，不能被静默当成“发色取自某张”。"""
        for text in ("发型用照片2的", "给照片1换个发型，参考照片2"):
            with self.subTest(text=text):
                cmd = parse_command(text, LABELS)
                self.assertIsNone(cmd.hair_source, text)
                self.assertIsNone(cmd.clothes_source, text)
                # 规则层不该硬解，要如实说“拿不准”
                self.assertTrue(need_llm(cmd, "auto"), text)

    def test_region_without_source_is_flagged(self):
        """只说“头发换个颜色”却没说颜色从哪来：不能瞎猜，要标记出来。"""
        cmd = parse_command("头发换个颜色", LABELS)
        self.assertIsNone(cmd.hair_source)
        self.assertTrue(cmd.suspicious, cmd.suspicion_reason)

    def test_two_ordinals_without_source_marker_is_not_guessed(self):
        """一小句里两个编号又没有来源标记：不硬猜，如实说拿不准。

        "我觉得第一张要是头发和衣服都是第三张那个配色" —— 就近往前取会拿到
        被改的第1张，置信度还有 0.95，属于静默做错，比解析失败更糟。
        """
        for text in (
            "我觉得第一张要是头发和衣服都是第三张那个配色会好看很多",
            "第一张的头发弄成第三张那个感觉",
        ):
            with self.subTest(text=text):
                cmd = parse_command(text, LABELS)
                self.assertIsNone(cmd.hair_source, text)
                self.assertIsNone(cmd.clothes_source, text)
                self.assertTrue(cmd.suspicious, text)
                self.assertIn("拿不准", cmd.suspicion_reason, text)

    def test_existing_sayings_untouched_by_region_roles(self):
        """“背景”一直是底图的说法，新增区域角色后不能变。"""
        cmd = parse_command("背景用照片2的", LABELS)
        self.assertEqual(idx(cmd.base), 2)
        self.assertIsNone(cmd.hair_source)
        self.assertIsNone(cmd.clothes_source)


class LlmRegionGuardTest(unittest.TestCase):
    """B 层输出的守卫：模型把“换发型”填成 hair_source 时必须拦下，不能带错出图。"""

    def _guard(self, text, hair=False, clothes=False):
        from modules.llm_client import LLMError, _guard_generative_request
        img = ComposeCommand(
            base=LABELS[0],
            hair_source=LABELS[1] if hair else None,
            clothes_source=LABELS[1] if clothes else None,
        )
        try:
            _guard_generative_request(text, img)
            return None
        except LLMError as exc:
            return str(exc)

    def test_hairstyle_request_mapped_to_hair_source_is_rejected(self):
        # DeepSeek 实测会把"发型用照片2的"填进 hair_source
        for text in ("发型用照片2的", "给照片1换个发型，参考照片2", "衣服款式跟照片2一样"):
            with self.subTest(text=text):
                message = self._guard(text, hair=True, clothes=True)
                self.assertIsNotNone(message, text)
                self.assertIn("生成式重绘", message)

    def test_genuine_color_requests_pass_through(self):
        for text in (
            "头发用照片2的颜色",
            "把头发染成照片2那种卷发的颜色",  # 提到“卷发”但说的是颜色
            "衣服颜色参考照片2",
        ):
            with self.subTest(text=text):
                self.assertIsNone(self._guard(text, hair=True, clothes=True), text)

    def test_no_region_source_never_blocks(self):
        # 没有区域来源时，守卫不该插手普通合成指令
        self.assertIsNone(self._guard("用2的嘴", hair=False, clothes=False))
        self.assertIsNone(self._guard("给照片1换个发型", hair=False, clothes=False))


if __name__ == "__main__":
    unittest.main()
