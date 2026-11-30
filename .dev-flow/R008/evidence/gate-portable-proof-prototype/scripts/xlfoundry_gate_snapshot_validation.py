"""Experimental structural v3 snapshot validation; does not prove provenance."""
import hashlib
import json
import re


def validate_snapshot(snapshot):
    keys = {'schema', 'task_id', 'system_version', 'planned_message', 'head_ref', 'head_oid', 'overlay_index', 'entries', 'digest'}
    if type(snapshot) is not dict or set(snapshot) != keys or snapshot['schema'] != 'xlfoundry.execute.gate-snapshot/v3':
        raise ValueError('snapshot schema')
    task = snapshot['task_id']
    match = re.fullmatch(r'(R[0-9]+(?:-PATCH[0-9]{2})?)-(?:BF|BB|FF|FB)[0-9]{3}', task) if type(task) is str else None
    version = snapshot['system_version']; message = snapshot['planned_message']
    if (not match or type(version) is not str or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version) or
            type(message) is not str or not message.endswith('xlfoundry:v' + version) or
            not re.search(r'(?<![A-Za-z0-9])' + re.escape(task) + r'(?![A-Za-z0-9])', message) or
            type(snapshot['head_ref']) is not str or not snapshot['head_ref'].startswith('refs/') or
            type(snapshot['head_oid']) is not str or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', snapshot['head_oid'])):
        raise ValueError('snapshot identity')
    raw = json.dumps({k:v for k,v in snapshot.items() if k != 'digest'}, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    if snapshot['digest'] != hashlib.sha256(raw).hexdigest(): raise ValueError('snapshot digest')
    paths = {f'.dev-flow/{match.group(1)}/evidence/{task}.md', f'.dev-flow/{match.group(1)}/evidence/stage-timing-ledger.json'}
    overlay = snapshot['overlay_index']
    if type(overlay) is not list or len(overlay) != 2: raise ValueError('overlay')
    seen = []
    for item in overlay:
        if type(item) is not dict or set(item) != {'path', 'state', 'index', 'head'} or item['path'] not in paths:
            raise ValueError('overlay entry')
        seen.append(item['path'])
        for side in ('index', 'head'):
            obj = item[side]
            if obj is not None and (type(obj) is not dict or set(obj) != {'mode', 'oid', 'sha256'} or
                    obj['mode'] not in ('100644', '100755') or type(obj['oid']) is not str or
                    not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', obj['oid']) or type(obj['sha256']) is not str or
                    not re.fullmatch(r'[0-9a-f]{64}', obj['sha256'])):
                raise ValueError('overlay object')
            if obj is not None and len(obj['oid']) != len(snapshot['head_oid']):
                raise ValueError('object format mismatch')
        if (item['index'] and item['head'] and item['index']['oid'] == item['head']['oid'] and
                item['index']['sha256'] != item['head']['sha256']):
            raise ValueError('conflicting object content')
        expected = 'present' if item['index'] else ('deleted' if item['head'] else 'absent')
        if item['state'] != expected: raise ValueError('overlay state')
    if seen != sorted(paths, key=lambda value: value.encode()): raise ValueError('overlay order')
    entries = snapshot['entries']
    if type(entries) is not list: raise ValueError('entries')
    ordered = []; counts = {}
    static = {'task_block', 'implementation_allowlist', 'normalized_evidence', 'gate_script',
              'system_version_rule', 'ledger_pre_gate', 'formal_test_log', 'contract', 'visual_report'}
    known = static | {'index_blob', 'worktree_blob'}
    for entry in entries:
        if (type(entry) is not dict or set(entry) != {'path', 'type', 'sha256', 'state', 'git_mode'} or
                type(entry['path']) is not str or not entry['path'] or entry['path'].startswith('/') or
                '\x00' in entry['path'] or '\\' in entry['path'] or
                any(x in ('', '.', '..') for x in entry['path'].split('/')) or
                type(entry['type']) is not str or entry['type'] not in known or
                type(entry['sha256']) is not str or not re.fullmatch(r'[0-9a-f]{64}', entry['sha256']) or
                entry['state'] not in ('present', 'deleted') or entry['git_mode'] not in ('none', '000000', '100644', '100755', '120000')):
            raise ValueError('source entry')
        if entry['type'] in static and (entry['state'] != 'present' or entry['git_mode'] != 'none'):
            raise ValueError('static source state')
        if entry['type'] not in static and ((entry['state'] == 'deleted') != (entry['git_mode'] == '000000') or
                (entry['state'] == 'present' and entry['git_mode'] not in ('100644', '100755', '120000'))):
            raise ValueError('tracked source state')
        counts[entry['type']] = counts.get(entry['type'], 0) + 1
        ordered.append((entry['path'].encode(), entry['type'].encode()))
    if ordered != sorted(set(ordered)): raise ValueError('source order')
    for kind in ('task_block', 'implementation_allowlist', 'normalized_evidence', 'gate_script', 'system_version_rule', 'ledger_pre_gate'):
        if counts.get(kind) != 1: raise ValueError('source cardinality')
    staged = {entry['path']: entry for entry in entries if entry['type'] == 'index_blob'}
    for item in overlay:
        index, head = item['index'], item['head']
        changed = ((index is None) != (head is None) or
                   (index is not None and head is not None and (index['mode'], index['oid']) != (head['mode'], head['oid'])))
        entry = staged.get(item['path'])
        if changed != (entry is not None): raise ValueError('overlay staged presence')
        if entry is None: continue
        if index is None:
            if (entry['state'] != 'deleted' or entry['git_mode'] != '000000' or
                    entry['sha256'] != hashlib.sha256(b'xlfoundry:deleted/v1').hexdigest()):
                raise ValueError('overlay deletion')
        elif entry['state'] != 'present' or entry['git_mode'] != index['mode'] or entry['sha256'] != index['sha256']:
            raise ValueError('overlay staged content')
    return True
