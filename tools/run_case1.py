"""案例一：一句许愿 → 可编辑工程 + 网表 + BOM + 复验报告。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from wishboard.bom import Catalog, catalog_path
from wishboard.design import build
from wishboard.eda_cli import EdaCli
from wishboard.generator import Generator
from wishboard.spec import parse_rules
from wishboard.util import write_json
from wishboard.verify import render_markdown, verify_board

WISH = "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。"
CASE = Path("runs/case1")

if __name__ == "__main__":
    spec = parse_rules(WISH)
    cat = Catalog.load(catalog_path())
    board = build(spec, cat)
    errs = board.errors()
    print("IR:", board.slug, "| 器件", len(board.components), "| 网络", len(board.nets), "| ERROR", len(errs))
    for e in errs:
        print("  ", e.code, e.message)
    if errs:
        raise SystemExit(1)

    write_json(CASE / "spec.json", spec.to_dict())
    cli = EdaCli()
    gen = Generator(cli, Path(".").resolve(), cat)
    res = gen.generate(board, CASE, fresh=True)
    print("project:", res.project_path)
    print("wires:", res.wires, "flags:", res.flags, "noconnect:", res.noconnects, "notes:", res.notes)

    cost = cat.cost(board)
    report = verify_board(board, CASE / "netlist.json", cost_total=cost["total_cny"])
    (CASE / "report.md").write_text(
        render_markdown(report, "案例一复验：一声许愿 → Type-C 充电 555 呼吸灯板"), encoding="utf-8"
    )
    write_json(CASE / "report.json", report)
    print(f"verify: {report['passed']}/{report['total']} -> {'PASS' if report['ok'] else 'FAIL'}")
    for c in report["checks"]:
        print(("  ✅ " if c["ok"] else "  ❌ ") + c["name"] + "：" + c["detail"])
    raise SystemExit(0 if report["ok"] else 2)
