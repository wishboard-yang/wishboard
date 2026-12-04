"""案例二：需求变更 → 增量改版（锁定项不动 + 最小 diff + BOM diff + 复验）。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from wishboard.bom import Catalog, catalog_path
from wishboard.design import build
from wishboard.eda_cli import EdaCli
from wishboard.generator import Generator
from wishboard.ir import Board, diff_board
from wishboard.patch import execute_patch
from wishboard.spec import parse_rules
from wishboard.util import read_json, write_json
from wishboard.verify import render_markdown, verify_board

WISH2 = "做一块锂电池供电的 555 呼吸灯板，要能 Type-C 充电。再加一个按键，LED 改成 3 颗。"
CASE1 = Path("runs/case1")
CASE2 = Path("runs/case2")

if __name__ == "__main__":
    spec2 = parse_rules(WISH2)
    cat = Catalog.load(catalog_path())
    board_new = build(spec2, cat)
    old = Board.from_dict(read_json(CASE1 / "ir.json"))
    old_cost = cat.cost(old)
    new_cost = cat.cost(board_new)

    print(f"旧版：{len(old.components)} 器件 / ¥{old_cost['total_cny']}")
    print(f"新版：{len(board_new.components)} 器件 / ¥{new_cost['total_cny']}")
    d = diff_board(old, board_new)
    print("新增：", d["components_added"])
    print("删除：", d["components_removed"])
    print("引脚变化：", [(c["ref"], list(c["changes"].keys())) for c in d["components_changed"]])
    print("新增网络：", d["nets_added"])

    cli = EdaCli()
    gen = Generator(cli, Path(".").resolve(), cat)
    CASE2.mkdir(parents=True, exist_ok=True)
    result = execute_patch(
        cli, board_new, CASE2, Path(".").resolve(), cat, gen,
        state_path=CASE1 / "state.json", old_board=old,
    )
    print("改版计数：", result["counts"])
    write_json(CASE2 / "spec.json", spec2.to_dict())

    report = verify_board(board_new, CASE2 / "netlist.json", cost_total=new_cost["total_cny"])
    (CASE2 / "report.md").write_text(
        render_markdown(report, "案例二复验：需求变更后的增量改版"), encoding="utf-8"
    )
    write_json(CASE2 / "report.json", report)

    # BOM diff
    old_lines = {ln["ref"]: ln for ln in old_cost["lines"]}
    new_lines = {ln["ref"]: ln for ln in new_cost["lines"]}
    bom_diff = {
        "added": sorted(set(new_lines) - set(old_lines)),
        "removed": sorted(set(old_lines) - set(new_lines)),
        "changed": sorted(r for r in set(old_lines) & set(new_lines)
                          if old_lines[r]["part"] != new_lines[r]["part"]),
        "cost_before": old_cost["total_cny"],
        "cost_after": new_cost["total_cny"],
    }
    write_json(CASE2 / "bom_diff.json", bom_diff)
    print("BOM 变化：", json.dumps(bom_diff, ensure_ascii=False))

    locked_ok = all(r not in bom_diff["changed"] for r in old.locks if r.startswith(("J", "U", "BT")))
    print(f"verify: {report['passed']}/{report['total']} -> {'PASS' if report['ok'] else 'FAIL'}")
    for c in report["checks"]:
        print(("  ✅ " if c["ok"] else "  ❌ ") + c["name"] + "：" + c["detail"])
    print("锁定器件未变：", locked_ok)
    raise SystemExit(0 if (report["ok"] and locked_ok) else 2)
