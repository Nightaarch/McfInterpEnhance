# -*- coding: utf-8 -*-
"""CLI 前端：装配后端 + 评估器，打印指令数/外部命令/热点函数报告。

用法：
    python -m src <数据包目录|pack.zip>
    python -m src                          # 默认脚本上级目录的 namespace.zip
"""
import argparse
import os
import sys

from .evaluator import evaluate
from .loader import load_all, resolve_root

# 默认计数入口（可按需修改）
ENTRY = 'namespace:namespace/main'


def main(argv=None):
    argv = sys.argv if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, 'reconfigure'):
                stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError, OSError):
            pass

    parser = argparse.ArgumentParser(description='McfInterp CLI evaluator & MC 26.3 TUI launcher')
    parser.add_argument('pack', nargs='*', help='Datapack directory or .zip path')
    parser.add_argument('--entry', help='Evaluate a specific function entry in headless CLI mode')
    parser.add_argument('--validate', action='store_true', help='Run MC 26.3 static validation and exit')
    parser.add_argument('--tui', action='store_true', help='Launch the interactive MC 26.3 TUI console')
    args = parser.parse_args(argv[1:])

    path = ' '.join(args.pack).strip() if args.pack else None
    if path and len(path) >= 2 and path[0] == path[-1] and path[0] in ('"', "'"):
        path = path[1:-1]

    if args.validate or args.tui:
        from .tui import main as tui_main
        t_argv = [argv[0]]
        if args.validate:
            t_argv.append('--validate')
        if path:
            t_argv.append(path)
        return tui_main(t_argv)

    default_zip = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'namespace.zip')
    if path is None and not os.path.exists(default_zip):
        from .tui import main as tui_main
        return tui_main([argv[0]])

    if path is not None and not os.path.exists(path):
        print(f'Error: Datapack path not found: {path}', file=sys.stderr)
        return 2

    root = resolve_root(path)
    funcs = load_all(root)
    entry = args.entry or ENTRY
    if args.entry is None and entry not in funcs:
        # Standard MC 26.3 datapack without legacy namespace:namespace/main -> open TUI directly
        from .tui import main as tui_main
        t_argv = [argv[0]] + ([path] if path else [])
        return tui_main(t_argv)

    print('已加载函数数:', len(funcs))

    ev = evaluate(funcs, entry)

    print('入口:', ev.entry)
    print('返回:', ev.ret)
    print('指令数 (INSTRUCTION COUNT):', ev.counter)
    print('外部/原版叶子命令数:', len(ev.external))
    for c in ev.external:
        print('   EXT>', c)
    print('进入的不同函数数:', len(ev.fn_entries))
    print('函数体执行总次数:', sum(ev.fn_entries.values()))
    print('最热的 15 个函数（进入次数）:')
    for fn, c in ev.fn_entries.most_common(15):
        print(f'   {c:>7}  {fn}')
    return 0


if __name__ == '__main__':
    main()
