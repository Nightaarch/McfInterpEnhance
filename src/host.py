# -*- coding: utf-8 -*-
"""Host：后端执行引擎与外部世界（原版 MC / 控制台模拟器）之间的接缝。

默认实现忽略一切外部世界效果并返回 1（保持原有离线核心 VM 行为），同时暴露
MC 26.3 控制台模拟器可重写的扩展钩子（schedule / world / compute / predicate / slots）。
"""


class Host:
    def external(self, cmd):
        """处理一条后端不建模的完整命令，返回其整型结果（默认成功=1）。"""
        return 1

    def call_missing(self, name):
        """调用了未知函数目标 name，返回其整型结果。"""
        return self.external('function ' + name)

    def schedule(self, fn_ref, ticks, mode='replace'):
        return 1

    def schedule_clear(self, fn_ref):
        return 1

    def get_pos(self):
        return (0.0, 0.0, 0.0)

    def push_pos(self, x_tok, y_tok, z_tok):
        return None

    def pop_pos(self):
        return None

    def eval_block(self, x_tok, y_tok, z_tok, block_spec):
        return False

    def eval_block_data(self, x_tok, y_tok, z_tok, path):
        return 0

    def eval_predicate(self, pred_id):
        return False

    def eval_slots(self, args):
        return 0

    def eval_selector(self, selector):
        return False

    def compute(self, cmd, toks):
        return self.external(cmd)

    def data_external(self, cmd, toks):
        return self.external(cmd)

    def trigger(self, obj, op='add', value=1):
        return self.external(f'trigger {obj} {op} {value}'.strip())
