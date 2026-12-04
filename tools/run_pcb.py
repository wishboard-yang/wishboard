"""把当前工程同步到 PCB：导入变更 → 自动布局 → 自动布线，并输出统计。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from wishboard.eda_cli import EdaCli
from wishboard.pcb import build_pcb

PROJ = ("C:/Users/LENOVO/Documents/deepseek-harness/default-workspace/lceda-data/projects/"
        "wishboard-555-breathing-led-charger-led1/wishboard-555-breathing-led-charger-led1.eprj3")

if __name__ == "__main__":
    cli = EdaCli()
    cli.ensure_bridge()
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "runs/case2")
    res = build_pcb(cli, PROJ, out)
    print(json.dumps(res.to_dict(), ensure_ascii=False, indent=1))
