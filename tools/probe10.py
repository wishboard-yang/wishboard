"""探测第十轮：读取典型器件的真实引脚名/编号，用于建立 IR→库引脚 的映射规则。"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, ".")
from wishboard.eda_cli import EdaCli

SID = sys.argv[1]

TARGETS = [
    ("NE555", "NE555PE4"),
    ("TP4056", "TP4056"),
    ("LED", "KT-0603R"),
    ("USBC", "USB3.1TYPE-C16P"),
    ("PH2", "PH2.0-2P"),
    ("SW", "SS12D00G2"),
    ("TACT", "TS-1187A-B-E-B"),
]

if __name__ == "__main__":
    cli = EdaCli()
    code = """
const pid = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const sch = schs[0];
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const page = pages.find(p => p.parentSchematicUuid === sch.uuid) || pages[0];
const identity = { projectId: pid, schematicName: sch.name, pageName: page.name };
const lib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const out = [];
let y = 300;
for (const [tag, mpn] of __CLI__.args.targets) {
  const found = await eda.lib_Device.search(mpn, lib, [], undefined, 3, 1);
  const exact = (found || []).find(d => d.name === mpn) || (found || [])[0];
  if (!exact) { out.push({ tag, error: 'not found' }); continue; }
  const r = await eda.sch_SourcePrimitiveComponent.add({ ...identity, libraryUuid: exact.libraryUuid, name: exact.name, x: 200, y, designator: 'X' + tag });
  if (!r.ok) { out.push({ tag, error: r.error.code + ' ' + r.error.message }); continue; }
  const g = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: r.value.primitiveId });
  out.push({ tag, mpn: exact.name, fp: exact.footprintName, pins: (g.value || []).map(p => p.pinNumber + ':' + p.pinName + '@' + p.x + ',' + p.y + ':' + p.side) });
  y += 300;
}
return out;
"""
    val = cli.invoke(SID, code, args={"targets": TARGETS}, timeout_ms=300000)
    for row in val or []:
        print(f"## {row.get('tag')} {row.get('mpn','')} [{row.get('fp','')}] {row.get('error','')}")
        for pin in row.get("pins", []):
            print("   ", pin)
