"""探测第五轮：让按路径打开的工程成为"当前工程"，然后建原理图与图页。"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, ".")
from wishboard.eda_cli import EdaCli

SID = sys.argv[1] if len(sys.argv) > 1 else ""


def main() -> None:
    cli = EdaCli()
    if not SID:
        print("need session id")
        return

    def run(name: str, code: str, args: dict | None = None) -> dict:
        try:
            val = cli.invoke(SID, code, args=args, timeout_ms=180000)
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] ERROR {exc}")
            return {}
        print(f"[{name}] {json.dumps(val, ensure_ascii=False)[:1200]}")
        return val if isinstance(val, dict) else {}

    run("state", """
const uuids = await eda.dmt_Project.getAllProjectsUuid();
const out = [];
for (const u of (uuids || [])) {
  let st = null;
  try { st = await eda.dmt_Project.getReadyState(u); } catch (e) { st = 'ERR:' + e.message; }
  const info = await eda.dmt_Project.getProjectInfo(u).catch(() => null);
  out.push({ uuid: u, state: st, name: info?.friendlyName });
}
return { n: (uuids||[]).length, out };
""")

    run("open", """
const uuids = await eda.dmt_Project.getAllProjectsUuid();
const target = __CLI__.args.uuid || uuids[uuids.length - 1];
const opened = await eda.dmt_Project.openProject(target);
const ready = await eda.dmt_Project.waitForReady(target, 60000);
const cur = await eda.dmt_Project.getCurrentProjectInfo();
return { target, opened, ready, cur: cur ? { uuid: cur.uuid, name: cur.friendlyName } : null };
""")

    run("schematic", """
const pid = (await eda.dmt_Project.getCurrentProjectInfo())?.uuid;
if (!pid) throw new Error('没有当前工程');
const schUuid = await eda.dmt_Schematic.createSchematic('MAIN');
await eda.dmt_Project.waitForReady(pid, 60000);
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
return { pid, schUuid, schs };
""")

    run("page", """
const pid = (await eda.dmt_Project.getCurrentProjectInfo())?.uuid;
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const sch = schs[schs.length - 1];
const pageUuid = await eda.dmt_Schematic.createSchematicPage(sch.uuid);
await eda.dmt_Project.waitForReady(pid, 60000);
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
return { sch: sch.name, schUuid: sch.uuid, pageUuid, pages };
""")


if __name__ == "__main__":
    main()
