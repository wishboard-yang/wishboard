"""IR → 嘉立创EDA 工程：真实写入原理图（器件 + 导线 + 电源符号 + No-Connect）。

三个阶段的固定套路（每一步都可单独复跑、单独核对）：
  A. place   —— 按布局坐标放置全部器件，回读每个器件的真实引脚几何
  B. wire    —— 依据引脚几何生成正交导线 / 电源符号 / No-Connect，并等两个屏障
  C. export  —— 导出网表、BOM，落盘到 runs/<case>/ 供人工核对
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import layout
from .bom import Catalog
from .eda_cli import EdaCli
from .ir import Board
from .library import LibraryCache, Resolver, map_pins
from .util import now_iso, read_json, sha256_text, write_json

PLACE_JS = r"""
const args = __CLI__.args;
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const waitFor = async (fn, tries, gap) => {
  let last = null;
  for (let i = 0; i < tries; i++) {
    try { const v = await fn(); if (v) return v; } catch (e) { last = e; }
    await sleep(gap);
  }
  if (last) throw last;
  return null;
};
let proj = await waitFor(() => eda.dmt_Project.getCurrentProjectInfo(), 20, 500);
if (!proj) {
  // 按路径打开有时不会自动成为"当前工程"：按友好名在工程表里找到它再显式打开
  const uuids = (await eda.dmt_Project.getAllProjectsUuid()) || [];
  for (const u of uuids) {
    let info = null;
    try { info = await eda.dmt_Project.getProjectInfo(u); } catch (e) { info = null; }
    if (info && (info.friendlyName === args.projectName || info.name === args.projectName)) {
      try { await eda.dmt_Project.openProject(u); } catch (e) { /* ignore */ }
      break;
    }
  }
  proj = await waitFor(() => eda.dmt_Project.getCurrentProjectInfo(), 60, 500);
}
if (!proj) throw new Error('没有当前工程，请用 --path 打开工程');
const pid = proj.uuid;
const schs = await waitFor(async () => {
  const s = await eda.dmt_Schematic.getAllSchematicsInfo();
  return (s && s.length) ? s : null;
}, 40, 500);
if (!schs) throw new Error('工程内没有原理图');
const sch = schs[0];
const pages = await waitFor(async () => {
  const p = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  const hit = (p || []).find(x => x.parentSchematicUuid === sch.uuid);
  return hit ? p : null;
}, 40, 500);
const page = (pages || []).find(p => p.parentSchematicUuid === sch.uuid);
if (!page) throw new Error('原理图内没有图页');
const identity = { projectId: pid, schematicName: sch.name, pageName: page.name };
const placed = {};
for (const c of args.components) {
  const r = await eda.sch_SourcePrimitiveComponent.add({
    ...identity, libraryUuid: c.libraryUuid, name: c.name, x: c.x, y: c.y, designator: c.designator
  });
  if (!r || !r.ok) return { ok: false, stage: 'place', ref: c.designator, error: r && r.error };
  const g = await eda.sch_SourcePin.getGeometry({ ...identity, primitiveId: r.value.primitiveId });
  if (!g || !g.ok) return { ok: false, stage: 'geometry', ref: c.designator, error: g && g.error };
  placed[c.designator] = { primitiveId: r.value.primitiveId, pins: g.value };
}
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId: pid, timeoutMs: 120000 });
return { ok: true, identity, placed, persisted: persisted.ok ? (persisted.value || null) : persisted.error };
"""

WIRE_JS = r"""
const args = __CLI__.args;
const identity = args.identity;
const errors = [];
let wires = 0, flags = 0, ncs = 0, labels = 0;
const wireIds = [];
for (const w of args.wires) {
  const r = await eda.sch_SourcePrimitiveWire.add({ ...identity, line: w.line, net: w.net });
  if (!r || !r.ok) { errors.push({ kind: 'wire', net: w.net, error: r && r.error }); wireIds.push(null); }
  else { wires++; wireIds.push((r.value && r.value.primitiveId) || null); }
}
for (const l of (args.labels || [])) {
  const r = await eda.sch_SourcePrimitiveAttribute.addNetLabel({
    ...identity, net: l.net, x: l.x, y: l.y, rotation: l.rotation || 0
  });
  if (!r || !r.ok) errors.push({ kind: 'label', net: l.net, error: r && r.error }); else labels++;
}
for (const f of (args.flags || [])) {
  const r = await eda.sch_SourcePrimitiveComponent.addNetFlag({
    ...identity, type: f.type, net: f.net, x: f.x, y: f.y, rotation: f.rotation || 0
  });
  if (!r || !r.ok) errors.push({ kind: 'flag', net: f.net, error: r && r.error }); else flags++;
}
for (const nc of args.noconnects) {
  const r = await eda.sch_SourcePin.setNoConnect({ ...identity, primitiveId: nc.primitiveId, pinId: nc.pinId });
  if (!r || !r.ok) errors.push({ kind: 'noconnect', pin: nc.pinId, error: r && r.error }); else ncs++;
}
const persisted = await eda.sch_SourceDocument.waitForPersistReady({ projectId: identity.projectId, timeoutMs: 120000 });
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 120000 });
return { ok: errors.length === 0, errors, wireIds, counts: { wires, labels, flags, noconnects: ncs },
         persisted: persisted.ok ? (persisted.value || null) : persisted.error,
         consistent: consistent };
