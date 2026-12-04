"""Spec → 电路 IR：功能块组合、参数求解、位号分配。"""
from __future__ import annotations

import math
from dataclasses import dataclass

from . import blocks
from .bom import Catalog
from .ir import Board, Component, Constraint
from .spec import Spec
from .util import now_iso, sha256_text

E12 = [1.0, 1.2, 1.5, 1.8, 2.2, 2.7, 3.3, 3.9, 4.7, 5.6, 6.8, 8.2]

# 目标频率求解时允许使用的定时电容（key, 容值F, 显示值, 封装）；与 catalog/parts.json 保持一致
TIMING_CAPS = [
    ("C-10N", 10e-9, "10nF", "0603"),
    ("C-100N", 100e-9, "100nF", "0603"),
    ("C-1U", 1e-6, "1µF/16V", "0603"),
    ("C-10U", 10e-6, "10µF/16V", "0805"),
]


def e12_round(x: float) -> float:
    """把电阻值吸附到 E12 系列（跨十倍档取最近值，含 1.0×10^(d+1)）。"""
    if x <= 0:
        return 0.0
    decade = 10 ** math.floor(math.log10(x))
    candidates = [v * decade for v in E12] + [10 * decade]
    best = min(candidates, key=lambda v: abs(v - x))
    return round(best, 6)


def resistor_key(value_ohm: float) -> str:
    for suffix, mult in (("M", 1e6), ("K", 1e3), ("", 1.0)):
        if value_ohm >= mult * 0.999:
            v = value_ohm / mult
            if abs(v - round(v)) < 1e-6:
                return f"R-{int(round(v))}{suffix}"
            return f"R-{str(round(v, 1)).replace('.', '')}{suffix}"
    return "R-1"


def format_ohm(value_ohm: float) -> str:
    if value_ohm >= 1e6:
        return f"{value_ohm / 1e6:g}MΩ"
    if value_ohm >= 1e3:
        return f"{value_ohm / 1e3:g}kΩ"
    return f"{value_ohm:g}Ω"


@dataclass
class TimingSolution:
    ra_key: str
    ra_value: str
    rb_key: str
    rb_value: str
    c_key: str
    c_value: str
    c_pkg: str
    f_hz: float
    f_target: float
    error_pct: float

    def to_dict(self) -> dict:
        return {
            "ra": self.ra_value, "rb": self.rb_value, "c": self.c_value,
            "f_actual_hz": round(self.f_hz, 4), "f_target_hz": self.f_target,
            "error_pct": round(self.error_pct, 3),
        }


def solve_555_timing(f_target: float, ra_ohm: float = 10_000.0) -> TimingSolution:
    """给定目标呼吸频率，选定时电容并按 E12 吸附 Rb，返回误差最小的组合。"""
    best: TimingSolution | None = None
    for c_key, c_farad, c_value, c_pkg in TIMING_CAPS:
        rb_ideal = (1.44 / (f_target * c_farad) - ra_ohm) / 2.0
        if not (1_000.0 <= rb_ideal <= 1_000_000.0):
            continue
        rb = e12_round(rb_ideal)
        f_actual = 1.44 / ((ra_ohm + 2 * rb) * c_farad)
        err = abs(f_actual - f_target) / f_target * 100.0
        cand = TimingSolution(
            ra_key=resistor_key(ra_ohm), ra_value=format_ohm(ra_ohm),
            rb_key=resistor_key(rb), rb_value=format_ohm(rb),
            c_key=c_key, c_value=c_value, c_pkg=c_pkg,
            f_hz=f_actual, f_target=f_target, error_pct=err,
        )
        if best is None or cand.error_pct < best.error_pct - 1e-9:
            best = cand
    if best is None:
        raise ValueError(f"目标频率 {f_target}Hz 在现有器件档位内无可行解")
    return best


