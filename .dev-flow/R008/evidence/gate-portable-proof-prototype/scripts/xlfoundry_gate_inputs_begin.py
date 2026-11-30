"""Experimental comparison of gate inputs across a single real timing begin."""
import copy
import hashlib
import json
import re

from xlfoundry_gate_ledger_begin import verify_begin_phase
from xlfoundry_gate_snapshot_validation import validate_snapshot


def verify_inputs_begin(before, before_ledger, after, after_ledger, *, task_id, run_id, sequence, begin_id):
    verify_begin_phase(before_ledger, after_ledger, task_id=task_id, run_id=run_id, sequence=sequence, begin_id=begin_id)
    if not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}', task_id): raise ValueError('task')
    rc = task_id.rsplit('-', 1)[0]; path = f'.dev-flow/{rc}/evidence/stage-timing-ledger.json'
    snapshots = []
    for is_before, inputs, raw in ((True, before, before_ledger), (False, after, after_ledger)):
        if type(inputs) is not dict or set(inputs) != {'snapshot','preexisting_untracked'} or type(inputs['preexisting_untracked']) is not list: raise ValueError('inputs')
        snap = inputs['snapshot']
        validate_snapshot(snap)
        keys = {'schema','task_id','system_version','planned_message','head_ref','head_oid','overlay_index','entries','digest'}
        if type(snap) is not dict or set(snap) != keys or snap['schema'] != 'xlfoundry.execute.gate-snapshot/v3' or snap['task_id'] != task_id: raise ValueError('snapshot')
        encoded = json.dumps({k:v for k,v in snap.items() if k != 'digest'}, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
        if snap['digest'] != hashlib.sha256(encoded).hexdigest(): raise ValueError('snapshot digest')
        entries = snap['entries']
        if type(entries) is not list or any(type(e) is not dict or set(e) != {'path','type','state','git_mode','sha256'} for e in entries): raise ValueError('entries')
        source = [e for e in entries if e['path'] == path and e['type'] == 'ledger_pre_gate']
        worktree = [e for e in entries if e['path'] == path and e['type'] == 'worktree_blob']
        overlay = [e for e in snap['overlay_index'] if e.get('path') == path]
        if len(source) != 1 or len(worktree) > 1 or len(overlay) != 1: raise ValueError('ledger cardinality')
        checksum = hashlib.sha256(raw).hexdigest()
        if source[0] != {'path':path, 'type':'ledger_pre_gate', 'state':'present', 'git_mode':'none', 'sha256':checksum}: raise ValueError('ledger source mismatch')
        index = overlay[0].get('index')
        if overlay[0].get('state') != 'present' or type(index) is not dict or index.get('mode') not in ('100644','100755'): raise ValueError('ledger must be tracked')
        if is_before and worktree: raise ValueError('ledger not staged at baseline')
        if worktree:
            if worktree[0] != {'path':path, 'type':'worktree_blob', 'state':'present', 'git_mode':'100644', 'sha256':checksum}: raise ValueError('ledger worktree mismatch')
        else:
            if not is_before and index['mode'] != '100644': raise ValueError('missing worktree mode change')
            oid = index.get('oid')
            if type(oid) is not str or not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', oid): raise ValueError('index oid')
            git_blob = b'blob ' + str(len(raw)).encode('ascii') + b'\0' + raw
            actual_oid = (hashlib.sha1(git_blob) if len(oid) == 40 else hashlib.sha256(git_blob)).hexdigest()
            if checksum != index.get('sha256') or oid != actual_oid: raise ValueError('missing worktree ledger change')
        normalized = copy.deepcopy(snap); normalized.pop('digest')
        normalized['entries'] = [e for e in normalized['entries'] if not (e['path'] == path and e['type'] in ('ledger_pre_gate','worktree_blob'))]
        snapshots.append(normalized)
    if snapshots[0] != snapshots[1] or before['preexisting_untracked'] != after['preexisting_untracked']: raise ValueError('other gate inputs changed')
    return True
