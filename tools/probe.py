"""API 探测：把写生成器需要的签名一次性拉全，紧凑打印。"""
from __future__ import annotations

import json
import sys

sys.path.insert(0, ".")

from wishboard.eda_cli import EdaCli


def show(cli: EdaCli, cls: str, methods: list[str] | None = None) -> None:
    try:
        data = cli.doc_api(cls)
    except Exception as exc:  # noqa: BLE001
        print(f"!! {cls}: {exc}")
        return
    if methods is None:
        ms = [m["name"] for m in data.get("methods", [])]
        print(f"{cls}: {', '.join(ms)}")
        return
    for m in methods:
        try:
            d = cli.doc_api(cls, m)
        except Exception as exc:  # noqa: BLE001
            print(f"!! {cls}.{m}: {exc}")
            continue
        params = d.get("params") or d.get("fields") or []
        sig = ", ".join(f"{p.get('name')}:{p.get('type')}" for p in params)
        ret = (d.get("returns") or {}).get("type", "")
        print(f"{cls}.{m}({sig}) -> {ret}")


if __name__ == "__main__":
    cli = EdaCli(verbose=False)
    print("exe:", cli.exe)
    print("doctor:", json.dumps(cli.doctor(), ensure_ascii=False))
    print("mode:", cli.mode())

    show(cli, "LIB_Device")
    show(cli, "LIB_Symbol")
    show(cli, "LIB_Footprint")
    show(cli, "LIB_LibrariesList")
    print("--- signatures ---")
    show(cli, "DMT_Schematic", ["createSchematic", "createSchematicPage", "getAllSchematicsInfo", "getAllSchematicPagesInfo"])
    show(cli, "SCH_SourcePin", ["getGeometry"])
    show(cli, "SCH_SourceDocument", ["waitForPersistReady", "getPersistState"])
    show(cli, "SCH_Document", ["waitForAllDocsConsistent"])
    show(cli, "SCH_Drc")
    show(cli, "SCH_Netlist")
    show(cli, "SCH_ManufactureData")
