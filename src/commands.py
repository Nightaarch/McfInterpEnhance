# -*- coding: utf-8 -*-
"""命令语义（CommandsMixin）：data / scoreboard / execute / function / return / schedule / compute / 宏。

被 vm.Interpreter 混入，保持对原版 Host 的零耦合，同时支持 Minecraft 26.3 命令特性。
"""
import copy
import re

from .nbtpath import Missing
from .snbt import snbt, snbt_cached, w32


def _parse_time_ticks(tok):
    if tok.endswith('t'):
        return max(1, int(tok[:-1]))
    if tok.endswith('s'):
        return max(1, int(float(tok[:-1]) * 20))
    if tok.endswith('d'):
        return max(1, int(float(tok[:-1]) * 24000))
    return max(1, int(tok))


def split_top_spans(cmd):
    """按顶层空白拆分为 [(start, end, token)]，保留引号与括号内的空格。"""
    spans = []
    n = len(cmd)
    i = 0
    while i < n:
        while i < n and cmd[i] in ' \t\r\n':
            i += 1
        if i >= n:
            break
        start = i
        depth = 0
        quote = None
        while i < n:
            ch = cmd[i]
            if quote is not None:
                if ch == '\\' and i + 1 < n:
                    i += 2
                    continue
                if ch == quote:
                    quote = None
                i += 1
                continue
            if ch in ('"', "'"):
                quote = ch
            elif ch in '([{':
                depth += 1
            elif ch in ')]}' and depth > 0:
                depth -= 1
            elif ch in ' \t\r\n' and depth == 0:
                break
            i += 1
        spans.append((start, i, cmd[start:i]))
    return spans


