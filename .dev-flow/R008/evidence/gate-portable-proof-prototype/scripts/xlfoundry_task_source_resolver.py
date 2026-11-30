"""Experimental task/source resolution; not a production recovery verifier.

This parser intentionally accepts a conservative subset of the task document
format. Unsupported or ambiguous input raises ValueError rather than guessing.
It identifies paths and verifies required sources, but does not freeze file
identities or provide an atomic snapshot to a recovery operation.
"""
import json
from pathlib import Path
import re
import stat


TASK = re.compile(r'^(R[0-9]+(?:-PATCH[0-9]{2})?)-(?:BF|BB|FF|FB)[0-9]{3}$')
TOKEN = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9_-]*$')
HEADING = re.compile(r'^##[ \t]+(R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3})[ \t]*[：:]')


def _safe_path(value):
    return (isinstance(value, str) and bool(value) and not value.startswith('/') and '\\' not in value and
            '\0' not in value and all(part not in ('', '.', '..') for part in value.split('/')))


def _visible_lines(text):
    lines = text.splitlines(keepends=True)
    visible = []
    fence = None
    comment = False
    for line in lines:
        raw = line.rstrip('\r\n')
        masked = list(raw)
        if fence is None:
            i = 0
            while i < len(raw):
                if comment:
                    end = raw.find('-->', i)
                    stop = len(raw) if end < 0 else end + 3
                    masked[i:stop] = ' ' * (stop - i); i = stop
                    if end >= 0: comment = False
                elif raw.startswith('<!--', i):
                    comment = True
                else:
                    i += 1
        clean = ''.join(masked)
        mark = re.match(r'^[ \t]{0,3}(`{3,}|~{3,})', clean)
        if mark:
            marker = mark.group(1)
            if fence is None: fence = (marker[0], len(marker))
            elif marker[0] == fence[0] and len(marker) >= fence[1] and not clean[mark.end():].strip(): fence = None
            visible.append(None)
        else:
            visible.append(clean if fence is None else None)
    if fence is not None or comment: raise ValueError('unclosed markdown region')
    return lines, visible


def _list(value):
    try:
        values = json.loads(value)
    except (ValueError, TypeError):
        if not value.startswith('[') or not value.endswith(']'): raise ValueError('invalid list')
        body = value[1:-1].strip()
        values = [] if not body else [part.strip() for part in body.split(',')]
    if type(values) is not list or any(type(x) is not str or not TOKEN.fullmatch(x) for x in values):
        raise ValueError('invalid list')
    if len(set(values)) != len(values): raise ValueError('duplicate list item')
    return values


def _files(value):
    quoted = re.findall(r'`([^`]+)`', value)
    if quoted:
        residue = re.sub(r'`[^`]+`', '', value)
        if not re.fullmatch(r'[\s,+]*', residue): raise ValueError('ambiguous file list')
        paths = quoted
    else:
        paths = [item.strip() for item in value.split(',')]
    if not paths or any(not _safe_path(path) for path in paths): raise ValueError('unsafe declared file')
    return list(dict.fromkeys(paths))


def parse_task(text, rc, task):
    match = TASK.fullmatch(task) if type(task) is str else None
    if not match or match.group(1) != rc or type(text) is not str: raise ValueError('task identity')
    lines, visible = _visible_lines(text)
    matches = [i for i, line in enumerate(visible) if line is not None and HEADING.match(line) and HEADING.match(line).group(1) == task]
    if len(matches) != 1: raise ValueError('task heading cardinality')
    start = matches[0]
    end = next((i for i in range(start+1, len(lines)) if visible[i] is not None and re.match(r'^##(?:[ \t]+|$)', visible[i])), len(lines))
    fields = {}
    test_lines = []
    collecting = False
    for line in visible[start+1:end]:
        if line is None: continue
        top = re.match(r'^-[ \t]+([^:]+):[ \t]*(.*)$', line)
        if top:
            collecting = False
            key, value = top.group(1).strip(), top.group(2).strip()
            if key in ('文件', 'files', 'domain', 'mode', 'risk_tags', 'riskTags', 'test_tasks', 'blocked_files'):
                canonical = 'files' if key in ('文件', 'files') else 'risk_tags' if key == 'riskTags' else key
                if canonical in fields: raise ValueError('duplicate task field')
                fields[canonical] = value
                collecting = canonical == 'test_tasks'
        elif collecting:
            test_lines.append(line)
    domain = fields.get('domain', '')
    if not TOKEN.fullmatch(domain): raise ValueError('invalid domain')
    mode = fields.get('mode', 'direct')
    if mode not in ('direct', 'negotiated'): raise ValueError('invalid mode')
    tags = _list(fields.get('risk_tags', '[]'))
    mode = 'mode1' if mode == 'negotiated' or domain == 'integration' or set(tags) & {'network','auth','first_use'} else 'mode2'
    declared_files = _files(fields.get('files', ''))
    try:
        blocked_files = json.loads(fields.get('blocked_files', '[]'))
    except (TypeError, ValueError):
        raw_blocked = fields.get('blocked_files', '').strip()
        if raw_blocked.startswith('['):
            if not raw_blocked.endswith(']'): raise ValueError('invalid blocked files')
            raw_blocked = raw_blocked[1:-1].strip()
        blocked_files = _files(raw_blocked)
    if type(blocked_files) is not list or any(not _safe_path(p) for p in blocked_files) or len(set(blocked_files)) != len(blocked_files):
        raise ValueError('invalid blocked files')
    test_value = fields.get('test_tasks')
    if test_value not in (None, '', '[]'): raise ValueError('invalid test tasks')
    if test_value == '[]' and any(line.strip() for line in test_lines): raise ValueError('invalid empty test tasks')
    test_items = []
    current = None
    for line in test_lines:
        if not line.strip(): continue
        first = re.match(r'^  -[ \t]+type:[ \t]*(.*)$', line)
        if first:
            value = first.group(1).strip()
            if not TOKEN.fullmatch(value): raise ValueError('invalid test type')
            current = {}; test_items.append(current); continue
        item = re.match(r'^    (layer|domain):[ \t]*(.*)$', line)
        if item:
            if current is None or item.group(1) in current: raise ValueError('ambiguous test task')
            value = item.group(2).strip()
            if not TOKEN.fullmatch(value): raise ValueError('invalid test task token')
            current[item.group(1)] = value
        elif re.match(r'^  -[ \t]+', line):
            raise ValueError('invalid test task')
        elif current is None or not re.match(r'^ {4,}\S', line):
            raise ValueError('invalid test task indentation')
    if test_value == '' and not test_items: raise ValueError('missing declared test task')
    pairs = [(item.get('layer', 'unit'), item.get('domain', 'backend')) for item in test_items]
    if len(pairs) != len(set(pairs)): raise ValueError('duplicate test pair')
    return {'task_id':task, 'rc_id':rc, 'section':''.join(lines[start:end]), 'domain':domain,
            'mode':mode, 'risk_tags':tags, 'files':declared_files, 'blocked_files':blocked_files, 'test_pairs':sorted(pairs)}


