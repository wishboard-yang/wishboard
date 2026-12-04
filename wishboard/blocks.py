"""电路功能块库。

每个功能块只负责"这一段电路的正确连接"，不含布局与选型细节：
- 引脚名使用行业通用名（NE555: GND/TRIG/OUT/RESET/CTRL/THR/DIS/VCC），
  生成阶段再由 library.resolve_pin_map() 映射到 EDA 库器件的真实引脚。
- 网络名全局约定：VBUS / GND / VBAT / V_SW / N_OUT ...

新增电路能力 = 新增一个功能块，而不是改生成器。
"""
from __future__ import annotations

from .ir import Board, Component

# 通用封装约定
PKG_R = "0603"
PKG_C = "0603"
PKG_LED = "0805"


def _comp(ref: str, part: str, value: str, package: str, role: str, **pins: str) -> Component:
    return Component(ref=ref, part=part, value=value, package=package, pins=dict(pins), role=role)


def usb_c_power(b: Board, ref_j: str = "J1", ref_cc1: str = "R1", ref_cc2: str = "R2") -> None:
    """USB Type-C 受电口（UFP）：VBUS/GND + 两路 5.1k CC 下拉，声明 5V 3A 能力。"""
    b.ensure_net("VBUS", "power")
    b.ensure_net("GND", "ground")
    pins = {"VBUS": "VBUS", "GND": "GND", "CC1": "N_CC1", "CC2": "N_CC2", "EP": "GND"}
    b.add_component(_comp(ref_j, "USB-C-16P", "USB Type-C 16P", "USB-C-SMD-16P", "connector", **pins))
    b.add_component(_comp(ref_cc1, "R-5K1", "5.1kΩ", PKG_R, "resistor", P1="N_CC1", P2="GND"))
    b.add_component(_comp(ref_cc2, "R-5K1", "5.1kΩ", PKG_R, "resistor", P1="N_CC2", P2="GND"))


def li_charger(b: Board, ref_u: str = "U1", ref_prog: str = "R3", ref_cin: str = "C1",
               ref_cbat: str = "C2") -> None:
    """TP4056 单节锂电线性充电：1.2k PROG ≈ 1A，TEMP 接地关闭温感，CE 使能。"""
    b.ensure_net("VBUS", "power")
    b.ensure_net("VBAT", "power")
    b.ensure_net("GND", "ground")
    b.add_component(
        _comp(ref_u, "TP4056", "TP4056", "SOP-8", "charger",
              TEMP="GND", PROG="N_PROG", GND="GND", VCC="VBUS",
              BAT="VBAT", STDBY="N_STDBY", CHRG="N_CHRG", CE="VBUS", EP="GND")
    )
    b.add_component(_comp(ref_prog, "R-1K2", "1.2kΩ", PKG_R, "resistor", P1="N_PROG", P2="GND"))
    b.add_component(_comp(ref_cin, "C-10U", "10µF/16V", "0805", "capacitor", P1="VBUS", P2="GND"))
    b.add_component(_comp(ref_cbat, "C-10U", "10µF/16V", "0805", "capacitor", P1="VBAT", P2="GND"))


def charge_status_leds(b: Board, ref_r_chrg: str = "R4", ref_d_chrg: str = "D1",
                       ref_r_stdby: str = "R5", ref_d_stdby: str = "D2") -> None:
    """充电状态指示：VBUS → 限流电阻 → LED → 开漏状态脚（低有效）。"""
    b.add_component(_comp(ref_r_chrg, "R-1K", "1kΩ", PKG_R, "resistor", P1="VBUS", P2="N_CHRG_A"))
    b.add_component(_comp(ref_d_chrg, "LED-RED", "红色 LED", PKG_LED, "led", A="N_CHRG_A", K="N_CHRG"))
    b.add_component(_comp(ref_r_stdby, "R-1K", "1kΩ", PKG_R, "resistor", P1="VBUS", P2="N_STDBY_A"))
    b.add_component(_comp(ref_d_stdby, "LED-GRN", "绿色 LED", PKG_LED, "led", A="N_STDBY_A", K="N_STDBY"))


