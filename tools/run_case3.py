"""案例三：异常与边界处理。

3a 缺货注入  —— 指定器件无货时，必须给出同类别、封装兼容的替代料，并写进报告与 BOM。
3b 不可行要求 —— 要求换成库里不存在的封装时，必须明确报错并保持原工程零改动（可回滚验证）。
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, ".")
from wishboard.bom import Catalog, catalog_path
from wishboard.design import build
from wishboard.eda_cli import EdaCli
from wishboard.generator import Generator
from wishboard.spec import parse_rules
from wishboard.util import read_json, sha256_file, write_json
from wishboard.verify import render_markdown, verify_board

WISH = "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。"
CASE = Path("runs/case3")


def hash_tree(path: Path) -> str:
    if not path.exists():
        return "absent"
    import hashlib

    h = hashlib.sha256()
    for f in sorted(path.rglob("*")):
        if f.is_file():
            h.update(str(f.relative_to(path)).encode())
            h.update(sha256_file(f).encode())
    return h.hexdigest()


def main() -> int:
    CASE.mkdir(parents=True, exist_ok=True)
    checks: list[dict] = []

    # ---------- 3a 缺货替代 ----------
    raw = read_json(catalog_path())
    for part in raw["parts"]:
        if part["key"] == "TP4056":
            part["stock"] = False
    fault_catalog = CASE / "catalog_out_of_stock.json"
    write_json(fault_catalog, raw)
    cat = Catalog.load(fault_catalog)

    spec = parse_rules(WISH)
    board = build(spec, cat)
    u1 = board.component("U1")
    notes = board.provenance.get("catalog_notes", [])
    same_pkg = u1.package.split("-EP")[0] == "ESOP-8_L4.9-W3.9-P1.27-LS6.0-BL"
    ok_a = u1.part != "TP4056" and any("缺货" in n for n in notes) and same_pkg
    checks.append({
        "name": "3a 缺货自动替代",
        "ok": ok_a,
        "detail": f"U1 = {u1.part}；替代说明 {notes}",
    })
    print(f"[3a] U1 -> {u1.part}  说明：{notes}")

    cli = EdaCli()
    gen = Generator(cli, Path(".").resolve(), cat)
    res = gen.generate(board, CASE / "build", project_slug=board.slug + "-fault", fresh=True)
    cost = cat.cost(board)
    report = verify_board(board, CASE / "build" / "netlist.json", cost_total=cost["total_cny"])
    (CASE / "build" / "report.md").write_text(
        render_markdown(report, "案例三 3a：缺货替代后的复验"), encoding="utf-8"
    )
    write_json(CASE / "build" / "report.json", report)
    checks.append({
        "name": "3a 替代料工程复验",
        "ok": report["ok"],
        "detail": f"{report['passed']}/{report['total']} 项通过，¥{cost['total_cny']}",
    })

    # ---------- 3b 不可行要求：必须报错且不改工程 ----------
    target_project = gen.project_path(board.slug + "-fault")
    before = hash_tree(target_project.parent)
    bad = build(parse_rules(WISH), Catalog.load(catalog_path()))
    led = bad.component("D3")
    led.part = "LED-SOT23-3"       # 库里不存在
    led.package = "SOT-23-3"
    error_msg = ""
    try:
        gen.generate(bad, CASE / "rejected", project_slug=bad.slug + "-fault", fresh=False)
        ok_b = False
        error_msg = "未按预期报错（这是缺陷）"
    except Exception as exc:  # noqa: BLE001
        error_msg = f"{type(exc).__name__}: {exc}"
        ok_b = True
    after = hash_tree(target_project.parent)
    checks.append({
        "name": "3b 不可行封装被拒绝",
        "ok": ok_b,
        "detail": error_msg[:200],
    })
    checks.append({
        "name": "3b 原工程零改动",
        "ok": before == after,
        "detail": f"hash {before[:12]} -> {after[:12]}",
    })

    result = {
        "ok": all(c["ok"] for c in checks),
        "checks": checks,
        "project": str(res.project_path),
        "cost": cost["total_cny"],
    }
    write_json(CASE / "report.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
