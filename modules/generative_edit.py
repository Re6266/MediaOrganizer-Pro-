# -*- coding: utf-8 -*-
"""生成式重绘：换发型 / 换衣服款式。

与 `region_transfer`（只改颜色）的分工：
- region_transfer：像素搬运，改色、换背景、调色 —— 快、稳、100% 保原图质感。
- 本模块：把「头发/衣服」区域挖掉，交给本地 SD1.5 + ControlNet-inpaint 重新画出来，
  再按 mask 贴回原图。能做到改形状/材质/款式，但属于**生成**，细节不再等于原照片。

生成式使用独立的 Python 环境，避免与图像分析环境产生依赖冲突。
交付包优先读取相邻 redraw 目录；开发环境可通过 GEN_PYTHON / GEN_MODELS 指定。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import cv2
import numpy as np

from config import BASE_DIR, DATA_DIR

_runtime_root = DATA_DIR / "redraw"
if not _runtime_root.exists():
    _runtime_root = BASE_DIR / "data" / "redraw"
_bundle = BASE_DIR.parent / "redraw"
_runtime_python = _bundle / "runtime" / "python.exe"
if not _runtime_python.is_file():
    _runtime_python = _runtime_root / "runtime" / "Scripts" / "python.exe"
_runtime_models = _bundle / "models" if (_bundle / "models").is_dir() else _runtime_root / "models"
_legacy_python = Path(r"D:\ai-genenv\Scripts\python.exe")
_legacy_models = Path(r"D:\ai-models")
if not _runtime_python.is_file():
    _runtime_python = _legacy_python
if not (_runtime_models / "inpaint" / "model_index.json").is_file():
    _runtime_models = _legacy_models
GEN_PYTHON = Path(os.environ.get("GEN_PYTHON") or (
    _runtime_python
))
MODELS = Path(os.environ.get("GEN_MODELS") or (
    _runtime_models
))
WORKER = Path(__file__).with_name("gen_worker.py")
STAMP = MODELS / ".env_ok"

ENGINE_NAME = "local-sd15-inpaint-v1"

# 常见说法 → SD 能懂的英文描述。命中就用，未命中再走 DeepSeek 翻译。
HAIR_WORDS = {
    "长卷发": "long wavy curly hair",
    "长直发": "long straight hair",
    "长发": "long hair",
    "短发": "short bob hair",
    "寸头": "buzz cut short hair",
    "丸子头": "hair bun updo",
    "盘发": "elegant updo hair",
    "马尾": "ponytail hair",
    "双马尾": "twin tails hair",
    "齐刘海": "blunt bangs hairstyle",
    "空气刘海": "wispy see-through bangs",
    "中分": "middle parted hair",
    "卷发": "curly wavy hair",
    "波浪卷": "big loose waves hair",
    "烫发": "permed curly hair",
    "编发": "braided hair",
    "染成金色": "blonde hair",
    "金发": "blonde hair",
    "棕发": "brown hair",
    "黑发": "black hair",
    "红发": "auburn red hair",
    "亚麻色": "ash blonde hair color",
    "精灵短发": "pixie cut hair",
}

CLOTHES_WORDS = {
    "牛仔外套": "wearing a denim jacket",
    "西装": "wearing a tailored suit jacket",
    "衬衫": "wearing a button-up shirt",
    "白衬衫": "wearing a white dress shirt",
    "格子衬衫": "wearing a plaid flannel shirt",
    "毛衣": "wearing a knit sweater",
    "高领毛衣": "wearing a turtleneck sweater",
    "卫衣": "wearing a hoodie",
    "连帽衫": "wearing a hooded sweatshirt",
    "皮夹克": "wearing a black leather jacket",
    "风衣": "wearing a trench coat",
    "大衣": "wearing a wool overcoat",
    "羽绒服": "wearing a puffer jacket",
    "T恤": "wearing a crew neck t-shirt",
    "polo": "wearing a polo shirt",
    "POLO": "wearing a polo shirt",
    "吊带": "wearing a camisole top",
    "连衣裙": "wearing a dress",
    "针织开衫": "wearing a knit cardigan",
    "冲锋衣": "wearing an outdoor shell jacket",
    "运动服": "wearing sportswear",
    "和服": "wearing a kimono",
}

# 颜色词表：词表里的 prompt 只有"款式"，颜色必须单独抽出来拼进去。
# 顺序重要 —— 长词在前，避免"深蓝色"被"蓝色"抢先匹配。
_COLOR_MAP = (
    ("深蓝色", "navy blue"), ("浅蓝色", "light blue"), ("酒红色", "burgundy"),
    ("牛仔蓝", "denim blue"), ("卡其色", "khaki"), ("咖啡色", "brown"),
    ("驼色", "camel"), ("米白色", "off-white"), ("米色", "beige"),
    ("深绿色", "dark green"), ("浅绿色", "light green"), ("墨绿色", "dark green"),
    ("藏青色", "navy"), ("银灰色", "silver grey"), ("浅灰色", "light grey"),
    ("深灰色", "dark grey"), ("深红色", "dark red"), ("粉红色", "pink"),
    ("黑色", "black"), ("白色", "white"), ("红色", "red"), ("蓝色", "blue"),
    ("绿色", "green"), ("黄色", "yellow"), ("紫色", "purple"), ("粉色", "pink"),
    ("灰色", "grey"), ("棕色", "brown"), ("褐色", "brown"), ("橙色", "orange"),
    ("金色", "gold"), ("银色", "silver"), ("彩色", "colorful"),
)

QUALITY = (
    "photorealistic, ultra detailed, natural skin texture, "
    "soft natural lighting, sharp focus, 85mm portrait photograph, "
    "matches the original photo's tone and lighting"
)

_READY_CACHE: tuple[bool, str] | None = None


def _models_present() -> tuple[bool, str]:
    if not GEN_PYTHON.exists():
        return False, f"未找到生成式环境：{GEN_PYTHON}"
    worker = WORKER
    if not worker.exists():
        return False, "缺少 gen_worker.py"
    inpaint = MODELS / "inpaint" / "model_index.json"
    if not inpaint.exists():
        return False, f"缺少 inpaint 底模：{MODELS / 'inpaint'}"
    if not (inpaint.parent / "feature_extractor" / "preprocessor_config.json").is_file():
        return False, "缺少重绘模型的预处理配置"
    for component, stem, legacy in (
        ("unet", "diffusion_pytorch_model", "diffusion_pytorch_model"),
        ("vae", "diffusion_pytorch_model", "diffusion_pytorch_model"),
        ("text_encoder", "model", "pytorch_model"),
    ):
        folder = MODELS / "inpaint" / component
        if not any((folder / filename).is_file() for filename in (
            f"{stem}.fp16.safetensors", f"{stem}.safetensors", f"{legacy}.bin",
        )):
            return False, f"缺少重绘模型权重（{component}）"
    return True, "ok"


def is_available(refresh: bool = False) -> tuple[bool, str]:
    """检查生成式链路是否就绪。

    结果带两级缓存：进程内缓存 + 磁盘时间戳。因为自检要起一个 torch 子进程
    （约 2 秒），Streamlit 每次交互都 rerun，不能每次都探。
    """
    global _READY_CACHE
    if _READY_CACHE is not None and _READY_CACHE[0] and not refresh:
        return _READY_CACHE
    ok, msg = _models_present()
    if ok and not refresh and STAMP.exists():
        try:
            if time.time() - STAMP.stat().st_mtime < 86400:
                _READY_CACHE = (True, "ok")
                return _READY_CACHE
        except OSError:
            pass
    if ok:
        try:
            out = subprocess.run(
                [str(GEN_PYTHON), "-c", "from diffusers import StableDiffusionInpaintPipeline; import torch"],
                capture_output=True, text=True, timeout=120,
            )
            if out.returncode:
                ok, msg = False, "重绘运行依赖未就绪"
            else:
                msg = "ok"
                try:
                    STAMP.write_text("ok", encoding="utf-8")
                except OSError:
                    pass
        except Exception as exc:
            ok, msg = False, f"环境自检失败：{exc}"
    _READY_CACHE = (ok, msg)
    return _READY_CACHE


def describe_to_prompt(text: str, region: str | None = None) -> tuple[str, str]:
    """把中文描述转成英文 prompt，返回 (prompt, 命中的中文词)。

    颜色必须单独抽出来拼进 prompt：词表里是 "wearing a turtleneck sweater"，
    原文的"黑色"如果只做子串匹配就会被丢掉，模型就自由发挥成米色毛衣
    （实测踩过：说"黑色高领毛衣"生成了一件米白的）。
    """
    text = (text or "").strip()
    if not text:
        return "", ""
    color_en, text_wo_color = _extract_color(text)
    scan = text_wo_color or text
    hits = []
    for table in (HAIR_WORDS, CLOTHES_WORDS):
        # 长词优先，避免"毛衣"抢在"高领毛衣"前面
        for cn in sorted(table, key=len, reverse=True):
            if cn in scan:
                hits.append(table[cn])
                break
    if hits:
        prompt = ", ".join(dict.fromkeys(hits))
        if color_en:
            prompt = _apply_color(prompt, color_en, region)
        return prompt, text
    # 没命中词表：原文可能是英文，直接拼进 prompt
    if all(ord(c) < 128 for c in text):
        return text, ""
    # 只有颜色没认出发型/衣服（例如"黑色"）时不算命中，交给上层报错
    return "", text


def _apply_color(prompt: str, color_en: str, region: str | None) -> str:
    """把颜色塞进英文 prompt 的语法位置。

    "wearing a turtleneck sweater" + black → "wearing a black turtleneck sweater"；
    头发则追加 "long wavy curly hair, black hair"，两种说法模型都认得。
    """
    head = prompt.split(",")[0].strip()
    if head.startswith("wearing "):
        rest = head[len("wearing "):]
        article = ""
        for cand in ("a ", "an "):
            if rest.startswith(cand):
                article, rest = cand, rest[len(cand):]
                break
        rest = f"{color_en} {rest}".strip()
        first = f"wearing {article}{rest}"
        tail = prompt[len(head):]
        return first + tail
    if region == "hair":
        return f"{prompt}, {color_en} hair"
    return f"{color_en} {prompt}"


def _extract_color(text: str) -> tuple[str, str]:
    """抽出颜色词，返回 (英文颜色, 去掉颜色后的文本)。长词优先。"""
    for cn, en in _COLOR_MAP:
        if cn in text:
            return en, text.replace(cn, " ", 1)
    return "", text


def _describe_hair_color(bgr: np.ndarray) -> str:
    """估底图发色，用于"只换发型、别换发色"。

    没有这个约束时，模型会把深棕发画成浅金棕（实测），
    因为 prompt 里"long wavy curly hair"默认就长得偏浅。
    """
    try:
        from modules.region_transfer import segment_masks

        masks = segment_masks(bgr)
        if not masks:
            return ""
        m = masks["hair"] > 0.5
    except Exception:
        return ""
    if int(m.sum()) < 500:
        return ""
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    lum = float(lab[:, :, 0][m].mean()) * 100.0 / 255.0
    warm = float(lab[:, :, 2][m].mean()) - 128.0
    if lum < 28:
        return "black"
    if lum < 46:
        return "dark brown" if warm > 6 else "black"
    if lum < 66:
        return "brown" if warm > 8 else "dark blonde"
    return "light brown" if warm > 10 else "blonde"


def default_prompt(region: str) -> str:
    if region == "hair":
        return "long natural wavy hair, realistic hair strands"
    return "wearing a clean casual shirt, realistic fabric folds"


def expand_mask(
    mask: np.ndarray,
    region: str,
    grow: float = 0.18,
    protect: np.ndarray | None = None,
) -> np.ndarray:
    """把分割出的区域往外扩一圈。

    换发型/换款式时，新内容会长到原区域之外（短发→长发、紧身→宽松），
    mask 卡得太紧模型就没地方画；扩太多又会啃到脸。这里按区域尺寸的百分比扩。

    `protect` 传人脸软蒙版：外扩后从 mask 里扣掉脸部，否则模型会把脸一起重画
    （实测换长发时整张脸被画成另一个人，还长出了胡子）。
    """
    m = (mask > 0.4).astype(np.uint8) * 255
    ys, xs = np.where(m > 0)
    if len(ys) == 0:
        return m
    h = ys.max() - ys.min() + 1
    pad = max(4, int(h * grow))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (pad * 2 + 1, pad * 2 + 1))
    grown = cv2.dilate(m, kernel, iterations=1)
    # 头发向下多长一些（长发垂下来），衣服左右多扩一些（版型宽松）
    if region == "hair":
        shift = int(h * 0.25)
        shifted = np.zeros_like(grown)
        if shift > 0:
            shifted[shift:, :] = grown[:-shift, :]
        grown = cv2.bitwise_or(grown, shifted)

    if protect is not None:
        face = (protect > 0.45).astype(np.uint8) * 255
        # 往里收几像素再扣，留出发际线的过渡带，否则头发和脸之间会出现一条缝
        face = cv2.erode(face, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        grew_back = cv2.subtract(grown, face)
        # 只有确实还有区域剩下才用，避免整块 mask 被扣没
        if (grew_back > 127).sum() > 0.15 * max(1, (grown > 127).sum()):
            grown = grew_back

    grown[grown > 0] = 255
    return cv2.GaussianBlur(grown, (0, 0), max(1.0, pad * 0.10))


def describe_vision(
    base_bgr: np.ndarray,
    ref_bgr: np.ndarray,
    description: str = "",
) -> tuple[str, dict]:
    """调用视觉模型读参考图发型，返回 (英文 prompt, 识别信息)。

    只发图片和文字，任何失败都抛异常，由上层决定是否回退本地词表。
    """
    from modules.llm_client import describe_hairstyle

    info = describe_hairstyle(ref_bgr, hint=description)
    prompt = info["prompt"]
    # 只换发型不改色时，钉住参考图发色，避免模型自由发挥
    color_en = ""
    for cn, en in _COLOR_MAP:
        if cn in str(info.get("color", "")):
            color_en = en
            break
    if not color_en:
        color_map = {"黑": "black", "深棕": "dark brown", "棕": "brown", "浅棕": "light brown",
                     "金": "blonde", "红": "auburn red", "灰": "grey", "白": "white"}
        color_en = color_map.get(str(info.get("color", "")), "")
    return prompt, {
        "source": "vision",
        "length": info.get("length"),
        "color": info.get("color"),
        "texture": info.get("texture"),
        "part": info.get("part"),
        "bangs": info.get("bangs"),
        "reason": info.get("reason"),
        "color_en": color_en,
        "prompt": prompt,
    }


def redraw_variants(
    base_bgr: np.ndarray,
    mask: np.ndarray,
    region: str,
    description: str = "",
    ref_bgr: np.ndarray | None = None,
    vision_prompt: str | None = None,
    steps: int = 28,
    guidance: float = 6.5,
    ip_scale: float = 0.6,
    strength: float = 1.0,
    seed: int = 1234,
    variants: int = 4,
    size: int = 768,
    timeout: int = 7200,
) -> tuple[list[np.ndarray], dict]:
    """一次加载模型生成多张候选，返回 (图片列表, 信息字典)。

    `vision_prompt` 由 describe_vision 提供；不传时退回本地词表。
    """
    ok, msg = is_available()
    if not ok:
        raise RuntimeError(f"生成式链路未就绪：{msg}")

    note = ""
    if vision_prompt:
        prompt = vision_prompt
        note = "视觉模型"
    else:
        prompt, note = describe_to_prompt(description, region)
        if not prompt:
            prompt = default_prompt(region)
            note = note or "未指定描述，使用默认描述"
            if note and all(ord(c) >= 128 for c in note):
                raise RuntimeError(
                    f"没识别出「{note}」对应的发型/衣服说法，请用更具体的词，"
                    "例如「长卷发」「牛仔外套」"
                )

    full_prompt = f"{prompt}, {QUALITY}"
    variants = max(1, min(4, int(variants)))
    seeds = [int(seed) + i * 7919 for i in range(variants)]
    tmp = Path(tempfile.mkdtemp(prefix="genvariants_"))
    try:
        base_path = tmp / "base.png"
        mask_path = tmp / "mask.png"
        ref_path = tmp / "ref.png"
        out_path = tmp / "out.png"
        job_path = tmp / "job.json"

        ok, buf = cv2.imencode(".png", base_bgr)
        buf.tofile(str(base_path))
        ok, buf = cv2.imencode(".png", mask)
        buf.tofile(str(mask_path))
        has_ref = False
        if ref_bgr is not None and getattr(ref_bgr, "size", 0):
            ok, buf = cv2.imencode(".png", ref_bgr)
            buf.tofile(str(ref_path))
            has_ref = True

        job = {
            "base": str(base_path),
            "mask": str(mask_path),
            "ref": str(ref_path) if has_ref else None,
            "out": str(out_path),
            "prompt": full_prompt,
            "steps": int(steps),
            "guidance": float(guidance),
            "ip_scale": float(ip_scale),
            "strength": float(strength),
            "seeds": seeds,
            "max_variants": variants,
            "size": int(size),
            "use_ip": bool(has_ref),
        }
        job_path.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")

        proc = subprocess.run(
            [str(GEN_PYTHON), str(WORKER), "--job", str(job_path)],
            capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "GEN_MODELS": str(MODELS)},
        )
        conf = None
        for line in (proc.stdout or "").splitlines():
            if line.startswith("@@RESULT@@"):
                conf = json.loads(line[len("@@RESULT@@"):])
        if conf is None:
            tail = (proc.stderr or "").strip().splitlines()[-4:]
            raise RuntimeError(f"生成进程异常退出（{proc.returncode}）：" + " | ".join(tail))
        if not conf.get("ok"):
            raise RuntimeError(conf.get("error", "未知错误"))

        images: list[np.ndarray] = []
        for path in conf.get("outs", [conf.get("out")]):
            data = np.fromfile(str(path), dtype=np.uint8)
            img = cv2.imdecode(data, cv2.IMREAD_COLOR)
            if img is not None:
                images.append(img)
        info = {
            "engine": ENGINE_NAME,
            "region": region,
            "prompt": full_prompt,
            "matched": note,
            "elapsed": conf.get("elapsed"),
            "gen_size": conf.get("gen_size"),
            "ip_adapter": conf.get("ip_adapter", False),
            "mask_ratio": conf.get("mask_ratio"),
            "seeds": conf.get("seeds", seeds),
            "variants": len(images),
            "local_only": True,
        }
        return images, {"info": info}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def redraw(
    base_bgr: np.ndarray,
    mask: np.ndarray,
    region: str,
    description: str = "",
    ref_bgr: np.ndarray | None = None,
    steps: int = 28,
    guidance: float = 6.5,
    ip_scale: float = 0.6,
    strength: float = 1.0,
    seed: int = 1234,
    size: int = 768,
    timeout: int = 1800,
    prompt_override: str | None = None,
) -> tuple[np.ndarray, dict]:
    """对 base 的 mask 区域做生成式重绘。返回 (新图, 信息字典)。"""
    ok, msg = is_available()
    if not ok:
        raise RuntimeError(f"生成式链路未就绪：{msg}")

    prompt, note = describe_to_prompt(description, region)
    prompt = prompt_override or prompt
    if not prompt:
        prompt = default_prompt(region)
        note = note or "未指定描述，使用默认描述"
        if note and all(ord(c) >= 128 for c in note):
            raise RuntimeError(
                f"没识别出「{note}」对应的发型/衣服说法，请用更具体的词，"
                "例如「长卷发」「牛仔外套」"
            )

    color_en, _ = _extract_color(description or "")
    color_kept = ""
    strength_bumped = False
    if color_en and strength < 1.0:
        # 指定了颜色就必须整块重绘：strength<1 时 SD 会保留一部分原底色，
        # 实测 0.9 下"黑色高领毛衣"仍被画成米色（衣服区 L=61），1.0 才真的黑（L=16）。
        strength = 1.0
        strength_bumped = True
    if region == "hair" and not color_en:
        # 只换发型时把原发色钉住，否则模型会顺手把深棕画成浅金棕（实测）。
        color_kept = _describe_hair_color(base_bgr)
        if color_kept:
            prompt = f"{prompt}, keep the same {color_kept} hair colour"

    full_prompt = f"{prompt}, {QUALITY}"
    tmp = Path(tempfile.mkdtemp(prefix="genredraw_"))
    try:
        base_path = tmp / "base.png"
        mask_path = tmp / "mask.png"
        ref_path = tmp / "ref.png"
        out_path = tmp / "out.png"
        raw_path = tmp / "raw.png"
        job_path = tmp / "job.json"

        ok, buf = cv2.imencode(".png", base_bgr)
        buf.tofile(str(base_path))
        ok, buf = cv2.imencode(".png", mask)
        buf.tofile(str(mask_path))
        has_ref = False
        if ref_bgr is not None and getattr(ref_bgr, "size", 0):
            ok, buf = cv2.imencode(".png", ref_bgr)
            buf.tofile(str(ref_path))
            has_ref = True

        job = {
            "base": str(base_path),
            "mask": str(mask_path),
            "ref": str(ref_path) if has_ref else None,
            "out": str(out_path),
            "dump_raw": str(raw_path),
            "prompt": full_prompt,
            "steps": int(steps),
            "guidance": float(guidance),
            "ip_scale": float(ip_scale),
            "strength": float(strength),
            "seed": int(seed),
            "size": int(size),
            "use_ip": bool(has_ref),
        }
        job_path.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")

        proc = subprocess.run(
            [str(GEN_PYTHON), str(WORKER), "--job", str(job_path)],
            capture_output=True, text=True, timeout=timeout,
            env={**os.environ, "GEN_MODELS": str(MODELS)},
        )
        conf = None
        for line in (proc.stdout or "").splitlines():
            if line.startswith("@@RESULT@@"):
                conf = json.loads(line[len("@@RESULT@@"):])
        if conf is None:
            tail = (proc.stderr or "").strip().splitlines()[-4:]
            raise RuntimeError(f"生成进程异常退出（{proc.returncode}）：" + " | ".join(tail))
        if not conf.get("ok"):
            raise RuntimeError(conf.get("error", "未知错误"))

        data = np.fromfile(str(out_path), dtype=np.uint8)
        result = cv2.imdecode(data, cv2.IMREAD_COLOR)
        raw = None
        if raw_path.exists():
            raw = cv2.imdecode(np.fromfile(str(raw_path), dtype=np.uint8), cv2.IMREAD_COLOR)

        info = {
            "engine": ENGINE_NAME,
            "region": region,
            "prompt": full_prompt,
            "matched": note,
            "hair_color_kept": color_kept or None,
            "color_word": color_en or None,
            "strength_used": round(float(strength), 2),
            "strength_bumped": strength_bumped,
            "elapsed": conf.get("elapsed"),
            "gen_size": conf.get("gen_size"),
            "ip_adapter": conf.get("ip_adapter", False),
            "mask_ratio": conf.get("mask_ratio"),
            "seed": int(seed),
            "local_only": True,
        }
        return (result if result is not None else base_bgr), {"info": info, "raw": raw}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
