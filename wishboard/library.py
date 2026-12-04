"""库器件解析：MPN → 编辑器内置库中的可放置器件 + 真实引脚。

两个职责：
1. 解析：用 `lib_Device.search` 按型号命中器件，缓存 libraryUuid/name/封装/LCSC 到
   catalog/library.cache.json，保证离线可复现、且型号可核对。
2. 引脚映射：把 IR 里的语义引脚名（VCC/GND/OUT/CTRL/THR/A/K/P1/P2…）映射到库器件
   的真实引脚（可能一对多，例如 USB-C 的两个 VBUS、四个 EP）。映射不上一律报错，
   绝不静默丢弃连接。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .eda_cli import EdaCli

CACHE_VERSION = 1

# IR 引脚名 → 库引脚名同义词（按优先级排列）
SYNONYMS: dict[str, list[str]] = {
    "GND": ["GND", "VSS", "GND2"],
    "VCC": ["VCC", "VDD", "V+"],
    "CTRL": ["CONT", "CTRL"],
    "THR": ["THRES", "THR"],
    "DIS": ["DISCH", "DIS"],
    "RESET": ["RESET", "RST"],
    "OUT": ["OUT", "Q", "DO"],
    "A": ["A", "ANODE", "+"],
    "K": ["K", "CATHODE", "-"],
    "EP": ["EP", "EPAD", "PAD"],
    # TP4056 部分替代料把第 1 脚（原 TEMP）标为 NC：引脚功能上等价于悬空/接地，按同义词处理
    "TEMP": ["TEMP", "NC"],
}


def _norm(s: str) -> str:
    return "".join(ch for ch in str(s).upper() if ch.isalnum())


@dataclass
class Device:
    mpn: str
    name: str
    libraryUuid: str
    footprint: str = ""
    lcsc: str = ""
    supplier: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "mpn": self.mpn, "name": self.name, "libraryUuid": self.libraryUuid,
            "footprint": self.footprint, "lcsc": self.lcsc, "supplier": self.supplier,
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Device":
        return Device(**{k: d.get(k, "") for k in ("mpn", "name", "libraryUuid", "footprint", "lcsc", "supplier")})


@dataclass
class LibraryCache:
    path: Path
    library_uuid: str = ""
    devices: dict[str, Device] = field(default_factory=dict)
    updated_at: str = ""

    @staticmethod
    def load(path: str | Path) -> "LibraryCache":
        p = Path(path)
        if not p.exists():
            return LibraryCache(path=p)
        data = json.loads(p.read_text(encoding="utf-8"))
        return LibraryCache(
            path=p,
            library_uuid=data.get("libraryUuid", ""),
            devices={k: Device.from_dict(v) for k, v in data.get("devices", {}).items()},
            updated_at=data.get("updatedAt", ""),
        )

    def save(self, updated_at: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": CACHE_VERSION,
            "libraryUuid": self.library_uuid,
            "updatedAt": updated_at,
            "devices": {k: v.to_dict() for k, v in sorted(self.devices.items())},
        }
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def get(self, mpn: str) -> Device | None:
        return self.devices.get(mpn)

    def require(self, mpn: str) -> Device:
        dev = self.devices.get(mpn)
        if dev is None:
            raise LookupError(f"库缓存里没有 {mpn}，先运行 wishboard library sync")
        return dev


class Resolver:
    """在线解析（需要编辑器会话）+ 落盘缓存。"""

    def __init__(self, cli: EdaCli, session_id: str, cache: LibraryCache):
        self.cli = cli
        self.session = session_id
        self.cache = cache

    def sync(self, mpns: list[str]) -> dict[str, Any]:
        mpns = sorted(set(mpns))
        code = """
