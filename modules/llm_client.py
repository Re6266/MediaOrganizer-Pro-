"""B 层：DeepSeek 语义理解 —— 把口语化一句话解析成合成指令。

- 走 DeepSeek 的 OpenAI 兼容 HTTP 接口，用标准库 requests，不新增 SDK 依赖。
- API key 优先级：系统环境变量 DEEPSEEK_API_KEY > 项目根目录 .env。
- 原图不会上传：只发送照片的文件名和本地统计摘要（亮度/色温/清晰度），
  图片像素始终留在本地。
- 任何失败（无 key / 网络错误 / 返回格式异常）都抛出可捕获的 LLMError，
  由上层决定降级到 A 层规则。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from modules.command_parser import ComposeCommand

API_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = "deepseek-chat"
TIMEOUT = 30


class LLMError(RuntimeError):
    """LLM 调用或解析失败。"""


def _candidate_dotenv_paths() -> list[Path]:
    """按优先级返回 .env 候选路径：应用根目录 .env、用户数据目录 .env。"""
    app_env = Path(__file__).resolve().parent.parent / ".env"
    paths = [app_env]
    try:
        import config

        data_env = config.DATA_DIR / ".env"
        if data_env.resolve() != app_env.resolve():
            paths.append(data_env)
    except Exception:
        pass
    return paths


def _read_dotenv() -> dict[str, str]:
    """极简 .env 解析：KEY=VALUE，忽略 # 注释与空行。用户数据目录覆盖应用根目录。"""
    values: dict[str, str] = {}
    for env_path in _candidate_dotenv_paths():
        if not env_path.exists():
            continue
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _is_placeholder(value: str) -> bool:
    """识别模板占位符 / 没替换的中文说明，避免混进 HTTP 头导致崩溃。"""
    if not value:
        return True
    if "这里填" in value or "自己的key" in value or "your" in value.lower():
        return True
    # 真实 key 都是 ASCII；含中文一律视为未正确填写
    if any("\u4e00" <= char <= "\u9fff" for char in value):
        return True
    return False


def get_config() -> tuple[str, str]:
    """返回 (api_key, model)。环境变量优先于 .env。"""
    env = _read_dotenv()
    api_key = os.environ.get("DEEPSEEK_API_KEY") or env.get("DEEPSEEK_API_KEY", "")
    model = os.environ.get("DEEPSEEK_MODEL") or env.get("DEEPSEEK_MODEL", DEFAULT_MODEL)
    api_key = api_key.strip()
    if _is_placeholder(api_key):
        api_key = ""
    return api_key, model.strip() or DEFAULT_MODEL


def is_configured() -> bool:
    """是否已配置有效的 key（排除模板占位符）。"""
    return bool(get_config()[0])


def key_problem() -> str:
    """诊断 key 未配置的具体原因，供界面直接展示。

    已配置时返回空字符串；未配置时返回人能看懂的原因，
    避免用户把"没填"误认为"程序没识别到"。
    """
    candidates = _candidate_dotenv_paths()
    raw = _read_dotenv().get("DEEPSEEK_API_KEY", "")
    if not raw:
        if not any(p.exists() for p in candidates):
            return "未找到 .env 文件（可放在用户数据目录或应用根目录）"
        return ".env 里没有 DEEPSEEK_API_KEY 这一行"
    if _is_placeholder(raw):
        return ".env 里的 DEEPSEEK_API_KEY 还是模板占位符，需要整行替换成真实 key"
    return ""