def _regular(root, path):
    if not _safe_path(path): raise ValueError('unsafe source path')
    cursor = root
    for i, part in enumerate(path.split('/')):
        cursor = cursor / part
        try: info = cursor.lstat()
        except FileNotFoundError as error: raise ValueError('missing source: ' + path) from error
        if i + 1 == len(path.split('/')):
            if not stat.S_ISREG(info.st_mode): raise ValueError('source not regular: ' + path)
        elif not stat.S_ISDIR(info.st_mode): raise ValueError('unsafe parent: ' + path)
    return path


def resolve_sources(root, rc, task):
    root = Path(root)
    if not root.is_absolute(): raise ValueError('root must be absolute')
    if not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?', rc): raise ValueError('invalid rc')
    directory = root / '.dev-flow' / rc
    if not stat.S_ISDIR(directory.lstat().st_mode): raise ValueError('invalid rc directory')
    candidates = list(directory.glob('*-tasks.md'))
    if len(candidates) != 1: raise ValueError('tasks document cardinality')
    task_doc = candidates[0].relative_to(root).as_posix()
    _regular(root, task_doc)
    parsed = parse_task(candidates[0].read_text(encoding='utf-8'), rc, task)
    evidence_dir = f'.dev-flow/{rc}/evidence'
    logs = sorted([f'{evidence_dir}/{task}-{layer}-{domain}-test.log' for layer, domain in parsed['test_pairs']], key=lambda x:x.encode())
    overrides = sorted([f'.dev-flow/{rc}/test-overrides/{task}/{layer}-{domain}.sh' for layer, domain in parsed['test_pairs']], key=lambda x:x.encode())
    expected = set(logs)
    actual = {p.relative_to(root).as_posix() for p in (root / evidence_dir).glob(f'{task}-*-test.log')}
    if actual != expected: raise ValueError('formal log cardinality')
    for path in logs: _regular(root, path)
    required = [f'{evidence_dir}/{task}.md', f'{evidence_dir}/execute-checkpoint.md',
                f'{evidence_dir}/stage-timing-ledger.json', 'scripts/xlfoundry-commit-gate.sh', 'rules/xlfoundry-system.json']
    for path in required: _regular(root, path)
    contract = f'.dev-flow/{rc}/contracts/{task}.md' if parsed['mode'] == 'mode1' else None
    if contract: _regular(root, contract)
    visual = None
    if parsed['domain'] == 'ui':
        for path in ('reports/visual_inspection_report.md', 'ai_artifacts/reports/visual_inspection_report.md'):
            if (root / path).exists() or (root / path).is_symlink():
                visual = _regular(root, path); break
        if visual is None: raise ValueError('missing visual source')
    allowlist = sorted(set(parsed['files'] + [task_doc, required[0], required[1], required[2]] + overrides +
                           ([contract] if contract else []) + ([visual] if visual else [])), key=lambda x:x.encode())
    if set(allowlist) & set(parsed['blocked_files']): raise ValueError('blocked path in allowlist')
    if set(allowlist) & set(logs): raise ValueError('formal log in allowlist')
    return dict(parsed, tasks_document=task_doc, logs=logs, overrides=overrides, contract=contract, visual=visual, allowlist=allowlist,
                checkpoint=required[1], evidence=required[0], ledger=required[2], gate_script=required[3], system_rule=required[4])
