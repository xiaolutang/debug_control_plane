"""Experimental untrusted reconstruction of a timing begin ledger; read-only."""
from xlfoundry_gate_git_environment import isolated_env as _isolated_git_env
import base64
import copy
import os
from pathlib import Path
import subprocess

from xlfoundry_gate_baseline_store import read_baseline, _identity
from xlfoundry_gate_git_provider import _read_stable
from xlfoundry_gate_ledger_begin import _load, _canonical, verify_begin_phase
from xlfoundry_gate_ledger_end import verify_end_phase


def rebuild_begin(root, git_dir, *, task, gate_id, run_id, sequence, begin_id, end_id, baseline_digest):
    _identity(task, run_id, begin_id, gate_id)
    if (not Path(root).is_absolute() or not Path(git_dir).is_absolute() or type(end_id) is not str or
        end_id in (begin_id, gate_id) or type(sequence) is not int or sequence < 1): raise ValueError('identity')
    env = _isolated_git_env()
    actual = subprocess.check_output(['git', '--no-lazy-fetch', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.attributesfile=/dev/null', '-c', 'init.templateDir=','-C',str(root),'rev-parse','--absolute-git-dir'], env=env).decode().strip()
    if not os.path.samefile(actual, git_dir): raise ValueError('git dir')
    bundle = read_baseline(git_dir, task_id=task, run_id=run_id, begin_id=begin_id, gate_id=gate_id, expected_digest=baseline_digest)
    baseline = base64.b64decode(bundle['ledger_base64'], validate=True)
    ledger_path = Path(root) / f'.dev-flow/{task.rsplit("-",1)[0]}/evidence/stage-timing-ledger.json'
    current, mode = _read_stable(Path(root), ledger_path, ledger_path.lstat())
    if mode not in ('100644', '100755'): raise ValueError('ledger mode')
    parsed = _load(current)
    ops = [o for o in parsed['operations'] if type(o) is dict and o.get('operation_id') == end_id]
    if len(ops) != 1 or not parsed['operations'] or parsed['operations'][-1] is not ops[0]: raise ValueError('end operation cardinality')
    if any(type(o) is dict and o.get('operation_id') == gate_id for o in parsed['operations']): raise ValueError('operation collision')
    runs = [r for r in parsed['runs'] if type(r) is dict and r.get('run_id') == run_id]
    if len(runs) != 1 or type(runs[0].get('records')) is not list: raise ValueError('run cardinality')
    records = [r for r in runs[0]['records'] if type(r) is dict and type(r.get('sequence')) is int and r['sequence'] == sequence]
    if len(records) != 1: raise ValueError('record cardinality')
    rebuilt = copy.deepcopy(parsed); rebuilt['operations'].pop()
    target = next(r for r in rebuilt['runs'] if r['run_id'] == run_id)
    record = next(r for r in target['records'] if type(r.get('sequence')) is int and r['sequence'] == sequence)
    record.update({'end_ts':None,'duration_ms':None,'status':'incomplete','quality_outcome':None,'subagent_execution_id':None})
    begun = _canonical(rebuilt)
    verify_begin_phase(baseline, begun, task_id=task, run_id=run_id, sequence=sequence, begin_id=begin_id)
    verify_end_phase(begun, current, task_id=task, run_id=run_id, sequence=sequence, end_id=end_id)
    return {'trust':'untrusted', 'begun_ledger':begun}
