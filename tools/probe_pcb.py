"""探测：原理图变更导入 PCB（importChanges）能否跑通，以及 PCB 上器件数量。"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, ".")
from wishboard.eda_cli import EdaCli

PROJ = ("C:/Users/LENOVO/Documents/deepseek-harness/default-workspace/lceda-data/projects/"
        "wishboard-555-breathing-led-charger-led1/wishboard-555-breathing-led-charger-led1.eprj3")


def main() -> None:
    cli = EdaCli()
    cli.ensure_bridge()
    for s in cli.sessions():
        if s.get("origin") == "cli":
            try:
                cli.close(s["sessionId"])
            except Exception:  # noqa: BLE001
                pass

    info = cli.open(PROJ, headless=True)
    sid = str(info["sessionId"])
    print("session:", sid)

    def run(name: str, code: str, args: dict | None = None) -> dict:
        try:
            val = cli.invoke(sid, code, args=args, timeout_ms=300000)
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] ERROR {str(exc)[:300]}")
            return {}
        print(f"[{name}] {json.dumps(val, ensure_ascii=False)[:800]}")
        return val if isinstance(val, dict) else {}

    run("pcbs", """
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let proj = null;
for (let i = 0; i < 60; i++) { proj = await eda.dmt_Project.getCurrentProjectInfo(); if (proj) break; await sleep(500); }
if (!proj) throw new Error('没有当前工程');
let schs = [];
for (let i = 0; i < 60 && (!schs || !schs.length); i++) { schs = await eda.dmt_Schematic.getAllSchematicsInfo(); if (!schs || !schs.length) await sleep(500); }
let pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
for (let i = 0; i < 40 && (!pcbs || !pcbs.length); i++) { await sleep(500); pcbs = await eda.dmt_Pcb.getAllPcbsInfo(); }
return { pid: proj.uuid, pcbs: (pcbs||[]).map(p => ({uuid: p.uuid, name: p.name})), schs: (schs||[]).map(s => ({uuid: s.uuid, name: s.name})) };
""")

    run("openPcb", """
const pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
const pcb = (pcbs||[])[0];
const tab = await eda.dmt_EditorControl.openDocument(pcb.uuid);
await eda.dmt_EditorControl.activateDocument(tab || pcb.uuid);
await eda.dmt_EditorControl.waitForDocumentReady(pcb.uuid, 60000);
const before = await eda.pcb_PrimitiveComponent.getAllPrimitiveId();
return { pcb: pcb && pcb.name, tab, componentsBefore: (before||[]).length };
""")

    run("import", """
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const ok = await eda.pcb_Document.importChanges(schs[0].uuid, true);
const after = await eda.pcb_PrimitiveComponent.getAllPrimitiveId();
return { imported: ok, componentsAfter: (after||[]).length };
""")


if __name__ == "__main__":
    main()