def battery_connector(b: Board, ref: str = "BT1") -> None:
    """1S 锂电池接口（PH2.0）。"""
    b.ensure_net("VBAT", "power")
    b.add_component(_comp(ref, "CONN-PH2", "PH2.0-2P", "CONN-PH2.0-2P", "connector", P1="VBAT", P2="GND"))


def power_switch(b: Board, ref: str = "SW1") -> None:
    """电池总开关：VBAT → V_SW。"""
    b.ensure_net("V_SW", "power")
    b.add_component(_comp(ref, "SW-SPDT", "SS12D00G2 拨动开关", "SW-TH_SS12D00G2", "switch", P2="VBAT", P1="V_SW"))


def astable_555(b: Board, ref_u: str = "U2", ref_ra: str = "R6", ref_rb: str = "R7",
                ref_ct: str = "C3", ref_cctrl: str = "C4", ref_cdec: str = "C5",
                ra: tuple[str, str] = ("R-10K", "10kΩ"),
                rb: tuple[str, str] = ("R-100K", "100kΩ"),
                ct: tuple[str, str] = ("C-10U", "10µF/16V"),
                ct_pkg: str = "0805") -> None:
    """555 无稳态多谐振荡：f ≈ 1.44 / ((Ra + 2Rb) · C)。

    默认 Ra=10k / Rb=100k / C=10µF → f ≈ 0.69Hz，肉眼可见呼吸节奏。
    Ra / Rb / C 由 design.solve_555_timing() 按目标频率求解后传入。
    """
    b.ensure_net("V_SW", "power")
    b.add_component(
        _comp(ref_u, "NE555P", "NE555", "DIP-8", "timer",
              GND="GND", TRIG="N_TIM", OUT="N_OUT", RESET="V_SW",
              CTRL="N_CTRL", THR="N_TIM", DIS="N_DIS", VCC="V_SW")
    )
    b.add_component(_comp(ref_ra, ra[0], ra[1], PKG_R, "resistor", P1="V_SW", P2="N_DIS"))
    b.add_component(_comp(ref_rb, rb[0], rb[1], PKG_R, "resistor", P1="N_DIS", P2="N_TIM"))
    b.add_component(_comp(ref_ct, ct[0], ct[1], ct_pkg, "capacitor", P1="N_TIM", P2="GND"))
    b.add_component(_comp(ref_cctrl, "C-10N", "10nF", PKG_C, "capacitor", P1="N_CTRL", P2="GND"))
    b.add_component(_comp(ref_cdec, "C-100N", "100nF", PKG_C, "capacitor", P1="V_SW", P2="GND"))


def breathing_led(b: Board, index: int, ref_r: str, ref_d: str) -> None:
    """一路呼吸 LED 支路：OUT → 限流电阻 → LED → GND。"""
    b.add_component(_comp(ref_r, "R-1K", "1kΩ", PKG_R, "resistor", P1="N_OUT", P2=f"N_LED{index}_A"))
    b.add_component(_comp(ref_d, "LED-BLUE", "蓝色 LED", PKG_LED, "led", A=f"N_LED{index}_A", K="GND"))


def reset_button(b: Board, ref_sw: str, ref_pu: str) -> None:
    """轻触按键 + 上拉：按下把 555 的 RESET 拉低，呼吸暂停。"""
    b.ensure_net("N_RESET", "signal")
    timer = next(c for c in b.components if c.role == "timer")
    timer.pins["RESET"] = "N_RESET"
    b.ensure_net("V_SW", "power")
    b.add_component(_comp(ref_pu, "R-10K", "10kΩ", PKG_R, "resistor", P1="V_SW", P2="N_RESET"))
    b.add_component(_comp(ref_sw, "SW-TACT", "TS-1187A 轻触按键", "SW-SMD_TS-1187A-B-E-B", "switch", P1="N_RESET", P2="GND"))


def _drop_empty_pins(b: Board, ref: str) -> None:
    comp = b.component(ref)
    comp.pins = {k: v for k, v in comp.pins.items() if v}
