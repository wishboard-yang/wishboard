"""复验层：把"设计意图（IR）"与"编辑器真实结果（网表）"逐引脚对齐。

这是整个项目最关键的证据：不是"看起来画出来了"，而是每个引脚落在哪个网络、
与 IR 是否一致，逐条可核对。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .ir import Board


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "ok": self.ok, "detail": self.detail, "data": self.data}


def load_netlist(path: str | Path) -> dict[str, Any]:
    text = Path(path).read_text(encoding="utf-8")
    return json.loads(text) if text.strip() else {}


def netlist_pin_nets(netlist: dict[str, Any]) -> tuple[dict[str, str], dict[str, dict]]:
    """返回 ({(位号, 引脚号): 网络}, {位号: 器件属性})"""
    pin_net: dict[str, str] = {}
    comps: dict[str, dict] = {}
    for _uid, comp in (netlist.get("components") or {}).items():
        props = comp.get("props") or {}
        ref = props.get("Designator") or ""
        if not ref:
            continue
        comps[ref] = props
        for num, pin in (comp.get("pinInfoMap") or {}).items():
            pin_net[f"{ref}.{num}"] = pin.get("net") or ""
    return pin_net, comps


def verify_board(board: Board, netlist_path: str | Path, cost_total: float | None = None) -> dict[str, Any]:
    netlist = load_netlist(netlist_path)
    pin_net, comps = netlist_pin_nets(netlist)
    checks: list[Check] = []

    # 1) 器件齐全
    want = {c.ref for c in board.components}
    got = set(comps)
    checks.append(Check(
        "器件一致",
        want == got,
        f"缺少 {sorted(want - got)}，多出 {sorted(got - want)}",
        {"expected": sorted(want), "actual": sorted(got)},
    ))

    # 2) 逐引脚网络一致
    mismatches: list[dict[str, str]] = []
    missing_pin_entries: list[str] = []
    for comp in board.components:
        pin_map = (comp.attrs or {}).get("pinMap", {})
        for ir_pin, net in comp.pins.items():
            nums = pin_map.get(ir_pin, [])
            if not nums:
                missing_pin_entries.append(f"{comp.ref}.{ir_pin}")
                continue
            for num in nums:
                key = f"{comp.ref}.{num}"
                actual = pin_net.get(key)
                if actual is None:
                    missing_pin_entries.append(key)
                    continue
                if (actual or "") != (net or ""):
                    mismatches.append({"pin": key, "expected": net, "actual": actual or "(未连接)"})
    checks.append(Check(
        "逐引脚网络一致",
        not mismatches and not missing_pin_entries,
        f"不一致 {len(mismatches)} 处，缺引脚记录 {len(missing_pin_entries)} 个",
        {"mismatches": mismatches[:40], "missing": missing_pin_entries[:40]},
    ))

    # 3) 电源网络覆盖（IR 里每个电源/地网络都应出现在网表中）
    power_nets = {n for n, meta in board.nets.items() if meta.kind in ("power", "ground")}
    actual_nets = {v for v in pin_net.values() if v}
    checks.append(Check(
        "电源/地网络齐全",
        power_nets <= actual_nets,
        f"缺失 {sorted(power_nets - actual_nets)}",
        {"expected": sorted(power_nets), "actual": sorted(actual_nets)},
    ))

    # 4) 关键网络引脚数一致
    ir_counts: dict[str, int] = {}
    for comp in board.components:
        pin_map = (comp.attrs or {}).get("pinMap", {})
        for ir_pin, net in comp.pins.items():
            ir_counts[net] = ir_counts.get(net, 0) + len(pin_map.get(ir_pin, []))
    actual_counts: dict[str, int] = {}
    for _key, net in pin_net.items():
        if net:
            actual_counts[net] = actual_counts.get(net, 0) + 1
    count_diff = {
        net: {"ir": ir_counts.get(net, 0), "netlist": actual_counts.get(net, 0)}
        for net in sorted(set(ir_counts) | set(actual_counts))
        if ir_counts.get(net, 0) != actual_counts.get(net, 0)
    }
    checks.append(Check(
        "网络引脚数一致",
        not count_diff,
        f"不一致 {len(count_diff)} 个网络",
        count_diff,
    ))

    # 5) 成本约束
    if cost_total is not None:
        limit = next((c.value for c in board.constraints if c.kind == "bom_cost_max_cny"), None)
        ok = limit is None or float(cost_total) <= float(limit)
        checks.append(Check("BOM 成本达标", ok, f"实测 {cost_total} / 上限 {limit}",
                            {"cost": cost_total, "limit": limit}))

    passed = sum(1 for c in checks if c.ok)
    return {
        "ok": passed == len(checks),
        "passed": passed,
        "total": len(checks),
        "checks": [c.to_dict() for c in checks],
    }


def render_markdown(report: dict[str, Any], title: str = "复验报告") -> str:
    lines = [f"# {title}", ""]
    lines.append(f"结论：**{'通过' if report['ok'] else '未通过'}**（{report['passed']}/{report['total']} 项）")
    lines.append("")
    lines.append("| 检查项 | 结论 | 说明 |")
    lines.append("| --- | --- | --- |")
    for c in report["checks"]:
        lines.append(f"| {c['name']} | {'✅' if c['ok'] else '❌'} | {c['detail']} |")
    return "\n".join(lines) + "\n"
