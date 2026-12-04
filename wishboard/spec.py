"""许愿解析：一句自然语言 → 结构化 Spec。

设计原则：
1. 规则解析永远可用（离线、无模型也能跑通端到端），保证可复现；
2. 模型解析是增强项（--model），输出必须通过 Spec 校验，否则回退规则结果；
3. 解析不了的要点进 open_questions，绝不静默猜测。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Any

SPEC_SCHEMA = "wishboard.spec/1"


@dataclass
class Spec:
    wish: str
    schema: str = SPEC_SCHEMA
    controller: str = "555"                 # 555 | mcu
    function: str = "breathing_led"          # breathing_led | blink | constant
    led_count: int = 1
    led_color: str = "blue"
    input_connector: str = "usb_c"           # usb_c | dc_jack | none
    input_voltage: float = 5.0
    power_source: str = "li_ion_1s"          # li_ion_1s | usb_only
    charging: bool = True
    power_switch: bool = True
    reset_button: bool = False
    target_freq_hz: float = 0.7
    cost_max_cny: float = 15.0
    parsed_by: str = "rules"
    open_questions: list[str] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["schema"] = SPEC_SCHEMA
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Spec":
        d = dict(d)
        d.pop("schema", None)
        return Spec(**d)

    def validate(self) -> list[str]:
        errs: list[str] = []
        if self.controller not in ("555", "mcu"):
            errs.append(f"不支持的控制器：{self.controller}")
        if self.function not in ("breathing_led", "blink", "constant"):
            errs.append(f"不支持的灯效：{self.function}")
        if self.led_count < 1 or self.led_count > 8:
            errs.append(f"LED 数量超出范围：{self.led_count}")
        if self.power_source == "li_ion_1s" and not self.charging:
            errs.append("锂电供电但未给出充电方式，需确认充电接口")
        if self.cost_max_cny <= 0:
            errs.append("成本上限必须为正数")
        return errs


_CN_NUM = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8}


def parse_rules(wish: str) -> Spec:
    w = wish.strip()
    low = w.lower()
    spec = Spec(wish=wish)
    tr = spec.trace

    if "呼吸" in w:
        spec.function = "breathing_led"
        tr.append("命中关键词『呼吸』→ 灯效 breathing_led")
    elif "闪" in w or "闪烁" in w:
        spec.function = "blink"
        tr.append("命中关键词『闪烁』→ 灯效 blink")
    elif "常亮" in w:
        spec.function = "constant"
        tr.append("命中关键词『常亮』→ 灯效 constant")

    if "555" in w:
        spec.controller = "555"
        tr.append("命中关键词『555』→ 控制器 NE555 无稳态振荡")
    elif re.search(r"单片机|mcu|stm32|esp32", low):
        spec.controller = "mcu"
        tr.append("命中『单片机/ESP32』→ 控制器 MCU（当前功能块库未覆盖，进入待确认）")
        spec.open_questions.append("MCU 方案需要固件与下载口，当前版本仅支持 555 纯硬件方案，是否改回 555？")

    if re.search(r"type[\-\s]?c|typec|usb[\-\s]?c|Type-C", w, re.I):
        spec.input_connector = "usb_c"
        tr.append("命中『Type-C』→ 输入口 USB-C")
    elif "dc" in low or "电源适配器" in w:
        spec.input_connector = "dc_jack"
        tr.append("命中『DC 头/适配器』→ 输入口 DC")
    if "充电" in w:
        spec.charging = True
        tr.append("命中『充电』→ 需要 TP4056 单节锂电充电")
    if "锂电" in w or "锂电池" in w:
        spec.power_source = "li_ion_1s"
        tr.append("命中『锂电池』→ 1S 锂电供电")
    elif "usb 供电" in low or "usb供电" in w:
        spec.power_source = "usb_only"
        tr.append("命中『USB 供电』→ 仅 USB 供电")

    if "按键" in w or "轻触" in w:
        spec.reset_button = True
        tr.append("命中『按键』→ 增加轻触按键（复位暂停）")
    if "开关" in w:
        spec.power_switch = True
        tr.append("命中『开关』→ 保留总电源开关")

    m = (re.search(r"([1-8一二两三四五六七八])\s*(?:颗|个|路|只)?\s*(?:led|灯)", low)
         or re.search(r"(?:led|灯)[^\d一二两三四五六七八]{0,8}([1-8一二两三四五六七八])\s*(?:颗|个|路|只)", low))
    if m:
        tok = m.group(1)
        spec.led_count = int(tok) if tok.isdigit() else _CN_NUM.get(tok, 1)
        tr.append(f"命中数量『{m.group(0)}』→ LED {spec.led_count} 路")
    elif re.search(r"([3三])\s*并", w):
        spec.led_count = 3
        tr.append("命中『三并』→ LED 3 路并联")

    for color, kw in (("red", "红"), ("green", "绿"), ("blue", "蓝"), ("white", "白")):
        if kw in w:
            spec.led_color = color
            tr.append(f"命中『{kw}』→ LED 颜色 {color}")
            break

    m = re.search(r"(\d+(?:\.\d+)?)\s*元", w) or re.search(r"成本[^\d]{0,4}(\d+(?:\.\d+)?)", w)
    if m:
        spec.cost_max_cny = float(m.group(1))
        tr.append(f"命中『成本 {spec.cost_max_cny} 元』→ BOM 上限")

    m = re.search(r"(\d+(?:\.\d+)?)\s*hz", low)
    if m:
        spec.target_freq_hz = float(m.group(1))
        tr.append(f"命中『{m.group(1)}Hz』→ 目标频率")

    if spec.controller == "mcu" and spec.function == "breathing_led":
        spec.open_questions.append("呼吸灯已按 555 方案解析，请确认改用 555 实现。")
        spec.controller = "555"
    if spec.power_source == "usb_only" and spec.charging:
        spec.open_questions.append("USB 直供不需要充电电路，已关闭 TP4056；如仍要电池请说明。")
        spec.charging = False
    if not tr:
        spec.open_questions.append("未能从需求中识别关键指标（灯效 / 供电 / 充电），已按默认最小方案生成，请确认。")
    return spec


def parse_llm(wish: str, call_model) -> Spec:
    """用模型解析；失败或校验不过时回退规则解析，并记录来源。"""
    base = parse_rules(wish)
    try:
        data = call_model(wish)
        merged = base.to_dict()
        for k, v in data.items():
            if k in merged and v not in (None, ""):
                merged[k] = v
        merged.pop("schema", None)
        spec = Spec(**merged)
        spec.parsed_by = "llm"
        errs = spec.validate()
        if errs:
            base.trace.append("模型结果未通过校验：" + "；".join(errs) + "，已回退规则解析")
            return base
        spec.trace.append("由模型解析并覆盖规则结果")
        return spec
    except Exception as exc:  # noqa: BLE001 - 模型不可用时必须可回退
        base.trace.append(f"模型解析不可用（{type(exc).__name__}: {exc}），已回退规则解析")
        return base