SYSTEM_PROMPT = """你是照片合成助手。用户会给出一句中文指令，并从一组照片中挑选底图、表情参考、光线参考。
你只能输出一个 JSON 对象，不要输出任何解释文字、不要套代码块。字段如下：
{
  "base": "底图的文件名（必须来自给定列表）",
  "expression": "表情参考文件名，或 null",
  "lighting": "光线参考文件名，或 null",
  "expression_strength": 0到1的小数，没说强度就填 null,
  "lighting_strength": 0到1的小数，没说强度就填 null,
  "eye_strength": 0到1的小数或 null,
  "mouth_strength": 0到1的小数或 null,
  "hair_source": "头发颜色参考文件名，或 null",
  "clothes_source": "衣服颜色参考文件名，或 null",
  "blend_mode": "auto 或 alpha 或 poisson 或 multiband 或 fidelity",
  "warp_strength": 0到1的小数,
  "reason": "一句话说明你的选择理由"
}
约束：
1. base / expression / lighting 的值必须严格等于给定照片文件名之一（不要写"照片1"这种代号），不参考就填 null。
2. 表情参考应优先选表情明显（笑容、睁眼）的照片；光线参考应优先选亮度/色温最接近用户描述的照片。
3. 用户说"自然一点/淡淡"时强度用 0.3-0.45；说"强烈/夸张"时用 0.75-0.9；完全没提强度就填 null（交给引擎按照搬默认值处理）。
4. 用户没提嘴型变形时 warp_strength 填 0。
5. 用户只说"要某张的嘴/表情"、没说强度时，blend_mode 填 "auto"（同一张脸会自动走照搬），不要填 alpha。
6. 只做组内局部融合，不要承诺换脸、改变姿态或重打光。
7. 用户说"头发/衣服用某张的颜色"时，把那张填进 hair_source / clothes_source。
   "换发型、换衣服款式"属于生成式重绘，本接口做不到，这两个字段填 null。
8. reason 保持 30 字以内，不要在字符串里使用英文双引号或换行。
"""


def _build_user_prompt(command: str, photos: list[dict[str, Any]]) -> str:
    lines = ["用户指令：", command.strip(), "", "可选照片（序号仅作说明，请返回完整文件名）："]
    for idx, photo in enumerate(photos, 1):
        name = photo.get("name", "")
        lines.append(
            f"{idx}. {name} | 亮度={photo.get('brightness', '?')} | "
            f"色温={photo.get('temperature', '?')} | 清晰度={photo.get('sharpness', '?')}"
        )
    lines.append("")
    lines.append("请直接输出 JSON 对象。")
    return "\n".join(lines)


def _extract_json(content: str) -> dict[str, Any]:
    """容忍模型偶尔套 ```json 代码块、前后夹杂说明文字、字符串内含换行或末尾轻度截断。"""
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

    candidates = [text]
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        sliced = text[first_brace : last_brace + 1]
        if sliced != text:
            candidates.append(sliced)

    last_exc: Exception | None = None
    for cand in candidates:
        try:
            data = json.loads(cand, strict=False)
            if isinstance(data, dict):
                return data
            last_exc = LLMError("模型返回的 JSON 不是对象")
        except json.JSONDecodeError as exc:
            last_exc = exc

    # 容错：若仅在末尾字符串字段（常见于 reason）被截断，尝试补齐引号与右花括号
    if first_brace != -1:
        tail = text[first_brace:].rstrip()
        if not tail.endswith("}"):
            repaired = tail.rstrip(",") + '"}'
            try:
                data = json.loads(repaired, strict=False)
                if isinstance(data, dict) and data.get("base"):
                    return data
            except json.JSONDecodeError:
                pass

    if isinstance(last_exc, LLMError):
        raise last_exc
    raise LLMError(f"模型返回内容不是合法 JSON：{last_exc}") from last_exc


def _resolve_name(value: Any, labels: list[str]) -> str | None:
    """把模型给的文件名做容错匹配，匹配不到返回 None。"""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw or raw.lower() in ("null", "none", "不使用", "无"):
        return None
    if raw in labels:
        return raw
    stem = re.sub(r"\.[^.]+$", "", raw)
    for label in labels:
        if label == raw or re.sub(r"\.[^.]+$", "", label) == stem:
            return label
    return None


def _as_float(value: Any, default: float = 0.6) -> float:
    try:
        return round(min(1.0, max(0.0, float(value))), 2)
    except (TypeError, ValueError):
        return default


