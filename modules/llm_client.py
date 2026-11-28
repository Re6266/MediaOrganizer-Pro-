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


def _read_dotenv() -> dict[str, str]:
    """极简 .env 解析：KEY=VALUE，忽略 # 注释与空行。"""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return {}
    values: dict[str, str] = {}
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
    env_path = Path(__file__).resolve().parent.parent / ".env"
    raw = _read_dotenv().get("DEEPSEEK_API_KEY", "")
    if not raw:
        if not env_path.exists():
            return "项目根目录没有 .env 文件"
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
    """容忍模型偶尔套 ```json 代码块。"""
    content = (content or "").strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise LLMError(f"模型返回内容不是合法 JSON：{exc}") from exc
    if not isinstance(data, dict):
        raise LLMError("模型返回的 JSON 不是对象")
    return data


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
    payload = {
        "model": model or default_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": _build_user_prompt(command, photo_info)},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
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
        raise LLMError(f"DeepSeek 响应格式异常：{exc}") from exc

    data = _extract_json(content)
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
        auto_fix=True,
        reason=str(data.get("reason", ""))[:120],
        confidence=1.0,
        source="deepseek",
    )
    return img
