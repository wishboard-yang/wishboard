"""增量改版引擎：在原工程上做最小改动，锁定项一律不动。

流程（每一步都可核对）：
  1. 旧 IR ∧ 新 IR → 结构 diff（只描述真正变化的部分）
  2. 锁定检查：锁定器件/约束有任何改动直接拒绝，不写工程
  3. 计算编辑集：删导线 → 删器件 → 加器件 → 加导线 → No-Connect
  4. 在编辑器里执行，落盘并重导网表复验

"复用"是这套东西的核心指标：未变化器件一个都不重新放置，它们的 primitiveId 与走线原样保留。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import generator as gen_mod
from .bom import Catalog
from .eda_cli import EdaCli
from .generator import Generator, _label_rotation, _outward, STUB
from .ir import Board, diff_board, lock_violations
from .library import Resolver, map_pins
from .util import now_iso, read_json, write_json

PATCH_JS = r"""
const args = __CLI__.args;
const identity = args.identity;
const errors = [];
let removedWires = 0, removedComps = 0, addedComps = 0, addedWires = 0, ncs = 0;
for (const wid of args.removeWires) {
  const r = await eda.sch_SourcePrimitiveWire.remove({ ...identity, primitiveId: wid });
  if (!r || !r.ok) errors.push({ kind: 'removeWire', id: wid, error: r && r.error }); else removedWires++;
}
for (const pid of args.removeComponents) {
  const r = await eda.sch_SourcePrimitiveComponent.remove({ ...identity, primitiveId: pid });
  if (!r || !r.ok) errors.push({ kind: 'removeComponent', id: pid, error: r && r.error }); else removedComps++;
}
const placed = {};
for (const c of args.addComponents) {
  const r = await eda.sch_SourcePrimitiveComponent.add({
    ...identity, libraryUuid: c.libraryUuid, name: c.name, x: c.x, y: c.y, designator: c.designator
  });
  if (!r || !r.ok) { errors.push({ kind: 'addComponent', ref: c.designator, error: r && r.error }); continue; }
  const g = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: r.value.primitiveId });
  if (!g || !g.ok) { errors.push({ kind: 'geometry', ref: c.designator, error: g && g.error }); continue; }
  placed[c.designator] = { primitiveId: r.value.primitiveId, pins: g.value };
  addedComps++;
}
const wireIds = [];
for (const w of args.wires) {
  const r = await eda.sch_SourcePrimitiveWire.add({ ...identity, line: w.line, net: w.net });
  if (!r || !r.ok) { errors.push({ kind: 'wire', net: w.net, error: r && r.error }); wireIds.push(null); }
  else { addedWires++; wireIds.push((r.value && r.value.primitiveId) || null); }
}
for (const nc of args.noconnects) {
  const r = await eda.sch_SourcePin.setNoConnect({ ...identity, primitiveId: nc.primitiveId, pinId: nc.pinId });
  if (!r || !r.ok) errors.push({ kind: 'noconnect', pin: nc.pinId, error: r && r.error }); else ncs++;
}
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId: identity.projectId, timeoutMs: 120000 });
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 120000 });
return { ok: errors.length === 0, errors, placed, wireIds,
         counts: { removedWires, removedComps, addedComps, addedWires, noconnects: ncs },
         persisted: persisted.ok ? (persisted.value || null) : persisted.error, consistent };
