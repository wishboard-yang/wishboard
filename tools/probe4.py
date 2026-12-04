"""探测第四轮：以 --path 打开既有工程，建原理图/图页，检索库器件并放置。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, ".")
from wishboard.eda_cli import EdaCli

PROJ = Path(
    r"C:\Users\LENOVO\Documents\deepseek-harness\default-workspace\lceda-data\projects"
    r"\WB 探测工程 1796361191638\WB 探测工程 1796361191638.eprj3"
)


def main() -> None:
    cli = EdaCli()
    for s in cli.sessions():
        if s.get("origin") == "cli":
            try:
                cli.close(s["sessionId"])
                print("closed stale cli session", s["sessionId"])
            except Exception as exc:  # noqa: BLE001
                print("close fail", exc)

    info = cli.open(str(PROJ), headless=True)
    sid = str(info["sessionId"])
    print("session:", sid, "path:", info.get("path"))

    def run(name: str, code: str, args: dict | None = None) -> dict:
        try:
            val = cli.invoke(sid, code, args=args, timeout_ms=180000)
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] ERROR {exc}")
            return {}
        print(f"[{name}] {json.dumps(val, ensure_ascii=False)[:1000]}")
        return val if isinstance(val, dict) else {}

    run("project", """
const info = await eda.dmt_Project.getCurrentProjectInfo();
return { info };
""")

    run("schematic", """
const pid = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const schUuid = await eda.dmt_Schematic.createSchematic('MAIN');
await eda.dmt_Project.waitForReady(pid, 60000);
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
return { schUuid, schs };
""")

    run("page", """
const pid = (await eda.dmt_Project.getCurrentProjectInfo()).uuid;
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const sch = schs[schs.length - 1];
const pageUuid = await eda.dmt_Schematic.createSchematicPage(sch.uuid);
await eda.dmt_Project.waitForReady(pid, 60000);
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
return { sch: { uuid: sch.uuid, name: sch.name }, pageUuid, pages };
""")

    run("search", """
const lib = await eda.lib_LibrariesList.getSystemLibraryUuid();
let last = null;
for (let i = 0; i < 8; i++) {
  try {
    const res = await eda.lib_Device.search('10K 0603', lib, [], undefined, 5, 1);
    return { lib, tries: i, n: (res||[]).length, items: (res||[]).slice(0, 3) };
  } catch (e) { last = e; await new Promise(r => setTimeout(r, 1500)); }
}
throw last;
""")


if __name__ == "__main__":
    main()
