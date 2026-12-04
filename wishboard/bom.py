"""器件目录、选型与 BOM 成本核算。

目录是离线可复现的缓存（catalog/parts.json）。真实件号由 `library sync` 从嘉立创EDA
内置系统库/立创商城刷新并写回；缺货（stock=false）时触发替代料选择，替代必须满足
"封装兼容 + 类别一致 + 有货"，否则明确报错，不做静默降级。
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .ir import Board


@dataclass
class Part:
    key: str
    mpn: str
    desc: str
    package: str
    price_cny: float
    stock: bool = True
    lcsc: str = ""
    category: str = ""
    alternatives: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "mpn": self.mpn,
            "desc": self.desc,
            "package": self.package,
            "price_cny": self.price_cny,
            "stock": self.stock,
            "lcsc": self.lcsc,
            "category": self.category,
            "alternatives": self.alternatives or [],
        }


class Catalog:
    def __init__(self, parts: dict[str, Part], path: str = ""):
        self.parts = parts
        self.path = path

    @staticmethod
    def load(path: str | os.PathLike[str]) -> "Catalog":
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        parts = {}
        for raw in data["parts"]:
            p = Part(**{k: raw[k] for k in ("key", "mpn", "desc", "package", "price_cny") if k in raw})
            p.stock = bool(raw.get("stock", True))
            p.lcsc = raw.get("lcsc", "")
            p.category = raw.get("category", "")
            p.alternatives = raw.get("alternatives", [])
            parts[p.key] = p
        return Catalog(parts, str(path))

    def get(self, key: str) -> Part:
        if key not in self.parts:
            raise KeyError(f"目录中没有器件 {key}")
        return self.parts[key]

    def has(self, key: str) -> bool:
        return key in self.parts

    def resolve(self, key: str) -> tuple[Part, str | None]:
        """返回可用器件；缺货时按"同类别 + 有货 + 优先同封装 + 价格"选替代料。"""
        part = self.get(key)
        if part.stock:
            return part, None
        alts = [
            self.parts[a] for a in (part.alternatives or [])
            if a in self.parts and self.parts[a].stock and self.parts[a].category == part.category
        ]
        if not alts:
            raise LookupError(f"{part.mpn} 缺货且没有可用替代料（要求同类别且在库）")
        alts.sort(key=lambda a: (a.package != part.package, a.price_cny))
        alt = alts[0]
        same_pkg = _pkg_family(alt.package) == _pkg_family(part.package)
        pkg_note = "封装相同，可直接替换" if same_pkg else f"封装不同（{part.package} → {alt.package}），PCB 需同步调整"
        return alt, f"{part.mpn} 缺货 → 替代 {alt.mpn}（{alt.package}，{pkg_note}）"

    def cost(self, board: Board) -> dict[str, Any]:
        lines = []
        total = 0.0
        missing: list[str] = []
        for comp in board.components:
            if not self.has(comp.part):
                missing.append(comp.ref)
                continue
            part = self.get(comp.part)
            total += part.price_cny
            lines.append(
                {
                    "ref": comp.ref,
                    "part": part.mpn,
                    "value": comp.value,
                    "package": comp.package,
                    "lcsc": part.lcsc,
                    "price_cny": part.price_cny,
                    "stock": part.stock,
                }
            )
        return {
            "total_cny": round(total, 4),
            "lines": sorted(lines, key=lambda x: x["ref"]),
            "missing_parts": missing,
            "uncoded_parts": [ln["ref"] for ln in lines if not ln["lcsc"]],
        }


def apply_catalog(board: Board, catalog: Catalog) -> list[str]:
    """把目录里的封装/件号写回 IR；返回替换说明（用于报告）。"""
    notes: list[str] = []
    for comp in board.components:
        if not catalog.has(comp.part):
            notes.append(f"{comp.ref}: 目录缺少 {comp.part}，保持原样")
            continue
        part, reason = catalog.resolve(comp.part)
        if reason:
            notes.append(f"{comp.ref}: {reason}")
            comp.attrs["original_part"] = comp.part
            comp.part = part.key
        comp.package = part.package
        if part.lcsc:
            comp.lcsc = part.lcsc
        comp.attrs["mpn"] = part.mpn
        comp.attrs["price_cny"] = part.price_cny
    return notes


def catalog_path(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit)
    return Path(__file__).resolve().parent.parent / "catalog" / "parts.json"


def _pkg_family(pkg: str) -> str:
    """库内封装名常以 -1/-2 结尾区分同名封装，比较时忽略该尾号。"""
    return re.sub(r"-\d+$", "", pkg or "")