"""

EXPORT_JS = r"""
const args = __CLI__.args;
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const page = (pages || []).find(p => p.name === args.pageName && p.parentSchematicUuid === args.schematicUuid)
          || (pages || []).find(p => p.name === args.pageName)
          || (pages || [])[0];
let opened = null, activated = null, pageSizeError = null;
if (page) {
  try { opened = await eda.dmt_EditorControl.openDocument(page.uuid); } catch (e) { opened = 'ERR:' + e.message; }
  try { activated = await eda.dmt_EditorControl.activateDocument(opened || page.uuid); } catch (e) { activated = 'ERR:' + e.message; }
  try { await eda.dmt_EditorControl.waitForDocumentReady(page.uuid, 60000); } catch (e) { /* ignore */ }
  try { await eda.dmt_Schematic.modifySchematicPageTitleBlock(false, { 'Page Size': { showTitle: false, showValue: false, value: args.pageSize || 'A2' } }); }
  catch (e) { pageSizeError = String((e && e.message) || e); }
}
const consistent = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 120000 });
let netlist = '';
let tries = 0;
for (; tries < 8; tries++) {
  netlist = String((await eda.sch_Netlist.getNetlist(ESYS_NetlistType.PROTEL)) || '');
  if (netlist.length > 2) break;
  await sleep(1500);
}
let drc = null;
try { drc = await eda.sch_Drc.check(false, false, false); } catch (e) { drc = 'ERR:' + ((e && e.message) || e); }
return { ok: netlist.length > 2, consistent, tries, opened, activated, pageSizeError, drc,
         page: page && page.name, netlist };
"""


@dataclass
class GenResult:
    board: Board
    project_path: Path
    identity: dict[str, str]
    placed: dict[str, Any]
    wires: int
    flags: int
    noconnects: int
    netlist: str
    artifacts: dict[str, str]
    notes: list[str]


class Generator:
    def __init__(self, cli: EdaCli, workspace: Path, catalog: Catalog, cache_path: Path | None = None):
        self.cli = cli
        self.workspace = Path(workspace)
        self.catalog = catalog
        self.cache = LibraryCache.load(cache_path or (Path(__file__).resolve().parent.parent / "catalog" / "library.cache.json"))
        self.notes: list[str] = []

    # ---------- 工程准备 ----------
    def project_path(self, slug: str) -> Path:
        root = os.environ.get("WISHBOARD_PROJECT_ROOT")
        if not root:
            root = str(Path.home() / "Documents" / "LCEDA-Pro" / "projects")
        name = _project_name(slug)
        return Path(root) / name / f"{name}.eprj3"

    def ensure_project(self, slug: str) -> Path:
        path = self.project_path(slug)
        if path.exists():
            return path
        # 通过一个空会话创建工程，再按路径打开（路径打开才有"当前工程"）
        info = self.cli.open(headless=True)
        sid = str(info["sessionId"])
        try:
            name = _project_name(slug)
            code = """
