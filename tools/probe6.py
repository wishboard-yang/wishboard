"""探测第六轮：放置库器件并读取真实引脚几何。"""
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
            val = cli.invoke(SID, code, args=args, timeout_ms=180000)
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] ERROR {exc}")
            return {}
        print(f"[{name}] {json.dumps(val, ensure_ascii=False)[:1400]}")
        return val if isinstance(val, dict) else {}

    ident = run("identity", """
const pid = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const sch = schs[0];
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const page = pages.find(p => p.parentSchematicUuid === sch.uuid) || pages[0];
return { pid, schematicName: sch.name, pageName: page.name, pages: pages.map(p => p.name) };
""")

    run("candidates", """
const lib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const res = await eda.lib_Device.search('RES 0603 10K', lib, [], undefined, 8, 1);
return { items: (res||[]).map(it => ({ name: it.name, symbolName: it.symbolName, footprintName: it.footprintName, lcsc: it.supplierId, hasSymbol: !!it.symbolUuid })) };
""", ident)

    run("add", """
const it = __CLI__.args.item;
const identity = { projectId: __CLI__.args.pid, schematicName: __CLI__.args.schematicName, pageName: __CLI__.args.pageName };
const res = await eda.sch_SourcePrimitiveComponent.add({ ...identity, libraryUuid: it.libraryUuid, name: it.name, x: 200, y: 200, designator: 'R100' });
if (!res.ok) throw new Error(res.error.code + ': ' + res.error.message);
const geo = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: res.value.primitiveId });
if (!geo.ok) throw new Error(geo.error.code + ': ' + geo.error.message);
return { added: res.value, pins: geo.value };
""", dict(ident, item={"libraryUuid": "", "name": ""}))


if __name__ == "__main__":
    main()
