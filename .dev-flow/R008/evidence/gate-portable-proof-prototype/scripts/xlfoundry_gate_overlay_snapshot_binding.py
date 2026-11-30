"""Experimental full-snapshot-to-v3-overlay binding; not a gate orchestrator."""
import hashlib
import json
from pathlib import Path
import re

from xlfoundry_gate_snapshot_capture import capture_gate_inputs
from xlfoundry_gate_overlay_v3 import capture as capture_overlay, read as read_overlay
from xlfoundry_gate_snapshot_validation import validate_snapshot


def capture_bound(root, git_dir, inputs, operation):
    if type(inputs) is not dict or set(inputs) != {'snapshot', 'preexisting_untracked'} or type(inputs['preexisting_untracked']) is not list:
        raise ValueError('gate inputs schema')
    snapshot = inputs['snapshot']
    validate_snapshot(snapshot)
    keys = {'schema', 'task_id', 'system_version', 'planned_message', 'head_ref', 'head_oid', 'overlay_index', 'entries', 'digest'}
    if type(snapshot) is not dict or set(snapshot) != keys or snapshot['schema'] != 'xlfoundry.execute.gate-snapshot/v3':
        raise ValueError('snapshot schema')
    task = snapshot['task_id']
    if type(task) is not str or not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}', task): raise ValueError('task')
    rc = task.rsplit('-', 1)[0]
    paths = {f'.dev-flow/{rc}/evidence/{task}.md', f'.dev-flow/{rc}/evidence/stage-timing-ledger.json'}
    raw = json.dumps({k:v for k,v in snapshot.items() if k != 'digest'}, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    if snapshot['digest'] != hashlib.sha256(raw).hexdigest(): raise ValueError('snapshot digest')
    if (type(snapshot['overlay_index']) is not list or len(snapshot['overlay_index']) != 2 or
            any(type(x) is not dict or set(x) != {'path', 'state', 'index', 'head'} for x in snapshot['overlay_index']) or
            {x['path'] for x in snapshot['overlay_index']} != paths): raise ValueError('overlay paths')

    def recheck():
        current = capture_gate_inputs(Path(root), rc, task, snapshot['planned_message'])
        if current != inputs: raise ValueError('gate inputs changed')
    recheck()
    digest = capture_overlay(root, git_dir, task, operation, snapshot['digest'], paths)
    observed = read_overlay(git_dir, task, operation, snapshot['digest'], paths, digest)
    if (observed['head_ref'], observed['head_oid']) != (snapshot['head_ref'], snapshot['head_oid']): raise ValueError('head mismatch')
    for expected in snapshot['overlay_index']:
        found = observed['paths'][expected['path']]
        if found['state'] != expected['state']: raise ValueError('overlay state mismatch')
        for side in ('index', 'head'):
            data = found[side + '_bytes']
            actual = None if data is None else {'mode': found[side + '_mode'], 'oid': found[side + '_oid'], 'sha256': hashlib.sha256(data).hexdigest()}
            if actual != expected[side]: raise ValueError('overlay metadata mismatch')
    recheck()
    return digest
