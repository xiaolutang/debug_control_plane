"""Read-only end classification; evidence remains untrusted without external provenance."""
from xlfoundry_gate_git_environment import isolated_env as _isolated_git_env
import base64
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess

from xlfoundry_gate_baseline_store import read_baseline
from xlfoundry_gate_orchestration_intent import load_verified, _read_file
from xlfoundry_gate_git_provider import _read_stable
from xlfoundry_gate_ledger_begin import verify_begin_phase, _load
from xlfoundry_gate_ledger_end import verify_end_phase
from xlfoundry_gate_overlay_store import _Directory
from xlfoundry_gate_end_intent_v3 import _encode
from xlfoundry_gate_rebuild_begin import rebuild_begin
from xlfoundry_gate_snapshot_capture import capture_gate_inputs
from xlfoundry_gate_snapshot_validation import validate_snapshot
from xlfoundry_gate_timing_runtime import capture_runtime
from xlfoundry_gate_inputs_begin import verify_inputs_begin
from xlfoundry_gate_baseline_store import _canonical


def classify_end(root, git_dir, *, task, gate_id, run_id, sequence, begin_id, end_id, message, baseline_digest):
    if (not Path(root).is_absolute() or not Path(git_dir).is_absolute() or type(task) is not str or not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}', task) or
        any(type(x) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{7,127}', x) for x in (gate_id, begin_id, end_id)) or len({gate_id, begin_id, end_id}) != 3 or
        type(run_id) is not str or not run_id or type(sequence) is not int or sequence < 1): raise ValueError('identity')
    env = _isolated_git_env()
    actual = subprocess.check_output(['git', '--no-lazy-fetch', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.attributesfile=/dev/null', '-c', 'init.templateDir=','-C',str(root),'rev-parse','--absolute-git-dir'], env=env).decode().strip()
    if not os.path.samefile(actual, git_dir): raise ValueError('git dir')
    bundle = read_baseline(git_dir, task_id=task, run_id=run_id, begin_id=begin_id, gate_id=gate_id, expected_digest=baseline_digest)
    before = base64.b64decode(bundle['ledger_base64'], validate=True); inputs = bundle['inputs']
    if inputs['snapshot']['planned_message'] != message: raise ValueError('message')
    orchestration = load_verified(git_dir, task_id=task, run_id=run_id, begin_id=begin_id, gate_id=gate_id,
                                  inputs=inputs, ledger_raw=before, runtime=bundle['runtime'])
    ledger_path = Path(root) / f'.dev-flow/{task.rsplit("-",1)[0]}/evidence/stage-timing-ledger.json'
    current, mode = _read_stable(Path(root), ledger_path, ledger_path.lstat())
    if mode not in ('100644', '100755'): raise ValueError('ledger mode')
    parsed = _load(current)
    end_ops = [item for item in parsed['operations'] if type(item) is dict and item.get('operation_id') == end_id]
    ended = bool(end_ops)
    if ended:
        rebuilt = rebuild_begin(root, git_dir, task=task, gate_id=gate_id, run_id=run_id, sequence=sequence,
                                begin_id=begin_id, end_id=end_id, baseline_digest=baseline_digest)
        begun_ledger = rebuilt['begun_ledger']
        verify_end_phase(begun_ledger, current, task_id=task, run_id=run_id, sequence=sequence, end_id=end_id)
    else:
        verify_begin_phase(before, current, task_id=task, run_id=run_id, sequence=sequence, begin_id=begin_id)
        begun_ledger = current
    live = capture_gate_inputs(Path(root), task.rsplit('-',1)[0], task, message)
    if _canonical(capture_runtime(root)) != _canonical(bundle['runtime']): raise ValueError('runtime changed')
    snap = live['snapshot']; validate_snapshot(snap)
    path = f'.dev-flow/{task.rsplit("-",1)[0]}/evidence/stage-timing-ledger.json'
    entries = snap['entries']; source = [e for e in entries if e['path'] == path and e['type'] == 'ledger_pre_gate']
    worktree = [e for e in entries if e['path'] == path and e['type'] == 'worktree_blob']
    overlay = [e for e in snap['overlay_index'] if e['path'] == path]
    checksum = hashlib.sha256(current).hexdigest()
    if len(source) != 1 or source[0]['sha256'] != checksum or len(worktree) > 1 or len(overlay) != 1: raise ValueError('live ledger binding')
    index = overlay[0]['index']
    if overlay[0]['state'] != 'present' or type(index) is not dict or index['mode'] not in ('100644','100755') or mode != '100644': raise ValueError('live ledger index')
    if worktree:
        if worktree[0] != {'path':path,'type':'worktree_blob','state':'present','git_mode':mode,'sha256':checksum}: raise ValueError('live ledger worktree')
    else:
        oid = index['oid']; blob = b'blob ' + str(len(current)).encode() + b'\0' + current
        actual_oid = (hashlib.sha1(blob) if len(oid) == 40 else hashlib.sha256(blob)).hexdigest()
        if index['sha256'] != checksum or oid != actual_oid: raise ValueError('live ledger index content')
    normalized = copy.deepcopy(live); target = normalized['snapshot']
    target['entries'] = [e for e in target['entries'] if not (e['path'] == path and e['type'] in ('ledger_pre_gate','worktree_blob'))]
    begun_hash = hashlib.sha256(begun_ledger).hexdigest()
    target['entries'].append({'path':path,'type':'ledger_pre_gate','state':'present','git_mode':'none','sha256':begun_hash})
    if begun_hash != index['sha256'] or index['mode'] != '100644':
        target['entries'].append({'path':path,'type':'worktree_blob','state':'present','git_mode':mode,'sha256':begun_hash})
    target['entries'].sort(key=lambda e:(e['path'].encode(),e['type'].encode()))
    target['digest'] = hashlib.sha256(json.dumps({k:v for k,v in target.items() if k != 'digest'}, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    verify_inputs_begin(inputs, before, normalized, begun_ledger, task_id=task, run_id=run_id, sequence=sequence, begin_id=begin_id)
    if any(type(item) is dict and item.get('operation_id') == gate_id for item in parsed['operations']):
        raise ValueError('gate operation collision')
    untracked_digest = hashlib.sha256(json.dumps(inputs['preexisting_untracked'], ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    gate_argv = ['bash','scripts/xlfoundry-commit-gate.sh',task,'--message',message]
    common = {'task':task,'operation':gate_id,'snapshot_digest':inputs['snapshot']['digest'],'untracked_digest':untracked_digest,'overlay_digest':orchestration['overlay_digest'],'argv':gate_argv}
    gate_intent = dict(common, schema='xlfoundry.execute.gate-intent/v3', timing={'run_id':run_id,'sequence':sequence,'begin_id':begin_id})
    receipt = dict(common, schema='xlfoundry.execute.gate-invocation/v3', run_id=run_id, sequence=sequence, begin_id=begin_id,
                   exit_code=0, stdout=f'[xlfoundry-commit-gate] ALLOWED: {task}\n', stderr='')
    receipt_raw = _encode(receipt)
    rc = task.rsplit('-',1)[0]
    argv = ['bash','scripts/xlfoundry-stage-timing.sh','end-phase','--rc',rc,'--task',task,'--operation-id',end_id,'--run-id',run_id,'--sequence',str(sequence),'--status','succeeded']
    end_intent = {'schema':'xlfoundry.execute.end-intent/v3','task':task,'gate_id':gate_id,'run_id':run_id,'sequence':sequence,
                  'begin_id':begin_id,'end_id':end_id,'gate_receipt_sha256':hashlib.sha256(receipt_raw).hexdigest(),'argv':argv}
    fd = os.open(git_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW); fds = [fd]; names = []
    try:
        for name in ('xlfoundry-gate-receipts-v3', task, gate_id):
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd); fds.append(fd); names.append(name)
        directory = _Directory(str(git_dir), fds, names); fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB); directory.check()
        for name, value in (('INTENT.json',gate_intent), ('INVOCATION.json',receipt), ('END_INTENT.json',end_intent)):
            if _read_file(directory, name) != _encode(value): raise ValueError('sidecar mismatch')
        for name in ('.END_INTENT.json.pending','.END_RESULT.json.pending'):
            try: os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError: pass
            else: raise ValueError('incomplete publication')
        try: result_raw = _read_file(directory, 'END_RESULT.json')
        except FileNotFoundError:
            directory.check(); return {'state':'end_outcome_unknown_untrusted', 'ledger_end_observed':ended}
        if not ended: raise ValueError('result without ledger end')
        operations = [o for o in json.loads(current)['operations'] if type(o) is dict and o.get('operation_id') == end_id]
        if len(operations) != 1 or result_raw != _encode(operations[0]['result']): raise ValueError('end result mismatch')
        directory.check(); return {'state':'end_completed_pending_validation_untrusted', 'ledger_end_observed':True}
    finally:
        for descriptor in reversed(fds): os.close(descriptor)
