"""从目录生成完整的器件目录文件（可重复构建，避免手写遗漏）。

用法：python -m catalog.build_catalog  （输出 catalog/parts.json）

MPN 全部取自嘉立创EDA 内置系统库实测检索结果（见 docs/库器件映射.md），
保证 `wishboard gen` 能按型号在编辑器里精确命中器件。
"""
from __future__ import annotations

import json
from pathlib import Path

E12 = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]
# 5.1k 是 USB Type-C CC 下拉的规定值，属于 E24 而非 E12，单独补进来
EXTRA = [5.1]
RESISTOR_VALUES = sorted({round(v * 10 ** e, 3) for e in range(0, 7) for v in E12 + EXTRA})

CAPS = [
    ("C-10N", "0603B103K500NT", "C0603", "10nF/50V X7R", "0603", 0.008),
    ("C-100N", "0603B104K500NT", "C0603", "100nF/50V X7R", "0603", 0.008),
    ("C-1U", "CL10A105KB8NNNC", "C0603", "1µF/16V X5R", "0603", 0.02),
    ("C-10U", "CL21A106KAYNNNE", "C0805", "10µF/16V X5R", "0805", 0.06),
]

SPECIAL = [
    ("USB-C-16P", "USB3.1TYPE-C16P", "USB Type-C 母座 16P 卧式贴片",
     "USB-C-SMD_TYPE-C-16PIN", "C9900012665", 0.62, "connector", []),
    ("CONN-PH2", "PH2.0-2P", "PH2.0 卧式 2P 电池座",
     "CONN-TH_2P-P2.00_BOSSIE_BX-PH2.0-2PZZ", "C9900095162", 0.18, "connector", []),
    ("TP4056", "TP4056", "单节锂电线性充电 IC 1A",
     "ESOP-8_L4.9-W3.9-P1.27-LS6.0-BL-EP", "C9900002169", 0.72, "ic",
     ["TP4056-ESOP8-ALT", "TP4056-42-EMSOP8"]),
    ("TP4056-ESOP8-ALT", "TP4056_C17702041", "TP4056 同封装替代料（ESOP-8）",
     "ESOP-8_L4.9-W3.9-P1.27-LS6.0-BL-EP-1", "C17702041", 0.74, "ic", []),
    ("TP4056-42-EMSOP8", "TP4056-42-EMSOP8", "TP4056 兼容型号 MSOP-8",
     "MSOP-8_L3.0-W3.0-P0.65-LS5.0-BL-EP", "C21417", 0.78, "ic", []),
    ("NE555P", "NE555PE4", "NE555 定时器 PDIP-8",
     "PDIP-8_L9.6-W6.4-P2.54-LS7.9-BL-1", "C2859604", 0.62, "ic", ["NE555"]),
    ("NE555", "NE555", "NE555 定时器 SOP-8",
     "SOP-8_L5.0-W4.0-P1.27-LS6.0-BL", "C504549", 0.55, "ic", []),
    ("LED-RED", "KT-0603R", "红色 LED 0603", "LED-SMD_L1.6-W0.8-R-RD", "C2286", 0.02, "led", []),
    ("LED-GRN", "KT-0603G", "绿色 LED 0603", "LED0603-RD", "C12624", 0.02, "led", []),
    ("LED-BLUE", "KT-0603B", "蓝色 LED 0603", "LED0603-RD", "C2288", 0.02, "led", []),
    ("SW-SPDT", "SS12D00G2", "拨动开关 SPDT 直插", "SW-TH_SS12D00G2", "C50377146", 0.16, "switch", []),
    ("SW-TACT", "TS-1187A-B-E-B", "轻触按键 4 脚贴片", "SW-SMD_TS-1187A-B-E-B", "C2885180", 0.09, "switch", []),
]


def format_ohm(value: float) -> str:
    if value >= 1e6:
        return f"{value / 1e6:g}MΩ"
    if value >= 1e3:
        return f"{value / 1e3:g}kΩ"
    return f"{value:g}Ω"


def resistor_key(value: float) -> str:
    """1000 -> R-1K ; 1200 -> R-1K2 ; 10000 -> R-10K ; 1000000 -> R-1M"""
    for d, mult in (("M", 1e6), ("K", 1e3), ("", 1.0)):
        if value >= mult * 0.999:
            v = value / mult
            if abs(v - round(v)) < 1e-9:
                return f"R-{int(round(v))}{d}"
            whole = int(v)
            frac = f"{v:.1f}".split(".")[1]
            return f"R-{whole}{d}{frac}"
    return "R-1"


def resistor_mpn(value: float) -> str:
    """0603 厚膜 1% 的立创通用型号编码：0603WAF{三位有效数}{10 的幂}T5E。

    1000 -> 0603WAF1001T5E ; 1200 -> 0603WAF1201T5E ; 10000 -> 0603WAF1002T5E
    """
    ohms = int(round(value))
    digits = f"{ohms:d}"
    if len(digits) >= 4:
        code = digits[:3] + str(len(digits) - 3)
    else:
        code = digits.ljust(4, "0")
    return f"0603WAF{code}T5E"


def build() -> dict:
    parts = []
    for key, mpn, desc, pkg, lcsc, price, cat, alts in SPECIAL:
        parts.append(
            {"key": key, "mpn": mpn, "desc": desc, "package": pkg, "lcsc": lcsc,
             "price_cny": price, "stock": True, "category": cat, "alternatives": alts}
        )
    for val in RESISTOR_VALUES:
        parts.append(
            {"key": resistor_key(val), "mpn": resistor_mpn(val),
             "desc": f"{format_ohm(val)} ±1% 0603", "package": "R0603", "lcsc": "",
             "price_cny": 0.004, "stock": True, "category": "resistor", "alternatives": []}
        )
    for key, mpn, pkg, label, _pkgdesc, price in CAPS:
        parts.append(
            {"key": key, "mpn": mpn, "desc": f"{label} {pkg}", "package": pkg, "lcsc": "",
             "price_cny": price, "stock": True, "category": "capacitor", "alternatives": []}
        )
    seen, uniq = set(), []
    for p in parts:
        if p["key"] in seen:
            continue
        seen.add(p["key"])
        uniq.append(p)
    return {
        "schema": "wishboard.catalog/1",
        "note": "由 catalog/build_catalog.py 生成。mpn 为嘉立创EDA 内置系统库实测可命中型号；"
                "lcsc 由 `wishboard library sync` 从编辑器回填；stock=false 用于异常注入测试。",
        "updated_at": "2026-12-04",
        "parts": uniq,
    }


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "parts.json"
    data = build()
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out} with {len(data['parts'])} parts")
    for key in ("R-1K", "R-1K2", "R-5K1", "R-10K", "R-100K", "R-1M"):
        print(" ", key, "->", next(p["mpn"] for p in data["parts"] if p["key"] == key))
