"""探测第二轮：关键接口的入参/出参字段。"""
from __future__ import annotations

import sys

sys.path.insert(0, ".")
from wishboard.eda_cli import EdaCli

TYPES = [
    "ISCH_SourcePinGetGeometryOptions",
    "ISCH_SourcePinGeometryItem",
    "ISCH_SourcePrimitiveComponentAddResult",
    "ISCH_SourceIdentity",
    "ISCH_SourcePrimitiveWireAddOptions",
    "ISCH_SourcePrimitiveAttributeAddNetLabelOptions",
    "ISCH_SourcePrimitiveComponentAddNetFlagOptions",
    "ESCH_SourcePrimitiveComponentNetFlagType",
]

if __name__ == "__main__":
    cli = EdaCli()
    for t in TYPES:
        try:
            d = cli.doc_api(t)
        except Exception as exc:  # noqa: BLE001
            print(f"!! {t}: {exc}")
            continue
        fields = d.get("fields") or []
        values = d.get("values") or []
        if fields:
            sig = ", ".join(
                f"{f.get('name')}:{f.get('type')}{'*' if f.get('required') else ''}" for f in fields
            )
            print(f"{t} {{ {sig} }}")
        elif values:
            print(f"{t} = {values}")
        else:
            print(f"{t} -> {str(d)[:200]}")
    for cls, methods in [
        ("LIB_Device", ["search", "get", "batchSearchDevices"]),
        ("SCH_Drc", ["check"]),
        ("SCH_Netlist", ["getNetlist"]),
        ("SCH_ManufactureData", ["getBomFile", "getNetlistFile"]),
    ]:
        for m in methods:
            try:
                d = cli.doc_api(cls, m)
            except Exception as exc:  # noqa: BLE001
                print(f"!! {cls}.{m}: {exc}")
                continue
            params = d.get("params") or []
            sig = ", ".join(f"{p.get('name')}:{p.get('type')}" for p in params)
            print(f"{cls}.{m}({sig}) -> {(d.get('returns') or {}).get('type','')}")
