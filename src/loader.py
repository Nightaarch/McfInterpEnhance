# -*- coding: utf-8 -*-
r"""数据包加载：zip 解压、递归发现 data/ 包、mcfunction 逻辑行提取与 MC 26.3 资源元数据读取。

保留原有的 `Instr`、`resolve_root`、`load_pack`、`load_all` 公共函数，同时提供
`DatapackBundle` 与 `load_bundle` 用于静态校验、函数标签（#load/#tick）、predicate 与 dialog 加载。
"""
import atexit
from dataclasses import dataclass, field
import glob
import json
import os
import re
import shutil
import tempfile
import zipfile

_MACRO_RE = re.compile(r'\$\(([^)]*)\)')
_LEGACY_PLURAL_DIRS = (
    'functions',
    'predicates',
    'loot_tables',
    'structures',
    'recipes',
    'advancements',
    'item_modifiers',
)


class Instr:
    """一条预编译的逻辑行。

    加载期一次性完成分词与宏模板拆分，执行期免重复 split/正则：
      非宏行： head=首 token，argv=已 split 的 token 列表，raw=原串
      宏行（$）： macro=True，parts=[str | ('k', 名)] 段列表，运行期直接拼接
    """

    __slots__ = ('raw', 'head', 'argv', 'macro', 'parts')

    def __init__(self, raw):
        self.raw = raw
        if raw[0] == '$':
            self.macro = True
            self.head = None
            self.argv = None
            self.parts = _compile_macro(raw[1:])
        else:
            self.macro = False
            self.argv = raw.split()
            self.head = self.argv[0]
            self.parts = None


@dataclass
class DatapackBundle:
    """完整数据包快照：函数、标签、predicate、dialog 与 pack.mcmeta。"""

    root: str
    pack_meta: dict | None = None
    pack_meta_error: str | None = None
    funcs: dict = field(default_factory=dict)
    mcfunction_raw: dict = field(default_factory=dict)
    function_tags: dict = field(default_factory=dict)
    predicates: dict = field(default_factory=dict)
    dialogs: dict = field(default_factory=dict)
    structures: dict = field(default_factory=dict)
    legacy_dirs: list = field(default_factory=list)
    json_errors: list = field(default_factory=list)


def _compile_macro(tmpl):
    """把宏模板拆成 [字面串 | ('k', 变量名)] 段列表，避免运行期反复正则替换。"""
    parts = []
    last = 0
    for m in _MACRO_RE.finditer(tmpl):
        if m.start() > last:
            parts.append(tmpl[last:m.start()])
        parts.append(('k', m.group(1)))
        last = m.end()
    if last < len(tmpl):
        parts.append(tmpl[last:])
    return parts


def resolve_root(path=None):
    """把命令行给的路径归一为一个含 data/ 的根目录。

    .zip → 解压到临时目录（进程退出时清理）；目录 → 原样；None → 脚本同目录 namespace.zip。
    """
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'namespace.zip')
    if path.lower().endswith('.zip'):
        tmp = tempfile.mkdtemp(prefix='mcfvm_')
        with zipfile.ZipFile(path) as z:
            z.extractall(tmp)
        atexit.register(shutil.rmtree, tmp, ignore_errors=True)
        return tmp
    return path


def _logical_lines(text):
    """把一个 .mcfunction 文本转为逻辑行：合并续行 → 去注释/空行。"""
    raw = text.splitlines()
    merged = []
    buf = None
    for ln in raw:
        r = ln.rstrip()
        if r.endswith('\\'):
            piece = r[:-1]
            buf = piece if buf is None else buf + ' ' + piece.strip()
        else:
            if buf is not None:
                merged.append(buf + ' ' + r.strip())
                buf = None
            else:
                merged.append(ln)
    if buf is not None:
        merged.append(buf)
    out = []
    for ln in merged:
        s = ln.strip()
        if s and not s.startswith('#'):
            out.append(s)
    return out


def load_pack(data_dir, funcs, raw_map=None):
    """把一个 data/ 目录下的所有函数加载进 funcs（键 ns:name，值 list[Instr]）。"""
    for f in glob.glob(os.path.join(glob.escape(data_dir), '**', '*.mcfunction'), recursive=True):
        rel = os.path.relpath(f, data_dir).replace('\\', '/').split('/')
        if len(rel) < 3 or rel[1] not in ('function', 'functions'):
            continue
        ns = rel[0]
        name = '/'.join(rel[2:])[:-len('.mcfunction')]
        with open(f, encoding='utf-8') as fh:
            txt = fh.read()
        ref = ns + ':' + name
        if raw_map is not None:
            raw_map[ref] = txt
        funcs[ref] = [Instr(ln) for ln in _logical_lines(txt)]