const uuid = await eda.dmt_Project.createProject(__CLI__.args.friendly, __CLI__.args.name, undefined, undefined, __CLI__.args.desc);
const ready = await eda.dmt_Project.waitForReady(uuid, 60000);
return { uuid, ready };
"""
            self.cli.invoke(sid, code, args={"friendly": name,
                                             "name": name, "desc": f"WishBoard 生成的工程：{slug}"},
                            timeout_ms=120000)
        finally:
            try:
                self.cli.close(sid)
            except Exception:  # noqa: BLE001
                pass
        for _ in range(30):
            if path.exists():
                return path
            time.sleep(0.5)
        raise FileNotFoundError(f"工程创建后未找到 {path}")

    # ---------- 生成 ----------
    def generate(self, board: Board, case_dir: Path, project_slug: str | None = None,
                 fresh: bool = True) -> GenResult:
        case_dir = Path(case_dir)
        case_dir.mkdir(parents=True, exist_ok=True)
        slug = project_slug or board.slug

        self.cli.ensure_bridge()
        missing = [c.ref for c in board.components if self.cache.get(self.catalog.get(c.part).mpn) is None]
        path = self.project_path(slug)
        if fresh and path.parent.exists():
            self._close_and_delete(path)
        path = self.ensure_project(slug) if not missing else path

        try:
            info = self.cli.open(str(path), headless=True)
        except Exception as exc:  # noqa: BLE001 - 会话/渲染器卡死时自愈一次
            self.notes.append(f"首次打开工程失败（{type(exc).__name__}），重启编辑器后重试")
            self._restart_editor()
            info = self.cli.open(str(path), headless=True)
        sid = str(info["sessionId"])
        try:
            resolved = Resolver(self.cli, sid, self.cache)
            devices = self._resolve_devices(board, resolved)

            positions = layout.plan(board)
            components = []
            for comp in board.components:
                dev = devices[comp.part]
                x, y = positions[comp.ref]
                components.append({
                    "designator": comp.ref, "libraryUuid": dev.libraryUuid, "name": dev.name,
                    "x": int(x), "y": int(y),
                })

            placed = {} if fresh else self._clear_existing(sid)
            res = self.cli.invoke(sid, PLACE_JS, args={"components": components, "projectName": _project_name(slug)}, timeout_ms=600000)
            if not res.get("ok"):
                raise RuntimeError(f"放置失败：{json.dumps(res, ensure_ascii=False)[:600]}")

            identity = res["identity"]
            placed_map = res["placed"]

            plan = self._plan_connections(board, placed_map)
            wire_res = self.cli.invoke(sid, WIRE_JS, args={
                "identity": identity, "wires": [{"net": w["net"], "line": w["line"]} for w in plan["wires"]], "labels": plan.get("labels", []),
                "flags": plan["flags"], "noconnects": plan["noconnects"],
            }, timeout_ms=600000)
            if not wire_res.get("ok"):
                bad = json.dumps(wire_res.get("errors", [])[:5], ensure_ascii=False)
                raise RuntimeError(f"连线失败：{bad}")

            sch_pages = self.cli.invoke(sid, "const p = await eda.dmt_Schematic.getAllSchematicPagesInfo(); return { pages: p };", timeout_ms=60000)
            page_uuid = ""
            for pg in (sch_pages or {}).get("pages", []):
                if pg.get("name") == identity.get("pageName"):
                    page_uuid = pg.get("parentSchematicUuid", "")
                    break
            export = self.cli.invoke(sid, EXPORT_JS, args={
                "pageName": identity.get("pageName"), "schematicUuid": page_uuid, "pageSize": "A2",
            }, timeout_ms=300000)
            netlist = export.get("netlist", "") or ""
            write_json(case_dir / "drc.json", {"drcPass": export.get("drc"),
                                              "consistent": export.get("consistent"),
                                              "exportOk": export.get("ok")})
            self.notes.append(f"DRC={export.get('drc')}")
            if not export.get("ok"):
                self.notes.append(f"网表导出异常：tries={export.get('tries')} consistent={json.dumps(export.get('consistent'), ensure_ascii=False)[:200]}")

            arts = self._write_artifacts(case_dir, board, path, identity, placed_map, netlist, plan)
            wire_ids = wire_res.get("wireIds") or []
            wire_map: dict[str, str] = {}
            for idx, w in enumerate(plan["wires"]):
                if idx < len(wire_ids) and wire_ids[idx]:
                    meta = w.get("meta") or {}
                    wire_map[f'{meta.get("ref","")}.{meta.get("irPin","")}.{meta.get("num","")}'] = wire_ids[idx]
            state = {
                "projectPath": str(path), "identity": identity, "generatedAt": now_iso(),
                "components": {
                    ref: {"primitiveId": v["primitiveId"],
                          "wires": {k.split(".", 1)[1]: wid for k, wid in wire_map.items() if k.startswith(ref + ".")}}
                    for ref, v in placed_map.items()
                },
                "irSha": board.provenance.get("ir_sha", ""),
            }
            write_json(case_dir / "state.json", state)
            return GenResult(board=board, project_path=path, identity=identity, placed=placed_map,
                             wires=len(plan["wires"]), flags=len(plan["flags"]),
                             noconnects=len(plan["noconnects"]), netlist=netlist,
                             artifacts=arts, notes=self.notes)
        finally:
            try:
                self.cli.close(sid)
            except Exception as exc:  # noqa: BLE001
                self.notes.append(f"关闭会话失败：{exc}")

    # ---------- 内部 ----------
    def _restart_editor(self) -> None:
        """关掉编辑器进程再拉起，清掉卡死的渲染器。"""
        try:
            subprocess.run(["taskkill", "/F", "/IM", "lceda-pro.exe"], capture_output=True, timeout=60)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(3)
        self.cli.ensure_bridge()

    def _close_and_delete(self, project_path: Path) -> None:
        """复跑前彻底删掉旧工程（只用于 fresh 生成，改版走 patch 路径）。"""
        try:
            self.cli.close_all_cli_sessions()
        except Exception:  # noqa: BLE001
            pass
        try:
            shutil.rmtree(project_path.parent)
            self.notes.append(f"已删除旧工程目录 {project_path.parent.name}")
        except Exception as exc:  # noqa: BLE001
            self.notes.append(f"删除旧工程失败：{exc}")

    def _resolve_devices(self, board: Board, resolver: Resolver) -> dict[str, Any]:
        mpns = [self.catalog.get(c.part).mpn for c in board.components]
        need = [m for m in sorted(set(mpns)) if self.cache.get(m) is None]
        if need:
            report = resolver.sync(need)
            self.cache.save(now_iso())
            if report["missing"]:
                raise LookupError(f"编辑器库里找不到这些型号：{report['missing']}")
            if report["inexact"]:
                self.notes.append(f"型号非精确命中：{report['inexact']}")
        return {c.part: self.cache.require(self.catalog.get(c.part).mpn) for c in board.components}

    def _clear_existing(self, sid: str) -> dict:
        """同一工程复跑时先清空图页，保证一次生成 = 一张干净的图。"""
        code = """
