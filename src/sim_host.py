# -*- coding: utf-8 -*-
"""Minecraft 26.3 控制台模拟宿主（SimHost）与交互会话（ConsoleSession）。

把 McfInterp 核心 VM 连接到稀疏 3D 方块世界、定时调度器、聊天框文本组件、
`/compute`、`/posteffect`、`/dialog`、`execute if slots/block/predicate` 与记分板差异追踪。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
import math
import random
import re
from typing import Any
import zipfile

from .commands import split_top_spans
from .evaluator import Profiler
from .host import Host
from .loader import DatapackBundle, Instr, load_bundle
from .nbtpath import Missing
from .snbt import snbt, w32
from .text_component import ClickButton, RenderedMessage, TextSpan, render_text_component
from .validator import ValidationReport, validate_datapack
from .vm import Interpreter
from .world import BlockWorld, parse_coord, parse_structure_nbt

MAX_COMMANDS_PER_TICK = 65_536


@dataclass
class ConsoleEvent:
    kind: str  # 'chat' | 'info' | 'warn' | 'error' | 'title'
    text: str
    rendered: RenderedMessage | None = None


def _parse_selector_scores(sel: str) -> list[tuple[str, str]]:
    m = re.search(r'scores=\{([^}]*)\}', sel)
    if not m:
        return []
    out: list[tuple[str, str]] = []
    for item in m.group(1).split(','):
        if '=' in item:
            k, v = item.split('=', 1)
            out.append((k.strip(), v.strip()))
    return out


class SimHost(Host):
    def __init__(self, session: 'ConsoleSession') -> None:
        self.s = session
        self._struct_cache: dict[str, list[tuple[int, int, int, Any]]] = {}

    def get_pos(self) -> tuple[float, float, float]:
        return self.s.pos_stack[-1] if self.s.pos_stack else (0.0, 0.0, 0.0)

    def push_pos(self, x_tok: str, y_tok: str, z_tok: str) -> None:
        bx, by, bz = self.get_pos()
        nx = float(parse_coord(x_tok, bx)) if x_tok.startswith('~') else float(x_tok)
        ny = float(parse_coord(y_tok, by)) if y_tok.startswith('~') else float(y_tok)
        nz = float(parse_coord(z_tok, bz)) if z_tok.startswith('~') else float(z_tok)
        self.s.pos_stack.append((nx, ny, nz))

    def pop_pos(self) -> None:
        if len(self.s.pos_stack) > 1:
            self.s.pos_stack.pop()

    def schedule(self, fn_ref: str, ticks: int, mode: str = 'replace') -> int:
        due_tick = self.s.tick + max(1, ticks)
        if mode == 'replace':
            for q in self.s.scheduled.values():
                while fn_ref in q:
                    q.remove(fn_ref)
        q = self.s.scheduled.setdefault(due_tick, [])
        if fn_ref not in q:
            q.append(fn_ref)
        return 1

    def schedule_clear(self, fn_ref: str) -> int:
        count = 0
        for q in self.s.scheduled.values():
            while fn_ref in q:
                q.remove(fn_ref)
                count += 1
        return count

    def eval_selector(self, selector: str) -> bool:
        if selector.startswith('@e') and '[type=' not in selector and 'scores=' not in selector:
            return True
        if not selector.startswith(('@s', '@a', '@p', '@n')):
            return False
        for obj, rng in _parse_selector_scores(selector):
            v = self.s.vm.score.get('@s', obj)
            if not self.s.vm._match_range(v, rng):
                return False
        return True

    def eval_block(self, x_tok: str, y_tok: str, z_tok: str, block_spec: str) -> bool:
        bx, by, bz = self.get_pos()
        x = parse_coord(x_tok, bx)
        y = parse_coord(y_tok, by)
        z = parse_coord(z_tok, bz)
        return self.s.world.match_block(x, y, z, block_spec)

    def eval_block_data(self, x_tok: str, y_tok: str, z_tok: str, path: str) -> int:
        bx, by, bz = self.get_pos()
        x = parse_coord(x_tok, bx)
        y = parse_coord(y_tok, by)
        z = parse_coord(z_tok, bz)
        try:
            self.s.world.get_nbt(x, y, z, path)
            return 1
        except Missing:
            return 0

    def eval_predicate(self, pred_id: str) -> bool:
        if pred_id in self.s.predicates_override:
            return self.s.predicates_override[pred_id]
        if self.s.bundle and pred_id in self.s.bundle.predicates:
            pred = self.s.bundle.predicates[pred_id]
            cond = pred.get('type') or pred.get('condition', '')
            if cond == 'minecraft:entity_properties':
                p_obj = pred.get('predicate', {})
                player_sub = p_obj.get('minecraft:type_specific/player') or p_obj.get('type_specific') or {}
                inp = player_sub.get('input', {})
                if isinstance(inp, dict) and inp:
                    return all(bool(self.s.player_input.get(k, False)) == bool(v) for k, v in inp.items())
            elif cond == 'minecraft:random_chance':
                chance = float(pred.get('chance', 0.5))
                return self.s.rng.random() < chance
        return False

    def eval_slots(self, args: list[str]) -> int:
        # MC 26.3: slots|items entity|block <target> <slot_spec> <item_id>
        if len(args) < 5:
            return 0
        src_kind = args[1]
        slot_spec = args[3]
        item_spec = args[4].split('[', 1)[0]
        if ':' not in item_spec:
            item_spec = 'minecraft:' + item_spec
        if src_kind == 'entity':
            pe = self.s.player_entity
            inv = list(pe.get('Inventory', []))
            sel_item = pe.get('SelectedItem')
            if sel_item and sel_item.get('id') not in (None, 'minecraft:air'):
                sel_entry = dict(sel_item)
                sel_entry.setdefault('Slot', pe.get('SelectedItemSlot', 0))
                if not any(it.get('Slot') == sel_entry['Slot'] for it in inv):
                    inv.append(sel_entry)
            total = 0
            for it in inv:
                if it.get('id') != item_spec:
                    continue
                if slot_spec in ('inventory.*', 'container.*', '*') or slot_spec.endswith(str(it.get('Slot', -1))):
                    total += int(it.get('count', 1))
            return total
        return 0

    def trigger(self, obj: str, op: str = 'add', value: int = 1) -> int:
        sc = self.s.vm.score
        if not sc.is_enabled('@s', obj):
            self.s.emit('error', f'You cannot trigger {obj} right now (not enabled)')
            return 0
        cur = sc.get('@s', obj)
        nxt = value if op == 'set' else (cur + value)
        sc.set('@s', nxt, obj)
        sc.disable('@s', obj)
        return nxt

    def compute(self, cmd: str, toks: list[str]) -> int:
        # compute <context> <integer|float> <provider> [scale]
        spans = [t for _, _, t in split_top_spans(cmd)]
        if len(spans) < 4:
            self.s.emit('error', f'Invalid compute command: {cmd}')
            return 0
        i = 1
        ctx = spans[i]
        if ctx == 'default':
            i += 1
        elif ctx == 'entity':
            i += 2
        elif ctx == 'block':
            i += 4
        if i + 1 >= len(spans):
            return 0
        kind = spans[i]
        prov_raw = spans[i + 1]
        scale = float(spans[i + 2]) if i + 2 < len(spans) else 1.0
        prov = snbt(prov_raw)
        val = self._eval_number_provider(prov)
        if kind == 'integer':
            return w32(int(round(val * scale)))
        return w32(int(val * scale))

    def _eval_number_provider(self, prov: Any) -> float:
        if isinstance(prov, (int, float)):
            return float(prov)
        if not isinstance(prov, dict):
            return 0.0
        ptype = prov.get('type', 'minecraft:constant')
        if ':' not in ptype:
            ptype = 'minecraft:' + ptype
        if ptype == 'minecraft:constant':
            return float(prov.get('value', 0))
        if ptype == 'minecraft:uniform':
            lo = self._eval_number_provider(prov.get('min', 0))
            hi = self._eval_number_provider(prov.get('max', 1))
            return float(self.s.rng.randint(int(lo), int(hi)))
        if ptype == 'minecraft:binomial':
            n = int(self._eval_number_provider(prov.get('n', 1)))
            p = float(self._eval_number_provider(prov.get('p', 0.5)))
            return float(sum(1 for _ in range(max(0, n)) if self.s.rng.random() < p))
        if ptype == 'minecraft:score':
            tgt = prov.get('target', {})
            name = tgt.get('name', '@s') if isinstance(tgt, dict) else '@s'
            obj = prov.get('score')
            sc_scale = float(prov.get('scale', 1.0))
            return float(self.s.vm.score.get(name, obj)) * sc_scale
        if ptype == 'minecraft:storage':
            try:
                v = self.s.vm.store.get(str(prov.get('storage')), str(prov.get('path')))
                return float(v)
            except Missing:
                return 0.0
        return 0.0

    def data_external(self, cmd: str, toks: list[str]) -> int:
        spans = [t for _, _, t in split_top_spans(cmd)]
        sub = spans[1]
        if sub == 'get':
            if spans[2] == 'entity':
                val = self._read_entity_path(spans[4] if len(spans) > 4 else '')
                if val is None:
                    return 0
                scale = float(spans[5]) if len(spans) > 5 else 1.0
                if isinstance(val, (list, dict, str)):
                    return len(val)
                return int(float(val) * scale)
            if spans[2] == 'block':
                bx, by, bz = self.get_pos()
                x = parse_coord(spans[3], bx)
                y = parse_coord(spans[4], by)
                z = parse_coord(spans[5], bz)
                path = spans[6] if len(spans) > 6 and not spans[6].replace('.', '').replace('-', '').isdigit() else ''
                scale = float(spans[7]) if len(spans) > 7 else 1.0
                try:
                    val = self.s.world.get_nbt(x, y, z, path)
                except Missing:
                    return 0
                if isinstance(val, (list, dict, str)):
                    return len(val)
                return int(float(val) * scale)
            return 0
        if sub == 'merge' and spans[2] == 'block':
            bx, by, bz = self.get_pos()
            x = parse_coord(spans[3], bx)
            y = parse_coord(spans[4], by)
            z = parse_coord(spans[5], bz)
            comp = snbt(spans[6])
            return self.s.world.merge_nbt(x, y, z, comp if isinstance(comp, dict) else {})
        if sub == 'modify':
            # 重点兼容 data modify storage <ns> <path> set from entity/block ...
            if spans[2] == 'storage' and spans[5] == 'set' and spans[6] == 'from':
                dst_ns, dst_p = spans[3], spans[4]
                src_kind = spans[7]
                if src_kind == 'entity':
                    val = self._read_entity_path(spans[9])
                    if val is None:
                        return 0
                    return self.s.vm.store.set(dst_ns, dst_p, copy.deepcopy(val))
                if src_kind == 'block':
                    bx, by, bz = self.get_pos()
                    x = parse_coord(spans[8], bx)
                    y = parse_coord(spans[9], by)
                    z = parse_coord(spans[10], bz)
                    try:
                        val = self.s.world.get_nbt(x, y, z, spans[11])
                    except Missing:
                        return 0
                    return self.s.vm.store.set(dst_ns, dst_p, copy.deepcopy(val))
        return 1

    def _read_entity_path(self, path: str) -> Any:
        from . import nbtpath
        try:
            return nbtpath.get(self.s.player_entity, path) if path else self.s.player_entity
        except Missing:
            return None

    def external(self, cmd: str) -> int:
        raw_spans = split_top_spans(cmd)
        spans = [t for _, _, t in raw_spans]
        if not spans:
            return 0
        head = spans[0]
        bx, by, bz = self.get_pos()

        if head == 'setblock' and len(spans) >= 5:
            x = parse_coord(spans[1], bx)
            y = parse_coord(spans[2], by)
            z = parse_coord(spans[3], bz)
            mode = spans[5] if len(spans) > 5 else 'replace'
            return self.s.world.setblock(x, y, z, spans[4], mode)

        if head == 'fill' and len(spans) >= 8:
            x1, y1, z1 = parse_coord(spans[1], bx), parse_coord(spans[2], by), parse_coord(spans[3], bz)
            x2, y2, z2 = parse_coord(spans[4], bx), parse_coord(spans[5], by), parse_coord(spans[6], bz)
            mode = spans[8] if len(spans) > 8 else 'replace'
            flt = spans[9] if len(spans) > 9 else None
            return self.s.world.fill(x1, y1, z1, x2, y2, z2, spans[7], mode, flt)

        if head == 'forceload':
            return 1

        if head == 'place' and len(spans) >= 3 and spans[1] == 'template':
            tid = spans[2] if ':' in spans[2] else 'minecraft:' + spans[2]
            if len(spans) >= 6:
                ox = parse_coord(spans[3], bx)
                oy = parse_coord(spans[4], by)
                oz = parse_coord(spans[5], bz)
            else:
                ox, oy, oz = int(bx), int(by), int(bz)
            rotation = spans[6] if len(spans) >= 7 else 'none'
            mirror = spans[7] if len(spans) >= 8 else 'none'
            if rotation not in ('none', 'clockwise_90', '180', 'counterclockwise_90'):
                self.s.emit('warn', f'Invalid place template rotation: {rotation}')
                return 0
            if mirror not in ('none', 'left_right', 'front_back'):
                self.s.emit('warn', f'Invalid place template mirror: {mirror}')
                return 0
            blk_list = self._struct_cache.get(tid)
            if blk_list is None:
                raw = self.s.bundle.structures.get(tid) if self.s.bundle else None
                if raw is None:
                    self.s.emit('warn', f'Structure template {tid} not found in datapack')
                    return 0
                _, blk_list = parse_structure_nbt(raw)
                self._struct_cache[tid] = blk_list
            return self.s.world.place_structure(ox, oy, oz, blk_list, rotation=rotation, mirror=mirror)

        if head == 'clone' and len(spans) >= 10:
            x1, y1, z1 = parse_coord(spans[1], bx), parse_coord(spans[2], by), parse_coord(spans[3], bz)
            x2, y2, z2 = parse_coord(spans[4], bx), parse_coord(spans[5], by), parse_coord(spans[6], bz)
            dx, dy, dz = parse_coord(spans[7], bx), parse_coord(spans[8], by), parse_coord(spans[9], bz)
            mode = spans[10] if len(spans) > 10 else 'replace'
            flt = spans[11] if len(spans) > 11 else None
            return self.s.world.clone(x1, y1, z1, x2, y2, z2, dx, dy, dz, mode, flt)

        if head == 'tellraw' and len(spans) >= 3:
            raw_comp = cmd[raw_spans[2][0]:]
            rendered = render_text_component(raw_comp, self.s.vm.store, self.s.vm.score)
            for w in rendered.warnings:
                self.s.emit('warn', w)
            self.s.record_chat(rendered)
            return 1

        if head == 'say':
            msg = cmd[4:].strip()
            self.s.record_chat(RenderedMessage(plain=f'[@s] {msg}', spans=[TextSpan(text=f'[@s] {msg}', style='white')]))
            return 1

        if head == 'title' and len(spans) >= 4:
            slot = spans[2]
            if slot in ('clear', 'reset'):
                return 1
            raw_comp = cmd[raw_spans[3][0]:]
            rendered = render_text_component(raw_comp, self.s.vm.store, self.s.vm.score)
            self.s.last_title[slot] = rendered.plain
            self.s.emit('title', f'[{slot}] {rendered.plain}', rendered)
            return 1

        if head == 'posteffect' and len(spans) >= 3:
            act = spans[1]
            if act == 'add' and len(spans) >= 4:
                eff = spans[3] if ':' in spans[3] else 'minecraft:' + spans[3]
                if eff not in self.s.active_posteffects:
                    self.s.active_posteffects.append(eff)
                return 1
            if act == 'remove' and len(spans) >= 4:
                eff = spans[3] if ':' in spans[3] else 'minecraft:' + spans[3]
                if eff in self.s.active_posteffects:
                    self.s.active_posteffects.remove(eff)
                return 1
            if act == 'clear':
                n = len(self.s.active_posteffects)
                self.s.active_posteffects.clear()
                return 1 if n > 0 else 0
            return 0

        if head == 'dialog' and len(spans) >= 4 and spans[1] == 'show':
            raw_arg = cmd[raw_spans[3][0]:].strip()
            self.s.open_dialog(raw_arg)
            return 1
        if head == 'dialog' and len(spans) >= 2 and spans[1] == 'clear':
            self.s.active_dialog = None
            return 1

        if head == 'give' and len(spans) >= 3:
            item_id = spans[2] if ':' in spans[2] else 'minecraft:' + spans[2]
            cnt = int(spans[3]) if len(spans) > 3 else 1
            if cnt < 1 or cnt > 99:
                self.s.emit('error', f'MC 26.3 give failed: count {cnt} exceeds item stack limit')
                return 0
            entry = {'id': item_id, 'count': cnt, 'Slot': len(self.s.player_entity['Inventory']), 'components': {}}
            self.s.player_entity['Inventory'].append(entry)
            self.s.player_entity['SelectedItem'] = copy.deepcopy(entry)
            return 1

        if head == 'clear':
            self.s.player_entity['Inventory'].clear()
            self.s.player_entity['SelectedItem'] = {'id': 'minecraft:air', 'count': 0, 'components': {}}
            return 1

        if head == 'tp' and len(spans) >= 5:
            x = parse_coord(spans[2], bx)
            y = parse_coord(spans[3], by)
            z = parse_coord(spans[4], bz)
            self.s.pos_stack[0] = (float(x), float(y), float(z))
            return 1

        if head == 'random' and len(spans) >= 3:
            rng = spans[2]
            if '..' in rng:
                lo_s, hi_s = rng.split('..', 1)
                return self.s.rng.randint(int(lo_s), int(hi_s))
            return int(rng)

        if head == 'tag' and len(spans) >= 4:
            if spans[2] == 'add':
                if spans[3] not in self.s.player_entity['Tags']:
                    self.s.player_entity['Tags'].append(spans[3])
                return 1
            if spans[2] == 'remove':
                if spans[3] in self.s.player_entity['Tags']:
                    self.s.player_entity['Tags'].remove(spans[3])
                return 1
        return 1

    def call_missing(self, name: str) -> int:
        self.s.emit('error', f'Missing function: {name}')
        return 0


class ConsoleSession:
    """完整的 McfInterp 控制台会话（数据包加载 + 校验 + 执行 + 世界状态 + tick 循环）。"""

    def __init__(self, pack_path: str | None = None, seed: int = 2603) -> None:
        self.pack_path = pack_path
        self.seed = seed
        self.rng = random.Random(seed)
        self.bundle: DatapackBundle | None = None
        self.validation: ValidationReport | None = None
        self.world = BlockWorld()
        self.host = SimHost(self)
        self.vm = Interpreter({}, host=self.host)

        self.tick = 0
        self.total_cmds = 0
        self.last_tick_cmds = 0
        self.peak_tick_cmds = 0
        self.speed_multiplier: float = 1.0
        self.ticks_per_step: int = 1
        self.max_commands_per_tick: int = MAX_COMMANDS_PER_TICK
        self.scheduled: dict[int, list[str]] = {}
        self.pos_stack: list[tuple[float, float, float]] = [(0.0, 64.0, 0.0)]

        self.chat_history: list[ConsoleEvent] = []
        self.chat_epoch: int = 0
        self.latest_buttons: list[ClickButton] = []
        self.active_posteffects: list[str] = []
        self.active_dialog: tuple[str, dict[str, Any]] | None = None
        self.last_title: dict[str, str] = {}

        self.predicates_override: dict[str, bool] = {}
        self.panel_handler: Any = None
        self.speed_handler: Any = None
        self.player_input: dict[str, bool] = {
            k: False for k in ('forward', 'backward', 'left', 'right', 'jump', 'sneak', 'sprint')
        }
        self.player_entity: dict[str, Any] = {
            'SelectedItemSlot': 0,
            'Rotation': [0.0, 0.0],
            'SelectedItem': {'id': 'minecraft:air', 'count': 0, 'components': {}},
            'Inventory': [],
            'Tags': [],
        }
        self.score_deltas: dict[tuple[str, str], int] = {}

        if pack_path is not None:
            self.load(pack_path)

    def emit(self, kind: str, text: str, rendered: RenderedMessage | None = None) -> None:
        self.chat_history.append(ConsoleEvent(kind=kind, text=text, rendered=rendered))

    def record_chat(self, rendered: RenderedMessage) -> None:
        self.chat_history.append(ConsoleEvent(kind='chat', text=rendered.plain, rendered=rendered))
        if rendered.plain.startswith('\n\n'):
            self.latest_buttons.clear()
        if rendered.buttons:
            self.latest_buttons.extend(rendered.buttons)
            if len(self.latest_buttons) > 96:
                self.latest_buttons = self.latest_buttons[-96:]

    def load(self, path: str) -> ValidationReport:
        clean_path = path.strip()
        if len(clean_path) >= 2 and clean_path[0] == clean_path[-1] and clean_path[0] in ('"', "'"):
            clean_path = clean_path[1:-1]
        bundle = load_bundle(clean_path)
        validation = validate_datapack(bundle)
        self.pack_path = clean_path
        self.host._struct_cache.clear()
        self.bundle = bundle
        self.validation = validation
        self.reset(run_load=True)
        return self.validation

    def reset(self, run_load: bool = True) -> None:
        self.rng = random.Random(self.seed)
        self.world.clear()
        self.tick = 0
        self.total_cmds = 0
        self.last_tick_cmds = 0
        self.peak_tick_cmds = 0
        self.scheduled.clear()
        self.pos_stack = [(0.0, 64.0, 0.0)]
        self.chat_history.clear()
        self.chat_epoch += 1
        self.latest_buttons.clear()
        self.active_posteffects.clear()
        self.active_dialog = None
        self.last_title.clear()
        self.score_deltas.clear()
        self.player_entity = {
            'SelectedItemSlot': 0,
            'Rotation': [0.0, 0.0],
            'SelectedItem': {'id': 'minecraft:air', 'count': 0, 'components': {}},
            'Inventory': [],
            'Tags': [],
        }

        funcs = self.bundle.funcs if self.bundle else {}
        tags = self.bundle.function_tags if self.bundle else {}
        self.vm = Interpreter(funcs, host=self.host, function_tags=tags)

        if self.validation is not None:
            lvl = 'info' if self.validation.ok else 'warn'
            self.emit(lvl, self.validation.format_text())

        if run_load and self.bundle and '#minecraft:load' in self.bundle.function_tags:
            self._run_timed(lambda: self.vm.run_top('#minecraft:load', None))

    def _run_timed(self, fn) -> int:
        before = self.vm.score.snapshot()
        prof = Profiler(max_instructions=self.max_commands_per_tick)
        self.vm.profiler = prof
        ret = 0
        try:
            ret = fn()
        except Exception as exc:
            self.emit('error', str(exc))
        finally:
            self.vm.profiler = None
            cmds = prof.counter
            self.last_tick_cmds = cmds
            self.total_cmds += cmds
            if cmds > self.peak_tick_cmds:
                self.peak_tick_cmds = cmds
            after = self.vm.score.snapshot()
            self.score_deltas = {
                k: after[k] - before.get(k, 0)
                for k in after
                if after[k] != before.get(k, 0)
            }
        return ret

    def step_tick(self, count: int = 1) -> None:
        for _ in range(max(1, count)):
            self.tick += 1
            due = self.scheduled.pop(self.tick, [])
            has_tick_tag = bool(self.bundle and '#minecraft:tick' in self.bundle.function_tags)
            if not due and not has_tick_tag:
                continue

            def _do() -> int:
                last = 0
                if has_tick_tag:
                    last = self.vm.run_top('#minecraft:tick', None)
                for ref in due:
                    last = self.vm.run_top(ref, None)
                return last

            self._run_timed(_do)

    def open_dialog(self, ref_or_spec: Any) -> tuple[str, dict[str, Any]]:
        if isinstance(ref_or_spec, dict):
            did = '<inline>'
            spec = copy.deepcopy(ref_or_spec)
        else:
            s = str(ref_or_spec).strip()
            if s.startswith('{'):
                did = '<inline>'
                spec = snbt(s)
            else:
                did = s
                spec = copy.deepcopy(self.bundle.dialogs.get(did, {})) if self.bundle else {}
                if not spec:
                    self.emit('warn', f'Dialog {did} not defined in datapack; using notice fallback')
                    spec = {'type': 'minecraft:notice', 'title': did}
        self.active_dialog = (did, spec)
        self.emit('info', f'Dialog opened: {did} (submit with `:dialog <text>`)')
        return self.active_dialog

    def trigger_click(self, btn: ClickButton) -> tuple[str, Any]:
        act = btn.action.removeprefix('minecraft:')
        if act == 'run_command':
            self.execute_command(btn.command)
            return ('ran', btn.command)
        if act == 'suggest_command':
            return ('suggest', btn.command)
        if act == 'copy_to_clipboard':
            return ('copy', btn.copy_value)
        if act == 'change_page':
            self.emit('info', f'Change book page: {btn.page}')
            return ('page', btn.page)
        if act == 'show_dialog':
            dlg = self.open_dialog(btn.dialog)
            return ('dialog', dlg)
        if act == 'open_url':
            self.emit('info', f'Open URL: {btn.url}')
            return ('url', btn.url)
        if act == 'custom':
            self.emit('info', f'Custom click event: {btn.custom_id}')
            return ('custom', btn.custom_id)
        return ('noop', None)

    def submit_dialog(
        self,
        values: dict[str, Any] | str,
        action_spec: dict[str, Any] | None = None,
    ) -> tuple[str, Any]:
        if self.active_dialog is None and action_spec is None:
            self.emit('warn', 'No active dialog to submit')
            return ('none', None)
        did, spec = self.active_dialog if self.active_dialog is not None else ('<dialog>', {})
        self.active_dialog = None

        if isinstance(values, str):
            val_map: dict[str, Any] = {'text': values}
        else:
            val_map = dict(values)

        if action_spec is None:
            if isinstance(spec.get('action'), dict):
                action_spec = spec['action'].get('action') or spec['action'].get('on_submit')
            elif isinstance(spec.get('yes'), dict):
                action_spec = spec['yes'].get('action')

        if not isinstance(action_spec, dict) or action_spec.get('type') in (None, '', 'minecraft:close', 'close'):
            self.emit('info', f'Dialog {did} closed')
            return ('closed', val_map)

        def _fmt_val(v: Any) -> str:
            if isinstance(v, bool):
                return 'true' if v else 'false'
            if isinstance(v, float) and v.is_integer():
                return str(int(v))
            return str(v)

        def _subst(tmpl: str) -> str:
            out = tmpl
            for k, v in val_map.items():
                escaped = (
                    _fmt_val(v)
                    .replace('\\', '\\\\')
                    .replace('"', '\\"')
                    .replace('\t', '\\t')
                    .replace('\n', '\\n')
                    .replace('\r', '\\r')
                )
                out = out.replace(f'$({k})', escaped)
            return out

        atype = str(action_spec.get('type', ''))
        if atype in ('minecraft:dynamic/run_command', 'dynamic/run_command'):
            cmd = _subst(str(action_spec.get('template', '')))
            self.execute_command(cmd)
            return ('ran', cmd)
        if atype in ('minecraft:run_command', 'run_command'):
            cmd = str(action_spec.get('command', ''))
            self.execute_command(cmd)
            return ('ran', cmd)
        if atype in ('minecraft:suggest_command', 'suggest_command'):
            return ('suggest', str(action_spec.get('command', '')))
        if atype in ('minecraft:show_dialog', 'show_dialog'):
            dlg = self.open_dialog(action_spec.get('dialog'))
            return ('dialog', dlg)
        if atype in ('minecraft:dynamic/custom', 'dynamic/custom', 'minecraft:custom', 'custom'):
            cid = str(action_spec.get('id', ''))
            self.emit('info', f'Dialog custom action: {cid} {val_map}')
            return ('custom', (cid, val_map))
        return ('closed', val_map)

    def execute_command(self, raw: str) -> None:
        line = raw.strip()
        if not line:
            return
        if line.startswith(':'):
            self._handle_meta_command(line[1:].strip())
            return
        if line.startswith('/'):
            line = line[1:].strip()
        self.emit('info', f'> /{line}')
        if line.startswith('function tinystory:keyboard') or line.startswith('function std:input/keyboard_open'):
            self.latest_buttons.clear()
        instr = Instr(line)
        self._run_timed(lambda: self.vm.exec_line(instr, None))

    def set_speed(self, multiplier: float, ticks_per_step: int | None = None, max_cmds: int | None = None) -> None:
        self.speed_multiplier = max(0.25, float(multiplier))
        self.ticks_per_step = max(1, int(ticks_per_step if ticks_per_step is not None else round(self.speed_multiplier)))
        if max_cmds is not None:
            self.max_commands_per_tick = max(1_000, int(max_cmds))
        else:
            scaled = int(MAX_COMMANDS_PER_TICK * max(1.0, self.speed_multiplier))
            self.max_commands_per_tick = 10_000_000 if self.speed_multiplier >= 64.0 else scaled

    def _handle_meta_command(self, body: str) -> None:
        toks = body.split()
        if not toks:
            return
        cmd = toks[0].lower()
        if cmd == 'help':
            self.emit('info', 'Meta: :load <path> | :reload | :tick [N] | :speed <val|max> | :validate | :reset | :panel <cmd> | :pred <id> <0|1> | :dialog <txt>')
        elif cmd == 'speed':
            arg = body[len('speed'):].strip()
            if self.speed_handler is not None:
                self.speed_handler(arg)
            else:
                low = arg.lower()
                if not low:
                    self.emit('info', f'Speed: {self.speed_multiplier:g}x (ticks/step={self.ticks_per_step}, cmd_cap={self.max_commands_per_tick})')
                elif low in ('max', 'ultrafast', 'ultra'):
                    self.set_speed(64.0, 64, 10_000_000)
                    self.emit('info', 'Speed set to ULTRAFAST (64x, cmd_cap=10000000)')
                else:
                    try:
                        m = float(low.rstrip('x'))
                    except ValueError:
                        self.emit('warn', f'Usage: :speed <0.25|0.5|1|2|4|8|16|32|64|max> (got {arg!r})')
                        return
                    self.set_speed(m)
                    self.emit('info', f'Speed set to {self.speed_multiplier:g}x')
        elif cmd == 'panel' and self.panel_handler is not None:
            self.panel_handler(body[len('panel'):].strip())
        elif cmd == 'load' and len(toks) >= 2:
            try:
                self.load(body[len('load'):].strip())
            except (OSError, zipfile.BadZipFile, ValueError) as exc:
                self.emit('error', f'Failed to load datapack: {exc}')
        elif cmd == 'reload':
            if self.pack_path:
                try:
                    self.load(self.pack_path)
                except (OSError, zipfile.BadZipFile, ValueError) as exc:
                    self.emit('error', f'Failed to reload datapack: {exc}')
            else:
                self.emit('warn', 'No datapack loaded')
        elif cmd == 'reset':
            self.reset(run_load=True)
        elif cmd == 'tick':
            n = int(toks[1]) if len(toks) > 1 else 1
            self.step_tick(n)
        elif cmd == 'validate':
            if self.bundle:
                self.validation = validate_datapack(self.bundle)
                self.emit('info' if self.validation.ok else 'warn', self.validation.format_text())
        elif cmd == 'pred' and len(toks) >= 3:
            self.predicates_override[toks[1]] = toks[2] in ('1', 'true', 'on')
            self.emit('info', f'Predicate {toks[1]} = {self.predicates_override[toks[1]]}')
        elif cmd == 'dialog':
            self.submit_dialog(body[len('dialog'):].strip())
        else:
            self.emit('warn', f'Unknown console command :{body} (try :help)')
