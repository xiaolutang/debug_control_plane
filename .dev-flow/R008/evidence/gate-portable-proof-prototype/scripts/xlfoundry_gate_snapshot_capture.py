"""Experimental combined gate observation; not an execution/recovery gate."""
import hashlib
import json
from pathlib import Path
import re

from xlfoundry_gate_git_provider import _read_stable, tracked_snapshot, untracked_snapshot
from xlfoundry_gate_git_state import capture_git_state
from xlfoundry_gate_source_capture import capture_sources


def capture_snapshot(root, rc, task, message, *, _between_reads=None):
    root = Path(root)
    if not root.is_absolute(): raise ValueError('root must be absolute')

    def observe():
        source = capture_sources(root, rc, task)
        system_path = root / source['sources']['system_rule']
        raw, mode = _read_stable(root, system_path, system_path.lstat())
        system = json.loads(raw)
        version = system.get('system_version') if type(system) is dict else None
        if (type(version) is not str or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) or
                type(message) is not str or not message.endswith('xlfoundry:v' + version) or
                not re.search(r'(?<![A-Za-z0-9])' + re.escape(task) + r'(?![A-Za-z0-9])', message)):
            raise ValueError('message or version')
        paths = {source['sources']['evidence'], source['sources']['ledger']}
        state = capture_git_state(root, paths)
        if state['head_ref'] is None: raise ValueError('detached HEAD')
        overlay = []
        for path, item in state['paths'].items():
            record = {'path': path, 'state': 'present' if item['index'] else ('deleted' if item['head'] else 'absent')}
            for side in ('index', 'head'):
                value = item[side]
                record[side] = None if value is None else {key: value[key] for key in ('mode', 'oid', 'sha256')}
            overlay.append(record)
        entries = sorted(source['entries'] + tracked_snapshot(root), key=lambda e: (e['path'].encode(), e['type'].encode()))
        if any(item['type'] == 'index_blob' and item['path'] not in source['sources']['allowlist'] for item in entries):
            raise ValueError('staged path outside allowlist')
        keys = [(item['path'], item['type']) for item in entries]
        if len(keys) != len(set(keys)): raise ValueError('duplicate source')
        return {'schema': 'xlfoundry.execute.gate-snapshot/v3', 'task_id': task, 'system_version': version,
                'planned_message': message, 'head_ref': state['head_ref'], 'head_oid': state['head_oid'],
                'overlay_index': overlay, 'entries': entries}

    first = observe()
    if _between_reads: _between_reads()
    if observe() != first: raise ValueError('gate sources changed during capture')
    raw = json.dumps(first, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    return dict(first, digest=hashlib.sha256(raw).hexdigest())


def capture_gate_inputs(root, rc, task, message, *, _between_reads=None):
    """Capture an untracked baseline around a snapshot; caller must persist it."""
    root = Path(root)
    if not root.is_absolute(): raise ValueError('root must be absolute')
    before = untracked_snapshot(root)
    snapshot = capture_snapshot(root, rc, task, message)
    if _between_reads: _between_reads()
    if untracked_snapshot(root) != before: raise ValueError('untracked baseline changed')
    return {'snapshot': snapshot, 'preexisting_untracked': before}