def load_all(root):
    """递归发现 root 下所有 data/ 包（覆盖内嵌库包），返回 funcs 字典。"""
    funcs = {}
    for dirpath, _dirs, _files in os.walk(root):
        if os.path.basename(dirpath) == 'data' and os.path.isdir(dirpath):
            load_pack(dirpath, funcs)
    return funcs


def load_bundle(path_or_root):
    """加载完整数据包 bundle（含 pack.mcmeta、函数、标签、predicate、dialog）。"""
    if not os.path.exists(path_or_root):
        raise FileNotFoundError(f'Datapack path not found: {path_or_root}')
    root = resolve_root(path_or_root) if os.path.isfile(path_or_root) else path_or_root
    if not os.path.isfile(os.path.join(root, 'pack.mcmeta')) and not os.path.isdir(os.path.join(root, 'data')):
        entries = [os.path.join(root, e) for e in os.listdir(root) if not e.startswith('.') and e != '__MACOSX']
        if len(entries) == 1 and os.path.isdir(entries[0]):
            sub = entries[0]
            if os.path.isfile(os.path.join(sub, 'pack.mcmeta')) or os.path.isdir(os.path.join(sub, 'data')):
                root = sub
    bundle = DatapackBundle(root=root)

    meta_path = os.path.join(root, 'pack.mcmeta')
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, encoding='utf-8') as fh:
                bundle.pack_meta = json.load(fh)
        except Exception as exc:
            bundle.pack_meta_error = str(exc)

    for dirpath, dirnames, _files in os.walk(root):
        base = os.path.basename(dirpath)
        if base == 'data' and os.path.isdir(dirpath):
            load_pack(dirpath, bundle.funcs, bundle.mcfunction_raw)
            for ns in os.listdir(dirpath):
                ns_dir = os.path.join(dirpath, ns)
                if not os.path.isdir(ns_dir):
                    continue
                for legacy in _LEGACY_PLURAL_DIRS:
                    if os.path.isdir(os.path.join(ns_dir, legacy)):
                        bundle.legacy_dirs.append(os.path.relpath(os.path.join(ns_dir, legacy), root).replace('\\', '/'))
                tags_fn_plural = os.path.join(ns_dir, 'tags', 'functions')
                if os.path.isdir(tags_fn_plural):
                    bundle.legacy_dirs.append(os.path.relpath(tags_fn_plural, root).replace('\\', '/'))

                _load_json_dir(
                    os.path.join(ns_dir, 'tags', 'function'),
                    lambda name, obj: _merge_tag(bundle.function_tags, '#' + ns + ':' + name, obj),
                    bundle.json_errors,
                )
                _load_json_dir(
                    os.path.join(ns_dir, 'predicate'),
                    lambda name, obj: bundle.predicates.__setitem__(ns + ':' + name, obj),
                    bundle.json_errors,
                )
                _load_json_dir(
                    os.path.join(ns_dir, 'dialog'),
                    lambda name, obj: bundle.dialogs.__setitem__(ns + ':' + name, obj),
                    bundle.json_errors,
                )
                struct_dir = os.path.join(ns_dir, 'structure')
                if os.path.isdir(struct_dir):
                    for sf in glob.glob(os.path.join(glob.escape(struct_dir), '**', '*.nbt'), recursive=True):
                        srel = os.path.relpath(sf, struct_dir).replace('\\', '/')[:-len('.nbt')]
                        with open(sf, 'rb') as sfh:
                            bundle.structures[f'{ns}:{srel}'] = sfh.read()
    return bundle


def _load_json_dir(base_dir, on_item, errors):
    if not os.path.isdir(base_dir):
        return
    for f in glob.glob(os.path.join(glob.escape(base_dir), '**', '*.json'), recursive=True):
        rel = os.path.relpath(f, base_dir).replace('\\', '/')[:-len('.json')]
        try:
            with open(f, encoding='utf-8') as fh:
                on_item(rel, json.load(fh))
        except Exception as exc:
            errors.append((f.replace('\\', '/'), str(exc)))


def _merge_tag(tag_map, key, obj):
    replace = bool(obj.get('replace', False))
    vals = []
    for v in obj.get('values', []):
        vals.append(v['id'] if isinstance(v, dict) else v)
    if replace or key not in tag_map:
        tag_map[key] = vals
    else:
        for v in vals:
            if v not in tag_map[key]:
                tag_map[key].append(v)