def _as_float_or_none(value: Any) -> float | None:
    """模型没给（null）时保留 None —— "没说强度"和"说了 0.6"必须能区分。"""
    if value is None or str(value).strip().lower() in ("", "null", "none"):
        return None
    try:
        return round(min(1.0, max(0.0, float(value))), 2)
    except (TypeError, ValueError):
        return None


# 用户在说"造型"而不是"颜色"
_GENERATIVE_PAT = re.compile(r"发型|刘海|烫发|剪发|卷发|直发|短发|长发|发造型|衣服款式|换套衣服|换身衣服|穿搭")
# 用户确实在说颜色
_COLOUR_PAT = re.compile(r"颜色|发色|衣色|染色|染成|色一样|一个色|换个颜色")


def _guard_generative_request(command: str, img: ComposeCommand) -> None:
    """换发型/换衣服款式是生成式重绘的事，一句话合成只支持"取颜色"。

    模型偶尔会把"发型用2的"也填进 hair_source（DeepSeek 实测就出现过），
    那会静默变成"把头发染成照片2的发色"——和用户想要的完全不是一回事。
    宁可报错回退到规则层，也不带着错参数出图。
    """
    if not (img.hair_source or img.clothes_source):
        return
    if _GENERATIVE_PAT.search(command) and not _COLOUR_PAT.search(command):
        raise LLMError(
            "换发型、换衣服款式属于生成式重绘，一句话合成只支持取颜色。"
            "请到下方「生成式重绘」里操作"
        )


VISION_MODEL = "deepseek-flash"  # V4.1-Flash，原生支持图片理解
VISION_MAX_SIDE = 1024  # 图片最长边压到这个尺寸：够看清发型，又省 token
_VISION_TIMEOUT = 90


def _image_to_data_uri(image_bgr, max_side: int = VISION_MAX_SIDE) -> str:
    """把 BGR numpy 图压成 JPEG data URI。

    不落盘、不改原图；最长边限制在 max_side，避免大图吃满 token。
    """
    import base64

    import cv2

    h, w = image_bgr.shape[:2]
    long_side = max(h, w)
    img = image_bgr
    if long_side > max_side:
        scale = max_side / float(long_side)
        img = cv2.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))),
                         interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise LLMError("图片编码失败，无法发送给视觉模型")
    return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")