class RefAllocator:
    def __init__(self) -> None:
        self.counters: dict[str, int] = {}
        self.used: set[str] = set()

    def reserve(self, ref: str) -> str:
        self.used.add(ref)
        return ref

    def next(self, prefix: str) -> str:
        n = self.counters.get(prefix, 0)
        while True:
            n += 1
            ref = f"{prefix}{n}"
            if ref not in self.used:
                self.counters[prefix] = n
                self.used.add(ref)
                return ref


DEFAULT_LOCKS = ["J1", "BT1", "U1", "c_cost", "c_rail"]


def build(spec: Spec, catalog: Catalog, locks: list[str] | None = None) -> Board:
    """把 Spec 组合成一块完整电路板（IR）。"""
    board = Board(
        slug="", title="", rev="A",
        provenance={
            "wish": spec.wish,
            "spec_sha": sha256_text(str(spec.to_dict())),
            "created_at": now_iso(),
            "agent": "wishboard/0.1",
            "parsed_by": spec.parsed_by,
        },
    )
    board.slug = _slug(spec)
    board.title = _title(spec)
    alloc = RefAllocator()

    j1 = alloc.reserve("J1")
    blocks.usb_c_power(board, j1, alloc.next("R"), alloc.next("R"))

    u1 = alloc.reserve("U1")
    blocks.li_charger(board, u1, alloc.next("R"), alloc.next("C"), alloc.next("C"))
    blocks.charge_status_leds(
        board, alloc.next("R"), alloc.next("D"), alloc.next("R"), alloc.next("D")
    )

    bt1 = alloc.reserve("BT1")
    blocks.battery_connector(board, bt1)

    sw1 = alloc.reserve("SW1")
    blocks.power_switch(board, sw1)

    timing = solve_555_timing(spec.target_freq_hz)
    u2 = alloc.reserve("U2")
    blocks.astable_555(
        board, u2,
        alloc.next("R"), alloc.next("R"), alloc.next("C"), alloc.next("C"), alloc.next("C"),
        ra=(timing.ra_key, timing.ra_value),
        rb=(timing.rb_key, timing.rb_value),
        ct=(timing.c_key, timing.c_value),
        ct_pkg=timing.c_pkg,
    )
    board.provenance["timing"] = timing.to_dict()

    for idx in range(1, spec.led_count + 1):
        blocks.breathing_led(board, idx, alloc.next("R"), alloc.next("D"))

    if spec.reset_button:
        blocks.reset_button(board, alloc.next("SW"), alloc.next("R"))

    board.constraints = [
        Constraint("c_cost", "bom_cost_max_cny", spec.cost_max_cny, "BOM 总价上限（含税前）"),
        Constraint("c_rail", "input_voltage_v", spec.input_voltage, "输入电源电压"),
        Constraint("c_freq", "breathing_freq_hz", spec.target_freq_hz,
                   f"呼吸频率目标（实测 {timing.f_hz:.3f}Hz，误差 {timing.error_pct:.2f}%）"),
    ]

    lock_list = list(locks) if locks is not None else list(DEFAULT_LOCKS)
    present = {c.ref for c in board.components} | {c.id for c in board.constraints}
    board.locks = [l for l in lock_list if l in present]
    for ref in board.locks:
        if any(c.ref == ref for c in board.components):
            board.component(ref).locked = True

    _apply_catalog(board, catalog)
    board.provenance["ir_sha"] = sha256_text(str(board.to_dict()))
    return board


def _apply_catalog(board: Board, catalog: Catalog) -> None:
    from .bom import apply_catalog

    notes = apply_catalog(board, catalog)
    if notes:
        board.provenance["catalog_notes"] = notes


def _slug(spec: Spec) -> str:
    parts = ["555" if spec.controller == "555" else "mcu", spec.function]
    if spec.charging:
        parts.append("charger")
    parts.append(f"led{spec.led_count}")
    return "_".join(parts)


def _title(spec: Spec) -> str:
    bits = ["Type-C 充电 + 锂电供电" if spec.charging else "USB 供电",
            f"555 {spec.function.replace('_led', '')} 灯板",
            f"{spec.led_count} 路 {spec.led_color}"]
    if spec.reset_button:
        bits.append("带复位按键")
    return "，".join(bits)