class CommandsMixin:
    # ---------------- data 命令 ----------------
    def data_get(self, toks):
        # data get storage NS PATH [scale]
        ns = toks[3]
        path = toks[4]
        scale = float(toks[5]) if len(toks) >= 6 else 1.0
        try:
            v = self.store.get(ns, path)
        except Missing:
            return 0
        if isinstance(v, bool):
            v = int(v)
        if isinstance(v, (list, dict, str)):
            v = len(v)
        return int(v * scale)

    def data_cmd(self, cmd, toks):
        """执行 storage 上的 data 命令；目标/源为 block/entity 时返回 None 委托 host。"""
        sub = toks[1]
        if sub == 'get':
            if toks[2] == 'storage':
                return self.data_get(toks)
            return None
        if sub == 'remove':
            if toks[2] == 'storage':
                return self.store.remove(toks[3], toks[4])
            return None
        if sub == 'merge':
            if toks[2] != 'storage':
                return None
            valstr = cmd[re.search(r'\s', cmd[cmd.find(toks[3]) + len(toks[3]):]).start() + cmd.find(toks[3]) + len(toks[3]) + 1:].strip()
            return self.store.merge(toks[3], '', snbt_cached(valstr))
        if sub != 'modify':
            return 1

        if toks[2] != 'storage':
            return None
        ns = toks[3]
        path = toks[4]
        op = toks[5]
        if op == 'set':
            if toks[6] == 'value':
                valstr = cmd[re.search(r'\bset value ', cmd).end():]
                return self.store.set(ns, path, copy.deepcopy(snbt_cached(valstr)))
            if toks[6] == 'from':
                if toks[7] == 'storage':
                    sns = toks[8]
                    sp = toks[9]
                    if sp.endswith('[]'):
                        try:
                            els = list(self.store.get(sns, sp[:-2]))
                        except Missing:
                            return 0
                        return self.store.set(ns, path, copy.deepcopy(els))
                    try:
                        v = copy.deepcopy(self.store.get(sns, sp))
                    except Missing:
                        return 0
                    return self.store.set(ns, path, v)
                return None
            if toks[6] == 'string':
                if toks[7] != 'storage':
                    return None
                sns = toks[8]
                sp = toks[9]
                try:
                    v = self.store.get(sns, sp)
                except Missing:
                    return 0
                s = str(v)
                start = int(toks[10]) if len(toks) > 10 else 0
                end = int(toks[11]) if len(toks) > 11 else None
                return self.store.set(ns, path, s[start:end] if end is not None else s[start:])
        if op == 'merge':
            if toks[6] == 'value':
                valstr = cmd[re.search(r'\bmerge value ', cmd).end():]
                return self.store.merge(ns, path, snbt_cached(valstr))
        if op == 'append':
            if toks[6] == 'value':
                valstr = cmd[re.search(r'\bappend value ', cmd).end():]
                return self.store.append(ns, path, copy.deepcopy(snbt_cached(valstr)))
            if toks[6] == 'from' and toks[7] == 'storage':
                sns = toks[8]
                sp = toks[9]
                if sp.endswith('[]'):
                    try:
                        els = self.store.get(sns, sp[:-2])
                    except Missing:
                        return 0
                    if not isinstance(els, list):
                        return 0
                    if all(type(x) in (int, float, str, bool) for x in els[:16]):
                        return self.store.extend(ns, path, els)
                    n = 0
                    for el in els:
                        n += self.store.append(ns, path, copy.deepcopy(el))
                    return n
                try:
                    v = copy.deepcopy(self.store.get(sns, sp))
                except Missing:
                    return 0
                return self.store.append(ns, path, v)
            if toks[6] == 'from':
                return None
        return 1

    # ---------------- scoreboard ----------------
    def sb(self, toks):
        sc = self.score
        if toks[1] == 'objectives':
            sub = toks[2] if len(toks) > 2 else ''
            if sub == 'add' and len(toks) >= 5:
                return sc.add_objective(toks[3], toks[4])
            if sub == 'remove' and len(toks) >= 4:
                return sc.remove_objective(toks[3])
            return 0
        op = toks[2]
        if op == 'get':
            obj = toks[4] if len(toks) > 4 else None
            return sc.get(toks[3], obj)
        if op == 'set':
            val = sc.set(toks[3], int(toks[5]), toks[4])
            if toks[3] in ('@a', '@p', '@n'):
                sc.set('@s', int(toks[5]), toks[4])
            return val
        if op == 'add':
            return sc.set(toks[3], sc.get(toks[3], toks[4]) + int(toks[5]), toks[4])
        if op == 'remove':
            return sc.set(toks[3], sc.get(toks[3], toks[4]) - int(toks[5]), toks[4])
        if op == 'reset':
            obj = toks[4] if len(toks) > 4 else None
            return sc.reset(toks[3], obj)
        if op == 'enable':
            return sc.enable(toks[3], toks[4])
        if op == 'operation':
            dst, dobj, o, src, sobj = toks[3], toks[4], toks[5], toks[6], toks[7]
            a = sc.get(dst, dobj)
            b = sc.get(src, sobj)
            if o == '=':
                r = b
            elif o == '+=':
                r = a + b
            elif o == '-=':
                r = a - b
            elif o == '*=':
                r = a * b
            elif o == '/=':
                r = a if b == 0 else a // b
            elif o == '%=':
                r = a if b == 0 else a - (a // b) * b
            elif o == '><':
                sc.set(dst, b, dobj)
                sc.set(src, a, sobj)
                return sc.get(dst, dobj)
            elif o == '<':
                r = min(a, b)
            elif o == '>':
                r = max(a, b)
            else:
                raise RuntimeError('op ' + o)
            return sc.set(dst, r, dobj)
        raise RuntimeError('sb ' + str(toks))

    # ---------------- schedule / trigger / compute ----------------
    def schedule_cmd(self, toks):
        if len(toks) >= 4 and toks[1] == 'function':
            ticks = _parse_time_ticks(toks[3])
            mode = toks[4] if len(toks) > 4 else 'replace'
            return self.host.schedule(toks[2], ticks, mode)
        if len(toks) >= 3 and toks[1] == 'clear':
            return self.host.schedule_clear(toks[2])
        return 1

    # ---------------- 命令求值 ----------------
    def exec_value(self, cmd, toks=None):
        if toks is None:
            toks = cmd.split()
        t = toks[0]
        if t == 'scoreboard':
            return self.sb(toks)
        if t == 'data':
            r = self.data_cmd(cmd, toks)
            if r is None:
                return self.host.data_external(cmd, toks)
            return r
        if t == 'function':
            return self.call_function(cmd, toks)
        if t == 'schedule':
            return self.schedule_cmd(toks)
        if t == 'trigger':
            op = toks[2] if len(toks) > 2 else 'add'
            val = int(toks[3]) if len(toks) > 3 else 1
            return self.host.trigger(toks[1], op, val)
        if t == 'compute':
            return self.host.compute(cmd, toks)
        if t == 'return':
            return 1
        return self.host.external(cmd)

    # ---------------- 宏渲染 ----------------
    @staticmethod
    def render_parts(parts, macro):
        m = macro or {}
        out = []
        for p in parts:
            if type(p) is str:
                out.append(p)
            else:
                v = m.get(p[1], '')
                out.append(repr(v) if isinstance(v, float) else str(v))
        return ''.join(out)

    # ---------------- function 调用 ----------------
    def call_function(self, cmd, toks):
        target = toks[1]
        macro = None
        if 'with' in toks:
            wi = toks.index('with')
            assert toks[wi + 1] == 'storage'
            ns = toks[wi + 2]
            try:
                src = self.store.get(ns, toks[wi + 3]) if wi + 3 < len(toks) else self.store.root(ns)
            except Missing:
                src = {}
            macro = copy.deepcopy(src)
        elif '{' in cmd:
            after = cmd[cmd.find(target) + len(target):].strip()
            if after.startswith('{'):
                macro = copy.deepcopy(snbt(after))
        if target.startswith('#'):
            last = 0
            for sub in self.function_tags.get(target, ()):
                last = self.run_top(sub, macro)
            return last
        if target not in self.funcs:
            return self.host.call_missing(target)
        return self.run_top(target, macro)

    # ---------------- execute ----------------
    @staticmethod
    def _cmp_scores(a, o, b):
        return {'<': a < b, '<=': a <= b, '=': a == b, '>': a > b, '>=': a >= b}[o]

    @staticmethod
    def _match_range(v, rng):
        if '..' in rng:
            lo, hi = rng.split('..')
            if lo != '' and v < int(lo):
                return False
            if hi != '' and v > int(hi):
                return False
            return True
        return v == int(rng)

    def _apply_stores(self, stores, val):
        for st in stores:
            mode = st[-1]
            out = (1 if val != 0 else 0) if mode == 'success' else val
            if st[0] == 'score':
                self.score.set(st[1], out, st[2])
            else:
                _, ns, path, mult, _ = st
                self.store.set(ns, path, w32(int(out * mult)))

    def handle_execute(self, cmd, toks, macro):
        spans = split_top_spans(cmd)
        toks = [t for _, _, t in spans]
        i = 1
        stores = []
        last_count = 1
        pushed_pos = 0
        n = len(toks)
        try:
            while i < n:
                t = toks[i]
                if t == 'store':
                    mode = toks[i + 1]
                    assert mode in ('result', 'success')
                    if toks[i + 2] == 'storage':
                        stores.append(('storage', toks[i + 3], toks[i + 4], float(toks[i + 6]), mode))
                        i += 7
                    elif toks[i + 2] == 'score':
                        stores.append(('score', toks[i + 3], toks[i + 4], mode))
                        i += 5
                    else:
                        raise RuntimeError('store ' + cmd)
                elif t == 'if' or t == 'unless':
                    neg = (t == 'unless')
                    cond = toks[i + 1]
                    if cond == 'score':
                        a = self.score.get(toks[i + 2], toks[i + 3])
                        op = toks[i + 4]
                        if op == 'matches':
                            res = self._match_range(a, toks[i + 5])
                            i += 6
                        else:
                            res = self._cmp_scores(a, op, self.score.get(toks[i + 5], toks[i + 6]))
                            i += 7
                    elif cond == 'function':
                        res = (self.run_top(toks[i + 2], None) != 0)
                        i += 3
                    elif cond == 'data':
                        if toks[i + 2] == 'storage':
                            last_count = self.store.count(toks[i + 3], toks[i + 4])
                            res = last_count > 0
                            i += 5
                        elif toks[i + 2] == 'block':
                            last_count = self.host.eval_block_data(toks[i + 3], toks[i + 4], toks[i + 5], toks[i + 6])
                            res = last_count > 0
                            i += 7
                        else:
                            return None
                    elif cond == 'block':
                        res = bool(self.host.eval_block(toks[i + 2], toks[i + 3], toks[i + 4], toks[i + 5]))
                        i += 6
                    elif cond == 'predicate':
                        res = bool(self.host.eval_predicate(toks[i + 2]))
                        i += 3
                    elif cond in ('slots', 'items'):
                        j = i + 2
                        while j < n and toks[j] not in ('run', 'if', 'unless', 'store', 'as', 'at', 'positioned'):
                            j += 1
                        last_count = int(self.host.eval_slots(toks[i + 1:j]))
                        res = last_count > 0
                        i = j
                    else:
                        return None
                    if neg:
                        res = not res
                    if not res:
                        self._apply_stores(stores, 0)
                        return None
                elif t == 'run':
                    tail = cmd[spans[i + 1][0]:]
                    return self.run_action(tail, stores, macro)
                elif t in ('as', 'at'):
                    if not self.host.eval_selector(toks[i + 1]):
                        self._apply_stores(stores, 0)
                        return None
                    i += 2
                elif t == 'positioned':
                    self.host.push_pos(toks[i + 1], toks[i + 2], toks[i + 3])
                    pushed_pos += 1
                    i += 4
                elif t in ('align', 'anchored', 'in', 'rotated', 'facing', 'on'):
                    return None
                else:
                    raise RuntimeError('exec clause ' + t + ' :: ' + cmd)
            self._apply_stores(stores, last_count)
            return None
        finally:
            while pushed_pos > 0:
                self.host.pop_pos()
                pushed_pos -= 1

    def run_action(self, action, stores, macro):
        spans = split_top_spans(action)
        atoks = [t for _, _, t in spans]
        head = atoks[0]
        if head == 'return':
            return self.do_return(action, atoks, macro)
        if head == 'execute':
            return self.handle_execute(action, atoks, macro)
        val = self.exec_value(action, atoks)
        if val is None:
            val = 1
        self._apply_stores(stores, val)
        return None

    def do_return(self, action, atoks, macro):
        if len(atoks) == 2:
            if atoks[1] == 'fail':
                return ('return', 0)
            return ('return', int(atoks[1]))
        assert atoks[1] == 'run'
        spans = split_top_spans(action)
        rest = action[spans[2][0]:]
        rtoks = [t for _, _, t in spans[2:]]
        head = rtoks[0]
        if head == 'return':
            return self.do_return(rest, rtoks, macro)
        if head == 'execute':
            sig = self.handle_execute(rest, rtoks, macro)
            return sig if sig is not None else ('return', 0)
        if head == 'function' and 'with' not in rtoks and '{' not in rest:
            return ('tailcall', rtoks[1])
        val = self.exec_value(rest, rtoks)
        if val is None:
            val = 1
        return ('return', val)
