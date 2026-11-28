"""A 层：本地规则解析器 —— 一句话合成指令的「快路径」。

设计目标：
- 明确指令（"照片1做底图，照片2取嘴，照片3取光"）零成本本地解析，不联网、不消耗 token。
- 口语化/模糊指令（"笑得自然点、光线暖一点"）置信度低，交给 B 层 DeepSeek 语义理解。
- 两层输出统一为 ComposeCommand，由上层决定如何调用融合引擎。

全部为纯字符串规则，无第三方依赖，结果可复现。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class ComposeCommand:
    """统一的合成指令结构，A/B 两层都产出这个。"""

    base: str | None = None
    expression: str | None = None
    lighting: str | None = None
    expression_strength: float = 0.6
    lighting_strength: float = 0.6
    color_strength: float = 1.0
    eye_strength: float | None = None
    mouth_strength: float | None = None
    # 默认交给引擎的 auto 模式：先判是不是同一张脸，是就照搬保真（嘴型最像参考），
    # 不是就走稳妥泊松。这样"用2的嘴"这类指令不会默认被 alpha 稀释成"笑大了一点"。
    blend_mode: str = "auto"
    warp_strength: float = 0.0
    # 区域改色的颜色来源（第 8 节的能力，一句话也能触发）：
    # "头发用照片2的颜色" → hair_source=照片2。只管颜色，不管造型。
    hair_source: str | None = None
    clothes_source: str | None = None
    hair_strength: float | None = None
    clothes_strength: float | None = None
    auto_fix: bool = True
    reason: str = ""
    confidence: float = 0.0
    source: str = "rule"
    suspicious: bool = False
    suspicion_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# 角色关键词：命中即认为用户明确指定了对应角色
_BASE_PAT = re.compile(r"底图|底片|底版|底照|做底|当底|打底|为底|背景|(?<!笑)脸|放到.{0,8}上|拿.{0,8}当底|(?:^|[，,、\s的])底(?=\d|图|$)")
_EXPR_PAT = re.compile(r"表情|笑容|笑脸|微笑|大笑|笑|嘴|唇|眼神|眼睛|眼部")
_LIGHT_PAT = re.compile(
    r"光线|光照|亮度|暖光|冷光|打光|色调|滤镜|调色|光|暖一|冷一|亮一|暗一"
)

# 强度修饰词
_SOFT_PAT = re.compile(r"轻微|淡淡|一点点|稍微|自然|含蓄|柔和|轻一|弱一|弱些|淡一|淡些|收一|收着")
_STRONG_PAT = re.compile(r"强烈|明显|夸张|用力|大幅|很深|很强")
# 否定式："别太夸张 / 不要这么强烈" 是"收着点"，不是强指令。
# 不先判这一条，_STRONG_PAT 会抓到"夸张"给出 0.85，方向和用户说的正好相反。
_NEG_STRONG_PAT = re.compile(
    r"(?:别|不要|不用|不必|甭|勿|莫)\s*(?:太|这么|那么|过于|太过于)?\s*"
    r"(?:夸张|强烈|明显|用力|大幅|很深|很强|深|重|过)"
)
# 用户明确点名眼睛（"眼睛用2的"）时要真的动眼睛，不能被"默认不动眼"吃掉
_EYE_PAT = re.compile(r"眼睛|眼神|眼部|眼眶")
# 区域角色：头发/衣服"颜色"的来源照片。刻意不收"发型/款式/造型"——
# 那是生成式重绘（第 8.2 节）的事，被当成改色会静默做错。
_HAIR_PAT = re.compile(r"头发|发色|发丝")
_CLOTHES_PAT = re.compile(r"衣服|服装|衣着|衣色|上衣|外套")
# 全部角色的模式表。主角色在前（决定 last_role 的归属），区域角色在后。
_ROLE_PATTERNS = {
    "lighting": _LIGHT_PAT,
    "expression": _EXPR_PAT,
    "base": _BASE_PAT,
    "hair": _HAIR_PAT,
    "clothes": _CLOTHES_PAT,
}
_REGION_ROLES = ("hair", "clothes")
_REGION_LABELS = {"hair": "头发", "clothes": "衣服"}
# "把第1张的头发改成第2张的发色"：颜色来源在动词之后，被改的那张才是底图。
# 就近往前取会拿到被改的那张，所以这两个句式要单独认。
_CHANGE_TO_PAT = re.compile(r"改成|换成|变成|染成|改为|调成|弄成")
# "给第1张的衣服换个颜色，参考第3张"：紧跟"给/把/替"的编号属于被改的那张，
# 本句并没有说颜色从哪来，不能把它当成来源。
_REGION_TARGET_ONLY = re.compile(r"^\s*(?:给|把|替)")
# "让第1张的头发跟第2张一个颜色"：来源在"跟/像/参考"后面，被改的那张在前面
_FOLLOW_SOURCE_PAT = re.compile(r"(?:跟|像|照着|照|参照|参考|同)\s*(?:照片|图|第)?\s*([1-8])")
_REGION_TARGET_GIVEN_PAT = re.compile(
    r"(?:让|给|把|替|帮)\s*(?:照片|图|第)?\s*([1-8])\s*(?:张|号)?\s*的\s*"
    r"(?:头发|发色|衣服|服装|衣着|上衣|外套)"
)
_REGION_TARGET_PAT = re.compile(
    r"(?:照片|图|第)?\s*([1-8])\s*(?:张|号)?\s*的\s*"
    r"(?:头发|发色|衣服|服装|衣着|上衣|外套)[^，,。；;、\s]*?"
    r"(?:改成|换成|变成|染成|改为|调成|换个颜色|换个色|换颜色|换色|染色|染个颜色|染个色)"
)
# 把 X 放到 N 上 / 以 N 为底 —— 这类句式里 N 就是底图
_TARGET_TO_PAT = re.compile(
    r"(?:到|在)\s*(?:照片|图|第)?\s*([1-8])\s*(?:张|号)?\s*(?:上|身上|脸上)"
)
_BASE_OF_PAT = re.compile(
    r"(?:以|拿|用)?\s*(?:照片|图|第)?\s*([1-8])\s*(?:张|号)?\s*(?:为|做|当|作|作为)\s*底"
)
# "1和2合一下" —— 前者当底、后者取表情
_PAIR_PAT = re.compile(r"([1-8])\s*(?:和|与|跟|及)\s*([1-8])\s*(?:合|融|拼|叠|混)")
_PERCENT_PAT = re.compile(r"(\d{1,3})\s*%")
# 强度修饰句的统一识别表：抽取两处重复维护的关键词，避免新增词只改一处
_STRENGTH_HINT_PAT = re.compile(
    r"强度|%|" + _SOFT_PAT.pattern + "|" + _STRONG_PAT.pattern + r"|轻一|淡一"
)

# 角色词表（长词在前），供倒装句"嘴部2"/"光照3"/"背景1"取编号时复用
_ROLE_WORDS = (
    r"底图|底片|底版|底照|表情|光线|笑容|笑脸|大笑|嘴部|嘴巴|眼睛|眼神|光照|亮度|滤镜|调色|背景|"
    r"头发|发色|衣服|服装|衣着|衣色|上衣|外套|"
    r"色调|嘴|唇|光|笑|底|脸"
)

# 算法偏好
_POISSON_PAT = re.compile(r"泊松|平滑|无缝|边缘连续")
_MULTIBAND_PAT = re.compile(r"多频段|多尺度|保留光影|金字塔")
_WARP_PAT = re.compile(r"贴合嘴型|嘴型对齐|嘴型变形|变形贴合")


def _finding_photo_ref(text: str, labels: list[str]) -> str | None:
    """识别"照片2 / 第二张 / 图3 / 文件名"等引用，返回对应 label。"""
    # 中文数字/阿拉伯数字的序数引用
    cn_num = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8}
    ordinal = None
    m = re.search(r"(?:照片|图|第)\s*([1-8一二三四五六七八])\s*(?:张|号)?", text)
    if m:
        token = m.group(1)
        ordinal = int(token) if token.isdigit() else cn_num.get(token)
    if ordinal is None:
        m = re.search(r"([1-8])\s*号(?:照片|图)?", text)
        if m:
            ordinal = int(m.group(1))
    if ordinal is None:
        # 简写："用2的嘴" / "取3的光"（裸数字，排除 80% 这类）
        m = re.search(r"(?:用|取|拿|选|要)\s*([1-8])(?!\d)", text)
        if m:
            ordinal = int(m.group(1))

    if ordinal is not None and ordinal <= len(labels):
        return labels[ordinal - 1]

    # 直接出现文件名（允许带/不带扩展名）
    for label in labels:
        stem = re.sub(r"\.[^.]+$", "", label)
        if stem and stem in text:
            return label
    return None


def _pick_strength(text: str, default: float = 0.6) -> float:
    m = _PERCENT_PAT.search(text)
    if m:
        return round(min(1.0, max(0.0, int(m.group(1)) / 100.0)), 2)
    # 否定必须先判：否则"别太夸张"里的"夸张"会被当成强指令（0.85），
    # 用户要的"收着点"变成"更夸张"，是完全相反的结果。
    if _NEG_STRONG_PAT.search(text):
        return 0.35
    if _SOFT_PAT.search(text):
        return 0.35
    if _STRONG_PAT.search(text):
        return 0.85
    return default


def _split_role_clauses(text: str) -> dict[str, str]:
    """粗粒度切开句子，让每个角色只看自己附近的修饰词。

    没有角色关键词但含强度词的短句（如"强度80%"）继承上一个角色，
    避免强度被错误归给其他角色。
    """
    chunks = re.split(r"[，,。；;、\s]+", text)
    clauses = {"base": "", "expression": "", "lighting": ""}
    strength_hint = _STRENGTH_HINT_PAT
    last_role = None
    for chunk in chunks:
        if not chunk:
            continue
        role = None
        if _LIGHT_PAT.search(chunk):
            role = "lighting"
        elif _EXPR_PAT.search(chunk):
            role = "expression"
        elif _BASE_PAT.search(chunk):
            role = "base"

        if role:
            last_role = role
            clauses[role] += chunk
        elif last_role and strength_hint.search(chunk):
            clauses[last_role] += chunk
    return clauses


def _strip_filenames(text: str) -> str:
    """把带扩展名的文件名 token 替换成占位符，避免文件名里的词被当角色。

    例如 "1_底图_自然光平和.jpg做底" 中的"自然光"不该触发光线角色，
    真正的角色词是后面的"做底"。
    """
    # 注意：\w 在中文环境会匹配汉字，会把"做底"一起吞掉，
    # 所以这里用「非标点非空白」的字符类，且只到扩展名结束。
    # 不用 \b：中文在 \w 里，".jpg做底" 的 \b 不成立。
    # 扩展名是固定的 3-4 字母，后面直接跟动词，非贪婪匹配到扩展名即可。
    # 两遍：先保留「编号_文件名」开头的编号（"底图1_底图_自然光平和.jpg" → "底图1 Ｆ"），
    # 再剥掉没有编号前缀的文件名。这样角色词"底图"和编号都不会被吞掉。
    out = re.sub(
        r"([1-8])_[^，,。；;、\s]*?\.(?:jpeg|png|webp|bmp|jpg)",
        r"\1 Ｆ ", text, flags=re.I,
    )
    return re.sub(
        r"[^\s，,。；;、]+?\.(?:jpeg|png|webp|bmp|jpg)", " Ｆ ", out, flags=re.I
    )


def _strip_algorithms(text: str) -> str:
    """剥掉算法名，避免"保留光影"里的"光"被误判为光线角色。"""
    out = text
    for pattern in (_POISSON_PAT, _MULTIBAND_PAT, _WARP_PAT):
        out = pattern.sub(" ", out)
    return out


def _split_chunks(text: str) -> list[str]:
    """按中文/英文标点切开，保留每一小句。"""
    return [chunk for chunk in re.split(r"[，,。；;、\s]+", text) if chunk]


def _ordinals_in(chunk: str, labels: list[str]) -> list[int]:
    """取出一小句里所有照片编号（支持 照片N/图N/第N张/N号/用N）。"""
    cn_num = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8}
    found: list[int] = []
    # 直接出现文件名（含或不含扩展名）时，返回该照片的序号。
    # 必须按文本出现位置排序：倒装句"2的文件...放到1上"里 2 在前。
    stem_hits = []
    for index, label in enumerate(labels, 1):
        stem = re.sub(r"\.[^.]+$", "", label)
        if stem and stem in chunk:
            stem_hits.append((chunk.find(stem), index))
    for _, index in sorted(stem_hits):
        found.append(index)
    for pattern in (
        r"(?:照片|图|第)\s*([1-8一二三四五六七八])\s*(?:张|号)?",
        r"([1-8])\s*号(?:照片|图)?",
        r"(?:用|取|拿|选|要|照|参考|借)\s*([1-8])(?!\d)",
        # "1为底"/"1做底" —— 数字紧跟"为底"类动词
        r"([1-8])(?!\d)\s*(?:为|做|当|作)\s*底",
        # "放到1上"/"贴到第2张上" —— 目标图编号
        r"(?:到|在)\s*(?:照片|图|第)?\s*([1-8])\s*(?:张|号)?\s*(?:上|身上|脸上)",
        # 倒装/省略："底图1"/"嘴2"/"3的光" —— 数字紧跟角色词
        rf"(?:{_ROLE_WORDS})\s*([1-8])(?!\d)",
        # "光线跟3走"/"表情跟2走" —— 编号夹在"跟…走"中间
        r"跟\s*([1-8])\s*走",
        rf"([1-8])(?!\d)\s*的\s*(?:{_ROLE_WORDS})",
        # "1做底"/"2出笑" —— 数字紧跟动词短语
        r"([1-8])(?!\d)\s*(?:做底|当底|打底|出笑|出表情)",
    ):
        for token in re.findall(pattern, chunk):
            ordinal = int(token) if token.isdigit() else cn_num.get(token)
            if ordinal and ordinal <= len(labels) and ordinal not in found:
                found.append(ordinal)
    return found


def _roles_of(chunk: str) -> list[str]:
    """判断一小句里的全部角色（"图2的笑容放到图1上"同时含表情和底图）。"""
    roles = []
    for role, pattern in _ROLE_PATTERNS.items():
        if pattern.search(chunk):
            roles.append(role)
    return roles


def _role_of(chunk: str) -> str | None:
    """取一小句的主角色（第一个命中）。"""
    roles = _roles_of(chunk)
    return roles[0] if roles else None


def _region_source_is_implicit(chunk: str) -> bool:
    """区域改色这一小句里，有没有"明确的来源标记"。

    有标记 = "改成/染成 + 编号"（来源在动词后）或 "跟/像/参考 + 编号"（来源在介词后）。
    都没有时只能按"就近往前取"猜。小句里只有一个编号时猜得准；
    一旦出现两个编号（"我觉得第一张要是头发弄成第三张那个配色"），
    第一个往往是被改的那张 —— 与其自信地猜错，不如如实说拿不准。
    """
    change = _CHANGE_TO_PAT.search(chunk)
    if change and re.search(r"[1-8]", chunk[change.end():]):
        return False
    if _FOLLOW_SOURCE_PAT.search(chunk):
        return False
    return True


def _role_segment(chunk: str, role: str) -> str:
    """切出角色词附近的片段，供一句多角色时就近配对编号。

    "图2的笑容放到图1上"：表情词"笑容"前面是"图2"，底图词"放到图1上"自带编号1。
    """
    pattern = _ROLE_PATTERNS[role]
    match = pattern.search(chunk)
    if not match:
        return chunk
    if role in _REGION_ROLES:
        # "把第1张的头发改成第2张的发色"：颜色来源在"改成"之后。
        change = _CHANGE_TO_PAT.search(chunk)
        if change and re.search(r"[1-8]", chunk[change.end():]):
            return chunk[change.end():]
        follow = _FOLLOW_SOURCE_PAT.search(chunk)
        if follow:
            return chunk[follow.start():]
        if _REGION_TARGET_ONLY.match(chunk):
            # "给第1张的衣服换个颜色"：编号属于被改的那张，本句没有颜色来源
            return match.group()
    segment = match.group()
    if re.search(r"[1-8一二三四五六七八]", segment):
        return segment
    start = max(0, match.start() - 5)
    return chunk[start:match.end()]


def parse_command(text: str, labels: list[str]) -> ComposeCommand:
    """本地规则解析。labels 为界面上照片的顺序列表。

    分句驱动：每个小句内「角色词 + 就近照片编号」配对，
    解决"照片2的嘴，照片1的脸，光线参考照片3"这类跨句错配。
    confidence >= 0.6 视为明确指令，可直接执行；否则交给 B 层。
    """
    text = (text or "").strip()
    cmd = ComposeCommand()
    # 角色判断用剥掉文件名/算法名的文本，避免"自然光"/"大笑"/"保留光影"误判角色
    plain = _strip_algorithms(_strip_filenames(text))

    # 原文句（取编号）、净文句（取角色）一一对应
    chunks = _split_chunks(text)
    plain_chunks = _split_chunks(plain)
    if len(plain_chunks) != len(chunks):
        plain_chunks = [_strip_algorithms(_strip_filenames(chunk)) for chunk in chunks]

    # 先给每个含角色的小句分配照片编号；一句多编号时按顺序对应多个角色。
    assignments: dict[str, str] = {}
    role_chunks: dict[str, str] = {
        "base": "", "expression": "", "lighting": "", "hair": "", "clothes": "",
    }
    pending_roles: list[str] = []  # 有角色词但本句没编号，留给下一句数字补
    ambiguous_roles: list[str] = []  # 改色来源拿不准（一小句里两个编号又没有来源标记）
    strength_hint = _STRENGTH_HINT_PAT
    last_role: str | None = None

    for chunk, plain_chunk in zip(chunks, plain_chunks):
        roles = _roles_of(plain_chunk)
        ordinals = _ordinals_in(chunk, labels)

        if roles:
            last_role = roles[0]
            for role in roles:
                role_chunks[role] += chunk
                if ordinals:
                    # 一句多角色时按角色出现顺序分配编号：
                    # "图2的笑容放到图1上" → 表情=2，底图=1
                    ordinals_for_role = _ordinals_in(_role_segment(plain_chunk, role), labels)
                    # 就近片段取不到编号时（文件名被剥成占位符），按角色出现顺序
                    # 依次取本句的编号，而不是所有角色都抢第一个。
                    role_pos = roles.index(role)
                    if (role in _REGION_ROLES and len(ordinals) >= 2
                            and _region_source_is_implicit(plain_chunk)):
                        # "我觉得第一张要是头发弄成第三张那个配色"：两个编号、没有
                        # 来源标记，就近取大概率拿到被改的那张。不猜，交给兜底。
                        ambiguous_roles.append(role)
                        continue
                    if (
                        role in _REGION_ROLES
                        and not ordinals_for_role
                        and _REGION_TARGET_ONLY.match(plain_chunk)
                    ):
                        # "给第1张的衣服换个颜色"：编号是被改的那张，不是颜色来源，
                        # 留给后面的句子补（"…，参考第3张"）。
                        pending_roles.append(role)
                        continue
                    pick = (
                        ordinals_for_role[0] if ordinals_for_role
                        else ordinals[min(role_pos, len(ordinals) - 1)]
                    )
                    assignments[role] = labels[pick - 1]
                    if role in pending_roles:
                        pending_roles.remove(role)
                else:
                    pending_roles.append(role)
        elif strength_hint.search(chunk) and last_role:
            # "强度80%"/"轻一点"/"稍微自然些" 这类纯修饰句，归给最近提到的角色
            role_chunks[last_role] += chunk

    # 显式句式优先补齐缺口（不改动已经配对成功的角色）：
    #   放到 N 上 / 以 N 为底 → 底图；"1和2合一下" → 底图1 + 表情2
    #   "把第1张的头发改成…" → 被改的第1张是底图
    if "base" not in assignments:
        hit = (
            _TARGET_TO_PAT.search(text) or _BASE_OF_PAT.search(text)
            or _REGION_TARGET_PAT.search(text) or _REGION_TARGET_GIVEN_PAT.search(text)
        )
        if hit:
            ordinal = int(hit.group(1))
            if 1 <= ordinal <= len(labels):
                assignments["base"] = labels[ordinal - 1]
    pair = _PAIR_PAT.search(text)
    if pair:
        first, second = int(pair.group(1)), int(pair.group(2))
        if "base" not in assignments and 1 <= first <= len(labels):
            assignments["base"] = labels[first - 1]
        if "expression" not in assignments and 1 <= second <= len(labels):
            assignments["expression"] = labels[second - 1]

    # 兜底：角色在前一句、编号在后一句（如"表情参考……，用第2张"）
    if pending_roles:
        all_ordinals = _ordinals_in(text, labels)
        used = set(assignments.values())
        for role in pending_roles:
            spare = next((n for n in all_ordinals if labels[n - 1] not in used), None)
            if spare:
                assignments[role] = labels[spare - 1]
                used.add(labels[spare - 1])

    # 单句只有一个角色+一个编号时，用全局兜底（如"用2的嘴"）
    global_ordinals = _ordinals_in(text, labels)
    for role in ("base", "expression", "lighting"):
        if role not in assignments and _role_of(plain) == role and global_ordinals:
            assignments[role] = labels[global_ordinals[0] - 1]

    cmd.base = assignments.get("base")
    cmd.expression = assignments.get("expression")
    cmd.lighting = assignments.get("lighting")
    cmd.hair_source = assignments.get("hair")
    cmd.clothes_source = assignments.get("clothes")

    # 强度只从各自角色的分句取，不跨角色兜底
    cmd.expression_strength = _pick_strength(role_chunks["expression"])
    cmd.lighting_strength = _pick_strength(role_chunks["lighting"])
    # 眼/嘴分区之后，嘴部强度才是"表情像不像"的开关。
    # 用户说了"强度80%/自然一点/夸张一点"就必须落到嘴部强度上，
    # 否则引擎按照搬默认 1.0 走，改指令等于没改（曾经的结果一模一样）。
    if cmd.expression and _STRENGTH_HINT_PAT.search(role_chunks["expression"]):
        cmd.mouth_strength = cmd.expression_strength
    # 用户明确点名眼睛（"眼睛用2的"）时必须真的动眼睛：
    # 下面那条"指令流默认不动眼睛"只针对没提眼睛的情况。
    if cmd.expression and _EYE_PAT.search(role_chunks["expression"]):
        cmd.eye_strength = _pick_strength(role_chunks["expression"], 0.6)
    # 指令流默认不动眼睛：参考图的眼部常带伪影，眼嘴一起搬会脏。
    if cmd.eye_strength is None:
        cmd.eye_strength = 0.0

    # 区域改色强度：说了"淡一点/强烈一点"才落值，没说交给页面默认（0.75）。
    for role, attr in (("hair", "hair_strength"), ("clothes", "clothes_strength")):
        if assignments.get(role) and _STRENGTH_HINT_PAT.search(role_chunks[role]):
            setattr(cmd, attr, _pick_strength(role_chunks[role], 0.75))

    # 算法与变形偏好
    if _MULTIBAND_PAT.search(text):
        cmd.blend_mode = "multiband"
    elif _POISSON_PAT.search(text):
        cmd.blend_mode = "poisson"
    if _WARP_PAT.search(text):
        cmd.warp_strength = 0.4
    if re.search(r"不要(自动)?修正|关闭质检|不质检", text):
        cmd.auto_fix = False

    # 置信度（区域角色与主角色同权重：能配对上照片就是解出来了）
    assigned_count = sum(1 for role in assignments)
    score = 0.25 * assigned_count + (0.25 if global_ordinals else 0.0)
    if assigned_count:
        score += 0.2
    if _EXPR_PAT.search(plain) and not cmd.expression:
        score -= 0.15
    if _LIGHT_PAT.search(plain) and not cmd.lighting:
        score -= 0.15
    if _BASE_PAT.search(plain) and not cmd.base:
        score -= 0.1
    if _HAIR_PAT.search(plain) and not cmd.hair_source:
        score -= 0.1
    if _CLOTHES_PAT.search(plain) and not cmd.clothes_source:
        score -= 0.1

    cmd.confidence = round(max(0.0, min(1.0, score)), 2)

    # ── 可疑检测：规则层「知道自己不知道」──────────────────────────
    # 目的不是纠错，而是识别「可能解错」的情况，让上层转给 LLM 兜底，
    # 避免像之前"用2的嘴"那样静默执行错误结果。
    suspicion = []
    mentioned_roles = {role for role, pattern in _ROLE_PATTERNS.items() if pattern.search(plain)}
    # 0) 啥都没解析出来（无角色、无照片）却说了一句话 → 最该兜底的情况
    if (not assignments and not mentioned_roles
            and len(re.findall(r"[\u4e00-\u9fff]", text)) >= 4):
        suspicion.append("没有识别到任何合成角色或照片")
    # 1) 明确提到角色但没配对上照片
    for role, label in (
        ("base", "底图"), ("expression", "表情"), ("lighting", "光线"),
        *[(role, _REGION_LABELS[role]) for role in _REGION_ROLES],
    ):
        if role in mentioned_roles and not assignments.get(role):
            suspicion.append(f"提到{label}但没找到对应照片")

    # 2) 编号数量多于已分配角色数 —— 有编号没被用上，可能配错
    used_ordinals = {
        labels.index(value) + 1 for value in assignments.values() if value in labels
    }
    unused_ordinals = [n for n in global_ordinals if n not in used_ordinals]
    if unused_ordinals and len(global_ordinals) > len(assignments):
        suspicion.append(f"编号{unused_ordinals}未分配，可能配错")

    # 3) 句子较长却只认出一个角色 —— 可能漏掉了其他角色词
    if len(text) >= 18 and len(mentioned_roles) == 1 and len(global_ordinals) >= 2:
        suspicion.append("长句只识别到一个角色")

    # 3.5) 改色来源拿不准：一小句里两个编号又没有来源标记，不硬猜
    if ambiguous_roles:
        names = "、".join(_REGION_LABELS[role] for role in ambiguous_roles)
        suspicion.append(f"{names}的颜色来源拿不准（一句话里出现了多个编号）")

    # 4) 不认识的动词（用户可能在描述别的操作，规则层不该硬解）。
    #    先剔除算法词、强度词，避免"多频段"/"自然一点"被当成未知动词。
    stripped = text
    for pattern in (
        _POISSON_PAT, _MULTIBAND_PAT, _WARP_PAT, _SOFT_PAT, _STRONG_PAT,
        re.compile(r"强度|%|自动|修正|质检"),
    ):
        stripped = pattern.sub("", stripped)
    known_verbs = re.compile(r"用|取|拿|选|要|做|当|放|为底|打底|参考|融合|合成|的")
    chinese_chars = re.findall(r"[\u4e00-\u9fff]", stripped)
    # 只有「角色没配对成功」时才用这条；像"图1底图，图2嘴"这种名词短语
    # 虽然没有动词，但配对正确，不该被误判为可疑。
    if (not assignments and chinese_chars
            and not known_verbs.search(stripped) and len(chinese_chars) >= 4):
        suspicion.append("没有识别到明确的操作动词")

    cmd.suspicious = bool(suspicion)
    cmd.suspicion_reason = "；".join(suspicion)
    region_reason = "".join(
        f"，{_REGION_LABELS[role]}颜色={getattr(cmd, f'{role}_source')}"
        for role in _REGION_ROLES if getattr(cmd, f"{role}_source")
    )
    cmd.reason = (
        f"本地规则识别：底图={cmd.base or '未指定'}，"
        f"表情={cmd.expression or '未指定'}，光线={cmd.lighting or '未指定'}"
        f"{region_reason}"
    )
    return cmd


def need_llm(cmd: ComposeCommand, mode: str = "auto") -> bool:
    """是否应交给 B 层。mode: auto（规则优先）/ llm（强制智能）/ rule（只用规则）。"""
    if mode == "llm":
        return True
    if mode == "rule":
        return False
    # 低置信度 或 规则层自检可疑 → 交给 LLM 兜底，宁可花几厘钱也不静默出错
    return cmd.confidence < 0.6 or cmd.suspicious
