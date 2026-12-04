"""探测第九轮：放置两个电阻、读引脚几何、连一条导线、跑 DRC 与网表 —— 验证生成链路可行性。"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, ".")
from wishboard.eda_cli import EdaCli

SID = sys.argv[1]


def main() -> None:
    cli = EdaCli()

    def run(name: str, code: str, args: dict | None = None) -> dict:
        try:
            val = cli.invoke(SID, code, args=args, timeout_ms=240000)
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] ERROR {exc}")
            return {}
        print(f"[{name}] {json.dumps(val, ensure_ascii=False)[:1500]}")
        return val if isinstance(val, dict) else {}

    ident = run("identity", """
const pid = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const sch = schs[0];
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const page = pages.find(p => p.parentSchematicUuid === sch.uuid) || pages[0];
return { pid, schematicName: sch.name, pageName: page.name };
""")
    if not ident:
        return

    res = run("place", """
const lib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const found = await eda.lib_Device.search('0603WAF1002T5E', lib, [], undefined, 2, 1);
const it = (found || [])[0];
if (!it) throw new Error('找不到器件');
const identity = { projectId: __CLI__.args.pid, schematicName: __CLI__.args.schematicName, pageName: __CLI__.args.pageName };
const a = await eda.sch_SourcePrimitiveComponent.add({ ...identity, libraryUuid: it.libraryUuid, name: it.name, x: 200, y: 200, designator: 'R100' });
if (!a.ok) throw new Error('add A: ' + a.error.code + ' ' + a.error.message);
const b = await eda.sch_SourcePrimitiveComponent.add({ ...identity, libraryUuid: it.libraryUuid, name: it.name, x: 500, y: 200, designator: 'R101' });
if (!b.ok) throw new Error('add B: ' + b.error.code + ' ' + b.error.message);
const geometry = [];
for (const r of [a.value, b.value]) {
  const g = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: r.primitiveId });
  if (!g.ok) throw new Error('geo: ' + g.error.code + ' ' + g.error.message);
  geometry.push({ primitiveId: r.primitiveId, designator: r.designator, pins: g.value });
}
return { device: { name: it.name, fp: it.footprintName, lcsc: it.supplierId }, geometry };
""", ident)

    if not res.get("geometry"):
        return

    g = res["geometry"]
    p1 = s_pin(g[0]["pins"], 0)
    p2 = s_pin(g[1]["pins"], 0)
    print("pin coords:", p1, p2)

    wire = run("wire", """
const identity = { projectId: __CLI__.args.pid, schematicName: __CLI__.args.schematicName, pageName: __CLI__.args.pageName };
const a = __CLI__.args.a, b = __CLI__.args.b;
const midX = (a.x + b.x) / 2;
const line = [[a.x, a.y], [midX, a.y], [midX, b.y], [b.x, b.y]];
const w = await eda.sch_SourcePrimitiveWire.add({ ...identity, line, net: 'N_TEST' });
if (!w.ok) throw new Error('wire: ' + w.error.code + ' ' + w.error.message);
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId: identity.projectId, timeoutMs: 60000 });
return { wire: w.value, persisted: persisted.ok ? (persisted.value || true) : persisted.error };
""", dict(ident, a=p1, b=p2))

    run("drc", """
const drc = await eda.sch_Drc.check(false, false, false);
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
const netlist = await eda.sch_Netlist.getNetlist(ESYS_NetlistType.PROTEL);
return { drc, consistent, netlistPreview: String(netlist || '').slice(0, 700) };
""")


def s_pin(pins: list, idx: int) -> dict:
    item = pins[idx % len(pins)]
    return {"x": item["x"], "y": item["y"], "name": item.get("pinName"), "num": item.get("pinNumber")}


if __name__ == "__main__":
    main()
