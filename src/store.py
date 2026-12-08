# -*- coding: utf-8 -*-
"""状态容器：多命名空间 NBT 存储 Store 与多目标记分板 Scoreboard。

兼容原有 1 参数 `score.get(player)` / `score.set(player, v)` 接口，同时支持完整
Minecraft `(objective, player)` 二维记分板、objectives 注册与 `/trigger` 启用状态。
"""
from . import nbtpath
from .snbt import w32


class Store:
    """多命名空间 storage：ns -> 根 compound(dict)。

    读写方法委托给 nbtpath，在对应 ns 的根上操作。写方法返回修改计数。
    """

    def __init__(self):
        self.roots = {}

    def root(self, ns):
        return self.roots.setdefault(ns, {})

    def get(self, ns, path):
        return nbtpath.get(self.root(ns), path)

    def exists(self, ns, path):
        return nbtpath.exists(self.root(ns), path)

    def count(self, ns, path):
        return nbtpath.count(self.root(ns), path)

    def set(self, ns, path, value):
        return nbtpath.setv(self.root(ns), path, value)

    def merge(self, ns, path, comp):
        return nbtpath.mergev(self.root(ns), path, comp)

    def append(self, ns, path, value):
        return nbtpath.appendv(self.root(ns), path, value)

    def extend(self, ns, path, values):
        """批量追加标量列表到 storage 路径末尾，避免逐元素 deepcopy 开销。"""
        try:
            cur = nbtpath.get(self.root(ns), path)
        except nbtpath.Missing:
            cur = []
            nbtpath.setv(self.root(ns), path, cur)
        if not isinstance(cur, list):
            return 0
        if cur is values:
            snap = list(values)
            cur.extend(snap)
            return len(snap)
        cur.extend(values)
        return len(values)

    def remove(self, ns, path):
        return nbtpath.removev(self.root(ns), path)


class Scoreboard:
    """多目标记分板：table[objective][player] -> int32，并镜像平铺 scores 以兼容旧调用。"""

    def __init__(self):
        self.scores = {}
        self.table = {}
        self.objectives = {}
        self.enabled_triggers = {}

    def add_objective(self, obj, criteria='dummy'):
        existed = obj in self.objectives
        self.objectives[obj] = criteria
        self.table.setdefault(obj, {})
        if criteria == 'trigger':
            self.enabled_triggers.setdefault(obj, set())
        return 0 if existed else 1

    def remove_objective(self, obj):
        existed = obj in self.objectives or obj in self.table
        self.objectives.pop(obj, None)
        self.table.pop(obj, None)
        self.enabled_triggers.pop(obj, None)
        return 1 if existed else 0

    def enable(self, player, obj):
        self.add_objective(obj, self.objectives.get(obj, 'trigger'))
        tgt = '@s' if player in ('@a', '@p', '@n') else player
        self.enabled_triggers.setdefault(obj, set()).add(tgt)
        return 1

    def is_enabled(self, player, obj):
        en = self.enabled_triggers.get(obj)
        if not en:
            return False
        return player in en or '@a' in en

    def disable(self, player, obj):
        en = self.enabled_triggers.get(obj)
        if en:
            en.discard(player)
            if player == '@s':
                en.discard('@a')

    def get(self, player, obj=None):
        if obj is not None:
            return self.table.get(obj, {}).get(player, 0)
        return self.scores.get(player, 0)

    def set(self, player, v, obj=None):
        val = w32(int(v))
        target_obj = obj if obj is not None else '__default__'
        self.table.setdefault(target_obj, {})[player] = val
        self.scores[player] = val
        return val

    def reset(self, player, obj=None):
        changed = 0
        if obj is not None:
            if obj in self.table and player in self.table[obj]:
                del self.table[obj][player]
                changed = 1
        else:
            for d in self.table.values():
                if player in d:
                    del d[player]
                    changed = 1
            if player in self.scores:
                del self.scores[player]
                changed = 1
        return changed

    def snapshot(self):
        """返回 {(objective, player): int} 扁平快照（供 TUI diff 与展示）。"""
        out = {}
        for obj, holders in self.table.items():
            if obj == '__default__' and len(self.table) > 1:
                continue
            for holder, val in holders.items():
                out[(obj, holder)] = val
        return out