"""

EXPORT_JS = gen_mod.EXPORT_JS


@dataclass
class PatchPlan:
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    pin_changes: list[dict[str, Any]] = field(default_factory=list)
    remove_wires: list[str] = field(default_factory=list)
    remove_components: list[str] = field(default_factory=list)
    add_components: list[dict[str, Any]] = field(default_factory=list)
    wires: list[dict[str, Any]] = field(default_factory=list)
    noconnects: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "added": self.added, "removed": self.removed,
            "pinChanges": self.pin_changes,
            "counts": {
                "removeWires": len(self.remove_wires), "removeComponents": len(self.remove_components),
                "addComponents": len(self.add_components), "addWires": len(self.wires),
                "noconnects": len(self.noconnects),
            },
            "violations": self.violations, "notes": self.notes,
        }


def plan_patch(old: Board, new: Board, state: dict[str, Any]) -> PatchPlan:
    diff = diff_board(old, new)
    plan = PatchPlan(
        added=diff["components_added"],
        removed=diff["components_removed"],
        pin_changes=[
            c for c in diff["components_changed"] if "pins" in c.get("changes", {})
        ],
        violations=lock_violations(old, new, diff),
    )
    comp_state = (state or {}).get("components", {})
    old_comps = {c.ref: c for c in old.components}
    new_comps = {c.ref: c for c in new.components}

    # 删除器件：先删它的全部引脚导线
    for ref in plan.removed:
        st = comp_state.get(ref, {})
        plan.remove_wires.extend([w for w in (st.get("wires") or {}).values() if w])
        if st.get("primitiveId"):
            plan.remove_components.append(st["primitiveId"])

    # 引脚网络变化：删旧引出线，按同一引脚坐标补新引出线
    for entry in plan.pin_changes:
        ref = entry["ref"]
        st = comp_state.get(ref, {})
        geom = (old_comps[ref].attrs or {}).get("pinGeometry", {})
        for ir_pin, delta in entry["changes"]["pins"].items():
            old_net, new_net = delta.get("old"), delta.get("new")
            for pin in geom.get(ir_pin, []):
                key = f"{ir_pin}.{pin['num']}"
                wid = (st.get("wires") or {}).get(key)
                if wid:
                    plan.remove_wires.append(wid)
                if new_net:
                    dx, dy = _outward(pin.get("side"))
                    end = [pin["x"] + dx * STUB, pin["y"] + dy * STUB]
                    plan.wires.append({
                        "net": new_net, "line": [[pin["x"], pin["y"]], end],
                        "meta": {"ref": ref, "irPin": ir_pin, "num": pin["num"]},
                    })
                plan.notes.append(f"{ref}.{ir_pin}({pin['num']}): {old_net} → {new_net}")

    # 新增 / 改动器件：整器件重放（含几何与全部引脚）
    for ref in plan.added:
        comp = new_comps[ref]
        plan.add_components.append({"designator": ref, "part": comp.part})
    for entry in diff["components_changed"]:
        if entry["ref"] in plan.added or entry["ref"] in plan.removed:
            continue
        fields = entry["changes"]
        if any(k in fields for k in ("part", "value", "package", "lcsc")):
            ref = entry["ref"]
            st = comp_state.get(ref, {})
            plan.remove_wires.extend([w for w in (st.get("wires") or {}).values() if w])
            if st.get("primitiveId"):
                plan.remove_components.append(st["primitiveId"])
            plan.add_components.append({"designator": ref, "part": new_comps[ref].part})
            plan.notes.append(f"{ref}: 型号/参数变更，整器件替换")

    return plan



def _revision_positions(old_positions: dict[str, tuple[int, int]], refs: list[str],
                        per_col: int = 6, step_y: int = 150, step_x: int = 300) -> dict[str, tuple[int, int]]:
    """改版新增器件统一放到旧图右侧的"改版区"，与既有器件保持 600 单位安全距离。

    为什么不复用原网格：器件锚点不撞、引脚仍可能撞（不同符号的引脚偏移不同），
    放到独立区域可以从几何上排除短接，评审也能一眼看出"哪些是这次新增的"。
    """
    if old_positions:
        max_x = max(x for x, _y in old_positions.values())
        top_y = max(y for _x, y in old_positions.values())
    else:
        max_x, top_y = 500, 480
    base_x = max_x + 600
    out: dict[str, tuple[int, int]] = {}
    for idx, ref in enumerate(refs):
        col, row = divmod(idx, per_col)
        out[ref] = (base_x + col * step_x, top_y - row * step_y)
    return out

def execute_patch(cli: EdaCli, board_new: Board, case_dir: Path, workspace: Path,
                  catalog: Catalog, generator: Generator, state_path: Path,
                  old_board: Board) -> dict[str, Any]:
    state = read_json(state_path)
    identity = state["identity"]
    plan = plan_patch(old_board, board_new, state)
    if plan.violations:
        write_json(case_dir / "patch_plan.json", plan.to_dict())
        raise PermissionError("锁定项被改动，拒绝写入工程：" + "；".join(plan.violations))

    # 未改动器件沿用旧几何，保证复验可以逐引脚对齐
    old_comps = {c.ref: c for c in old_board.components}
    for comp in board_new.components:
        if comp.ref in old_comps and not comp.attrs.get("pinMap"):
            comp.attrs["pinMap"] = old_comps[comp.ref].attrs.get("pinMap", {})
            comp.attrs["pinGeometry"] = old_comps[comp.ref].attrs.get("pinGeometry", {})

    cli.ensure_bridge()
    info = cli.open(state["projectPath"], headless=True)
    sid = str(info["sessionId"])
    try:
        # 工程 UUID / 原理图名 / 图页名 一律以现场为准（重启编辑器后可能变化）
        live = cli.invoke(sid, """
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let proj = null;
for (let i = 0; i < 60; i++) {
  proj = await eda.dmt_Project.getCurrentProjectInfo();
  if (proj) break;
  await sleep(500);
}
if (!proj) throw new Error('没有当前工程');
let schs = await eda.dmt_Schematic.getAllSchematicsInfo();
if (!schs || !schs.length) {
  try { await eda.dmt_Project.openProject(proj.uuid); } catch (e) { /* 已打开则忽略 */ }
  for (let i = 0; i < 60 && (!schs || !schs.length); i++) {
    await sleep(500);
    schs = await eda.dmt_Schematic.getAllSchematicsInfo();
  }
}
if (!schs || !schs.length) throw new Error('工程内没有原理图');
let pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
for (let i = 0; i < 40 && (!pages || !pages.length); i++) {
  await sleep(500);
  pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
}
const page = (pages || []).find(p => p.parentSchematicUuid === schs[0].uuid) || (pages || [])[0];
return { projectId: proj.uuid, schematicName: schs[0].name, pageName: page && page.name };
""", timeout_ms=180000)
        identity = {
            "projectId": live.get("projectId"),
            "schematicName": live.get("schematicName"),
            "pageName": live.get("pageName"),
        }
        if identity["projectId"] != state.get("identity", {}).get("projectId"):
            plan.notes.append("工程 UUID 变化，已按现场身份重放改动")
        resolver = Resolver(cli, sid, generator.cache)
        devices = generator._resolve_devices(board_new, resolver)

        # 新器件坐标：沿用新布局，但必须避开旧图里已被占用的位置，否则引脚会短接
        from . import layout

        old_positions = layout.plan(old_board)
        rev_pos = _revision_positions(old_positions, [i["designator"] for i in plan.add_components])
        add_specs = []
        for item in plan.add_components:
            ref = item["designator"]
            dev = devices[board_new.component(ref).part]
            x, y = rev_pos[ref]
            add_specs.append({"designator": ref, "libraryUuid": dev.libraryUuid,
                              "name": dev.name, "x": int(x), "y": int(y)})

        res = cli.invoke(sid, PATCH_JS, args={
            "identity": identity,
            "removeWires": plan.remove_wires,
            "removeComponents": plan.remove_components,
            "addComponents": add_specs,
            "wires": [{"net": w["net"], "line": w["line"]} for w in plan.wires],
            "noconnects": plan.noconnects,
        }, timeout_ms=600000)
        if not res.get("ok"):
            raise RuntimeError("改版执行失败：" + json.dumps(res.get("errors", [])[:5], ensure_ascii=False))

        # 为新放置的器件补全引脚几何 + 每个引脚的引出线
        placed = res.get("placed") or {}
        extra_wires: list[dict[str, Any]] = []
        extra_nc: list[dict[str, Any]] = []
        for ref, geom in placed.items():
            comp = board_new.component(ref)
            mapping, leftover = map_pins(comp.pins, geom["pins"])
            comp.attrs["pinMap"] = {k: [p["pinNumber"] for p in v] for k, v in mapping.items()}
            comp.attrs["pinGeometry"] = {
                k: [{"num": p["pinNumber"], "x": p["x"], "y": p["y"], "side": p.get("side")} for p in v]
                for k, v in mapping.items()
            }
            for pin in leftover:
                extra_nc.append({"primitiveId": geom["primitiveId"], "pinId": pin["pinId"]})
            for ir_pin, net in comp.pins.items():
                for p in mapping.get(ir_pin, []):
                    dx, dy = _outward(p.get("side"))
                    end = [p["x"] + dx * STUB, p["y"] + dy * STUB]
                    extra_wires.append({
                        "net": net, "line": [[p["x"], p["y"]], end],
                        "meta": {"ref": ref, "irPin": ir_pin, "num": p["pinNumber"]},
                    })

        if extra_wires or extra_nc:
            res2 = cli.invoke(sid, PATCH_JS, args={
                "identity": identity, "removeWires": [], "removeComponents": [],
                "addComponents": [], "wires": [{"net": w["net"], "line": w["line"]} for w in extra_wires],
                "noconnects": extra_nc,
            }, timeout_ms=600000)
            if not res2.get("ok"):
                raise RuntimeError("新增器件连线失败：" + json.dumps(res2.get("errors", [])[:5], ensure_ascii=False))
            res["wireIds"] = res.get("wireIds", []) + (res2.get("wireIds") or [])

        # 重新导出网表
        pages = cli.invoke(sid, "const p = await eda.dmt_Schematic.getAllSchematicPagesInfo(); return { pages: p };", timeout_ms=60000)
        page_uuid = next((pg.get("parentSchematicUuid", "") for pg in (pages or {}).get("pages", [])
                          if pg.get("name") == identity.get("pageName")), "")
        export = cli.invoke(sid, EXPORT_JS, args={
            "pageName": identity.get("pageName"), "schematicUuid": page_uuid, "pageSize": "A2",
        }, timeout_ms=300000)
        netlist = export.get("netlist", "") or ""

        # 更新状态：保留未变器件的 primitiveId，写入新增/替换结果
        comp_state = state.get("components", {})
        for ref in plan.removed:
            comp_state.pop(ref, None)
        for ref, geom in placed.items():
            comp_state[ref] = {"primitiveId": geom["primitiveId"], "wires": {}}
        # 重算导线映射（新增导线按顺序对应）
        wire_ids = list(res.get("wireIds") or [])
        all_wires = list(plan.wires) + extra_wires
        for idx, w in enumerate(all_wires):
            if idx < len(wire_ids) and wire_ids[idx]:
                meta = w.get("meta") or {}
                entry = comp_state.setdefault(meta.get("ref", ""), {})
                entry.setdefault("wires", {})[f'{meta.get("irPin","")}.{meta.get("num","")}'] = wire_ids[idx]
        state.update({
            "generatedAt": now_iso(),
            "components": comp_state,
            "irSha": board_new.provenance.get("ir_sha", ""),
        })
        write_json(state_path, state)

        (case_dir / "netlist.json").write_text(netlist, encoding="utf-8")
        write_json(case_dir / "drc.json", {"drcPass": export.get("drc"),
                                          "consistent": export.get("consistent"),
                                          "exportOk": export.get("ok")})
        write_json(case_dir / "ir.json", board_new.to_dict())
        write_json(case_dir / "patch_plan.json", plan.to_dict())
        (case_dir / "patch.sql.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"plan": plan.to_dict(), "counts": res.get("counts"), "netlistBytes": len(netlist),
                "patchError": None}
    finally:
        try:
            cli.close(sid)
        except Exception:  # noqa: BLE001
            pass