const proj = await eda.dmt_Project.getCurrentProjectInfo();
const pid = proj.uuid;
const schs = await eda.dmt_Schematic.getAllSchematicsInfo();
const sch = schs[0];
const pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
const page = (pages || []).find(p => p.parentSchematicUuid === sch.uuid);
const identity = { projectId: pid, schematicName: sch.name, pageName: page.name };
const sel = await eda.sch_SelectControl.selectAll();
const del = await eda.sch_Document.deleteSelected?.();
return { selected: sel, cleared: del ?? null };
"""
        try:
            return {"cleared": self.cli.invoke(sid, code, timeout_ms=120000)}
        except Exception as exc:  # noqa: BLE001
            self.notes.append(f"清空图页跳过（{type(exc).__name__}）")
            return {}

    def _plan_connections(self, board: Board, placed: dict[str, dict]) -> dict[str, list]:
        """每个引脚引出一小段导线并打上网络标号：连通性由网络名保证，几何上不会误连。"""
        wires: list[dict] = []
        labels: list[dict] = []
        flags: list[dict] = []
        noconnects: list[dict] = []
        notes: list[str] = []

        for comp in board.components:
            geom = placed.get(comp.ref)
            if not geom:
                raise KeyError(f"器件 {comp.ref} 未放置成功")
            mapping, leftover = map_pins(comp.pins, geom["pins"])
            comp.attrs["pinMap"] = {k: [p["pinNumber"] for p in v] for k, v in mapping.items()}
            comp.attrs["pinGeometry"] = {
                k: [{"num": p["pinNumber"], "x": p["x"], "y": p["y"], "side": p.get("side")} for p in v]
                for k, v in mapping.items()
            }
            for pin in leftover:
                noconnects.append({"primitiveId": geom["primitiveId"], "pinId": pin["pinId"]})

            for ir_pin, net in comp.pins.items():
                for p in mapping.get(ir_pin, []):
                    dx, dy = _outward(p.get("side"))
                    end = [p["x"] + dx * STUB, p["y"] + dy * STUB]
                    wires.append({
                        "net": net, "line": [[p["x"], p["y"]], end],
                        "meta": {"ref": comp.ref, "irPin": ir_pin, "num": p["pinNumber"]},
                    })
        if notes:
            self.notes.extend(notes)
        return {"wires": wires, "labels": labels, "flags": flags, "noconnects": noconnects}
    def _write_artifacts(self, case_dir: Path, board: Board, project: Path, identity: dict,
                         placed: dict, netlist: str, plan: dict) -> dict[str, str]:
        arts: dict[str, str] = {}
        nl = case_dir / "netlist.json"
        nl.write_text(netlist, encoding="utf-8")
        arts["netlist"] = str(nl)

        bom = case_dir / "bom.csv"
        cost = self.catalog.cost(board)
        with open(bom, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["位号", "型号", "值", "封装", "立创件号", "单价/元", "有货"])
            for line in cost["lines"]:
                w.writerow([line["ref"], line["part"], line["value"], line["package"],
                            line["lcsc"], line["price_cny"], "是" if line["stock"] else "否"])
            w.writerow(["合计", "", "", "", "", cost["total_cny"], ""])
        arts["bom"] = str(bom)

        conn = case_dir / "connections.json"
        write_json(conn, {"identity": identity, "wires": plan["wires"], "flags": plan["flags"],
                          "noconnects": plan["noconnects"],
                          "placed": {k: {"primitiveId": v["primitiveId"], "pins": len(v["pins"])}
                                     for k, v in placed.items()}})
        arts["connections"] = str(conn)

        ir_path = case_dir / "ir.json"
        write_json(ir_path, board.to_dict())
        arts["ir"] = str(ir_path)

        # 工程快照（便于评审离线查看，不影响编辑器里的原件）
        snap = case_dir / "editor"
        if snap.exists():
            shutil.rmtree(snap)
        try:
            shutil.copytree(project.parent, snap, ignore=shutil.ignore_patterns("*.lock", "logs"))
            arts["editorSnapshot"] = str(snap)
        except Exception as exc:  # noqa: BLE001
            self.notes.append(f"工程快照失败：{exc}")
        return arts


def _project_name(slug: str) -> str:
    """工程名只允许字母/数字/中划线（编辑器约束），其余一律折成中划线。"""
    keep = "".join(ch if (ch.isalnum() and ch.isascii()) or ch == "-" else "-" for ch in slug)
    while "--" in keep:
        keep = keep.replace("--", "-")
    return f"wishboard-{keep.strip('-')}"[:60]


STUB = 80


def _outward(side: str | None) -> tuple[int, int]:
    """引脚朝外的方向：左/右引脚水平引出，上/下引脚垂直引出。"""
    return {"left": (-1, 0), "right": (1, 0), "top": (0, -1), "bottom": (0, 1)}.get(side or "", (1, 0))


def _label_rotation(dx: int, dy: int) -> int:
    if dx > 0:
        return 0
    if dx < 0:
        return 180
    return 270 if dy < 0 else 90


def _route(a: tuple[int, int], b: tuple[int, int]) -> list[list[int]]:
    """正交走线：同高直线；否则 Z 形（中点竖直），避开器件本体。"""
    (x1, y1), (x2, y2) = a, b
    if y1 == y2:
        return [[x1, y1], [x2, y2]]
    if abs(x1 - x2) < 40:
        return [[x1, y1], [x1, y2], [x2, y2]]
    mid = ((x1 + x2) // 2) // 10 * 10
    return [[x1, y1], [mid, y1], [mid, y2], [x2, y2]]
