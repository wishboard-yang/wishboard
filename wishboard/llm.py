"""多模型适配层：一套 OpenAI 兼容协议对接多家厂商，解析结果必须通过 Spec 校验。

为什么保留规则解析而不是全靠模型：硬件参数错一个数量级就是废板。因此规则解析永远可跑，
模型只做增强；模型输出必须过 Schema 与取值校验，不合格就回退，并在 trace 里写明依据。

用法：
  set WISHBOARD_MODEL_BASE=https://api.deepseek.com
  set WISHBOARD_MODEL_KEY=sk-xxx
  python -m wishboard wish "..." --model deepseek-chat
厂商预设见 providers.json；`python tools/model_matrix.py` 会把同一任务在各家跑一遍并生成记录。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SPEC_FIELDS = [
    "controller", "function", "led_count", "led_color", "input_connector", "input_voltage",
    "power_source", "charging", "power_switch", "reset_button", "target_freq_hz", "cost_max_cny",
]

SYSTEM_PROMPT = """你是硬件需求解析器。把用户的一句话硬件需求解析成 JSON，只输出 JSON，不要解释。
字段与取值：
- controller: "555" | "mcu"
- function: "breathing_led" | "blink" | "constant"
- led_count: 1-8 整数
- led_color: "red" | "green" | "blue" | "white"
- input_connector: "usb_c" | "dc_jack" | "none"
- input_voltage: 数字（伏）
- power_source: "li_ion_1s" | "usb_only"
- charging: 布尔
- power_switch: 布尔
- reset_button: 布尔
- target_freq_hz: 数字（呼吸/闪烁频率，默认 0.7）
- cost_max_cny: 数字（BOM 成本上限，默认 15）
不确定的字段不要猜，省略即可。"""


class ModelError(RuntimeError):
    pass


def providers() -> dict[str, Any]:
    path = Path(__file__).resolve().parent.parent / "catalog" / "providers.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("providers", {})


def _post(url: str, payload: dict, key: str, timeout: int = 60) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ModelError(f"HTTP {exc.code}: {exc.read()[:300].decode('utf-8', 'replace')}") from exc
    except Exception as exc:  # noqa: BLE001
        raise ModelError(str(exc)) from exc


def call_model(model: str, wish: str, base_url: str | None = None, key: str | None = None) -> dict[str, Any]:
    """调用 OpenAI 兼容接口，返回解析出的字段字典。"""
    preset = providers().get(model, {})
    base = base_url or os.environ.get("WISHBOARD_MODEL_BASE") or preset.get("baseUrl")
    api_key = key or os.environ.get("WISHBOARD_MODEL_KEY") or os.environ.get("OPENAI_API_KEY")
    if not base or not api_key:
        raise ModelError(
            "缺少模型接入参数：设置 WISHBOARD_MODEL_BASE 与 WISHBOARD_MODEL_KEY，"
            "或在 catalog/providers.json 里补全预设"
        )
    url = base.rstrip("/") + "/v1/chat/completions"
    payload = {
        "model": preset.get("model", model),
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": wish},
        ],
        "response_format": {"type": "json_object"},
    }
    data = _post(url, payload, api_key)
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as exc:
        raise ModelError(f"响应格式异常：{str(data)[:300]}") from exc
    content = content.strip()
    if content.startswith("```"):
        content = content.strip("`")
        content = content.split("\n", 1)[-1] if "\n" in content else content
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ModelError(f"模型未返回合法 JSON：{content[:200]}") from exc
    return {k: v for k, v in parsed.items() if k in SPEC_FIELDS}
