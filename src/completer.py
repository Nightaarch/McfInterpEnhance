# -*- coding: utf-8 -*-
"""Minecraft 26.3 与控制台元命令的上下文感知补全器（弹出候选 + Textual Suggester）。"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from textual.suggester import Suggester

from .commands import split_top_spans

if TYPE_CHECKING:
    from .sim_host import ConsoleSession

MC_COMMANDS: tuple[tuple[str, str], ...] = (
    ('function', 'Run datapack function or #tag'),
    ('setblock', 'Place block (x y z block [mode])'),
    ('fill', 'Fill region (x1 y1 z1 x2 y2 z2 block [mode])'),
    ('clone', 'Clone region (x1..z2 dx dy dz [mode])'),
    ('place', 'Place structure template (template <id> [x y z] [rot] [mirror])'),
    ('forceload', 'Force-load chunks (add/remove/query)'),
    ('scoreboard', 'Manage objectives & scores'),
    ('data', 'Read/modify storage/block/entity NBT'),
    ('execute', 'Execute conditional/context command'),
    ('schedule', 'Schedule or clear delayed function'),
    ('trigger', 'Trigger player-callable scoreboard'),
    ('compute', 'MC 26.3 evaluate number_provider'),
    ('posteffect', 'MC 26.3 toggle screen shader'),
    ('dialog', 'MC 26.3 show/clear interactive dialog'),
    ('tellraw', 'Send JSON/SNBT chat message'),
    ('title', 'Send title/subtitle/actionbar'),
    ('say', 'Broadcast chat text'),
    ('give', 'Give item stack (count <= 99)'),
    ('clear', 'Clear player inventory'),
    ('tp', 'Move execution position'),
    ('tag', 'Add/remove entity tag'),
    ('random', 'Roll random value'),
)

META_COMMANDS: tuple[tuple[str, str], ...] = (
    (':tick', 'Advance N ticks (:tick 5)'),
    (':speed', 'Set speed multiplier (:speed 4 | max)'),
    (':validate', 'Run MC 26.3 static validator'),
    (':reload', 'Reload current datapack'),
    (':load', 'Load datapack dir or .zip'),
    (':reset', 'Reset world & reload'),
    (':panel', 'Show/hide/zoom/resize TUI panes'),
    (':pred', 'Override predicate (:pred id 1)'),
    (':dialog', 'Submit active dialog (:dialog text)'),
    (':help', 'Show meta command help'),
)

MC_26_3_BLOCKS: tuple[str, ...] = (
    'minecraft:stone',
    'minecraft:stone_bricks',
    'minecraft:smooth_stone',
    'minecraft:deepslate',
    'minecraft:grass_block',
    'minecraft:dirt',
    'minecraft:oak_planks',
    'minecraft:poplar_log',
    'minecraft:poplar_planks',
    'minecraft:poplar_leaves',
    'minecraft:red_poplar_leaves',
    'minecraft:orange_poplar_leaves',
    'minecraft:yellow_poplar_leaves',
    'minecraft:red_wool_stairs',
    'minecraft:white_concrete_stairs',
    'minecraft:blue_cushion',
    'minecraft:straw_bed',
    'minecraft:glass',
    'minecraft:lectern',
    'minecraft:chest',
    'minecraft:redstone_lamp',
    'minecraft:redstone_block',
    'minecraft:water',
    'minecraft:air',
)

MC_ITEMS: tuple[str, ...] = (
    'minecraft:diamond',
    'minecraft:writable_book',
    'minecraft:golden_dandelion',
    'minecraft:name_tag',
    'minecraft:iron_sword',
    *MC_26_3_BLOCKS[:10],
)

POSTEFFECT_SHADERS: tuple[str, ...] = (
    'minecraft:creeper',
    'minecraft:spider',
    'minecraft:invert',
    'minecraft:blur',
    'minecraft:sobel',
    'minecraft:pencil',
    'minecraft:phosphor',
    'minecraft:bumpy',
)

COMPUTE_PROVIDERS: tuple[tuple[str, str], ...] = (
    ('{type:"minecraft:uniform",min:1,max:100}', 'Uniform integer range'),
    ('{type:"minecraft:constant",value:42}', 'Constant value'),
    ('{type:"minecraft:binomial",n:10,p:0.5}', 'Binomial trials'),
    ('{type:"minecraft:score",target:{name:"@s"},score:"demo_score"}', 'Score provider'),
)


def _filter_pairs(pairs: list[tuple[str, str]], prefix: str) -> list[tuple[str, str]]:
    low = prefix.lower()
    if not low:
        return pairs[:40]
    starts = [p for p in pairs if p[0].lower().startswith(low)]
    contains = [p for p in pairs if low in p[0].lower() and p not in starts]
    return (starts + contains)[:40]


def _complete_storage_path(root: Any, prefix: str) -> list[tuple[str, str]]:
    if not isinstance(root, dict):
        return []
    if '.' in prefix:
        parent_s, leaf_p = prefix.rsplit('.', 1)
        cur: Any = root
        for part in parent_s.split('.'):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                return []
        if not isinstance(cur, dict):
            return []
        cands = [(f'{parent_s}.{k}', type(v).__name__) for k, v in sorted(cur.items())]
        return _filter_pairs(cands, prefix)
    cands = [(k, type(v).__name__) for k, v in sorted(root.items())]
    return _filter_pairs(cands, prefix)


def complete_command(text: str, session: ConsoleSession | None) -> tuple[int, list[tuple[str, str]]]:
    """返回 (替换起点偏移, [(候选文本, 说明), ...])。"""
    if not text:
        return 0, [('/' + k, d) for k, d in MC_COMMANDS[:12]] + list(META_COMMANDS[:6])

    if text.startswith(':'):
        return _complete_meta(text, session)

    has_slash = text.startswith('/')
    body = text[1:] if has_slash else text
    base_off = 1 if has_slash else 0

    spans = split_top_spans(body)
    trailing_space = len(body) > 0 and body[-1].isspace()

    # 正在输入命令名本身
    if not spans:
        return base_off, _filter_pairs(list(MC_COMMANDS), '')
    if len(spans) == 1 and not trailing_space:
        return base_off + spans[0][0], _filter_pairs(list(MC_COMMANDS), spans[0][2])

    cmd = spans[0][2].lower()
    toks = [t for _, _, t in spans]
    arg_idx = len(toks) - (0 if trailing_space else 1)
    cur_prefix = '' if trailing_space else toks[-1]
    tok_start = len(text) if trailing_space else (base_off + spans[-1][0])

    # execute ... run <递归命令>
    if cmd == 'execute' and 'run' in toks:
        ri = toks.index('run')
        if ri < len(toks) - 1 or (ri == len(toks) - 1 and trailing_space):
            run_start = spans[ri][1]
            while run_start < len(body) and body[run_start].isspace():
                run_start += 1
            sub_off, sub_items = complete_command('/' + body[run_start:], session)
            # 去掉补全里子调用带出来的 '/' 前缀偏移 (1)
            return base_off + run_start + max(0, sub_off - 1), sub_items

    if session is None:
        return tok_start, []

    bundle = session.bundle
    funcs = sorted(
        bundle.funcs.keys() if bundle else (),
        key=lambda x: ('_internal' in x or '/_' in x, x),
    )
    tags = sorted(bundle.function_tags.keys() if bundle else ())
    preds = sorted(bundle.predicates.keys() if bundle else ())
    dlgs = sorted(bundle.dialogs.keys() if bundle else ())
    structs = sorted(bundle.structures.keys() if bundle else ())
    objs = sorted(k for k in session.vm.score.table if k != '__default__')
    holders = sorted({h for d in session.vm.score.table.values() for h in d} | {'@s', '@a', '#ticks'})
    storage_ns = sorted(session.vm.store.roots.keys())

    if cmd == 'function' and arg_idx == 1:
        cands = [(f, 'fn') for f in funcs] + [(t, 'tag') for t in tags]
        return tok_start, _filter_pairs(cands, cur_prefix)

    if cmd == 'schedule':
        if arg_idx == 1:
            return tok_start, _filter_pairs([('function', 'Schedule call'), ('clear', 'Cancel scheduled')], cur_prefix)
        if arg_idx == 2:
            if toks[1] == 'clear':
                sched = sorted({fn for q in session.scheduled.values() for fn in q})
                cands = [(fn, 'scheduled') for fn in sched] + [(fn, 'fn') for fn in funcs]
                return tok_start, _filter_pairs(cands, cur_prefix)
            return tok_start, _filter_pairs([(f, 'fn') for f in funcs], cur_prefix)
        if arg_idx == 3 and toks[1] == 'function':
            return tok_start, _filter_pairs([('1t', '1 tick'), ('5t', '5 ticks'), ('20t', '1 second'), ('1s', '1 second')], cur_prefix)
        if arg_idx == 4 and toks[1] == 'function':
            return tok_start, _filter_pairs([('replace', 'Replace'), ('append', 'Append')], cur_prefix)

    if cmd == 'trigger':
        if arg_idx == 1:
            trigs = sorted(session.vm.score.enabled_triggers.keys())
            cands = [(o, 'trigger') for o in trigs] + [(o, 'obj') for o in objs if o not in trigs]
            return tok_start, _filter_pairs(cands, cur_prefix)
        if arg_idx == 2:
            return tok_start, _filter_pairs([('set', 'Set value'), ('add', 'Add delta')], cur_prefix)

    if cmd == 'scoreboard':
        if arg_idx == 1:
            return tok_start, _filter_pairs([('players', 'Modify scores'), ('objectives', 'Manage objectives')], cur_prefix)
        if toks[1] == 'objectives':
            if arg_idx == 2:
                return tok_start, _filter_pairs([('add', 'Add objective'), ('remove', 'Remove objective')], cur_prefix)
            if arg_idx == 3:
                return tok_start, _filter_pairs([(o, 'objective') for o in objs], cur_prefix)
            if arg_idx == 4 and toks[2] == 'add':
                return tok_start, _filter_pairs([('dummy', 'Dummy'), ('trigger', 'Player trigger')], cur_prefix)
        elif toks[1] == 'players':
            if arg_idx == 2:
                return tok_start, _filter_pairs([
                    ('set', 'Set score'), ('add', 'Add score'), ('remove', 'Subtract'),
                    ('get', 'Read score'), ('reset', 'Reset score'), ('enable', 'Enable trigger'),
                    ('operation', 'Score math'),
                ], cur_prefix)
            if arg_idx == 3:
                return tok_start, _filter_pairs([(h, 'holder') for h in holders], cur_prefix)
            if arg_idx == 4:
                return tok_start, _filter_pairs([(o, 'objective') for o in objs], cur_prefix)

    if cmd == 'data':
        if arg_idx == 1:
            return tok_start, _filter_pairs([('get', 'Read NBT'), ('modify', 'Modify NBT'), ('merge', 'Merge compound'), ('remove', 'Remove path')], cur_prefix)
        if arg_idx == 2:
            return tok_start, _filter_pairs([('storage', 'Storage NS'), ('block', 'Block entity'), ('entity', 'Player @s')], cur_prefix)
        if toks[2] == 'storage':
            if arg_idx == 3:
                return tok_start, _filter_pairs([(ns, 'storage') for ns in storage_ns], cur_prefix)
            if arg_idx == 4:
                return tok_start, _complete_storage_path(session.vm.store.roots.get(toks[3], {}), cur_prefix)
            if toks[1] == 'modify' and arg_idx == 5:
                return tok_start, _filter_pairs([('set', 'Assign'), ('merge', 'Merge'), ('append', 'Append')], cur_prefix)
            if toks[1] == 'modify' and arg_idx == 6:
                return tok_start, _filter_pairs([('value', 'SNBT literal'), ('from', 'Copy from'), ('string', 'Slice string')], cur_prefix)

    if cmd == 'dialog':
        if arg_idx == 1:
            return tok_start, _filter_pairs([('show', 'Show dialog'), ('clear', 'Close dialog')], cur_prefix)
        if arg_idx == 2 and toks[1] == 'show':
            return tok_start, _filter_pairs([('@s', 'Self'), ('@a', 'All players')], cur_prefix)
        if arg_idx == 3 and toks[1] == 'show':
            return tok_start, _filter_pairs([(d, 'dialog') for d in dlgs], cur_prefix)

    if cmd in ('setblock', 'fill', 'clone'):
        if cmd == 'setblock':
            if arg_idx in (1, 2, 3):
                return tok_start, _filter_pairs([('~', 'Relative'), ('64', 'Ground Y')], cur_prefix)
            if arg_idx == 4:
                return tok_start, _filter_pairs([(b, 'block') for b in MC_26_3_BLOCKS], cur_prefix)
            if arg_idx == 5:
                return tok_start, _filter_pairs([('replace', 'Replace'), ('keep', 'Keep air'), ('destroy', 'Destroy')], cur_prefix)
        elif cmd == 'fill':
            if 1 <= arg_idx <= 6:
                return tok_start, _filter_pairs([('~', 'Relative')], cur_prefix)
            if arg_idx == 7:
                return tok_start, _filter_pairs([(b, 'block') for b in MC_26_3_BLOCKS], cur_prefix)
            if arg_idx == 8:
                return tok_start, _filter_pairs([('replace', 'Replace'), ('hollow', 'Hollow box'), ('outline', 'Shell only'), ('keep', 'Keep air')], cur_prefix)

    if cmd == 'place':
        if arg_idx == 1:
            return tok_start, _filter_pairs([('template', 'Place .nbt structure template')], cur_prefix)
        if toks[1] == 'template':
            if arg_idx == 2:
                return tok_start, _filter_pairs([(s, 'structure') for s in structs], cur_prefix)
            if arg_idx in (3, 4, 5):
                return tok_start, _filter_pairs([('~', 'Relative'), ('0', 'Origin')], cur_prefix)
            if arg_idx == 6:
                return tok_start, _filter_pairs([
                    ('none', 'No rotation'), ('clockwise_90', '90 deg CW'),
                    ('180', '180 deg'), ('counterclockwise_90', '90 deg CCW'),
                ], cur_prefix)
            if arg_idx == 7:
                return tok_start, _filter_pairs([
                    ('none', 'No mirror'), ('left_right', 'Mirror Z'), ('front_back', 'Mirror X'),
                ], cur_prefix)

    if cmd == 'forceload' and arg_idx == 1:
        return tok_start, _filter_pairs([('add', 'Force-load chunk'), ('remove', 'Unload chunk'), ('query', 'Check chunk')], cur_prefix)

    if cmd == 'give':
        if arg_idx == 1:
            return tok_start, _filter_pairs([('@s', 'Self'), ('@a', 'All')], cur_prefix)
        if arg_idx == 2:
            return tok_start, _filter_pairs([(it, 'item') for it in MC_ITEMS], cur_prefix)

    if cmd == 'posteffect':
        if arg_idx == 1:
            return tok_start, _filter_pairs([('add', 'Enable shader'), ('remove', 'Disable shader'), ('clear', 'Clear all')], cur_prefix)
        if arg_idx == 2:
            return tok_start, _filter_pairs([('@s', 'Self'), ('@a', 'All')], cur_prefix)
        if arg_idx == 3 and toks[1] in ('add', 'remove'):
            return tok_start, _filter_pairs([(s, 'shader') for s in POSTEFFECT_SHADERS], cur_prefix)

    if cmd == 'compute':
        if arg_idx == 1:
            return tok_start, _filter_pairs([('default', 'Default ctx'), ('entity', 'Entity ctx'), ('block', 'Block ctx')], cur_prefix)
        if arg_idx == 2 and toks[1] == 'default':
            return tok_start, _filter_pairs([('integer', 'Int result'), ('float', 'Float result')], cur_prefix)
        if arg_idx == 3 and toks[1] == 'default':
            return tok_start, _filter_pairs(list(COMPUTE_PROVIDERS), cur_prefix)

    if cmd == 'execute':
        prev = toks[-1] if trailing_space else (toks[-2] if len(toks) >= 2 else '')
        if prev in ('if', 'unless'):
            return tok_start, _filter_pairs([
                ('score', 'Score compare'), ('data', 'NBT check'), ('block', 'Block check'),
                ('predicate', 'Predicate'), ('slots', 'MC 26.3 slots'), ('function', 'Fn truthy'),
            ], cur_prefix)
        if prev == 'predicate':
            return tok_start, _filter_pairs([(p, 'predicate') for p in preds], cur_prefix)
        if prev == 'store':
            return tok_start, _filter_pairs([('result', 'Store value'), ('success', 'Store 0/1')], cur_prefix)
        if prev in ('result', 'success'):
            return tok_start, _filter_pairs([('score', 'To scoreboard'), ('storage', 'To NBT storage')], cur_prefix)
        return tok_start, _filter_pairs([
            ('if', 'Branch if'), ('unless', 'Branch unless'), ('store', 'Capture result'),
            ('as', 'Set @s'), ('at', 'Set pos'), ('positioned', 'Offset xyz'), ('run', 'Execute command'),
        ], cur_prefix)

    return tok_start, []


def _complete_meta(text: str, session: ConsoleSession | None) -> tuple[int, list[tuple[str, str]]]:
    spans = split_top_spans(text)
    trailing_space = text[-1].isspace()
    if len(spans) <= 1 and not trailing_space:
        return 0, _filter_pairs(list(META_COMMANDS), text)
    toks = [t for _, _, t in spans]
    cmd = toks[0].lower()
    arg_idx = len(toks) - (0 if trailing_space else 1)
    cur_prefix = '' if trailing_space else toks[-1]
    tok_start = len(text) if trailing_space else spans[-1][0]

    if cmd == ':panel':
        if arg_idx == 1:
            return tok_start, _filter_pairs([
                ('toggle', 'Toggle pane visibility'),
                ('show', 'Show pane(s)'),
                ('hide', 'Hide pane(s)'),
                ('zoom', 'Fullscreen zoom pane'),
                ('ratio', 'Set split ratios (col left right)'),
                ('reset', 'Reset 2x2 layout'),
            ], cur_prefix)
        if arg_idx == 2 and toks[1] in ('toggle', 'show', 'hide', 'zoom'):
            return tok_start, _filter_pairs([
                ('console', 'Pane 1: Console & Chat'),
                ('world', 'Pane 2: World Slice Viewer'),
                ('scoreboard', 'Pane 3: Scoreboard'),
                ('nbt', 'Pane 4: NBT Inspector'),
                ('side', 'Right column (World+NBT)'),
                ('all', 'All 4 panes'),
            ], cur_prefix)

    if cmd == ':pred' and session and session.bundle:
        if arg_idx == 1:
            return tok_start, _filter_pairs([(p, 'predicate') for p in sorted(session.bundle.predicates)], cur_prefix)
        if arg_idx == 2:
            return tok_start, _filter_pairs([('1', 'True'), ('0', 'False')], cur_prefix)

    if cmd == ':tick' and arg_idx == 1:
        return tok_start, _filter_pairs([('1', '1 tick'), ('5', '5 ticks'), ('20', '20 ticks')], cur_prefix)

    if cmd == ':speed' and arg_idx == 1:
        return tok_start, _filter_pairs([
            ('0.5', 'Half speed (0.5x)'),
            ('1', 'Normal speed (1x)'),
            ('4', 'Turbo speed (4x)'),
            ('16', 'Warp speed (16x)'),
            ('64', 'Max speed (64x)'),
            ('max', 'ULTRAFAST overdrive (64x + FX)'),
        ], cur_prefix)

    return tok_start, []


class McCommandSuggester(Suggester):
    """为 `#cmd-input` 提供实时灰色行尾幽灵补全提示。"""

    def __init__(self, session: ConsoleSession) -> None:
        super().__init__(use_cache=False, case_sensitive=True)
        self.session = session

    async def get_suggestion(self, value: str) -> str | None:
        if not value:
            return None
        tok_start, items = complete_command(value, self.session)
        if not items:
            return None
        cand = value[:tok_start] + items[0][0]
        if len(cand) > len(value) and cand.startswith(value):
            return cand
        return None