const args = __CLI__.args;
const lib = await eda.lib_LibrariesList.getSystemLibraryUuid();
const out = { lib, devices: [], errors: [] };
const searchWithRetry = async (mpn) => {
  let last = null;
  for (let i = 0; i < 12; i++) {
    try { return await eda.lib_Device.search(mpn, lib, [], undefined, 8, 1); }
    catch (e) { last = e; await new Promise(r => setTimeout(r, 1200)); }
  }
  throw last;
};
for (const mpn of args.mpns) {
  let found = [];
  try { found = await searchWithRetry(mpn); }
  catch (e) { found = []; out.errors.push({ mpn, message: String((e && e.message) || e) }); }
  const exact = (found || []).find(d => d.name === mpn) || (found || [])[0] || null;
  out.devices.push({ mpn, hit: exact ? {
      name: exact.name, libraryUuid: exact.libraryUuid,
      footprint: exact.footprintName, lcsc: exact.supplierId, supplier: exact.supplier,
      exact: exact.name === mpn, hasSymbol: !!exact.symbolUuid,
  } : null });
}
return out;
"""
        val = self.cli.invoke(self.session, code, args={"mpns": mpns}, timeout_ms=300000)
        self.cache.library_uuid = val.get("lib", "")
        missing = []
        inexact = []
        for row in val.get("devices", []):
            hit = row.get("hit")
            if not hit:
                missing.append(row["mpn"])
                continue
            if not hit.get("exact"):
                inexact.append({"mpn": row["mpn"], "matched": hit["name"]})
            self.cache.devices[row["mpn"]] = Device(
                mpn=row["mpn"], name=hit["name"], libraryUuid=hit["libraryUuid"],
                footprint=hit.get("footprint", ""), lcsc=hit.get("lcsc", ""),
                supplier=hit.get("supplier", ""),
            )
        return {"missing": missing, "inexact": inexact, "libraryUuid": self.cache.library_uuid}

    def require(self, mpn: str) -> Device:
        dev = self.cache.get(mpn)
        if dev is None:
            raise LookupError(f"库缓存里没有 {mpn}，先运行 wishboard library sync")
        return dev


# ---------------- 引脚映射 ----------------
def map_pins(ir_pins: dict[str, str], lib_pins: list[dict]) -> tuple[dict[str, list[dict]], list[dict]]:
    """返回 ({IR 引脚: [库引脚...]}, 未使用的库引脚列表)。"""
    remaining = {_norm(p.get("pinName", "")) + "|" + _norm(p.get("pinNumber", "")): p for p in lib_pins}
    used: dict[str, list[dict]] = {}
    unmatched: list[str] = []

    for ir_name in sorted(ir_pins):
        target = _norm(ir_name)
        candidates: list[dict] = []

        # 1) 精确同名（可能多个，例如 USB-C 的两个 VBUS）
        for key, p in list(remaining.items()):
            if _norm(p.get("pinName", "")) == target:
                candidates.append(p)
        # 2) 同义词
        if not candidates:
            for syn in SYNONYMS.get(ir_name.upper(), []):
                sn = _norm(syn)
                for key, p in list(remaining.items()):
                    if _norm(p.get("pinName", "")) == sn:
                        candidates.append(p)
                if candidates:
                    break
        # 3) P1/P2/1/2 这类数字引脚 → 按 pinNumber 匹配
        if not candidates:
            digits = "".join(ch for ch in ir_name if ch.isdigit())
            if digits:
                for key, p in list(remaining.items()):
                    if _norm(p.get("pinNumber", "")) == digits:
                        candidates.append(p)
        if not candidates:
            unmatched.append(ir_name)
            continue
        for p in candidates:
            remaining.pop(_norm(p.get("pinName", "")) + "|" + _norm(p.get("pinNumber", "")), None)
        used[ir_name] = candidates

    if unmatched:
        raise ValueError(f"引脚映射失败：{unmatched}；库引脚={[p.get('pinNumber') + ':' + str(p.get('pinName')) for p in lib_pins]}")
    return used, list(remaining.values())
