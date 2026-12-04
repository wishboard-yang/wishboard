"""PCB 环节：原理图变更导入 → 自动布局 → 自动布线 → 落盘统计。

说明：v4.1.123 的 PCB **源数据** API 仍是 alpha（无公开签名），因此这里走的是画布侧
`pcb_Document` 作业式接口（startAutoLayout / startAutoRouting + getAutoJobStatus 轮询），
这是该版本官方暴露的稳定入口。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .eda_cli import EdaCli
from .util import write_json

OPEN_PCB_JS = r"""
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
let proj = null;
for (let i = 0; i < 60; i++) { proj = await eda.dmt_Project.getCurrentProjectInfo(); if (proj) break; await sleep(500); }
if (!proj) throw new Error('没有当前工程');
let schs = [];
for (let i = 0; i < 60 && (!schs || !schs.length); i++) { schs = await eda.dmt_Schematic.getAllSchematicsInfo(); if (!schs || !schs.length) await sleep(500); }
if (!schs || !schs.length) throw new Error('工程内没有原理图');
let pcbs = [];
for (let i = 0; i < 40 && (!pcbs || !pcbs.length); i++) { pcbs = await eda.dmt_Pcb.getAllPcbsInfo(); if (!pcbs || !pcbs.length) await sleep(500); }
if (!pcbs || !pcbs.length) throw new Error('工程内没有 PCB');
const pcb = pcbs[0];
const tab = await eda.dmt_EditorControl.openDocument(pcb.uuid);
await eda.dmt_EditorControl.activateDocument(tab || pcb.uuid);
await eda.dmt_EditorControl.waitForDocumentReady(pcb.uuid, 60000);
const before = await eda.pcb_PrimitiveComponent.getAllPrimitiveId();
const imported = await eda.pcb_Document.importChanges(schs[0].uuid, true);
const after = await eda.pcb_PrimitiveComponent.getAllPrimitiveId();
const nets = await eda.pcb_Net.getAllNetsName();
return { projectId: proj.uuid, pcbUuid: pcb.uuid, pcbName: pcb.name,
         componentsBefore: (before || []).length, componentsAfter: (after || []).length,
         imported, nets: (nets || []).length };
"""

START_LAYOUT_JS = r"""
const job = await eda.pcb_Document.startAutoLayout();
return { jobId: (job && job.jobId) || String(job || '') };
"""

START_ROUTE_JS = r"""
const props = __CLI__.args.props || {};
const job = await eda.pcb_Document.startAutoRouting(props);
return { jobId: (job && job.jobId) || String(job || '') };
"""

POLL_JS = r"""
const st = await eda.pcb_Document.getAutoJobStatus(__CLI__.args.jobId);
return st || {};
"""

SAVE_STATS_JS = r"""
await eda.pcb_Document.save();
const comps = await eda.pcb_PrimitiveComponent.getAllPrimitiveId();
let lines = [];
try { lines = await eda.pcb_PrimitiveLine.getAllPrimitiveId(); } catch (e) { lines = null; }
let vias = [];
try { vias = await eda.pcb_PrimitiveVia.getAllPrimitiveId(); } catch (e) { vias = null; }
const ratlines = await eda.pcb_Document.getRatlines();
return { components: (comps || []).length,
         traces: lines === null ? null : (lines || []).length,
         vias: vias === null ? null : (vias || []).length,
         ratlines: ratlines === null ? null : (Array.isArray(ratlines) ? ratlines.length : null) };
"""


@dataclass
class PcbResult:
    opened: dict[str, Any] = field(default_factory=dict)
    layout: dict[str, Any] = field(default_factory=dict)
    routing: dict[str, Any] = field(default_factory=dict)
    stats: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"opened": self.opened, "layout": self.layout, "routing": self.routing,
                "stats": self.stats, "notes": self.notes}


def _poll(cli: EdaCli, sid: str, job_id: str, cap_s: int, label: str) -> dict:
    deadline = time.time() + cap_s
    last: dict = {}
    while time.time() < deadline:
        time.sleep(3)
        try:
            last = cli.invoke(sid, POLL_JS, args={"jobId": job_id}, timeout_ms=60000) or {}
        except Exception as exc:  # noqa: BLE001
            last = {"error": str(exc)[:200]}
        state = str(last.get("state", ""))
        if state.lower() in ("success", "succeeded", "finished", "done", "failed", "error", "cancelled"):
            break
    last["waitedFor"] = label
    return last


def build_pcb(cli: EdaCli, project_path: str, case_dir: Path, *, layout_cap_s: int = 240,
              routing_cap_s: int = 600, do_routing: bool = True) -> PcbResult:
    res = PcbResult()
    info = cli.open(project_path, headless=True)
    sid = str(info["sessionId"])
    try:
        res.opened = cli.invoke(sid, OPEN_PCB_JS, timeout_ms=300000) or {}
        res.notes.append(f"导入变更：{res.opened.get('imported')}，"
                         f"器件 {res.opened.get('componentsBefore')} → {res.opened.get('componentsAfter')}")

        job = cli.invoke(sid, START_LAYOUT_JS, timeout_ms=120000) or {}
        if job.get("jobId"):
            res.layout = _poll(cli, sid, job["jobId"], layout_cap_s, "layout")
        else:
            res.notes.append("自动布局未返回 jobId")

        if do_routing:
            try:
                rjob = cli.invoke(sid, START_ROUTE_JS, args={"props": {}}, timeout_ms=120000) or {}
            except Exception as exc:  # noqa: BLE001
                rjob = {"error": str(exc)[:300]}
            if rjob.get("jobId"):
                res.routing = _poll(cli, sid, rjob["jobId"], routing_cap_s, "routing")
            else:
                res.notes.append(f"自动布线未启动：{json.dumps(rjob, ensure_ascii=False)[:200]}")

        res.stats = cli.invoke(sid, SAVE_STATS_JS, timeout_ms=180000) or {}
        write_json(case_dir / "pcb.json", res.to_dict())
        return res
    finally:
        try:
            cli.close(sid)
        except Exception:  # noqa: BLE001
            pass
