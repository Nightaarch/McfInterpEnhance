# -*- coding: utf-8 -*-
"""后端执行引擎：Interpreter。

运行 mcfunction 逻辑行，处理 storage/scoreboard/execute/function/return/schedule/宏，
把世界与外部命令委托给注入的 Host。支持尾调用消解与可选 Profiler 钩子。
"""
import sys

from .commands import CommandsMixin
from .host import Host
from .store import Scoreboard, Store

# mcfunction 递归/尾调用可能极深，放宽 Python 递归上限。
sys.setrecursionlimit(2_000_000)


class Interpreter(CommandsMixin):
    """一个可复用的数据包执行实例。"""

    def __init__(self, funcs, host=None, profiler=None, function_tags=None):
        self.funcs = funcs
        self.function_tags = function_tags if function_tags is not None else {}
        self.store = Store()
        self.score = Scoreboard()
        self.host = host if host is not None else Host()
        self.profiler = profiler

    # ---------------- 行执行 ----------------
    def exec_line(self, instr, macro):
        if instr.macro:
            line = self.render_parts(instr.parts, macro)
            argv = line.split()
            if not argv:
                return None
            head = argv[0]
        else:
            line = instr.raw
            argv = instr.argv
            head = instr.head
        if head in ('scoreboard', 'data'):
            self.exec_value(line, argv)
            return None
        if head == 'function':
            self.call_function(line, argv)
            return None
        if head == 'execute':
            return self.handle_execute(line, argv, macro)
        if head == 'return':
            return self.do_return(line, argv, macro)
        if head == 'schedule':
            self.exec_value(line, argv)
            return None
        self.exec_value(line, argv)
        return None

    # ---------------- 函数运行循环（尾调用消解） ----------------
    def run_top(self, name, macro):
        prof = self.profiler
        funcs = self.funcs
        cur = name
        curmacro = macro
        while True:
            if prof is not None:
                prof.on_enter(cur)
            if cur.startswith('#'):
                last = 0
                for sub in self.function_tags.get(cur, ()):
                    last = self.run_top(sub, curmacro)
                return last
            body = funcs.get(cur)
            if body is None:
                return self.host.call_missing(cur)
            sig = None
            for instr in body:
                if prof is not None:
                    prof.on_instr()
                sig = self.exec_line(instr, curmacro)
                if sig is not None:
                    break
            if sig is None:
                return 0
            if sig[0] == 'return':
                return sig[1]
            cur = sig[1]  # tailcall
            curmacro = None