def _vision_request(messages: list[dict[str, Any]], max_tokens: int = 1000) -> str:
    """调用视觉模型，返回文本。失败一律抛 LLMError 由上层降级。"""
    api_key, _ = get_config()
    if not api_key:
        raise LLMError("未配置 DEEPSEEK_API_KEY")
    payload = {
        "model": VISION_MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    try:
        response = requests.post(
            API_URL, json=payload, headers=headers, timeout=_VISION_TIMEOUT
        )
    except requests.RequestException as exc:
        raise LLMError(f"连接视觉模型失败：{exc}") from exc
    if response.status_code != 200:
        detail = ""
        try:
            detail = response.json().get("error", {}).get("message", "")
        except ValueError:
            detail = response.text[:160]
        raise LLMError(f"视觉模型返回 {response.status_code}：{detail}")
    try:
        content = response.json()["choices"][0]["message"].get("content", "")
    except (ValueError, KeyError, IndexError) as exc:
        raise LLMError(f"视觉模型响应格式异常：{exc}") from exc
    if not content or not str(content).strip():
        raise LLMError("视觉模型没有返回内容（可能推理 token 不足）")
    return str(content).strip()


_VISION_HAIR_SYSTEM = """你是人像发型分析师。看图片描述这个人的发型，只输出 JSON，不要解释文字：
{
  "length": "短发/齐肩/中长/长发 之一",
  "color": "黑/深棕/棕/浅棕/金/红/灰/白 之一",
  "texture": "直发/微卷/卷发 之一",
  "part": "中分/左分/右分/无明确分缝 之一",
  "bangs": "有刘海/无刘海 之一",
  "prompt": "把以上特征翻译成一句英文 SD prompt，只描述头发，例如 short bob hair, black, straight, no bangs",
  "reason": "一句话说明判断依据"
}
只描述头发，不要描述脸、衣服、背景。判断不确定时选最接近的一项，不要填 null。"""


def describe_hairstyle(image_bgr, hint: str = "") -> dict[str, Any]:
    """看一张人像图，返回发型特征字典 + 英文 prompt。失败抛 LLMError。"""
    uri = _image_to_data_uri(image_bgr)
    user_text = "请描述图中人物的发型并输出 JSON。"
    if hint:
        user_text += f"\n用户补充：{hint.strip()[:120]}"
    content = _vision_request([
        {"role": "system", "content": _VISION_HAIR_SYSTEM},
        {"role": "user", "content": [
            {"type": "text", "text": user_text},
            {"type": "image_url", "image_url": {"url": uri}},
        ]},
    ])
    data = _extract_json(content)
    allowed = {
        "length": ("短发", "齐肩", "中长", "长发"),
        "texture": ("直发", "微卷", "卷发"),
        "part": ("中分", "左分", "右分", "无明确分缝"),
        "bangs": ("有刘海", "无刘海"),
    }
    for key, choices in allowed.items():
        val = str(data.get(key, "")).strip()
        if val not in choices:
            data[key] = choices[0]
    prompt = str(data.get("prompt", "")).strip()[:300]
    if not prompt:
        raise LLMError("视觉模型没有给出英文 prompt")
    data["prompt"] = prompt
    data["reason"] = str(data.get("reason", ""))[:120]
    return data


_VISION_RANK_SYSTEM = """你是图片相似度评审。用户想让参考图的发型迁移到目标图。
我会给你 1 张参考图和 N 张候选结果图。请按以下标准给每张候选打分（0-100）并排序：
1. 发型像不像参考图（长短、颜色、直卷最重要，占 60%）
2. 脸是否还是目标图本人（占 25%）
3. 衣服和背景是否基本没变（占 15%）
只输出 JSON：{"rank": [{"index": 从0开始的候选序号, "score": 0到100整数, "reason": "一句话理由"}], "summary": "一句话总结"}
index 必须覆盖全部候选，不能漏。不要输出解释文字。"""


def rank_candidates(reference_bgr, target_bgr, candidates: list) -> list[dict[str, Any]]:
    """看参考图+底图+候选图，返回按 index 排好序的打分列表。失败抛 LLMError。"""
    if not candidates:
        raise LLMError("没有候选图片可供评分")
    ref_uri = _image_to_data_uri(reference_bgr)
    tgt_uri = _image_to_data_uri(target_bgr)
    content_parts: list[dict[str, Any]] = [
        {"type": "text", "text": "第1张是发型参考图，第2张是目标底图，后面是候选结果图（候选序号从0开始）。"},
        {"type": "image_url", "image_url": {"url": ref_uri}},
        {"type": "image_url", "image_url": {"url": tgt_uri}},
    ]
    for i, cand in enumerate(candidates):
        content_parts.append({"type": "text", "text": f"候选 {i}："})
        content_parts.append({"type": "image_url", "image_url": {"url": _image_to_data_uri(cand)}})
    content_parts.append({"type": "text", "text": f"请给全部 {len(candidates)} 张候选打分并输出 JSON。"})
    # 排序要同时看多张图，推理 token 消耗远高于单图描述（实测 1500 会被截空）。
    content = _vision_request([
        {"role": "system", "content": _VISION_RANK_SYSTEM},
        {"role": "user", "content": content_parts},
    ], max_tokens=2500)
    data = _extract_json(content)
    raw_rank = data.get("rank")
    if not isinstance(raw_rank, list):
        raise LLMError("视觉模型没有给出排序列表")
    rank: list[dict[str, Any]] = []
    for item in raw_rank:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("index"))
            score = int(item.get("score"))
        except (TypeError, ValueError):
            continue
        if 0 <= idx < len(candidates) and 0 <= score <= 100:
            rank.append({"index": idx, "score": score,
                         "reason": str(item.get("reason", ""))[:80]})
    seen = {r["index"] for r in rank}
    for i in range(len(candidates)):
        if i not in seen:
            rank.append({"index": i, "score": 0, "reason": "模型未评分"})
    rank.sort(key=lambda r: r["score"], reverse=True)
    return rank


