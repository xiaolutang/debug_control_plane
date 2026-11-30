"""Experimental real begin-phase and gate chain; not a complete workflow."""
from xlfoundry_gate_git_environment import isolated_env as _isolated_git_env
import json
import os
from pathlib import Path
import re
import subprocess

from xlfoundry_gate_git_provider import _read_stable
from xlfoundry_gate_snapshot_capture import capture_gate_inputs
from xlfoundry_gate_overlay_snapshot_binding import capture_bound
from xlfoundry_gate_invocation_v3 import invoke


def _strict_response(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result: raise ValueError('duplicate response field')
            result[key] = value
        return result
    try:
        return json.loads(raw, object_pairs_hook=unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite value')))
    except (ValueError, UnicodeError, TypeError) as exc:
        raise ValueError('begin receipt') from exc


def run_gate(root, git_dir, rc, task, message, run_id, begin_id, gate_id):
    if (type(run_id) is not str or not run_id or type(begin_id) is not str or type(gate_id) is not str or begin_id == gate_id or
            not all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{7,127}', x) for x in (begin_id, gate_id))): raise ValueError('identity')
    root = Path(root)
    if not root.is_absolute(): raise ValueError('root')
    inputs = capture_gate_inputs(root, rc, task, message)
    ledger = root / f'.dev-flow/{rc}/evidence/stage-timing-ledger.json'
    before, mode = _read_stable(root, ledger, ledger.lstat())
    if mode not in ('100644', '100755'): raise ValueError('ledger mode')
    marker = capture_bound(root, git_dir, inputs, gate_id)
    env = _isolated_git_env()
    env['XLF_PROJECT_ROOT'] = str(root)
    argv = ['bash', 'scripts/xlfoundry-stage-timing.sh', 'begin-phase', '--rc', rc, '--task', task,
            '--operation-id', begin_id, '--run-id', run_id, '--phase', 'commit_gate']
    result = subprocess.run(argv, cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if result.returncode != 0 or result.stderr: raise ValueError('begin phase failed')
    response = _strict_response(result.stdout)
    if (type(response) is not dict or set(response) != {'result_code','data','warnings'} or response['result_code'] != 'phase_started' or
        type(response['data']) is not dict or set(response['data']) != {'run_id','sequence','phase','start_ts'} or
        response['data']['run_id'] != run_id or response['data']['phase'] != 'commit_gate' or
        type(response['data']['sequence']) is not int or response['data']['sequence'] < 1 or response['warnings'] != []): raise ValueError('begin receipt')
    timing = {'before_ledger':before, 'run_id':run_id, 'sequence':response['data']['sequence'], 'begin_id':begin_id}
    return invoke(root, git_dir, inputs, gate_id, marker, timing=timing)
