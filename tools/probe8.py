"""探测第八轮：按型号批量检索，输出紧凑候选表。"""
from __future__ import annotations

import sys

sys.path.insert(0, ".")
from wishboard.eda_cli import EdaCli

SID = sys.argv[1]

QUERIES = [
    "TP4056",
    "LED 0805 RED",
    "LED 0805 GREEN",
    "LED 0805 BLUE",
    "USB Type-C 16P",
    "PH2.0 2P",
    "SS-12D00",
    "TS-1187A",
    "0603WAF5101T5E",
    "0603WAF1201T5E",
    "0603WAF1003T5E",
    "0603WAF1001T5E",
    "CL21A106KAYNNNE",
    "0603B103K500NT",
    "0603B104K500NT",
    "KT-0603R",
    "KT-0603G",
]

if __name__ == "__main__":
    cli = EdaCli()
    code = """
const lib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const out = [];
for (const q of __CLI__.args.queries) {
  let line = { q, items: [] };
  try {
    const res = await eda.lib_Device.search(q, lib, [], undefined, 4, 1);
    line.items = (res || []).slice(0, 4).map(it => [it.name, it.footprintName, it.supplierId]);
  } catch (e) { line.err = e.message; }
  out.push(line);
}
return out;
"""
    val = cli.invoke(SID, code, args={"queries": QUERIES}, timeout_ms=300000)
    for row in val or []:
        print(f"## {row['q']}")
        for name, fp, lcsc in row.get("items", []):
            print(f"   {name} | {fp} | {lcsc}")
        if row.get("err"):
            print("   ERR", row["err"])