def parse_with_llm(
    command: str,
    labels: list[str],
    photos: list[dict[str, Any]] | None = None,
    model: str | None = None,
) -> ComposeCommand:
    """调用 DeepSeek 解析指令；失败抛 LLMError。"""
    api_key, default_model = get_config()
    if not api_key:
        raise LLMError("未配置 DEEPSEEK_API_KEY，请在项目根目录 .env 中填写")

    photo_info = photos or [{"name": name} for name in labels]
    base_messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_prompt(command, photo_info)},
    ]
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    max_attempts = 3
    data: dict[str, Any] | None = None
    last_parse_err: LLMError | None = None

    for attempt in range(max_attempts):
        messages = list(base_messages)
        if attempt > 0:
            messages.append(
                {
                    "role": "user",
                    "content": "请严格输出一个完整合法的 JSON 对象，reason 控制在 20 字以内且不要包含双引号。",
                }
            )
        payload = {
            "model": model or default_model,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "max_tokens": 1024,
            "temperature": 0.2 if attempt == 0 else 0.0,
            "stream": False,
        }

        try:
            response = requests.post(
                API_URL, json=payload, headers=headers, timeout=TIMEOUT
            )
        except requests.RequestException as exc:
            raise LLMError(f"连接 DeepSeek 失败：{exc}") from exc

        if response.status_code != 200:
            detail = ""
            try:
                detail = response.json().get("error", {}).get("message", "")
            except ValueError:
                detail = response.text[:200]
            raise LLMError(f"DeepSeek 返回 {response.status_code}：{detail}")

        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError) as exc:
            last_parse_err = LLMError(f"DeepSeek 响应格式异常：{exc}")
            continue

        try:
            data = _extract_json(content)
            break
        except LLMError as exc:
            last_parse_err = exc
            continue

    if data is None:
        raise last_parse_err or LLMError("模型多次返回均不是合法 JSON")
    base_name = _resolve_name(data.get("base"), labels)
    if base_name is None:
        raise LLMError("模型没有给出有效的底图，请换一句更明确的指令")

    expression = _resolve_name(data.get("expression"), labels)
    expression_strength = _as_float_or_none(data.get("expression_strength"))
    mouth_strength = _as_float_or_none(data.get("mouth_strength"))
    # 模型只给了"表情强度"没说"嘴部强度"时，把前者当作嘴部强度用。
    # 眼/嘴分区后嘴部强度才是真正决定像不像的参数，总强度只影响眼睛。
    if mouth_strength is None and expression is not None:
        mouth_strength = expression_strength

    img = ComposeCommand(
        base=base_name,
        expression=expression,
        lighting=_resolve_name(data.get("lighting"), labels),
        expression_strength=(
            expression_strength if expression_strength is not None else 0.6
        ),
        lighting_strength=_as_float(data.get("lighting_strength"), 0.6),
        color_strength=_as_float(data.get("color_strength", 1.0), 1.0),
        eye_strength=(
            _as_float(data["eye_strength"])
            if data.get("eye_strength") is not None else 0.0
        ),
        mouth_strength=mouth_strength,
        blend_mode=(
            data.get("blend_mode")
            if data.get("blend_mode") in ("auto", "alpha", "poisson", "multiband", "fidelity")
            else "auto"
        ),
        warp_strength=_as_float(data.get("warp_strength", 0.0), 0.0),
        hair_source=_resolve_name(data.get("hair_source"), labels),
        clothes_source=_resolve_name(data.get("clothes_source"), labels),
        auto_fix=True,
        reason=str(data.get("reason", ""))[:120],
        confidence=1.0,
        source="deepseek",
    )
    _guard_generative_request(command, img)
    return img
