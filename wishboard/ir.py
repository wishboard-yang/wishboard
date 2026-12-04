"""电路中立中间表示（IR）与结构校验。

IR 是所有生成 / 改版 / 复验动作的唯一真源：Agent 先把需求变成 IR，再把 IR 写进
嘉立创EDA；变更需求时先改 IR 并 diff，最后才回写工程。这样"做了什么改动"永远可核对。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

SCHEMA = "wishboard.ir/1"
REF_RE = re.compile(r"^[A-Z]{1,3}[0-9]{1,3}$")


@dataclass
class Issue:
    level: str  # ERROR | WARN | INFO
    code: str
    message: str
    where: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"level": self.level, "code": self.code, "message": self.message, "where": self.where}


@dataclass
class Net:
    name: str
    kind: str = "signal"  # power | ground | signal | bus | testpoint
    label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "label": self.label or self.name}


@dataclass
class Component:
    ref: str
    part: str
    value: str
    package: str
    pins: dict[str, str]
    role: str = ""
    lcsc: str = ""
    locked: bool = False
    pos: tuple[float, float] | None = None
    attrs: dict[str, Any] = field(default_factory=dict)

    def net_of(self, pin: str) -> str | None:
        return self.pins.get(pin)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "ref": self.ref,
            "role": self.role,
            "part": self.part,
            "value": self.value,
            "package": self.package,
            "lcsc": self.lcsc,
            "locked": self.locked,
            "pins": dict(sorted(self.pins.items())),
        }
        if self.attrs:
            d["attrs"] = dict(sorted(self.attrs.items()))
        return d

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Component":
        pos = d.get("pos")
        return Component(
            ref=d["ref"],
            part=d.get("part", ""),
            value=d.get("value", ""),
            package=d.get("package", ""),
            pins=dict(d.get("pins", {})),
            role=d.get("role", ""),
            lcsc=d.get("lcsc", ""),
            locked=bool(d.get("locked", False)),
            pos=tuple(pos) if pos else None,
            attrs=dict(d.get("attrs", {})),
        )


@dataclass
class Constraint:
    id: str
    kind: str
    value: Any
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = {"id": self.id, "kind": self.kind, "value": self.value}
        if self.note:
            d["note"] = self.note
        return d


@dataclass
class Board:
    slug: str
    title: str
    components: list[Component] = field(default_factory=list)
    nets: dict[str, Net] = field(default_factory=dict)
    constraints: list[Constraint] = field(default_factory=list)
    locks: list[str] = field(default_factory=list)
    rev: str = "A"
    provenance: dict[str, Any] = field(default_factory=dict)
    schema: str = SCHEMA

    # ---------- 组装 ----------
    def add_component(self, comp: Component) -> Component:
        if any(c.ref == comp.ref for c in self.components):
            raise ValueError(f"重复位号 {comp.ref}")
        self.components.append(comp)
        for net in comp.pins.values():
            self.ensure_net(net)
        return comp

    def ensure_net(self, name: str, kind: str = "signal") -> Net:
        if name not in self.nets:
            self.nets[name] = Net(name=name, kind=kind, label=name)
        return self.nets[name]

    def component(self, ref: str) -> Component:
        for c in self.components:
            if c.ref == ref:
                return c
        raise KeyError(f"没有位号 {ref}")

    def remove_component(self, ref: str) -> Component:
        for i, c in enumerate(self.components):
            if c.ref == ref:
                return self.components.pop(i)
        raise KeyError(f"没有位号 {ref}")

    def is_locked(self, ref: str) -> bool:
        return ref in self.locks or self.component(ref).locked

    def pins_on(self, net: str) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for c in self.components:
            for pin, n in c.pins.items():
                if n == net:
                    out.append((c.ref, pin))
        return sorted(out)

    # ---------- 序列化 ----------
    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "slug": self.slug,
            "title": self.title,
            "rev": self.rev,
            "nets": {k: v.to_dict() for k, v in sorted(self.nets.items())},
            "components": [c.to_dict() for c in self.components],
            "constraints": [c.to_dict() for c in self.constraints],
            "locks": sorted(self.locks),
            "provenance": self.provenance,
        }

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Board":
        b = Board(
            slug=d["slug"],
            title=d.get("title", d["slug"]),
            rev=d.get("rev", "A"),
            provenance=dict(d.get("provenance", {})),
            schema=d.get("schema", SCHEMA),
        )
        for name, net in d.get("nets", {}).items():
            b.nets[name] = Net(name=name, kind=net.get("kind", "signal"), label=net.get("label", ""))
        b.components = [Component.from_dict(c) for c in d.get("components", [])]
        b.constraints = [Constraint(**c) for c in d.get("constraints", [])]
        b.locks = list(d.get("locks", []))
        return b

    # ---------- 校验 ----------
    def validate(self) -> list[Issue]:
        issues: list[Issue] = []
        seen: set[str] = set()
        for c in self.components:
            if not REF_RE.match(c.ref):
                issues.append(Issue("ERROR", "REF_FORMAT", f"位号格式不合法：{c.ref}", c.ref))
            if c.ref in seen:
                issues.append(Issue("ERROR", "REF_DUP", f"位号重复：{c.ref}", c.ref))
            seen.add(c.ref)
            if not c.pins:
                issues.append(Issue("ERROR", "NO_PINS", f"{c.ref} 没有任何引脚连接", c.ref))
            for pin, net in c.pins.items():
                if net not in self.nets:
                    issues.append(Issue("ERROR", "NET_UNDECLARED", f"{c.ref}.{pin} 指向未声明网络 {net}", f"{c.ref}.{pin}"))
            if not c.package:
                issues.append(Issue("WARN", "NO_PACKAGE", f"{c.ref} 缺少封装，需选型补齐", c.ref))
            if not c.lcsc:
                issues.append(Issue("WARN", "NO_LCSC", f"{c.ref} 缺少立创件号，需选型补齐", c.ref))

        if "GND" not in self.nets:
            issues.append(Issue("ERROR", "NO_GND", "缺少 GND 网络", "nets"))
        if not any(n.kind == "power" for n in self.nets.values()):
            issues.append(Issue("ERROR", "NO_POWER", "缺少电源网络", "nets"))

        for name in self.nets:
            pins = self.pins_on(name)
            kind = self.nets[name].kind
            if len(pins) == 0:
                issues.append(Issue("ERROR", "NET_EMPTY", f"网络 {name} 没有连接任何引脚", name))
            elif len(pins) == 1 and kind != "testpoint":
                issues.append(Issue("WARN", "NET_SINGLE", f"网络 {name} 只有 1 个引脚（悬空）", name))

        ids: set[str] = set()
        for cst in self.constraints:
            if cst.id in ids:
                issues.append(Issue("ERROR", "CONSTRAINT_DUP", f"约束 id 重复：{cst.id}", cst.id))
            ids.add(cst.id)
        for lock in self.locks:
            if lock not in ids and lock not in seen:
                issues.append(Issue("ERROR", "LOCK_DANGLING", f"锁定项不存在：{lock}", lock))
        return issues

    def errors(self) -> list[Issue]:
        return [i for i in self.validate() if i.level == "ERROR"]

    # ---------- 统计 ----------
    def net_pin_count(self) -> dict[str, int]:
        return {name: len(self.pins_on(name)) for name in sorted(self.nets)}

    def summary(self) -> dict[str, Any]:
        return {
            "slug": self.slug,
            "rev": self.rev,
            "components": len(self.components),
            "nets": len(self.nets),
            "by_role": _count_by(self.components, lambda c: c.role or "misc"),
            "locks": sorted(self.locks),
        }


def _count_by(items: Iterable[Any], key) -> dict[str, int]:
    out: dict[str, int] = {}
    for it in items:
        k = key(it)
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


# ---------------- 结构 diff ----------------
def diff_board(old: Board, new: Board) -> dict[str, Any]:
    """只描述"结构上真正变了什么"，供改版报告与评审核对。"""
    old_c = {c.ref: c for c in old.components}
    new_c = {c.ref: c for c in new.components}

    added = sorted(set(new_c) - set(old_c))
    removed = sorted(set(old_c) - set(new_c))
    changed: list[dict[str, Any]] = []
    for ref in sorted(set(old_c) & set(new_c)):
        a, b = old_c[ref], new_c[ref]
        fields = {}
        for f in ("part", "value", "package", "lcsc", "locked"):
            if getattr(a, f) != getattr(b, f):
                fields[f] = {"old": getattr(a, f), "new": getattr(b, f)}
        pin_delta = {}
        for pin in sorted(set(a.pins) | set(b.pins)):
            if a.pins.get(pin) != b.pins.get(pin):
                pin_delta[pin] = {"old": a.pins.get(pin), "new": b.pins.get(pin)}
        if pin_delta:
            fields["pins"] = pin_delta
        if fields:
            changed.append({"ref": ref, "changes": fields})

    nets_added = sorted(set(new.nets) - set(old.nets))
    nets_removed = sorted(set(old.nets) - set(new.nets))
    nets_changed = []
    for name in sorted(set(old.nets) & set(new.nets)):
        before, after = old.pins_on(name), new.pins_on(name)
        if before != after:
            nets_changed.append(
                {
                    "net": name,
                    "added_pins": [f"{r}.{p}" for r, p in after if (r, p) not in before],
                    "removed_pins": [f"{r}.{p}" for r, p in before if (r, p) not in after],
                }
            )

    constraints_old = {c.id: c for c in old.constraints}
    constraints_new = {c.id: c for c in new.constraints}
    c_delta = {
        "added": sorted(set(constraints_new) - set(constraints_old)),
        "removed": sorted(set(constraints_old) - set(constraints_new)),
        "changed": sorted(
            i for i in set(constraints_old) & set(constraints_new) if constraints_old[i].value != constraints_new[i].value
        ),
    }

    return {
        "components_added": added,
        "components_removed": removed,
        "components_changed": changed,
        "nets_added": nets_added,
        "nets_removed": nets_removed,
        "nets_changed": nets_changed,
        "constraints": c_delta,
        "locks_added": sorted(set(new.locks) - set(old.locks)),
        "locks_removed": sorted(set(old.locks) - set(new.locks)),
        "is_empty": not (added or removed or changed or nets_added or nets_removed or nets_changed),
    }


def lock_violations(old: Board, new: Board, diff: dict[str, Any]) -> list[str]:
    """锁定项在改版后是否被改动。锁定 = 位号 + 型号 + 封装 + 引脚连接 不变。"""
    problems: list[str] = []

    for ref in sorted(set(old.locks)):
        if ref in diff["components_removed"]:
            problems.append(f"锁定器件 {ref} 被删除")
            continue
        entry = next((c for c in diff["components_changed"] if c["ref"] == ref), None)
        if entry:
            for f, delta in entry["changes"].items():
                problems.append(f"锁定器件 {ref} 的 {f} 被改动：{delta}")
        if old.is_locked(ref) and not new.is_locked(ref):
            problems.append(f"锁定器件 {ref} 的锁定标记被清除")

    old_c = {c.id: c for c in old.constraints if c.id in old.locks}
    new_c = {c.id: c for c in new.constraints}
    for cid, cst in old_c.items():
        if cid not in new_c:
            problems.append(f"锁定约束 {cid} 被删除")
        elif new_c[cid].value != cst.value:
            problems.append(f"锁定约束 {cid} 取值被改动：{cst.value} -> {new_c[cid].value}")
    return problems
