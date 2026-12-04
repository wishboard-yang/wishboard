"""探测第三轮：真实驱动编辑器跑通最小闭环（建工程→建页→放器件→读几何→连导线→DRC→网表）。"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, ".")
from wishboard.eda_cli import EdaCli

SESSION: str | None = None


def step(cli: EdaCli, name: str, code: str, args: dict | None = None) -> dict:
    assert SESSION, "no session"
    try:
        val = cli.invoke(SESSION, code, args=args, timeout_ms=180000)
    except Exception as exc:  # noqa: BLE001
        print(f"[{name}] ERROR {exc}")
        return {}
    print(f"[{name}] {json.dumps(val, ensure_ascii=False)[:900]}")
    return val if isinstance(val, dict) else {}


if __name__ == "__main__":
    cli = EdaCli()
    info = cli.open(headless=True)
    SESSION = str(info["sessionId"])
    print("session:", SESSION, "path:", info.get("path"), "headless:", info.get("headless"))

    try:
        step(cli, "env", """
const libs = {
  system: await eda.lib_LibrariesList.getSystemLibraryUuid(),
  personal: await eda.lib_LibrariesList.getPersonalLibraryUuid(),
  project: await eda.lib_LibrariesList.getProjectLibraryUuid(),
};
return { version: eda.sys_Environment.getEditorCurrentVersion(), isClient: eda.sys_Environment.isClient(), libs };
""")

        step(cli, "search", """
const lib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const res = await eda.lib_Device.search('0603 10K', lib, [], undefined, 10, 1);
return { lib, n: (res||[]).length, items: (res||[]).slice(0,3) };
""")

        proj = step(cli, "createProject", """
const uuid = await eda.dmt_Project.createProject('WB 探测工程 ' + Date.now(), undefined, undefined, undefined, 'wishboard probe');
const ready = await eda.dmt_Project.waitForReady(uuid, 60000);
const info = await eda.dmt_Project.getProjectInfo(uuid);
return { uuid, ready, info };
""")
        pid = proj.get("uuid")

        step(cli, "createSchematic", """
const pid = __CLI__.args.pid;
const schUuid = await eda.dmt_Schematic.createSchematic('主图');
await eda.dmt_Project.waitForReady(pid, 60000);
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
return { schUuid, schs };
""", {"pid": pid})

        step(cli, "createPage", """
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const sch = schs[schs.length-1];
const pageUuid = await eda.dmt_Schematic.createSchematicPage(sch.uuid);
await eda.dmt_Project.waitForReady(__CLI__.args.pid, 60000);
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
return { sch: {uuid: sch.uuid, name: sch.name}, pageUuid, pages };
""", {"pid": pid})
    finally:
        print("session kept open:", SESSION)
