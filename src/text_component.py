# -*- coding: utf-8 -*-
"""Minecraft 26.3（1.21.5+）文本组件解析与渲染器。

支持 JSON 与 SNBT 组件、storage NBT 插值（带 MC 26.3 的 64k 求值上限）、
score 插值、`click_event`（`run_command`/`suggest_command`/`open_url`/`copy_to_clipboard`/`show_dialog`/`custom`）、
`hover_event`（`show_text`）与旧版 `clickEvent`/`hoverEvent` 弃用告警。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from typing import Any

from .nbtpath import Missing
from .snbt import snbt

MAX_COMPONENT_EVALS = 64_000


@dataclass
class ClickButton:
    label: str
    action: str
    command: str = ''
    url: str = ''
    custom_id: str = ''
    copy_value: str = ''
    page: int | None = None
    dialog: Any = None
    hover_text: str = ''


@dataclass
class TextSpan:
    text: str
    style: str
    click_idx: int | None = None
    hover_text: str = ''


@dataclass
class RenderedMessage:
    plain: str
    spans: list[TextSpan] = field(default_factory=list)
    buttons: list[ClickButton] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def parse_text_component(raw: str) -> Any:
    s = raw.strip()
    if not s:
        return ''
    try:
        return json.loads(s)
    except Exception:
        return snbt(s)


def flatten_plain_text(comp: Any) -> str:
    """将任意文本组件扁平化为纯文本（用于 Dialog 标题、正文与 hover 提示）。"""
    if comp is None:
        return ''
    if isinstance(comp, list):
        return ''.join(flatten_plain_text(x) for x in comp)
    if isinstance(comp, dict):
        base = ''
        if 'text' in comp:
            base = str(comp['text'])
        elif 'translate' in comp:
            base = str(comp['translate'])
        return base + ''.join(flatten_plain_text(x) for x in comp.get('extra', ()))
    return str(comp)


_MC_COLOR_TO_RICH: dict[str, str] = {
    'black': 'black',
    'dark_blue': 'blue3',
    'dark_green': 'green4',
    'dark_aqua': 'cyan3',
    'dark_red': 'red3',
    'dark_purple': 'purple3',
    'gold': 'gold1',
    'gray': 'grey70',
    'grey': 'grey70',
    'dark_gray': 'grey42',
    'dark_grey': 'grey42',
    'blue': 'dodger_blue1',
    'green': 'green1',
    'aqua': 'cyan1',
    'bright_aqua': 'bright_cyan',
    'red': 'red1',
    'light_purple': 'magenta1',
    'yellow': 'yellow1',
    'white': 'white',
}


def _format_style(comp: dict[str, Any]) -> str:
    parts: list[str] = []
    col = comp.get('color')
    if isinstance(col, str):
        parts.append(_MC_COLOR_TO_RICH.get(col, col if col.startswith('#') else 'white'))
    if comp.get('bold'):
        parts.append('bold')
    if comp.get('italic'):
        parts.append('italic')
    if comp.get('underlined'):
        parts.append('underline')
    return ' '.join(parts) if parts else 'white'


def render_text_component(raw_or_obj: Any, store: Any, score: Any) -> RenderedMessage:
    obj = parse_text_component(raw_or_obj) if isinstance(raw_or_obj, str) else raw_or_obj
    spans: list[TextSpan] = []
    buttons: list[ClickButton] = []
    warnings: list[str] = []
    eval_budget = [0]

    def tick_eval() -> bool:
        eval_budget[0] += 1
        if eval_budget[0] > MAX_COMPONENT_EVALS:
            if 'Exceeded MC 26.3 64k text component resolution cap' not in warnings:
                warnings.append('Exceeded MC 26.3 64k text component resolution cap')
            return False
        return True

    def resolve_nbt(ns: str, path: str, sep: str) -> str:
        if not tick_eval():
            return ''
        if path.endswith('[]'):
            try:
                val = store.get(ns, path[:-2])
            except Missing:
                return ''
            if isinstance(val, list):
                out = []
                for item in val:
                    if not tick_eval():
                        break
                    out.append(str(item))
                return sep.join(out)
            return str(val)
        try:
            val = store.get(ns, path)
            if isinstance(val, list):
                return sep.join(str(x) for x in val[:MAX_COMPONENT_EVALS])
            return '' if val is None else str(val)
        except Missing:
            return ''

    def _resolve_node_meta(
        node: dict[str, Any],
        inherited_style: str,
        inherited_click: int | None,
        inherited_hover: str,
    ) -> tuple[str, int | None, str, str]:
        style = _format_style(node) if any(k in node for k in ('color', 'bold', 'italic', 'underlined')) else inherited_style

        hover_txt = inherited_hover
        he = node.get('hover_event')
        if isinstance(he, dict):
            hact = str(he.get('action', '')).removeprefix('minecraft:')
            if hact == 'show_text':
                hover_txt = flatten_plain_text(he.get('value', he.get('contents', '')))
            elif hact == 'show_item':
                hover_txt = f"Item: {he.get('id', he.get('item', ''))}"
            elif hact == 'show_entity':
                hover_txt = f"Entity: {he.get('name', he.get('id', ''))}"

        if 'clickEvent' in node:
            warnings.append("Deprecated 'clickEvent' ignored in MC 26.3; use 'click_event' + 'command'")
        if 'hoverEvent' in node:
            warnings.append("Deprecated 'hoverEvent' in MC 26.3; use 'hover_event'")

        text = ''
        if 'text' in node:
            text = str(node['text'])
        elif 'storage' in node and 'nbt' in node:
            sep = str(node.get('separator', ''))
            text = resolve_nbt(str(node['storage']), str(node['nbt']), sep)
        elif 'score' in node and isinstance(node['score'], dict):
            sc = node['score']
            text = str(score.get(str(sc.get('name', '@s')), sc.get('objective')))
        elif 'translate' in node:
            text = str(node['translate'])

        click_idx = inherited_click
        ce = node.get('click_event')
        if isinstance(ce, dict):
            act = str(ce.get('action', '')).removeprefix('minecraft:')
            cmd = str(ce.get('command', '') or ce.get('value', '')) if act in ('run_command', 'suggest_command') else str(ce.get('command', ''))
            url = str(ce.get('url', '') or ce.get('value', '')) if act == 'open_url' else str(ce.get('url', ''))
            cid = str(ce.get('id', ''))
            copy_val = str(ce.get('value', ''))
            page_raw = ce.get('page')
            page = int(page_raw) if page_raw is not None else None
            dlg = ce.get('dialog')
            lbl = (
                text.strip()
                or flatten_plain_text(node).strip()
                or cmd
                or cid
                or str(dlg or '')
                or (f'page:{page}' if page is not None else '[btn]')
            )
            click_idx = len(buttons)
            buttons.append(ClickButton(
                label=lbl,
                action=act,
                command=cmd,
                url=url,
                custom_id=cid,
                copy_value=copy_val,
                page=page,
                dialog=dlg,
                hover_text=hover_txt,
            ))
        return style, click_idx, hover_txt, text

    def visit(
        node: Any,
        inherited_style: str = 'white',
        inherited_click: int | None = None,
        inherited_hover: str = '',
    ) -> str:
        if not tick_eval():
            return ''
        if isinstance(node, list):
            if not node:
                return ''
            first = node[0]
            if isinstance(first, dict):
                f_style, f_click, f_hover, f_text = _resolve_node_meta(first, inherited_style, inherited_click, inherited_hover)
                if f_text:
                    spans.append(TextSpan(text=f_text, style=f_style, click_idx=f_click, hover_text=f_hover))
                first_extra = ''.join(visit(ex, f_style, f_click, f_hover) for ex in first.get('extra', ()))
                rest_acc = ''.join(visit(item, f_style, f_click, f_hover) for item in node[1:])
                return f_text + first_extra + rest_acc
            return ''.join(visit(item, inherited_style, inherited_click, inherited_hover) for item in node)
        if not isinstance(node, dict):
            s = '' if node is None else str(node)
            if s:
                spans.append(TextSpan(text=s, style=inherited_style, click_idx=inherited_click, hover_text=inherited_hover))
            return s

        style, click_idx, hover_txt, text = _resolve_node_meta(node, inherited_style, inherited_click, inherited_hover)
        if text:
            spans.append(TextSpan(text=text, style=style, click_idx=click_idx, hover_text=hover_txt))

        extra_acc = [visit(ex, style, click_idx, hover_txt) for ex in node.get('extra', ())]
        return text + ''.join(extra_acc)

    plain = visit(obj)
    return RenderedMessage(plain=plain, spans=spans, buttons=buttons, warnings=warnings)
