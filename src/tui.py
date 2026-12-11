# -*- coding: utf-8 -*-
"""Minecraft 26.3 Datapack 控制台模拟器 & 灵活平铺 TUI（基于 Textual）。

用法:
    python -m src.tui [pack_dir_or_zip]
    python -m src.tui --validate <pack_dir_or_zip>
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import io
import os
import sys
import time
from typing import Any
import zipfile

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, HorizontalScroll, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Button, Checkbox, DataTable, Footer, Header, Input, OptionList, Select, Static, Tree
from textual.widgets.option_list import Option

from .completer import McCommandSuggester, complete_command
from .loader import load_bundle
from .sim_host import ConsoleSession
from .text_component import ClickButton, flatten_plain_text
from .validator import validate_datapack
from .world import block_visual

MAX_LIST_DIRECT = 24
MAX_DICT_DIRECT = 48
LIST_CHUNK_SIZE = 100
MAX_VIEW_W = 48
MAX_VIEW_H = 18
MAX_CHAT_LINES = 300
MIN_RATIO = 0.15
MAX_RATIO = 0.85

PANE_NAMES = ('console', 'world', 'scoreboard', 'nbt')

RAINBOW_HEX: tuple[str, ...] = (
    '#ff5f6d',
    '#ff9a56',
    '#ffc371',
    '#f9f871',
    '#43e97b',
    '#38f9d7',
    '#4facfe',
    '#7f7fd5',
    '#c471ed',
    '#f64f59',
)


@dataclass(frozen=True)
class SpeedTier:
    mult: float
    interval: float
    ticks_per_step: int
    cmd_cap: int
    label: str
    ultrafast: bool = False


SPEED_TIERS: tuple[SpeedTier, ...] = (
    SpeedTier(0.25, 0.20, 1, 65_536, 'Slow'),
    SpeedTier(0.5, 0.10, 1, 65_536, 'Half'),
    SpeedTier(1.0, 0.05, 1, 65_536, 'Normal'),
    SpeedTier(2.0, 0.05, 2, 131_072, 'Fast'),
    SpeedTier(4.0, 0.05, 4, 262_144, 'Turbo'),
    SpeedTier(8.0, 0.05, 8, 524_288, 'Hyper'),
    SpeedTier(16.0, 0.04, 16, 1_048_576, 'Warp'),
    SpeedTier(32.0, 0.04, 32, 2_097_152, 'Overdrive'),
    SpeedTier(64.0, 0.03, 64, 10_000_000, 'ULTRAFAST', ultrafast=True),
)
DEFAULT_SPEED_IDX = 2
MAX_SPEED_IDX = len(SPEED_TIERS) - 1


def _rainbow_shimmer(text: str, phase: int, bold: bool = True) -> Text:
    """Render Claude Code CLI-inspired animated rainbow shimmer text."""
    out = Text()
    n = len(RAINBOW_HEX)
    for i, ch in enumerate(text):
        col = RAINBOW_HEX[(i - phase) % n]
        style = f'bold {col}' if bold else col
        out.append(ch, style=style)
    return out


class SpeedSlider(Widget, can_focus=True):
    """鼠标拖拽与键盘可调的计算速度倍率滑块（最高档触发 ULTRAFAST 彩虹流光特效）。"""

    DEFAULT_CSS = """
    SpeedSlider {
        height: 3;
        width: 100%;
        border: round $accent;
        background: $panel-darken-1;
        padding: 0 1;
        content-align: center middle;
    }
    SpeedSlider:focus {
        border: round $warning;
    }
    """

    class Changed(Message):
        def __init__(self, slider: 'SpeedSlider', index: int) -> None:
            super().__init__()
            self.slider = slider
            self.index = index

        @property
        def control(self) -> 'SpeedSlider':
            return self.slider

    def __init__(self, value_idx: int = DEFAULT_SPEED_IDX, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.value_idx = max(0, min(MAX_SPEED_IDX, value_idx))
        self.phase = 0
        self._dragging = False

    @property
    def is_ultrafast(self) -> bool:
        return SPEED_TIERS[self.value_idx].ultrafast

    def set_index(self, idx: int, emit: bool = True) -> None:
        clamped = max(0, min(MAX_SPEED_IDX, int(idx)))
        if clamped != self.value_idx:
            self.value_idx = clamped
            self.refresh()
            if emit:
                self.post_message(self.Changed(self, self.value_idx))

    def _index_from_x(self, x: int) -> int:
        # Leave 2 chars padding inside border + left/right caps
        w = max(16, (self.content_size.width or 40) - 2)
        rel = max(0, min(w - 1, x - 1))
        return round(rel * MAX_SPEED_IDX / max(1, w - 1))

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button != 1:
            return
        self.focus()
        self._dragging = True
        self.capture_mouse()
        self.set_index(self._index_from_x(event.x))
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if not self._dragging:
            return
        self.set_index(self._index_from_x(event.x))
        event.stop()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if self._dragging:
            self._dragging = False
            self.release_mouse()
            event.stop()

    def on_key(self, event: events.Key) -> None:
        if event.key in ('left', 'down', 'minus'):
            self.set_index(self.value_idx - 1)
            event.stop()
        elif event.key in ('right', 'up', 'plus', 'equals_sign'):
            self.set_index(self.value_idx + 1)
            event.stop()
        elif event.key == 'home':
            self.set_index(0)
            event.stop()
        elif event.key == 'end':
            self.set_index(MAX_SPEED_IDX)
            event.stop()

    def render(self) -> Text:
        tier = SPEED_TIERS[self.value_idx]
        w = max(20, (self.content_size.width or 48) - 18)
        fill = round(self.value_idx * w / MAX_SPEED_IDX)
        out = Text()
        if tier.ultrafast:
            sparks = ('✦', '✧', '⚡', '═', '━')
            for i in range(w):
                col = RAINBOW_HEX[(i - self.phase) % len(RAINBOW_HEX)]
                if i == (self.phase * 2) % w:
                    out.append('⚡', style=f'bold bright_white on {col}')
                elif (i + self.phase) % 5 == 0:
                    out.append(sparks[(i + self.phase) % 3], style=f'bold {col}')
                else:
                    out.append('━', style=f'bold {col}')
            out.append('  ')
            out.append_text(_rainbow_shimmer(f'⚡ {tier.mult:g}x ULTRAFAST', self.phase))
            return out

        col = 'cyan1' if self.value_idx <= 2 else ('green1' if self.value_idx <= 4 else 'gold1')
        out.append('[' if self.has_focus else '', style='dim')
        for i in range(w):
            if i < fill:
                out.append('━', style=f'bold {col}')
            elif i == fill:
                out.append('●', style='bold bright_white')
            else:
                out.append('─', style='grey42')
        out.append(']' if self.has_focus else '', style='dim')
        out.append(f'  {tier.mult:g}x ({tier.label})', style=f'bold {col}')
        return out


def _clamp_ratio(v: float) -> float:
    return max(MIN_RATIO, min(MAX_RATIO, round(v, 3)))


class PaneSplitter(Static):
    """可鼠标拖拽调整相邻窗格/分栏比例的分隔条。"""

    DEFAULT_CSS = """
    PaneSplitter.splitter-v {
        width: 1;
        height: 100%;
        background: $panel;
        color: $accent;
        content-align: center middle;
    }
    PaneSplitter.splitter-h {
        height: 1;
        width: 100%;
        background: $panel;
        color: $accent;
        content-align: center middle;
    }
    PaneSplitter:hover {
        background: $accent-darken-1;
        color: $text;
    }
    """

    def __init__(self, orientation: str, target: str, **kwargs: Any) -> None:
        glyph = '│' if orientation == 'vertical' else '─'
        super().__init__(glyph, classes=f'splitter-{"v" if orientation == "vertical" else "h"}', **kwargs)
        self.orientation = orientation
        self.target = target
        self._dragging = False
        self._start_coord = 0
        self._start_ratio = 0.5

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button != 1:
            return
        self._dragging = True
        self._start_coord = event.screen_x if self.orientation == 'vertical' else event.screen_y
        app = self.app
        if isinstance(app, McfConsoleApp):
            self._start_ratio = app.get_split_ratio(self.target)
        self.capture_mouse()
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if not self._dragging:
            return
        app = self.app
        if not isinstance(app, McfConsoleApp):
            return
        parent = self.parent
        total = (parent.size.width if self.orientation == 'vertical' else parent.size.height) if parent else 1
        total = max(10, total)
        cur = event.screen_x if self.orientation == 'vertical' else event.screen_y
        delta = (cur - self._start_coord) / float(total)
        app.set_split_ratio(self.target, self._start_ratio + delta)
        event.stop()

    def on_mouse_up(self, event: events.MouseUp) -> None:
        if self._dragging:
            self._dragging = False
            self.release_mouse()
            event.stop()


class McDialogScreen(ModalScreen[tuple[dict[str, Any], dict[str, Any] | None] | None]):
    """Minecraft 1.21.6–26.3 数据驱动 Dialog 交互弹窗。"""

    CSS = """
    McDialogScreen {
        align: center middle;
        background: rgba(0, 0, 0, 0.65);
    }
    #dlg-card {
        width: 72;
        max-height: 85%;
        border: double $accent;
        background: $surface;
        padding: 1 2;
    }
    #dlg-title {
        text-style: bold;
        color: $warning;
        margin-bottom: 1;
    }
    #dlg-body {
        margin-bottom: 1;
        color: $text;
    }
    #dlg-inputs {
        height: auto;
        max-height: 18;
        margin-bottom: 1;
    }
    .dlg-field-label {
        margin-top: 1;
        color: $text-muted;
    }
    .dlg-num-row {
        height: 3;
        align: left middle;
    }
    .dlg-num-btn {
        min-width: 4;
        height: 3;
        margin-right: 1;
    }
    .dlg-num-input {
        width: 12;
        margin-right: 1;
    }
    #dlg-actions {
        height: auto;
        align: center middle;
        margin-top: 1;
    }
    .dlg-act-btn {
        margin: 0 1;
    }
    """

    BINDINGS = [Binding('escape', 'cancel_dialog', 'Close')]

    def __init__(self, dialog_id: str, spec: dict[str, Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.dialog_id = dialog_id
        self.spec = spec or {}
        self._input_defs: list[dict[str, Any]] = list(self.spec.get('inputs', []))
        self._action_specs: dict[str, dict[str, Any] | None] = {}

    def compose(self) -> ComposeResult:
        title = flatten_plain_text(self.spec.get('title', self.dialog_id)) or self.dialog_id
        body_lines: list[str] = []
        raw_body = self.spec.get('body')
        body_items = raw_body if isinstance(raw_body, list) else ([raw_body] if raw_body else [])
        for item in body_items:
            if isinstance(item, dict):
                btype = str(item.get('type', 'minecraft:plain_message'))
                if btype.endswith('item'):
                    it_id = item.get('item', {}).get('id', item.get('id', 'item'))
                    desc = flatten_plain_text(item.get('description', ''))
                    body_lines.append(f'[{it_id}] {desc}'.strip())
                else:
                    body_lines.append(flatten_plain_text(item.get('contents', item.get('text', ''))))
            else:
                body_lines.append(flatten_plain_text(item))

        with Vertical(id='dlg-card'):
            yield Static(Text(f'[{self.dialog_id}] {title}'), id='dlg-title')
            if body_lines:
                yield Static(Text('\n'.join(ln for ln in body_lines if ln)), id='dlg-body')

            with VerticalScroll(id='dlg-inputs'):
                for inp in self._input_defs:
                    key = str(inp.get('key', 'input'))
                    itype = str(inp.get('type', 'minecraft:text'))
                    if ':' not in itype:
                        itype = 'minecraft:' + itype
                    lbl = flatten_plain_text(inp.get('label', '')) or key
                    if itype == 'minecraft:boolean':
                        yield Checkbox(lbl, value=bool(inp.get('initial', False)), id=f'dlg-bool-{key}')
                    elif itype == 'minecraft:single_option':
                        yield Static(Text(lbl), classes='dlg-field-label')
                        opts: list[tuple[str, str]] = []
                        init_val = None
                        for opt in inp.get('options', []):
                            if isinstance(opt, dict):
                                oid = str(opt.get('id', opt.get('display', '')))
                                odisp = flatten_plain_text(opt.get('display', oid)) or oid
                                opts.append((odisp, oid))
                                if opt.get('initial'):
                                    init_val = oid
                            else:
                                s = str(opt)
                                opts.append((s, s))
                        if opts:
                            if init_val is None:
                                init_val = opts[0][1]
                            yield Select(opts, value=init_val, allow_blank=False, id=f'dlg-sel-{key}')
                    elif itype == 'minecraft:number_range':
                        start = float(inp.get('start', 0))
                        end = float(inp.get('end', 10))
                        step = float(inp.get('step', 1) or 1)
                        init_n = float(inp.get('initial', start))
                        yield Static(Text(f'{lbl} [{start:g}..{end:g}, step={step:g}]'), classes='dlg-field-label')
                        with Horizontal(classes='dlg-num-row'):
                            yield Button('-', id=f'dlg-dec-{key}', classes='dlg-num-btn')
                            yield Input(value=f'{init_n:g}', id=f'dlg-num-{key}', classes='dlg-num-input')
                            yield Button('+', id=f'dlg-inc-{key}', classes='dlg-num-btn')
                    else:
                        yield Static(Text(lbl), classes='dlg-field-label')
                        init_s = str(inp.get('initial', ''))
                        max_len = int(inp.get('max_length', 256))
                        yield Input(value=init_s, max_length=max_len, id=f'dlg-txt-{key}')

            with Horizontal(id='dlg-actions'):
                for bid, blabel, act_spec, variant in self._collect_buttons():
                    self._action_specs[bid] = act_spec
                    yield Button(blabel, id=bid, variant=variant, classes='dlg-act-btn')

    def _collect_buttons(self) -> list[tuple[str, str, dict[str, Any] | None, str]]:
        dtype = str(self.spec.get('type', 'minecraft:notice'))
        if ':' not in dtype:
            dtype = 'minecraft:' + dtype
        out: list[tuple[str, str, dict[str, Any] | None, str]] = []

        if dtype == 'minecraft:confirmation':
            yes = self.spec.get('yes', {'label': 'Yes'})
            no = self.spec.get('no', {'label': 'No'})
            out.append(('dlg-act-yes', flatten_plain_text(yes.get('label', 'Yes')), yes.get('action'), 'primary'))
            out.append(('dlg-act-no', flatten_plain_text(no.get('label', 'No')), no.get('action'), 'default'))
            return out

        if dtype in ('minecraft:multi_action', 'minecraft:multi_action_input_form'):
            for idx, act_btn in enumerate(self.spec.get('actions', [])):
                lbl = flatten_plain_text(act_btn.get('label', f'Action {idx + 1}'))
                out.append((f'dlg-act-{idx}', lbl, act_btn.get('action'), 'primary'))
            exit_act = self.spec.get('exit_action')
            if isinstance(exit_act, dict):
                out.append(('dlg-act-exit', flatten_plain_text(exit_act.get('label', 'Close')), exit_act.get('action'), 'default'))
            elif not out:
                out.append(('dlg-act-close', 'Close', {'type': 'minecraft:close'}, 'default'))
            return out

        if dtype == 'minecraft:dialog_list':
            for idx, dref in enumerate(self.spec.get('dialogs', [])):
                lbl = str(dref) if isinstance(dref, str) else flatten_plain_text(dref.get('title', f'Dialog {idx + 1}'))
                out.append((f'dlg-act-list-{idx}', lbl, {'type': 'minecraft:show_dialog', 'dialog': dref}, 'primary'))
            out.append(('dlg-act-close', 'Back', {'type': 'minecraft:close'}, 'default'))
            return out

        if dtype == 'minecraft:server_links':
            out.append(('dlg-act-links', 'Server Links', {'type': 'minecraft:close'}, 'primary'))
            return out

        # minecraft:notice 默认格式
        act = self.spec.get('action', {})
        lbl = flatten_plain_text(act.get('label', 'OK')) or 'OK'
        sub = act.get('action') or act.get('on_submit') or {'type': 'minecraft:close'}
        out.append(('dlg-act-ok', lbl, sub, 'primary'))
        return out

    def _gather_values(self) -> dict[str, Any]:
        vals: dict[str, Any] = {}
        for inp in self._input_defs:
            key = str(inp.get('key', 'input'))
            itype = str(inp.get('type', 'minecraft:text'))
            if ':' not in itype:
                itype = 'minecraft:' + itype
            if itype == 'minecraft:boolean':
                vals[key] = self.query_one(f'#dlg-bool-{key}', Checkbox).value
            elif itype == 'minecraft:single_option':
                sel = self.query_one(f'#dlg-sel-{key}', Select)
                vals[key] = '' if sel.value is Select.BLANK else str(sel.value)
            elif itype == 'minecraft:number_range':
                raw = self.query_one(f'#dlg-num-{key}', Input).value.strip()
                start = float(inp.get('start', 0))
                end = float(inp.get('end', 10))
                try:
                    num = float(raw)
                except ValueError:
                    num = float(inp.get('initial', start))
                num = max(min(start, end), min(max(start, end), num))
                vals[key] = int(num) if num.is_integer() else num
            else:
                vals[key] = self.query_one(f'#dlg-txt-{key}', Input).value
        return vals

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ''
        if bid.startswith('dlg-dec-') or bid.startswith('dlg-inc-'):
            delta_sign = -1.0 if bid.startswith('dlg-dec-') else 1.0
            key = bid[len('dlg-dec-'):]
            inp_def = next((x for x in self._input_defs if str(x.get('key', '')) == key), {})
            start = float(inp_def.get('start', 0))
            end = float(inp_def.get('end', 10))
            step = float(inp_def.get('step', 1) or 1)
            box = self.query_one(f'#dlg-num-{key}', Input)
            try:
                cur = float(box.value.strip())
            except ValueError:
                cur = float(inp_def.get('initial', start))
            nxt = max(min(start, end), min(max(start, end), cur + delta_sign * step))
            box.value = f'{nxt:g}'
            event.stop()
            return

        if bid in self._action_specs:
            self.dismiss((self._gather_values(), self._action_specs[bid]))
            event.stop()

    def action_cancel_dialog(self) -> None:
        self.dismiss(None)


class SpeedModalScreen(ModalScreen[int | None]):
    """计算速度倍率调节浮窗（最高档触发 Claude Code CLI 风格 ULTRAFAST 流光特效）。"""

    CSS = """
    SpeedModalScreen {
        align: center middle;
        background: rgba(0, 0, 0, 0.65);
    }
    #speed-card {
        width: 70;
        height: auto;
        border: round $accent;
        background: $surface;
        padding: 1 2;
    }
    #speed-title {
        text-style: bold;
        color: $warning;
        margin-bottom: 1;
    }
    #speed-banner {
        height: 2;
        content-align: center middle;
        margin-bottom: 1;
    }
    #speed-scale {
        color: $text-muted;
        margin-bottom: 1;
    }
    #speed-stats {
        color: $text;
        margin-bottom: 1;
    }
    #speed-presets {
        height: 3;
        align: center middle;
        margin-bottom: 1;
    }
    .speed-pre-btn {
        min-width: 8;
        margin: 0 1;
    }
    #speed-actions {
        height: 3;
        align: center middle;
    }
    .speed-act-btn {
        margin: 0 1;
    }
    """

    BINDINGS = [
        Binding('escape', 'cancel_speed', 'Close'),
        Binding('enter', 'apply_speed', 'Apply'),
    ]

    def __init__(self, initial_idx: int = DEFAULT_SPEED_IDX, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.speed_idx = max(0, min(MAX_SPEED_IDX, initial_idx))
        self._phase = 0
        self._fx_timer = None

    @property
    def is_ultrafast(self) -> bool:
        return SPEED_TIERS[self.speed_idx].ultrafast

    def compose(self) -> ComposeResult:
        with Vertical(id='speed-card'):
            yield Static('Compute Speed Multiplier', id='speed-title')
            yield Static('', id='speed-banner')
            yield SpeedSlider(value_idx=self.speed_idx, id='speed-slider')
            yield Static('0.25x    0.5x     1x     2x     4x     8x    16x    32x    64x(MAX)', id='speed-scale')
            yield Static('', id='speed-stats')
            with Horizontal(id='speed-presets'):
                yield Button('0.5x', id='speed-preset-half', classes='speed-pre-btn')
                yield Button('1x', id='speed-preset-1x', classes='speed-pre-btn')
                yield Button('4x', id='speed-preset-4x', classes='speed-pre-btn')
                yield Button('16x', id='speed-preset-16x', classes='speed-pre-btn')
                yield Button('⚡MAX', id='speed-preset-max', classes='speed-pre-btn')
            with Horizontal(id='speed-actions'):
                yield Button('Apply', id='speed-apply', variant='primary', classes='speed-act-btn')
                yield Button('Close', id='speed-cancel', classes='speed-act-btn')

    def on_mount(self) -> None:
        self._fx_timer = self.set_interval(0.06, self._on_fx_tick)
        self._sync_ui()
        self.query_one('#speed-slider', SpeedSlider).focus()

    def on_unmount(self) -> None:
        if self._fx_timer is not None:
            self._fx_timer.stop()
            self._fx_timer = None

    def _on_fx_tick(self) -> None:
        if not self.is_ultrafast:
            return
        self._phase = (self._phase + 1) % 120
        slider = self.query_one('#speed-slider', SpeedSlider)
        slider.phase = self._phase
        slider.refresh()
        self._sync_fx_widgets()

    def _sync_fx_widgets(self) -> None:
        tier = SPEED_TIERS[self.speed_idx]
        banner = self.query_one('#speed-banner', Static)
        card = self.query_one('#speed-card', Vertical)
        max_btn = self.query_one('#speed-preset-max', Button)

        if tier.ultrafast:
            t1 = _rainbow_shimmer('⚡  U L T R A F A S T   O V E R D R I V E  ⚡', self._phase)
            sweep = '»✦»✧»⚡»  64.0x Compute Multiplier  «⚡«✧«✦«'
            t2 = _rainbow_shimmer(sweep, self._phase + 4)
            full = Text.assemble(t1, '\n', t2)
            banner.update(full)
            col = RAINBOW_HEX[self._phase % len(RAINBOW_HEX)]
            card.styles.border = ('double', col)
            max_btn.label = _rainbow_shimmer('⚡MAX', self._phase)
        else:
            col = 'cyan1' if self.speed_idx <= 2 else ('green1' if self.speed_idx <= 4 else 'gold1')
            banner.update(Text(f'Mode: {tier.label} ({tier.mult:g}x)\nDrag slider or press ← / → to adjust', style=col))
            card.styles.border = ('round', '#4facfe')
            max_btn.label = '⚡MAX'

    def _sync_ui(self) -> None:
        tier = SPEED_TIERS[self.speed_idx]
        eff_tps = tier.ticks_per_step / tier.interval
        self.query_one('#speed-stats', Static).update(
            f'Tier {self.speed_idx + 1}/{len(SPEED_TIERS)}: {tier.mult:g}x ({tier.label}) | '
            f'batch={tier.ticks_per_step} tick(s)/{int(tier.interval * 1000)}ms (~{eff_tps:.0f} TPS) | '
            f'cmd_cap={tier.cmd_cap:,}/step'
        )
        self._sync_fx_widgets()

    def on_speed_slider_changed(self, event: SpeedSlider.Changed) -> None:
        self.speed_idx = event.index
        self._sync_ui()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ''
        preset_map = {
            'speed-preset-half': 1,
            'speed-preset-1x': 2,
            'speed-preset-4x': 4,
            'speed-preset-16x': 6,
            'speed-preset-max': MAX_SPEED_IDX,
        }
        if bid in preset_map:
            idx = preset_map[bid]
            self.speed_idx = idx
            self.query_one('#speed-slider', SpeedSlider).set_index(idx, emit=False)
            self._sync_ui()
            event.stop()
            return
        if bid == 'speed-apply':
            self.action_apply_speed()
            event.stop()
            return
        if bid == 'speed-cancel':
            self.action_cancel_speed()
            event.stop()

    def action_apply_speed(self) -> None:
        self.dismiss(self.speed_idx)

    def action_cancel_speed(self) -> None:
        self.dismiss(None)


class McfConsoleApp(App[None]):
    """支持内联点击、MC 26.3 对话框、命令补全与 dshtui 自由分屏的 TUI 控制台。"""

    TITLE = 'McfInterp MC 26.3 Datapack Console'
    SUB_TITLE = 'Minecraft Java 26.3 (Data Format 121.0)'

    CSS = """
    Screen {
        layout: vertical;
        background: $surface-darken-1;
    }

    #pane-bar {
        height: 1;
        padding: 0 1;
        background: $panel;
        align: left middle;
    }
    .bar-btn {
        min-width: 7;
        height: 1;
        margin: 0 1 0 0;
        padding: 0 1;
        border: none;
    }

    #layout-root {
        height: 1fr;
        padding: 0 1;
    }
    .split-col {
        height: 100%;
    }
    .tile {
        border: round $accent;
        background: $surface;
        padding: 0 1;
    }

    #pane-console {
        layout: vertical;
    }
    #console-log {
        height: 1fr;
        scrollbar-gutter: stable;
    }
    .chat-line {
        width: 100%;
    }
    #cmd-complete {
        height: auto;
        max-height: 7;
        border: solid $accent;
        background: $panel;
        display: none;
    }
    #cmd-input {
        height: 3;
    }

    #pane-world {
        layout: vertical;
    }
    #world-controls {
        height: 1;
        align: left middle;
        margin-bottom: 1;
    }
    .mini-btn {
        min-width: 4;
        height: 1;
        margin: 0 1 0 0;
        padding: 0 1;
        border: none;
    }
    #world-slice-info {
        width: 1fr;
        content-align: left middle;
        padding: 0 1;
        color: $text;
    }
    #world-grid {
        height: 1fr;
        overflow: auto;
    }

    #pane-scoreboard {
        layout: vertical;
    }
    #score-filter {
        height: 3;
    }
    #score-table {
        height: 1fr;
    }

    #pane-nbt {
        layout: vertical;
    }
    #nbt-tree {
        height: 1fr;
    }
    """

    BINDINGS = [
        Binding('f1', 'reload_pack', 'Reload', priority=True),
        Binding('f2', 'tick_one', 'Tick +1', priority=True),
        Binding('f3', 'tick_ten', 'Tick +10', priority=True),
        Binding('f4', 'toggle_autotick', 'AutoTick', priority=True),
        Binding('f5', 'validate_pack', 'Validate 26.3', priority=True),
        Binding('f6', 'open_speed', 'Speed', priority=True),
        Binding('f9', 'toggle_zoom', 'Zoom', priority=True),
        Binding('ctrl+b', 'toggle_side', 'SidePanel', priority=True),
        Binding('ctrl+left', 'shrink_col', 'Col-', show=False, priority=True),
        Binding('ctrl+right', 'grow_col', 'Col+', show=False, priority=True),
        Binding('ctrl+up', 'shrink_row', 'Row-', show=False, priority=True),
        Binding('ctrl+down', 'grow_row', 'Row+', show=False, priority=True),
        Binding('pageup', 'slice_next', 'Slice +1', priority=True),
        Binding('pagedown', 'slice_prev', 'Slice -1', priority=True),
        Binding('escape', 'handle_escape', 'Back', show=False, priority=True),
        Binding('[', 'slice_prev', 'Slice -1'),
        Binding(']', 'slice_next', 'Slice +1'),
        Binding('v', 'cycle_axis', 'Axis'),
        Binding('c', 'next_chunk', 'Chunk'),
        Binding('a', 'world_fit', 'AutoFit'),
        Binding('ctrl+q', 'quit', 'Quit', priority=True),
    ]

    def __init__(self, session: ConsoleSession | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.session = session if session is not None else ConsoleSession()
        self.session.panel_handler = self._handle_panel_command

        self.axis: str = 'XZ'
        self.slice_coord: int = 64
        self._world_auto_fit: bool = True
        self.chunk_idx: int = 0
        self.chunk_filter: tuple[int, int] | None = None
        self.score_filter_text: str = ''

        # dshtui 风格布局状态
        self.visible_panes: dict[str, bool] = {k: True for k in PANE_NAMES}
        self.zoom_pane: str | None = None
        self.col_ratio: float = 0.50
        self.left_row_ratio: float = 0.62
        self.right_row_ratio: float = 0.60

        self.cmd_history: list[str] = []
        self.history_cursor: int = 0
        self._last_chat_idx: int = 0
        self._last_chat_epoch: int = -1
        self._chat_widget_seq: int = 0
        self._chat_actions: list[ClickButton] = []
        self._ac_tok_start: int = 0
        self._ac_items: list[tuple[str, str]] = []
        self._suppress_ac: bool = False
        self._dialog_modal_open: bool = False
        self._autotick: bool = False
        self._autotick_timer = None
        self.speed_idx: int = DEFAULT_SPEED_IDX
        self._ultra_phase: int = 0
        self._ultra_timer = None
        self._last_nbt_refresh: float = 0.0
        self._last_aux_refresh: float = 0.0
        self.session.speed_handler = self._handle_speed_command

    def _has_tick_work(self) -> bool:
        return bool(self.session.scheduled) or bool(
            self.session.bundle and '#minecraft:tick' in self.session.bundle.function_tags
        )

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)

        with Horizontal(id='pane-bar'):
            yield Button('1:Console', id='pane-btn-console', classes='bar-btn')
            yield Button('2:World', id='pane-btn-world', classes='bar-btn')
            yield Button('3:Score', id='pane-btn-scoreboard', classes='bar-btn')
            yield Button('4:NBT', id='pane-btn-nbt', classes='bar-btn')
            yield Button('Side(^B)', id='pane-btn-side', classes='bar-btn')
            yield Button('Zoom(F9)', id='pane-btn-zoom', classes='bar-btn')
            yield Button('Reset', id='pane-btn-reset', classes='bar-btn')
            yield Button('Speed: 1x', id='pane-btn-speed', classes='bar-btn')

        with Horizontal(id='layout-root'):
            with Vertical(id='col-left', classes='split-col'):
                with Container(id='pane-console', classes='tile') as p_con:
                    p_con.border_title = '1. Console & Chat (Inline click_event)'
                    yield VerticalScroll(id='console-log')
                    yield OptionList(id='cmd-complete')
                    yield Input(
                        id='cmd-input',
                        placeholder='/function ... | :panel ... | Tab=complete',
                        suggester=McCommandSuggester(self.session),
                    )
                yield PaneSplitter('horizontal', 'left', id='split-left')
                with Container(id='pane-scoreboard', classes='tile') as p_sb:
                    p_sb.border_title = '3. Scoreboard Variables'
                    yield Input(id='score-filter', placeholder='Filter objective or holder...')
                    yield DataTable(id='score-table', zebra_stripes=True)

            yield PaneSplitter('vertical', 'main', id='split-main')

            with Vertical(id='col-right', classes='split-col'):
                with Container(id='pane-world', classes='tile') as p_wld:
                    p_wld.border_title = '2. World Block Slicer (Chunks & Slices)'
                    with Horizontal(id='world-controls'):
                        yield Button('Axis', id='btn-axis', classes='mini-btn')
                        yield Button('◀', id='btn-slice-prev', classes='mini-btn')
                        yield Static('XZ Y=64', id='world-slice-info')
                        yield Button('▶', id='btn-slice-next', classes='mini-btn')
                        yield Button('Chunk', id='btn-chunk', classes='mini-btn')
                        yield Button('Fit', id='btn-fit', classes='mini-btn')
                    yield Static('No blocks placed yet.', id='world-grid')
                yield PaneSplitter('horizontal', 'right', id='split-right')
                with Container(id='pane-nbt', classes='tile') as p_nbt:
                    p_nbt.border_title = '4. NBT / Storage / World Inspector'
                    yield Tree('MC 26.3 State', id='nbt-tree')

        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one('#score-table', DataTable)
        table.add_columns('Objective', 'Holder', 'Value', 'Δ')
        self._apply_speed(self.speed_idx, quiet=True)
        self._apply_layout()
        self.action_world_fit()
        self.refresh_all()
        self.query_one('#cmd-input', Input).focus()
        self._maybe_open_dialog()

    def on_unmount(self) -> None:
        if self._autotick_timer is not None:
            self._autotick_timer.stop()
            self._autotick_timer = None
        if self._ultra_timer is not None:
            self._ultra_timer.stop()
            self._ultra_timer = None

    # ---------------- 布局管理（dshtui 风格） ----------------
    def get_split_ratio(self, target: str) -> float:
        if target == 'main':
            return self.col_ratio
        if target == 'left':
            return self.left_row_ratio
        return self.right_row_ratio

    def set_split_ratio(self, target: str, val: float) -> None:
        v = _clamp_ratio(val)
        if target == 'main':
            self.col_ratio = v
        elif target == 'left':
            self.left_row_ratio = v
        else:
            self.right_row_ratio = v
        self._apply_layout()

    def _apply_layout(self) -> None:
        vis = dict(self.visible_panes)
        if self.zoom_pane in PANE_NAMES:
            vis = {k: (k == self.zoom_pane) for k in PANE_NAMES}

        show_left = vis['console'] or vis['scoreboard']
        show_right = vis['world'] or vis['nbt']

        col_l = self.query_one('#col-left', Vertical)
        col_r = self.query_one('#col-right', Vertical)
        sp_main = self.query_one('#split-main', PaneSplitter)
        sp_l = self.query_one('#split-left', PaneSplitter)
        sp_r = self.query_one('#split-right', PaneSplitter)
        p_con = self.query_one('#pane-console', Container)
        p_sb = self.query_one('#pane-scoreboard', Container)
        p_wld = self.query_one('#pane-world', Container)
        p_nbt = self.query_one('#pane-nbt', Container)

        col_l.display = show_left
        col_r.display = show_right
        sp_main.display = show_left and show_right

        if show_left and show_right:
            lp = max(15, min(85, int(round(self.col_ratio * 100))))
            col_l.styles.width = f'{lp}fr'
            col_r.styles.width = f'{100 - lp}fr'
        elif show_left:
            col_l.styles.width = '1fr'
        elif show_right:
            col_r.styles.width = '1fr'

        p_con.display = vis['console']
        p_sb.display = vis['scoreboard']
        sp_l.display = vis['console'] and vis['scoreboard']
        if vis['console'] and vis['scoreboard']:
            tp = max(15, min(85, int(round(self.left_row_ratio * 100))))
            p_con.styles.height = f'{tp}fr'
            p_sb.styles.height = f'{100 - tp}fr'
        elif vis['console']:
            p_con.styles.height = '1fr'
        elif vis['scoreboard']:
            p_sb.styles.height = '1fr'

        p_wld.display = vis['world']
        p_nbt.display = vis['nbt']
        sp_r.display = vis['world'] and vis['nbt']
        if vis['world'] and vis['nbt']:
            tp = max(15, min(85, int(round(self.right_row_ratio * 100))))
            p_wld.styles.height = f'{tp}fr'
            p_nbt.styles.height = f'{100 - tp}fr'
        elif vis['world']:
            p_wld.styles.height = '1fr'
        elif vis['nbt']:
            p_nbt.styles.height = '1fr'

        for name in PANE_NAMES:
            btn = self.query_one(f'#pane-btn-{name}', Button)
            btn.variant = 'success' if vis[name] else 'default'
        self.query_one('#pane-btn-side', Button).variant = 'primary' if (vis['world'] or vis['nbt']) else 'default'
        self.query_one('#pane-btn-zoom', Button).variant = 'warning' if self.zoom_pane else 'default'

    def _active_pane_name(self) -> str:
        foc = self.focused
        cur = foc
        while cur is not None:
            cid = getattr(cur, 'id', '') or ''
            if cid.startswith('pane-') and cid[5:] in PANE_NAMES:
                return cid[5:]
            cur = cur.parent
        for name in PANE_NAMES:
            if self.visible_panes.get(name):
                return name
        return 'console'

    def _handle_panel_command(self, arg_str: str) -> None:
        toks = arg_str.lower().split()
        if not toks:
            self.session.emit('info', 'Usage: :panel toggle|show|hide|zoom|ratio|reset <pane|side|all>')
            return
        act = toks[0]
        tgt = toks[1] if len(toks) > 1 else 'side'

        def _targets(name: str) -> list[str]:
            if name == 'all':
                return list(PANE_NAMES)
            if name == 'side':
                return ['world', 'nbt']
            if name in PANE_NAMES:
                return [name]
            return []

        if act == 'reset':
            self.visible_panes = {k: True for k in PANE_NAMES}
            self.zoom_pane = None
            self.col_ratio = 0.50
            self.left_row_ratio = 0.62
            self.right_row_ratio = 0.60
            self._apply_layout()
            return
        if act == 'zoom':
            if tgt in ('off', 'none', 'reset') or self.zoom_pane == tgt:
                self.zoom_pane = None
            elif tgt in PANE_NAMES:
                self.zoom_pane = tgt
            else:
                self.action_toggle_zoom()
                return
            self._apply_layout()
            return
        if act == 'ratio':
            try:
                if len(toks) >= 2:
                    self.col_ratio = _clamp_ratio(float(toks[1]))
                if len(toks) >= 3:
                    self.left_row_ratio = _clamp_ratio(float(toks[2]))
                if len(toks) >= 4:
                    self.right_row_ratio = _clamp_ratio(float(toks[3]))
            except ValueError:
                self.session.emit('warn', 'Usage: :panel ratio <col> [left_row] [right_row]')
            self._apply_layout()
            return

        tlist = _targets(tgt)
        if not tlist:
            self.session.emit('warn', f'Unknown panel target: {tgt}')
            return
        self.zoom_pane = None
        for name in tlist:
            if act == 'show':
                self.visible_panes[name] = True
            elif act == 'hide':
                if sum(1 for v in self.visible_panes.values() if v) > 1 or not self.visible_panes[name]:
                    self.visible_panes[name] = False
            elif act == 'toggle':
                nxt = not self.visible_panes[name]
                if nxt or sum(1 for v in self.visible_panes.values() if v) > 1:
                    self.visible_panes[name] = nxt
        if not any(self.visible_panes.values()):
            self.visible_panes['console'] = True
        self._apply_layout()

    # ---------------- 键盘 & 补全交互 ----------------
    def _update_completions(self, text: str) -> None:
        ol = self.query_one('#cmd-complete', OptionList)
        cmd_in = self.query_one('#cmd-input', Input)
        if not text or not cmd_in.has_focus:
            self._ac_items = []
            ol.clear_options()
            ol.display = False
            return
        tok_start, items = complete_command(text, self.session)
        self._ac_tok_start = tok_start
        self._ac_items = items
        ol.clear_options()
        if not items:
            ol.display = False
            return
        for idx, (cand, hint) in enumerate(items[:10]):
            ol.add_option(Option(Text.assemble((f'{cand:<28}  ', ''), (hint, 'dim')), id=str(idx)))
        ol.highlighted = 0
        ol.display = True

    def _apply_completion(self, idx: int | None = None) -> bool:
        if not self._ac_items:
            return False
        ol = self.query_one('#cmd-complete', OptionList)
        if idx is None:
            idx = ol.highlighted if ol.highlighted is not None else 0
        if idx < 0 or idx >= len(self._ac_items):
            return False
        cand = self._ac_items[idx][0]
        cmd_in = self.query_one('#cmd-input', Input)
        prefix = cmd_in.value[:self._ac_tok_start]
        new_val = prefix + cand
        if not cand.endswith((':', '{', '[')) and ' ' not in cand:
            if prefix in ('', '/', ':') or cand in ('objectives', 'players', 'storage', 'block', 'entity', 'show', 'toggle', 'hide'):
                new_val += ' '
        self._suppress_ac = True
        cmd_in.value = new_val
        cmd_in.cursor_position = len(new_val)
        self._suppress_ac = False
        self._update_completions(new_val)
        return True

    def on_key(self, event: events.Key) -> None:
        if self._dialog_modal_open:
            return
        cmd_input = self.query_one('#cmd-input', Input)
        if not cmd_input.has_focus:
            return
        ol = self.query_one('#cmd-complete', OptionList)

        if event.key == 'tab':
            if not self._ac_items:
                self._update_completions(cmd_input.value or '/')
            if self._apply_completion():
                event.stop()
                event.prevent_default()
            return

        if event.key in ('ctrl+n', 'ctrl+p') and ol.display and self._ac_items:
            cur = ol.highlighted if ol.highlighted is not None else 0
            cnt = min(10, len(self._ac_items))
            ol.highlighted = (cur + 1) % cnt if event.key == 'ctrl+n' else (cur - 1) % cnt
            event.stop()
            event.prevent_default()
            return

        if event.key == 'up':
            if ol.display and self._ac_items and self.history_cursor == len(self.cmd_history) and not self.cmd_history:
                cur = ol.highlighted or 0
                ol.highlighted = (cur - 1) % min(10, len(self._ac_items))
                event.stop()
                return
            if self.cmd_history and self.history_cursor > 0:
                self.history_cursor -= 1
                self._suppress_ac = True
                cmd_input.value = self.cmd_history[self.history_cursor]
                cmd_input.cursor_position = len(cmd_input.value)
                self._suppress_ac = False
                ol.display = False
                event.stop()
        elif event.key == 'down':
            if ol.display and self._ac_items and self.history_cursor == len(self.cmd_history):
                cur = ol.highlighted or 0
                ol.highlighted = (cur + 1) % min(10, len(self._ac_items))
                event.stop()
                return
            if self.cmd_history:
                if self.history_cursor < len(self.cmd_history) - 1:
                    self.history_cursor += 1
                    val = self.cmd_history[self.history_cursor]
                else:
                    self.history_cursor = len(self.cmd_history)
                    val = ''
                self._suppress_ac = True
                cmd_input.value = val
                cmd_input.cursor_position = len(val)
                self._suppress_ac = False
                ol.display = False
                event.stop()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == 'score-filter':
            self.score_filter_text = event.value.strip().lower()
            self._refresh_scoreboard()
        elif event.input.id == 'cmd-input' and not self._suppress_ac:
            self._update_completions(event.value)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option_list.id == 'cmd-complete' and event.option.id is not None:
            self._apply_completion(int(event.option.id))
            self.query_one('#cmd-input', Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != 'cmd-input':
            return
        raw = event.value.strip()
        self._suppress_ac = True
        event.input.value = ''
        self._suppress_ac = False
        self.query_one('#cmd-complete', OptionList).display = False
        if not raw:
            return
        self.cmd_history.append(raw)
        self.history_cursor = len(self.cmd_history)
        self.session.execute_command(raw)
        if raw.lstrip('/').startswith('trigger ') and self._has_tick_work():
            self.session.step_tick(1)
        if self.session.world.blocks and not self.session.world.slice_bounds(self.axis, self.slice_coord):
            self.action_world_fit()
        self.refresh_all()
        self._maybe_open_dialog()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ''
        if bid == 'btn-axis':
            self.action_cycle_axis()
        elif bid == 'btn-slice-prev':
            self.action_slice_prev()
        elif bid == 'btn-slice-next':
            self.action_slice_next()
        elif bid == 'btn-chunk':
            self.action_next_chunk()
        elif bid == 'btn-fit':
            self.action_world_fit()
        elif bid.startswith('pane-btn-'):
            tgt = bid[len('pane-btn-'):]
            if tgt == 'side':
                self.action_toggle_side()
            elif tgt == 'zoom':
                self.action_toggle_zoom()
            elif tgt == 'reset':
                self._handle_panel_command('reset')
            elif tgt == 'speed':
                self.action_open_speed()
            elif tgt in PANE_NAMES:
                self._handle_panel_command(f'toggle {tgt}')

    # ---------------- 内联点击 & Dialog 弹窗 ----------------
    def action_chat_click(self, action_id: int) -> None:
        if action_id < 0 or action_id >= len(self._chat_actions):
            return
        btn = self._chat_actions[action_id]
        kind, payload = self.session.trigger_click(btn)
        if kind == 'suggest':
            inp = self.query_one('#cmd-input', Input)
            self._suppress_ac = True
            inp.value = str(payload)
            inp.cursor_position = len(inp.value)
            self._suppress_ac = False
            inp.focus()
            self._refresh_console()
            return
        if kind == 'copy':
            self.copy_to_clipboard(str(payload))
            self.session.emit('info', f'Copied to clipboard: {payload}')
            self._refresh_console()
            return
        if (
            kind == 'ran'
            and str(payload).lstrip('/').startswith('trigger ')
            and self._has_tick_work()
        ):
            self.session.step_tick(1)
        self.refresh_all()
        self._maybe_open_dialog()

    def _maybe_open_dialog(self) -> None:
        if self._dialog_modal_open or self.session.active_dialog is None:
            return
        did, spec = self.session.active_dialog
        self._dialog_modal_open = True

        def _on_dismiss(result: tuple[dict[str, Any], dict[str, Any] | None] | None) -> None:
            self._dialog_modal_open = False
            if result is None:
                self.session.active_dialog = None
                self.session.emit('info', f'Dialog {did} cancelled')
                self._refresh_console()
                return
            vals, act_spec = result
            kind, payload = self.session.submit_dialog(vals, act_spec)
            if kind == 'suggest':
                inp = self.query_one('#cmd-input', Input)
                self._suppress_ac = True
                inp.value = str(payload)
                inp.cursor_position = len(inp.value)
                self._suppress_ac = False
                inp.focus()
            elif (
                kind == 'ran'
                and not self._autotick
                and self._has_tick_work()
            ):
                self.session.step_tick(1)
            self.refresh_all()
            if kind == 'dialog' or self.session.active_dialog is not None:
                self._maybe_open_dialog()

        self.push_screen(McDialogScreen(did, spec), _on_dismiss)

    # ---------------- Actions ----------------
    def action_reload_pack(self) -> None:
        self._last_chat_idx = 0
        self._chat_actions.clear()
        self._world_auto_fit = True
        self.query_one('#console-log', VerticalScroll).remove_children()
        self.session.execute_command(':reload')
        self._last_chat_epoch = self.session.chat_epoch
        self.action_world_fit()
        self.refresh_all()
        self._maybe_open_dialog()

    def action_tick_one(self) -> None:
        self.session.step_tick(1)
        self.refresh_all()
        self._maybe_open_dialog()

    def action_tick_ten(self) -> None:
        self.session.step_tick(10)
        self.refresh_all()
        self._maybe_open_dialog()

    def action_toggle_autotick(self) -> None:
        self._autotick = not self._autotick
        tier = SPEED_TIERS[self.speed_idx]
        if self._autotick:
            self._autotick_timer = self.set_interval(tier.interval, self._on_autotick)
            self.session.emit('info', f'AutoTick enabled ({tier.mult:g}x, {tier.ticks_per_step} tick(s)/{int(tier.interval * 1000)}ms)')
        else:
            if self._autotick_timer is not None:
                self._autotick_timer.stop()
                self._autotick_timer = None
            self.session.emit('info', 'AutoTick paused')
        self._refresh_console()

    def _on_autotick(self) -> None:
        if not self._autotick or self._dialog_modal_open:
            return
        if not self._has_tick_work():
            self.session.step_tick(self.session.ticks_per_step)
            self._update_subtitle()
            self._refresh_console()
            return
        t_start = time.monotonic()
        for step in range(self.session.ticks_per_step):
            self.session.step_tick(1)
            if not self._has_tick_work():
                break
            if step >= 0 and (time.monotonic() - t_start) >= 0.08:
                break
        now = time.monotonic()
        self._update_subtitle()
        self._refresh_console()
        if self.session.score_deltas or (now - self._last_aux_refresh) >= 0.15:
            self._refresh_world()
            self._refresh_scoreboard()
        if (now - self._last_nbt_refresh) >= 0.25:
            self._refresh_nbt()

    def _apply_speed(self, idx: int, quiet: bool = False) -> None:
        self.speed_idx = max(0, min(MAX_SPEED_IDX, int(idx)))
        tier = SPEED_TIERS[self.speed_idx]
        self.session.set_speed(tier.mult, tier.ticks_per_step, tier.cmd_cap)
        if self._autotick:
            if self._autotick_timer is not None:
                self._autotick_timer.stop()
            self._autotick_timer = self.set_interval(tier.interval, self._on_autotick)

        btn = self.query_one('#pane-btn-speed', Button)
        if tier.ultrafast:
            if self._ultra_timer is None:
                self._ultra_timer = self.set_interval(0.08, self._on_ultra_shimmer)
            btn.label = _rainbow_shimmer('⚡ULTRAFAST', self._ultra_phase)
        else:
            if self._ultra_timer is not None:
                self._ultra_timer.stop()
                self._ultra_timer = None
            btn.label = f'Speed: {tier.mult:g}x'

        if not quiet:
            self.session.emit(
                'title' if tier.ultrafast else 'info',
                f'Speed: {tier.mult:g}x {tier.label} (batch={tier.ticks_per_step} tick(s), cmd_cap={tier.cmd_cap:,})',
            )
        self.refresh_all()

    def _on_ultra_shimmer(self) -> None:
        if not SPEED_TIERS[self.speed_idx].ultrafast:
            return
        self._ultra_phase = (self._ultra_phase + 1) % 120
        try:
            self.query_one('#pane-btn-speed', Button).label = _rainbow_shimmer('⚡ULTRAFAST', self._ultra_phase)
        except Exception:
            pass

    def _handle_speed_command(self, body: str) -> None:
        arg = body.strip().lower()
        if not arg:
            self.action_open_speed()
            return
        if arg in ('max', 'ultrafast', 'ultra'):
            self._apply_speed(MAX_SPEED_IDX)
            return
        try:
            val = float(arg.rstrip('x'))
        except ValueError:
            self.session.emit('warn', f'Usage: :speed <0.25|0.5|1|2|4|8|16|32|64|max> (got {body!r})')
            self._refresh_console()
            return
        best = min(range(len(SPEED_TIERS)), key=lambda i: abs(SPEED_TIERS[i].mult - val))
        self._apply_speed(best)

    def action_open_speed(self) -> None:
        def _on_close(new_idx: int | None) -> None:
            if new_idx is not None:
                self._apply_speed(new_idx)

        self.push_screen(SpeedModalScreen(self.speed_idx), _on_close)

    def action_validate_pack(self) -> None:
        self.session.execute_command(':validate')
        self._refresh_console()

    def action_toggle_side(self) -> None:
        side_open = self.visible_panes['world'] or self.visible_panes['nbt']
        self.zoom_pane = None
        if side_open:
            self.visible_panes['world'] = False
            self.visible_panes['nbt'] = False
            if not (self.visible_panes['console'] or self.visible_panes['scoreboard']):
                self.visible_panes['console'] = True
        else:
            self.visible_panes['world'] = True
            self.visible_panes['nbt'] = True
        self._apply_layout()

    def action_toggle_zoom(self) -> None:
        if self.zoom_pane is not None:
            self.zoom_pane = None
        else:
            self.zoom_pane = self._active_pane_name()
        self._apply_layout()

    def action_shrink_col(self) -> None:
        self.set_split_ratio('main', self.col_ratio - 0.05)

    def action_grow_col(self) -> None:
        self.set_split_ratio('main', self.col_ratio + 0.05)

    def action_shrink_row(self) -> None:
        tgt = 'right' if self._active_pane_name() in ('world', 'nbt') else 'left'
        self.set_split_ratio(tgt, self.get_split_ratio(tgt) - 0.05)

    def action_grow_row(self) -> None:
        tgt = 'right' if self._active_pane_name() in ('world', 'nbt') else 'left'
        self.set_split_ratio(tgt, self.get_split_ratio(tgt) + 0.05)

    def action_handle_escape(self) -> None:
        if self._dialog_modal_open:
            return
        ol = self.query_one('#cmd-complete', OptionList)
        if ol.display:
            ol.display = False
            return
        self.query_one('#score-table', DataTable).focus()

    def action_slice_prev(self) -> None:
        self._world_auto_fit = False
        self.slice_coord -= 1
        self._refresh_world()

    def action_slice_next(self) -> None:
        self._world_auto_fit = False
        self.slice_coord += 1
        self._refresh_world()

    def action_cycle_axis(self) -> None:
        order = ('XZ', 'XY', 'ZY')
        self.axis = order[(order.index(self.axis) + 1) % len(order)]
        self._world_auto_fit = True
        slices = self.session.world.populated_slices(self.axis)
        if slices:
            self.slice_coord = slices[len(slices) // 2]
        self._refresh_world()

    def action_next_chunk(self) -> None:
        chunks = self.session.world.populated_chunks()
        if not chunks:
            self.chunk_filter = None
        elif self.chunk_filter is None:
            self.chunk_idx = 0
            self.chunk_filter = chunks[0]
        else:
            self.chunk_idx += 1
            if self.chunk_idx >= len(chunks):
                self.chunk_filter = None
            else:
                self.chunk_filter = chunks[self.chunk_idx]
        self._refresh_world()

    def action_world_fit(self) -> None:
        self._world_auto_fit = True
        self.chunk_filter = None
        slices = self.session.world.populated_slices(self.axis)
        if slices and self.slice_coord not in slices:
            self.slice_coord = slices[0]
        self._refresh_world()

    # ---------------- Renderers ----------------
    def _update_subtitle(self) -> None:
        pack_name = os.path.basename(self.session.pack_path) if self.session.pack_path else '<empty>'
        tier = SPEED_TIERS[self.speed_idx]
        spd = '⚡ULTRAFAST(64x)' if tier.ultrafast else f'{tier.mult:g}x'
        self.sub_title = (
            f'MC 26.3 | {pack_name} | {spd} | tick={self.session.tick} | '
            f'cmds={self.session.last_tick_cmds} (peak={self.session.peak_tick_cmds}/{self.session.max_commands_per_tick}) | '
            f'blocks={len(self.session.world.blocks)}'
        )

    def refresh_all(self) -> None:
        self._update_subtitle()
        self._refresh_console()
        self._refresh_world()
        self._refresh_scoreboard()
        self._refresh_nbt()

    def _refresh_console(self) -> None:
        log = self.query_one('#console-log', VerticalScroll)
        hist = self.session.chat_history
        if self._last_chat_epoch != self.session.chat_epoch or self._last_chat_idx > len(hist):
            for child in list(log.children):
                child.remove()
            self._chat_actions.clear()
            self._last_chat_idx = 0
            self._last_chat_epoch = self.session.chat_epoch
        elif len(hist) - self._last_chat_idx > MAX_CHAT_LINES:
            for child in list(log.children):
                child.remove()
            self._last_chat_idx = len(hist) - MAX_CHAT_LINES

        new_widgets: list[Static] = []
        for ev in hist[self._last_chat_idx:]:
            hover_hints: list[str] = []
            if ev.rendered is not None and ev.rendered.spans:
                t = Text()
                local_gids: dict[int, int] = {}
                for idx, btn in enumerate(ev.rendered.buttons):
                    gid = len(self._chat_actions)
                    self._chat_actions.append(btn)
                    local_gids[idx] = gid
                for sp in ev.rendered.spans:
                    start = len(t)
                    style = sp.style
                    if sp.click_idx is not None and 'underline' not in style:
                        style = f'{style} underline'
                    t.append(sp.text, style=style)
                    if sp.click_idx is not None and sp.click_idx in local_gids:
                        t.apply_meta({'@click': f'app.chat_click({local_gids[sp.click_idx]})'}, start, len(t))
                    if sp.hover_text and sp.hover_text not in hover_hints:
                        hover_hints.append(sp.hover_text)
            else:
                col = {'error': 'red1', 'warn': 'yellow1', 'info': 'cyan', 'title': 'gold1'}.get(ev.kind, 'white')
                t = Text(ev.text, style=col)

            msg_id = f'chat-msg-{self._chat_widget_seq}'
            self._chat_widget_seq += 1
            self._last_chat_idx += 1
            lbl = Static(t, id=msg_id, classes='chat-line')
            if hover_hints:
                lbl.tooltip = ' | '.join(hover_hints)
            new_widgets.append(lbl)

        if new_widgets:
            excess = len(log.children) + len(new_widgets) - MAX_CHAT_LINES
            if excess > 0:
                for child in list(log.children)[:excess]:
                    child.remove()
            log.mount(*new_widgets)
            log.scroll_end(animate=False)
            self.call_after_refresh(log.scroll_end, animate=False)

    def _refresh_world(self) -> None:
        world = self.session.world
        info = self.query_one('#world-slice-info', Static)
        grid_w = self.query_one('#world-grid', Static)
        axis_lbl = {'XZ': f'Y={self.slice_coord}', 'XY': f'Z={self.slice_coord}', 'ZY': f'X={self.slice_coord}'}[self.axis]
        chunks = world.populated_chunks()
        c_lbl = f'c({self.chunk_filter[0]},{self.chunk_filter[1]})' if self.chunk_filter else f'all({len(chunks)}ch)'
        info.update(f'{self.axis} {axis_lbl} [{c_lbl}] blk={len(world.blocks)}')

        if not world.blocks:
            if self.session.scheduled:
                nxt = min(self.session.scheduled)
                fns = ', '.join(self.session.scheduled[nxt][:3])
                grid_w.update(Text(
                    f'World is empty (scheduled @ tick {nxt}: {fns}).\n'
                    'Press F4 (AutoTick) or F2/F3 to run ticks (F6 for Speed).',
                    style='dim',
                ))
            else:
                grid_w.update(Text('World is empty. Run /setblock, /fill, or /function ... to place blocks.', style='dim'))
            return

        if self.chunk_filter is not None and self.axis == 'XZ':
            cx, cz = self.chunk_filter
            u0, u1 = cx * 16, cx * 16 + 15
            v0, v1 = cz * 16, cz * 16 + 15
        else:
            sb = world.slice_bounds(self.axis, self.slice_coord)
            if sb is None and self._world_auto_fit:
                slices = world.populated_slices(self.axis)
                if slices:
                    self.slice_coord = slices[len(slices) // 2]
                    axis_lbl = {'XZ': f'Y={self.slice_coord}', 'XY': f'Z={self.slice_coord}', 'ZY': f'X={self.slice_coord}'}[self.axis]
                    info.update(f'{self.axis} {axis_lbl} [{c_lbl}] blk={len(world.blocks)}')
                    sb = world.slice_bounds(self.axis, self.slice_coord)
            if sb is None:
                slices = world.populated_slices(self.axis)
                hint = f'Non-empty slices for {self.axis}: {slices[:12]}'
                grid_w.update(Text(f'No blocks on {self.axis} {axis_lbl}.\n{hint}', style='yellow'))
                return
            u0, u1, v0, v1 = sb
            u0 -= 1
            u1 += 1
            v0 -= 1
            v1 += 1
            if u1 - u0 + 1 > MAX_VIEW_W:
                u1 = u0 + MAX_VIEW_W - 1
            if v1 - v0 + 1 > MAX_VIEW_H:
                v1 = v0 + MAX_VIEW_H - 1

        rows = world.slice_grid(self.axis, self.slice_coord, u0, u1, v0, v1)
        legend: dict[str, tuple[str, str]] = {}
        out = Text()
        v_w = max(4, len(str(v0)), len(str(v1)))

        out.append(' ' * (v_w + 1), style='dim')
        for u in range(u0, u1 + 1):
            if self.axis in ('XZ', 'XY') and u % 16 == 0:
                out.append('|', style='bold bright_cyan')
            elif abs(u) % 5 == 0:
                out.append(str(abs(u) % 10), style='cyan')
            else:
                out.append(' ', style='dim')
        out.append(f'  [{u0}..{u1}]\n', style='dim')

        for vi, row in enumerate(rows):
            v = v0 + vi
            is_chunk_edge = (self.axis == 'XZ' and v % 16 == 0)
            out.append(f'{v:>{v_w}} ', style='bold bright_cyan' if is_chunk_edge else 'dim')
            for ui, st in enumerate(row):
                u = u0 + ui
                if st is None or st.is_air():
                    is_seam = (self.axis in ('XZ', 'XY') and u % 16 == 0) or is_chunk_edge
                    out.append('+' if is_seam else '·', style='grey27')
                else:
                    glyph, color, label = block_visual(st.block_id, st.props)
                    legend[label] = (glyph, color)
                    out.append(glyph, style=color)
            out.append('\n')

        if legend:
            out.append('\nLegend: ', style='bold')
            for idx, (lbl, (gl, col)) in enumerate(sorted(legend.items())):
                if idx:
                    out.append('  ')
                out.append(gl, style=col)
                out.append(f'={lbl}', style='grey74')
        grid_w.update(out)

    def _refresh_scoreboard(self) -> None:
        self._last_aux_refresh = time.monotonic()
        table = self.query_one('#score-table', DataTable)
        table.clear()
        snap = self.session.vm.score.snapshot()
        deltas = self.session.score_deltas
        flt = self.score_filter_text
        for (obj, holder), val in sorted(snap.items()):
            if flt and flt not in obj.lower() and flt not in holder.lower():
                continue
            d = deltas.get((obj, holder), 0)
            if d > 0:
                d_txt = Text(f'+{d}', style='green1')
            elif d < 0:
                d_txt = Text(str(d), style='red1')
            else:
                d_txt = Text('', style='dim')
            table.add_row(Text(obj), Text(holder), str(val), d_txt)

    def _refresh_nbt(self) -> None:
        self._last_nbt_refresh = time.monotonic()
        tree = self.query_one('#nbt-tree', Tree)
        root = tree.root
        root.remove_children()

        st_node = root.add(Text(f'storage ({len(self.session.vm.store.roots)})'), expand=True)
        for ns in sorted(self.session.vm.store.roots):
            data = self.session.vm.store.roots[ns]
            ns_node = st_node.add(Text(f'{ns} ({len(data)} keys)'), expand=(ns != 'std:vm'))
            self._populate_nbt_node(ns_node, data, depth=0)

        blocks = self.session.world.blocks
        blk_root = root.add(Text(f'blocks ({len(blocks)})'), expand=len(blocks) <= 64)
        by_chunk: dict[tuple[int, int], list[tuple[tuple[int, int, int], Any]]] = {}
        for pos, state in sorted(blocks.items()):
            by_chunk.setdefault((pos[0] // 16, pos[2] // 16), []).append((pos, state))
        for ck, items in sorted(by_chunk.items()):
            ck_node = blk_root.add(Text(f'chunk ({ck[0]}, {ck[1]}) [{len(items)} blocks]'))
            for pos, state in items[:48]:
                tag = f'{pos} {state.block_id}'
                if state.props:
                    tag += f' {state.props}'
                if state.nbt:
                    b_node = ck_node.add(Text(tag), expand=True)
                    self._populate_nbt_node(b_node, state.nbt, depth=0)
                else:
                    ck_node.add_leaf(Text(tag))
            if len(items) > 48:
                ck_node.add_leaf(Text(f'... ({len(items) - 48} more blocks)'))

        pl_node = root.add(Text('player (@s)'))
        self._populate_nbt_node(pl_node, self.session.player_entity, depth=0)

        if self.session.scheduled:
            sc_node = root.add(Text(f'schedule ({len(self.session.scheduled)} ticks)'), expand=True)
            for t_due in sorted(self.session.scheduled)[:16]:
                sc_node.add_leaf(Text(f'tick {t_due}: {self.session.scheduled[t_due]}'))

        if self.session.active_posteffects:
            pe_node = root.add(Text(f'posteffects ({len(self.session.active_posteffects)})'), expand=True)
            for eff in self.session.active_posteffects:
                pe_node.add_leaf(Text(eff))

        root.expand()

    def _populate_nbt_node(self, parent: Any, val: Any, depth: int = 0) -> None:
        if depth >= 5:
            parent.add_leaf(Text(repr(val)[:120]))
            return
        if isinstance(val, dict):
            keys = sorted(val.keys())
            for k in keys[:MAX_DICT_DIRECT]:
                v = val[k]
                if isinstance(v, (dict, list)):
                    lbl = f'{k}: dict[{len(v)}]' if isinstance(v, dict) else f'{k}: list[{len(v)}]'
                    child = parent.add(Text(lbl))
                    self._populate_nbt_node(child, v, depth + 1)
                else:
                    parent.add_leaf(Text(f'{k}: {v!r}'))
            if len(keys) > MAX_DICT_DIRECT:
                parent.add_leaf(Text(f'... ({len(keys) - MAX_DICT_DIRECT:,} more keys omitted)'))
        elif isinstance(val, list):
            n = len(val)
            if n <= MAX_LIST_DIRECT:
                for idx, item in enumerate(val):
                    if isinstance(item, (dict, list)):
                        child = parent.add(Text(f'[{idx}]'))
                        self._populate_nbt_node(child, item, depth + 1)
                    else:
                        parent.add_leaf(Text(f'[{idx}]: {item!r}'))
            else:
                max_chunks = 6
                for ci in range(max_chunks):
                    s = ci * LIST_CHUNK_SIZE
                    if s >= n:
                        break
                    e = min(n, s + LIST_CHUNK_SIZE)
                    preview = ', '.join(repr(x) for x in val[s:min(s + 8, e)])
                    cnode = parent.add(Text(f'[{s}..{e - 1}] ({preview}...)'))
                    for idx in range(s, min(s + 16, e)):
                        cnode.add_leaf(Text(f'[{idx}]: {val[idx]!r}'))
                if n > max_chunks * LIST_CHUNK_SIZE:
                    parent.add_leaf(Text(f'... ({n - max_chunks * LIST_CHUNK_SIZE:,} more elements omitted)'))


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, 'reconfigure'):
                stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError, OSError):
            pass

    parser = argparse.ArgumentParser(description='McfInterp Minecraft 26.3 Datapack Console & TUI')
    parser.add_argument('pack', nargs='*', help='Datapack directory or .zip path')
    parser.add_argument('--validate', action='store_true', help='Run MC 26.3 static validation and exit')
    args = parser.parse_args(sys.argv[1:] if argv is None else argv[1:])

    pack_path = ' '.join(args.pack).strip() if args.pack else None
    if pack_path and len(pack_path) >= 2 and pack_path[0] == pack_path[-1] and pack_path[0] in ('"', "'"):
        pack_path = pack_path[1:-1]
    if not pack_path:
        default_demo = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'examples', 'demo_26_3')
        if os.path.isdir(default_demo):
            pack_path = default_demo

    if args.validate:
        if not pack_path:
            print('Error: specify a datapack directory or .zip path', file=sys.stderr)
            return 2
        try:
            bundle = load_bundle(pack_path)
        except (OSError, zipfile.BadZipFile, ValueError) as exc:
            print(f'Error loading datapack: {exc}', file=sys.stderr)
            return 2
        report = validate_datapack(bundle)
        print(report.format_text())
        return 0 if report.ok else 1

    try:
        session = ConsoleSession(pack_path)
    except (OSError, zipfile.BadZipFile, ValueError) as exc:
        print(f'Error loading datapack: {exc}', file=sys.stderr)
        return 2
    app = McfConsoleApp(session)
    app.run()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
