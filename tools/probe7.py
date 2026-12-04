"""探测第七轮：为每个功能角色挑选可用库器件（打印候选，人工/规则择优后写入缓存）。"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, ".")
from wishboard.eda_cli import EdaCli

SID = sys.argv[1]

QUERIES = [
    "0603WAF1002T5E",
    "0603 10K",
    "NE555",
    "TP4056",
    "LED 0805",
    "USB Type-C 16P",
    "PH2.0",
]

if __name__ == "__main__":
    cli = EdaCli()
    code = """
const lib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const out = {};
for (const q of __CLI__.args.queries) {
  let items = [];
  try {
    const res = await eda.lib_Device.search(q, lib, [], undefined, 6, 1);
    items = (res || []).map(it => ({ name: it.name, fp: it.footprintName, lcsc: it.supplierId, sym: !!it.symbolUuid }));
  } catch (e) { items = [{ error: e.message }]; }
  out[q] = items;
}
return out;
"""
    val = cli.invoke(SID, code, args={"queries": QUERIES}, timeout_ms=240000)
    print(json.dumps(val, ensure_ascii=False, indent=1)[:6000])
