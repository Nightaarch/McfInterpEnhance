# -*- coding: utf-8 -*-
"""稀疏 3D 方块世界模型（适配 Minecraft 26.3 方块集与实体 NBT / 多轴切片视图）。"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
import math
import re
from typing import Any

from . import nbtpath
from .snbt import snbt

MAX_FILL_VOLUME = 262_144

_BLOCK_SPEC_RE = re.compile(r'^([a-z0-9_.:-]+?)(?:\[([^\]]*)\])?(\{.*\})?$')

# (字符, Rich 前景色, 简短图例)
_BLOCK_PALETTE: dict[str, tuple[str, str, str]] = {
    'minecraft:air': ('·', 'grey35', 'air'),
    'minecraft:cave_air': ('·', 'grey35', 'cave_air'),
    'minecraft:void_air': ('·', 'grey35', 'void_air'),
    'minecraft:stone': ('#', 'grey70', 'stone'),
    'minecraft:cobblestone': ('%', 'grey58', 'cobble'),
    'minecraft:smooth_stone': ('=', 'grey74', 'smooth_stone'),
    'minecraft:stone_bricks': ('H', 'grey66', 'stone_bricks'),
    'minecraft:deepslate': ('#', 'grey42', 'deepslate'),
    'minecraft:dirt': ('d', 'dark_orange3', 'dirt'),
    'minecraft:grass_block': ('g', 'green3', 'grass'),
    'minecraft:sand': ('s', 'khaki1', 'sand'),
    'minecraft:oak_log': ('O', 'orange4', 'oak_log'),
    'minecraft:oak_planks': ('=', 'tan', 'oak_planks'),
    'minecraft:poplar_log': ('P', 'wheat4', 'poplar_log'),
    'minecraft:poplar_planks': ('p', 'light_goldenrod2', 'poplar_planks'),
    'minecraft:poplar_leaves': ('♣', 'green', 'poplar_leaves'),
    'minecraft:red_poplar_leaves': ('♣', 'red3', 'red_leaves'),
    'minecraft:orange_poplar_leaves': ('♣', 'dark_orange', 'orange_leaves'),
    'minecraft:yellow_poplar_leaves': ('♣', 'gold1', 'yellow_leaves'),
    'minecraft:oak_leaves': ('♣', 'chartreuse3', 'oak_leaves'),
    'minecraft:glass': ('□', 'cyan1', 'glass'),
    'minecraft:glass_pane': ('┆', 'light_cyan1', 'pane'),
    'minecraft:water': ('~', 'dodger_blue2', 'water'),
    'minecraft:lava': ('~', 'orangered1', 'lava'),
    'minecraft:lectern': ('L', 'gold3', 'lectern'),
    'minecraft:oak_sign': ('T', 'yellow3', 'sign'),
    'minecraft:chest': ('C', 'orange3', 'chest'),
    'minecraft:redstone_block': ('R', 'red1', 'redstone'),
    'minecraft:redstone_lamp': ('*', 'bright_yellow', 'lamp'),
    'minecraft:torch': ('i', 'yellow1', 'torch'),
    'minecraft:straw_bed': ('B', 'wheat1', 'straw_bed'),
    'minecraft:diamond_block': ('◆', 'cyan1', 'diamond_blk'),
    'minecraft:gold_block': ('◆', 'gold1', 'gold_blk'),
    'minecraft:iron_block': ('■', 'white', 'iron_blk'),
}

_COLOR_PREFIXES: dict[str, str] = {
    'white': 'white',
    'light_gray': 'grey74',
    'gray': 'grey50',
    'black': 'grey23',
    'brown': 'orange4',
    'red': 'red1',
    'orange': 'dark_orange',
    'yellow': 'yellow1',
    'lime': 'green1',
    'green': 'green3',
    'cyan': 'cyan3',
    'light_blue': 'sky_blue1',
    'blue': 'blue1',
    'purple': 'purple3',
    'magenta': 'magenta2',
    'pink': 'hot_pink',
}


def normalize_block_id(name: str) -> str:
    return name if ':' in name else f'minecraft:{name}'


def parse_block_spec(spec: str) -> 'BlockState':
    s = spec.strip()
    m = _BLOCK_SPEC_RE.fullmatch(s)
    if not m:
        return BlockState(block_id=normalize_block_id(s))
    bid = normalize_block_id(m.group(1))
    props: dict[str, str] = {}
    if m.group(2):
        for item in m.group(2).split(','):
            if '=' in item:
                k, v = item.split('=', 1)
                props[k.strip()] = v.strip()
    nbt: dict[str, Any] = {}
    if m.group(3):
        parsed = snbt(m.group(3))
        if isinstance(parsed, dict):
            nbt = parsed
    return BlockState(block_id=bid, props=props, nbt=nbt)


def parse_coord(tok: str, base: float) -> int:
    s = tok.strip()
    if s.startswith('~'):
        off = float(s[1:]) if len(s) > 1 else 0.0
        return math.floor(base + off)
    if s.startswith('^'):
        off = float(s[1:]) if len(s) > 1 else 0.0
        return math.floor(base + off)
    return math.floor(float(s))


def block_visual(block_id: str, props: dict[str, str] | None = None) -> tuple[str, str, str]:
    bid = normalize_block_id(block_id)
    if bid in _BLOCK_PALETTE:
        glyph, color, label = _BLOCK_PALETTE[bid]
        if bid == 'minecraft:redstone_lamp' and props and props.get('lit') == 'true':
            return '☼', 'bright_yellow bold', 'lamp(lit)'
        return glyph, color, label

    short = bid.split(':', 1)[1]
    fg = 'white'
    for cname, rcol in _COLOR_PREFIXES.items():
        if short.startswith(cname + '_'):
            fg = rcol
            break
    if short.endswith('_stairs'):
        return '◢', fg, short
    if short.endswith('_slab'):
        return '▄', fg, short
    if short.endswith('_cushion'):
        return '▫', fg, short
    if short.endswith('_wool'):
        return '▓', fg, short
    if short.endswith('_concrete'):
        return '█', fg, short
    if short.endswith('_door'):
        return '▯', 'orange3', short
    if 'leaves' in short:
        return '♣', 'green3', short
    if 'log' in short or 'wood' in short:
        return 'O', 'orange4', short
    if 'planks' in short:
        return '=', 'tan', short
    return short[0].upper() if short else '?', fg, short


@dataclass
class BlockState:
    block_id: str
    props: dict[str, str] = field(default_factory=dict)
    nbt: dict[str, Any] = field(default_factory=dict)

    def is_air(self) -> bool:
        return self.block_id in ('minecraft:air', 'minecraft:cave_air', 'minecraft:void_air')

    def matches(self, target: 'BlockState') -> bool:
        if self.block_id != target.block_id:
            return False
        for k, v in target.props.items():
            if self.props.get(k) != v:
                return False
        if target.nbt:
            return _dict_match(self.nbt, target.nbt)
        return True

    def copy(self) -> 'BlockState':
        return BlockState(
            block_id=self.block_id,
            props=dict(self.props),
            nbt=copy.deepcopy(self.nbt),
        )


def _dict_match(actual: Any, pat: Any) -> bool:
    if isinstance(pat, dict):
        return isinstance(actual, dict) and all(k in actual and _dict_match(actual[k], v) for k, v in pat.items())
    return actual == pat


class BlockWorld:
    """稀疏三维方块世界，支持 setblock / fill / clone、方块实体 NBT 与切片查询。"""

    def __init__(self) -> None:
        self.blocks: dict[tuple[int, int, int], BlockState] = {}

    def clear(self) -> None:
        self.blocks.clear()

    def get_block(self, x: int, y: int, z: int) -> BlockState | None:
        return self.blocks.get((x, y, z))

    def setblock(self, x: int, y: int, z: int, spec: str | BlockState, mode: str = 'replace') -> int:
        state = parse_block_spec(spec) if isinstance(spec, str) else spec.copy()
        pos = (x, y, z)
        cur = self.blocks.get(pos)
        if mode == 'keep' and cur is not None and not cur.is_air():
            return 0
        if state.is_air():
            if cur is None:
                return 0
            del self.blocks[pos]
            return 1
        if cur is not None and cur.block_id == state.block_id and cur.props == state.props and cur.nbt == state.nbt:
            return 0
        self.blocks[pos] = state
        return 1

    def fill(
        self,
        x1: int,
        y1: int,
        z1: int,
        x2: int,
        y2: int,
        z2: int,
        spec: str | BlockState,
        mode: str = 'replace',
        filter_spec: str | None = None,
    ) -> int:
        lo_x, hi_x = min(x1, x2), max(x1, x2)
        lo_y, hi_y = min(y1, y2), max(y1, y2)
        lo_z, hi_z = min(z1, z2), max(z1, z2)
        vol = (hi_x - lo_x + 1) * (hi_y - lo_y + 1) * (hi_z - lo_z + 1)
        if vol > MAX_FILL_VOLUME:
            raise ValueError(f'Fill volume {vol} exceeds limit {MAX_FILL_VOLUME}')

        template = parse_block_spec(spec) if isinstance(spec, str) else spec
        flt = parse_block_spec(filter_spec) if filter_spec else None
        air_state = BlockState('minecraft:air')
        changed = 0

        for x in range(lo_x, hi_x + 1):
            for y in range(lo_y, hi_y + 1):
                for z in range(lo_z, hi_z + 1):
                    is_shell = x in (lo_x, hi_x) or y in (lo_y, hi_y) or z in (lo_z, hi_z)
                    if mode == 'outline' and not is_shell:
                        continue
                    if mode == 'hollow' and not is_shell:
                        changed += self.setblock(x, y, z, air_state, 'replace')
                        continue
                    if flt is not None:
                        cur = self.blocks.get((x, y, z)) or air_state
                        if not cur.matches(flt):
                            continue
                    place_mode = 'keep' if mode == 'keep' else 'replace'
                    changed += self.setblock(x, y, z, template, place_mode)
        return changed

    def clone(
        self,
        x1: int,
        y1: int,
        z1: int,
        x2: int,
        y2: int,
        z2: int,
        dx: int,
        dy: int,
        dz: int,
        mode: str = 'replace',
        filter_spec: str | None = None,
    ) -> int:
        lo_x, hi_x = min(x1, x2), max(x1, x2)
        lo_y, hi_y = min(y1, y2), max(y1, y2)
        lo_z, hi_z = min(z1, z2), max(z1, z2)
        vol = (hi_x - lo_x + 1) * (hi_y - lo_y + 1) * (hi_z - lo_z + 1)
        if vol > MAX_FILL_VOLUME:
            raise ValueError(f'Clone volume {vol} exceeds limit {MAX_FILL_VOLUME}')

        flt = parse_block_spec(filter_spec) if filter_spec else None
        snapshot: list[tuple[int, int, int, BlockState | None]] = []
        for x in range(lo_x, hi_x + 1):
            for y in range(lo_y, hi_y + 1):
                for z in range(lo_z, hi_z + 1):
                    src = self.blocks.get((x, y, z))
                    if mode == 'masked' and (src is None or src.is_air()):
                        continue
                    if flt is not None and (src is None or not src.matches(flt)):
                        continue
                    snapshot.append((x - lo_x, y - lo_y, z - lo_z, src.copy() if src else None))

        changed = 0
        for ox, oy, oz, state in snapshot:
            if state is None:
                changed += self.setblock(dx + ox, dy + oy, dz + oz, 'minecraft:air', 'replace')
            else:
                changed += self.setblock(dx + ox, dy + oy, dz + oz, state, 'replace')
        return changed

    def match_block(self, x: int, y: int, z: int, spec: str) -> bool:
        target = parse_block_spec(spec)
        cur = self.blocks.get((x, y, z)) or BlockState('minecraft:air')
        return cur.matches(target)

    def get_nbt(self, x: int, y: int, z: int, path: str | None = None) -> Any:
        st = self.blocks.get((x, y, z))
        if st is None:
            raise nbtpath.Missing()
        if not path:
            return st.nbt
        return nbtpath.get(st.nbt, path)

    def merge_nbt(self, x: int, y: int, z: int, comp: dict[str, Any]) -> int:
        st = self.blocks.get((x, y, z))
        if st is None:
            return 0
        return nbtpath.mergev(st.nbt, '', comp)

    def bounding_box(self) -> tuple[int, int, int, int, int, int] | None:
        if not self.blocks:
            return None
        xs = [p[0] for p in self.blocks]
        ys = [p[1] for p in self.blocks]
        zs = [p[2] for p in self.blocks]
        return min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)

    def populated_chunks(self) -> list[tuple[int, int]]:
        return sorted({(x // 16, z // 16) for x, _, z in self.blocks})

    def populated_slices(self, axis: str) -> list[int]:
        idx = {'XZ': 1, 'XY': 2, 'ZY': 0}[axis]
        return sorted({p[idx] for p in self.blocks})

    def slice_bounds(self, axis: str, slice_coord: int) -> tuple[int, int, int, int] | None:
        """返回指定切片平面内有方块的 (u_min, u_max, v_min, v_max)。"""
        pts = []
        for x, y, z in self.blocks:
            if axis == 'XZ' and y == slice_coord:
                pts.append((x, z))
            elif axis == 'XY' and z == slice_coord:
                pts.append((x, y))
            elif axis == 'ZY' and x == slice_coord:
                pts.append((z, y))
        if not pts:
            return None
        us = [p[0] for p in pts]
        vs = [p[1] for p in pts]
        return min(us), max(us), min(vs), max(vs)

    def slice_grid(
        self,
        axis: str,
        slice_coord: int,
        u0: int,
        u1: int,
        v0: int,
        v1: int,
    ) -> list[list[BlockState | None]]:
        rows: list[list[BlockState | None]] = []
        for v in range(v0, v1 + 1):
            row: list[BlockState | None] = []
            for u in range(u0, u1 + 1):
                if axis == 'XZ':
                    pos = (u, slice_coord, v)
                elif axis == 'XY':
                    pos = (u, v, slice_coord)
                else:
                    pos = (slice_coord, v, u)
                row.append(self.blocks.get(pos))
            rows.append(row)
        return rows
