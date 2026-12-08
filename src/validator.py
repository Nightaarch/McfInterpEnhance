# -*- coding: utf-8 -*-
"""Minecraft 26.3 数据包静态校验器（pack.mcmeta / 路径规范 / 文本组件 / 悬空引用）。"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any

from .loader import DatapackBundle, _logical_lines
from .text_component import parse_text_component
from .world import parse_structure_nbt

MC_26_3_FORMAT = 121

_FN_CALL_RE = re.compile(r'\bfunction\s+(#?[a-z0-9_\-.]+:[a-z0-9_\-./]+)')
_PRED_RE = re.compile(r'\bpredicate\s+([a-z0-9_\-.]+:[a-z0-9_\-./]+)')
_DIALOG_RE = re.compile(r'\bdialog\s+show\s+\S+\s+([a-z0-9_\-.]+:[a-z0-9_\-./]+)')
_PLACE_TEMPLATE_RE = re.compile(r'\bplace\s+template\s+([a-z0-9_\-.]+:[a-z0-9_\-./]+)')
_CLICK_DIALOG_RE = re.compile(r'"action"\s*:\s*"show_dialog"\s*,\s*"dialog"\s*:\s*"([a-z0-9_\-.]+:[a-z0-9_\-./]+)"')


@dataclass
class ValidationIssue:
    severity: str  # 'ERROR' | 'WARN' | 'INFO'
    code: str
    location: str
    message: str


@dataclass
class ValidationReport:
    issues: list[ValidationIssue] = field(default_factory=list)
    function_count: int = 0
    tag_count: int = 0
    predicate_count: int = 0
    dialog_count: int = 0
    structure_count: int = 0

    @property
    def errors(self) -> list[ValidationIssue]:
        return [x for x in self.issues if x.severity == 'ERROR']

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [x for x in self.issues if x.severity == 'WARN']

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0

    def format_text(self) -> str:
        lines = [
            f'MC 26.3 Validation: {"PASS" if self.ok else "FAIL"} '
            f'({len(self.errors)} errors, {len(self.warnings)} warnings | '
            f'{self.function_count} functions, {self.tag_count} tags, '
            f'{self.predicate_count} predicates, {self.dialog_count} dialogs, '
            f'{self.structure_count} structures)'
        ]
        for it in self.issues:
            lines.append(f'  [{it.severity}] {it.code} @ {it.location}: {it.message}')
        return '\n'.join(lines)


def _to_ver_tuple(val: Any, default_minor: int = 0) -> tuple[int, int] | None:
    if isinstance(val, int) and not isinstance(val, bool):
        return (val, default_minor)
    if isinstance(val, (list, tuple)) and len(val) >= 2:
        return (int(val[0]), int(val[1]))
    if isinstance(val, (list, tuple)) and len(val) == 1:
        return (int(val[0]), default_minor)
    return None


def validate_datapack(bundle: DatapackBundle) -> ValidationReport:
    report = ValidationReport(
        function_count=len(bundle.funcs),
        tag_count=len(bundle.function_tags),
        predicate_count=len(bundle.predicates),
        dialog_count=len(bundle.dialogs),
        structure_count=len(bundle.structures),
    )

    # 1. pack.mcmeta 检查（MC 26.3 格式为 121.0）
    if bundle.pack_meta_error is not None:
        report.issues.append(ValidationIssue('ERROR', 'PACK_META_JSON', 'pack.mcmeta', bundle.pack_meta_error))
    elif bundle.pack_meta is None:
        report.issues.append(ValidationIssue('ERROR', 'PACK_META_MISSING', 'pack.mcmeta', 'Missing pack.mcmeta'))
    else:
        pack = bundle.pack_meta.get('pack')
        if not isinstance(pack, dict):
            report.issues.append(ValidationIssue('ERROR', 'PACK_META_INVALID', 'pack.mcmeta', 'Missing "pack" object'))
        else:
            if 'supported_formats' in pack:
                report.issues.append(ValidationIssue(
                    'WARN', 'PACK_SUPPORTED_FORMATS', 'pack.mcmeta',
                    '"supported_formats" was replaced by "min_format"/"max_format" in MC 1.21.9+ / 26.3',
                ))
            min_f = _to_ver_tuple(pack.get('min_format'), 0)
            max_f = _to_ver_tuple(pack.get('max_format'), 999)
            pf = pack.get('pack_format')
            target = (MC_26_3_FORMAT, 0)
            if min_f is not None and max_f is not None:
                if not (min_f <= target <= max_f):
                    report.issues.append(ValidationIssue(
                        'ERROR', 'PACK_FORMAT_RANGE', 'pack.mcmeta',
                        f'min_format={pack.get("min_format")}..max_format={pack.get("max_format")} does not cover 26.3 ({MC_26_3_FORMAT})',
                    ))
            elif isinstance(pf, int):
                if pf < MC_26_3_FORMAT:
                    report.issues.append(ValidationIssue(
                        'ERROR', 'PACK_FORMAT_OLD', 'pack.mcmeta',
                        f'pack_format={pf} < {MC_26_3_FORMAT} (MC 26.3) and min_format/max_format are missing',
                    ))
                else:
                    report.issues.append(ValidationIssue(
                        'WARN', 'PACK_FORMAT_NO_RANGE', 'pack.mcmeta',
                        'Recommend setting min_format and max_format for MC 26.3',
                    ))
            else:
                report.issues.append(ValidationIssue(
                    'ERROR', 'PACK_FORMAT_MISSING', 'pack.mcmeta',
                    'Missing pack_format / min_format / max_format',
                ))

    # 2. 旧版复数目录检查
    for legacy in bundle.legacy_dirs:
        report.issues.append(ValidationIssue(
            'ERROR', 'LEGACY_PLURAL_DIR', legacy,
            'Plural datapack directories are invalid in MC 1.21+ / 26.3 (use singular e.g. function/)',
        ))

    # 3. JSON 解析错误
    for path, err in bundle.json_errors:
        report.issues.append(ValidationIssue('ERROR', 'INVALID_JSON', path, err))

    known_ns = {ref.split(':', 1)[0] for ref in bundle.funcs}
    known_ns.update(k.lstrip('#').split(':', 1)[0] for k in bundle.function_tags)

    def check_fn_ref(ref: str, loc: str) -> None:
        if ref.startswith('#'):
            ns = ref[1:].split(':', 1)[0]
            if ref not in bundle.function_tags:
                sev = 'ERROR' if ns in known_ns else 'WARN'
                report.issues.append(ValidationIssue(sev, 'DANGLING_TAG', loc, f'Function tag {ref} not found'))
            return
        ns = ref.split(':', 1)[0]
        if ref not in bundle.funcs:
            sev = 'ERROR' if ns in known_ns else 'WARN'
            report.issues.append(ValidationIssue(sev, 'DANGLING_FUNCTION', loc, f'Function {ref} not found'))

    # 4. 标签引用检查
    for tag_id, entries in bundle.function_tags.items():
        for target in entries:
            check_fn_ref(target, tag_id)

    # 5. mcfunction 命令与 MC 26.3 文本组件检查
    for fn_ref, raw_txt in bundle.mcfunction_raw.items():
        for idx, line in enumerate(_logical_lines(raw_txt), 1):
            loc = f'{fn_ref}#L{idx}'
            is_macro = line.startswith('$')
            body = line[1:] if is_macro else line

            for m in _FN_CALL_RE.finditer(body):
                if is_macro and '$(' in body[m.start():m.end() + 8]:
                    continue
                check_fn_ref(m.group(1), loc)

            for m in _PRED_RE.finditer(body):
                pid = m.group(1)
                ns = pid.split(':', 1)[0]
                if ns != 'minecraft' and pid not in bundle.predicates:
                    sev = 'ERROR' if ns in known_ns else 'WARN'
                    report.issues.append(ValidationIssue(sev, 'DANGLING_PREDICATE', loc, f'Predicate {pid} not found'))

            for m in _DIALOG_RE.finditer(body):
                did = m.group(1)
                ns = did.split(':', 1)[0]
                if did not in bundle.dialogs:
                    sev = 'ERROR' if ns in known_ns else 'WARN'
                    report.issues.append(ValidationIssue(sev, 'DANGLING_DIALOG', loc, f'Dialog {did} not found'))

            for m in _PLACE_TEMPLATE_RE.finditer(body):
                if '$(' in body[m.start():m.end() + 8]:
                    continue
                sid = m.group(1)
                ns = sid.split(':', 1)[0]
                if sid not in bundle.structures:
                    sev = 'ERROR' if ns in known_ns else 'WARN'
                    report.issues.append(ValidationIssue(sev, 'DANGLING_STRUCTURE', loc, f'Structure {sid} not found'))

            for m in _CLICK_DIALOG_RE.finditer(body):
                did = m.group(1)
                ns = did.split(':', 1)[0]
                if did not in bundle.dialogs:
                    sev = 'ERROR' if ns in known_ns else 'WARN'
                    report.issues.append(ValidationIssue(sev, 'DANGLING_DIALOG', loc, f'Dialog {did} not found'))

            if 'clickEvent' in body:
                report.issues.append(ValidationIssue(
                    'ERROR', 'DEPRECATED_CLICK_EVENT', loc,
                    '"clickEvent" was replaced by "click_event" + "command" in MC 1.21.5+ / 26.3',
                ))
            if 'hoverEvent' in body:
                report.issues.append(ValidationIssue(
                    'WARN', 'DEPRECATED_HOVER_EVENT', loc,
                    '"hoverEvent" was replaced by "hover_event" in MC 1.21.5+ / 26.3',
                ))

            if not is_macro and body.startswith('tellraw '):
                parts = body.split(None, 2)
                if len(parts) < 3:
                    report.issues.append(ValidationIssue('ERROR', 'TELLRAW_SYNTAX', loc, 'Incomplete tellraw command'))
                else:
                    try:
                        parse_text_component(parts[2])
                    except Exception as exc:
                        report.issues.append(ValidationIssue('ERROR', 'TELLRAW_PARSE', loc, f'Invalid text component: {exc}'))

    # 6. 谓词结构检查（MC 26.2+ / 26.3 要求 "type" 与扁平化的 "minecraft:type_specific/*"）
    def _check_predicate_obj(obj: Any, loc: str) -> None:
        if isinstance(obj, list):
            for idx, elem in enumerate(obj):
                _check_predicate_obj(elem, f'{loc}[{idx}]')
            return
        if not isinstance(obj, dict):
            return
        if 'condition' in obj and 'type' not in obj:
            report.issues.append(ValidationIssue(
                'ERROR', 'LEGACY_PREDICATE_CONDITION', loc,
                '"condition" was renamed to "type" in MC 26.2+ / 26.3 predicates',
            ))
        ent_pred = obj.get('predicate')
        if isinstance(ent_pred, dict) and 'type_specific' in ent_pred:
            report.issues.append(ValidationIssue(
                'ERROR', 'LEGACY_PREDICATE_TYPE_SPECIFIC', loc,
                '"type_specific" was replaced by top-level "minecraft:type_specific/*" in MC 26.2+ / 26.3',
            ))
        if 'terms' in obj:
            _check_predicate_obj(obj['terms'], f'{loc}.terms')
        if 'term' in obj:
            _check_predicate_obj(obj['term'], f'{loc}.term')

    for pid, pspec in bundle.predicates.items():
        _check_predicate_obj(pspec, f'predicate/{pid}')

    # 7. 结构模板 .nbt 二进制解析完整性检查
    for sid, raw in bundle.structures.items():
        try:
            parse_structure_nbt(raw)
        except Exception as exc:
            report.issues.append(ValidationIssue(
                'ERROR', 'STRUCTURE_NBT_PARSE', f'structure/{sid}.nbt', f'Invalid structure NBT: {exc}',
            ))

    return report
