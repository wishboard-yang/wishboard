"""原理图布局规划：只决定"每个器件放在哪个网格位置"，不决定画布几何细节。

坐标单位是编辑器的 10mil（1 英寸 = 100 单位）。一个 0603 电阻符号本体约 20×8、
连引脚约 40×10，因此网格取 320×170 既能放下器件与网络名，又不会把图拉得过大。

生成器采用"每个引脚引出一小段导线并带网络名"的工程写法：连通性由网络名保证，
几何上不会误连，图面也比跨越全图的走线干净得多。
"""
from __future__ import annotations

from dataclasses import dataclass

from .ir import Board

STEP_X = 300
STEP_Y = 150
ORIGIN_X = 500
ORIGIN_Y = 480
COLUMNS = 5

# 布局分组：连接器/开关靠前，主 IC 居中，无源器件随后，指示灯最后
_GROUP_ORDER = {
    "connector": 0,
    "switch": 1,
    "charger": 2,
    "timer": 2,
    "resistor": 3,
    "capacitor": 4,
    "led": 5,
}


@dataclass
class Slot:
    ref: str
    col: int
    row: int
    x: int
    y: int


def plan(board: Board, step_x: int = STEP_X, step_y: int = STEP_Y, cols: int = COLUMNS) -> dict[str, tuple[int, int]]:
    """按功能分组顺序，行优先铺进 cols 列的网格。"""
    ordered = sorted(
        board.components,
        key=lambda c: (_GROUP_ORDER.get(c.role, 2), _ref_sort_key(c.ref)),
    )
    positions: dict[str, tuple[int, int]] = {}
    for idx, comp in enumerate(ordered):
        row, col = divmod(idx, cols)
        # 原理图坐标系 y 向上，图框占据 y<0 区域，因此行号向下取负
        positions[comp.ref] = (ORIGIN_X + col * step_x, ORIGIN_Y - row * step_y)
    for comp in board.components:
        if comp.ref in positions:
            comp.pos = positions[comp.ref]
    return positions


def _ref_sort_key(ref: str) -> tuple[str, int]:
    prefix = "".join(ch for ch in ref if ch.isalpha())
    digits = "".join(ch for ch in ref if ch.isdigit())
    return (prefix, int(digits) if digits else 0)


def slots(board: Board) -> list[Slot]:
    out = []
    for ref, (x, y) in sorted(plan(board).items()):
        out.append(Slot(ref=ref, col=(x - ORIGIN_X) // STEP_X, row=(y - ORIGIN_Y) // STEP_Y, x=x, y=y))
    return out
