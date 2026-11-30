"""Portable consistency evidence from a real gate/timing run; NEVER commit authorization.

The baseline digest is supplied by the caller and is not a source of authority.
The bundle is not a substitute for independent subagent evidence, a trusted
snapshot, the prepared/sealed manifest, or commit and recovery validation.
"""
import base64
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets

from xlfoundry_gate_baseline_store import read_baseline, _canonical, _validate, _identity
from xlfoundry_gate_cold_end import classify_end
from xlfoundry_gate_end_intent_v3 import _encode
from xlfoundry_gate_git_provider import _read_stable
from xlfoundry_gate_ledger_begin import _load, _canonical as ledger_canonical, verify_begin_phase
from xlfoundry_gate_ledger_end import verify_end_phase
from xlfoundry_gate_orchestration_intent import _read_file
from xlfoundry_gate_overlay_store import _Directory
from xlfoundry_gate_snapshot_validation import validate_snapshot


def _read_sidecars(git_dir, task, gate):
    fds = []; names = []
    try:
        fd = os.open(git_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW); fds.append(fd)
        for name in ('xlfoundry-gate-receipts-v3', task, gate):
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            fds.append(fd); names.append(name)
        directory = _Directory(str(git_dir), fds, names)
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB); directory.check()
        result = {}
        for filename, key in (('INTENT.json','gate_intent'), ('INVOCATION.json','gate_receipt'),
                              ('END_INTENT.json','end_intent'), ('END_RESULT.json','end_result')):
            raw = _read_file(directory, filename)
            try: value = json.loads(raw)
            except (ValueError, UnicodeError) as exc: raise ValueError('sidecar json') from exc
            if _encode(value) != raw: raise ValueError('noncanonical sidecar')
            result[key] = value
        directory.check(); return result
    finally:
        for fd in reversed(fds): os.close(fd)


def collect(*, root, git_dir, task, gate_id, run_id, sequence, begin_id, end_id, message, baseline_digest):
    args = dict(task=task, gate_id=gate_id, run_id=run_id, sequence=sequence, begin_id=begin_id,
                end_id=end_id, message=message, baseline_digest=baseline_digest)
    result = classify_end(root, git_dir, **args)
    if result != {'state':'end_completed_pending_validation_untrusted', 'ledger_end_observed':True}:
        raise ValueError('incomplete end evidence')
    baseline = read_baseline(git_dir, task_id=task, run_id=run_id, begin_id=begin_id,
                             gate_id=gate_id, expected_digest=baseline_digest)
    path = Path(root) / f'.dev-flow/{task.rsplit("-",1)[0]}/evidence/stage-timing-ledger.json'
    ledger, mode = _read_stable(Path(root), path, path.lstat())
    if mode not in ('100644','100755'): raise ValueError('ledger mode')
    sidecars = _read_sidecars(git_dir, task, gate_id)
    bundle = {'schema':'xlfoundry.execute.portable-gate-evidence/v1', 'baseline_digest':baseline_digest,
              'baseline':baseline, 'end_ledger_base64':base64.b64encode(ledger).decode('ascii'), **sidecars}
    validate(bundle)
    if classify_end(root, git_dir, **args) != result: raise ValueError('live state drift')
    again, again_mode = _read_stable(Path(root), path, path.lstat())
    if (again, again_mode) != (ledger, mode) or _read_sidecars(git_dir, task, gate_id) != sidecars:
        raise ValueError('lineage drift')
    return bundle


def validate(bundle, expected_digest=None):
    if type(bundle) is not dict or set(bundle) != {'schema','baseline_digest','baseline','end_ledger_base64',
                                                   'gate_intent','gate_receipt','end_intent','end_result'}:
        raise ValueError('bundle schema')
    if bundle['schema'] != 'xlfoundry.execute.portable-gate-evidence/v1': raise ValueError('bundle schema')
    raw = _encode(bundle)
    if expected_digest is not None and hashlib.sha256(raw).hexdigest() != expected_digest: raise ValueError('bundle digest')
    base = bundle['baseline']
    keys = {'schema','task_id','run_id','begin_id','gate_id','inputs','ledger_base64','ledger_sha256','runtime'}
    if type(base) is not dict or set(base) != keys or base['schema'] != 'xlfoundry.execute.gate-baseline/v1': raise ValueError('baseline schema')
    if hashlib.sha256(_encode(base)).hexdigest() != bundle['baseline_digest']: raise ValueError('baseline digest')
    task, run, begin, gate = (base[k] for k in ('task_id','run_id','begin_id','gate_id'))
    _identity(task, run, begin, gate)
    try:
        before = base64.b64decode(base['ledger_base64'], validate=True)
        ended = base64.b64decode(bundle['end_ledger_base64'], validate=True)
    except (ValueError, TypeError) as exc: raise ValueError('ledger encoding') from exc
    if hashlib.sha256(before).hexdigest() != base['ledger_sha256']: raise ValueError('ledger digest')
    _validate(base['inputs'], before, base['runtime'], task, run, begin, gate)
    validate_snapshot(base['inputs']['snapshot'])
    result = bundle['end_result']; intent = bundle['end_intent']
    if type(intent) is not dict or set(intent) != {'schema','task','gate_id','run_id','sequence','begin_id','end_id','gate_receipt_sha256','argv'}:
        raise ValueError('end intent')
    sequence, end = intent['sequence'], intent['end_id']
    if type(sequence) is not int or sequence < 1 or type(end) is not str or not end or len({begin, gate, end}) != 3:
        raise ValueError('timing identity')
    parsed = _load(ended)
    matches = [x for x in parsed['operations'] if type(x) is dict and x.get('operation_id') == end]
    if len(matches) != 1 or parsed['operations'][-1] is not matches[0] or _encode(matches[0].get('result')) != _encode(result):
        raise ValueError('end result binding')
    rebuilt = copy.deepcopy(parsed); rebuilt['operations'].pop()
    runs = [x for x in rebuilt['runs'] if type(x) is dict and x.get('run_id') == run]
    if len(runs) != 1: raise ValueError('run identity')
    records = [x for x in runs[0]['records'] if type(x) is dict and type(x.get('sequence')) is int and x['sequence'] == sequence]
    if len(records) != 1: raise ValueError('sequence identity')
    records[0].update({'end_ts':None,'duration_ms':None,'status':'incomplete','quality_outcome':None,'subagent_execution_id':None})
    begun = ledger_canonical(rebuilt)
    verify_begin_phase(before, begun, task_id=task, run_id=run, sequence=sequence, begin_id=begin)
    verify_end_phase(begun, ended, task_id=task, run_id=run, sequence=sequence, end_id=end)
    inputs = base['inputs']; snapshot = inputs['snapshot']; message = snapshot['planned_message']
    overlay = bundle['gate_receipt'].get('overlay_digest') if type(bundle['gate_receipt']) is dict else None
    if type(overlay) is not str or len(overlay) != 64 or any(c not in '0123456789abcdef' for c in overlay): raise ValueError('overlay')
    untracked = hashlib.sha256(_canonical(inputs['preexisting_untracked'])).hexdigest()
    argv = ['bash','scripts/xlfoundry-commit-gate.sh',task,'--message',message]
    common = {'task':task,'operation':gate,'snapshot_digest':snapshot['digest'],'untracked_digest':untracked,'overlay_digest':overlay,'argv':argv}
    expected_gate_intent = dict(common, schema='xlfoundry.execute.gate-intent/v3', timing={'run_id':run,'sequence':sequence,'begin_id':begin})
    expected_gate_receipt = dict(common, schema='xlfoundry.execute.gate-invocation/v3', run_id=run, sequence=sequence, begin_id=begin,
                                 exit_code=0, stdout=f'[xlfoundry-commit-gate] ALLOWED: {task}\n', stderr='')
    if _encode(bundle['gate_intent']) != _encode(expected_gate_intent) or _encode(bundle['gate_receipt']) != _encode(expected_gate_receipt): raise ValueError('gate receipt binding')
    expected_end = {'schema':'xlfoundry.execute.end-intent/v3','task':task,'gate_id':gate,'run_id':run,'sequence':sequence,
                    'begin_id':begin,'end_id':end,'gate_receipt_sha256':hashlib.sha256(_encode(expected_gate_receipt)).hexdigest(),
                    'argv':['bash','scripts/xlfoundry-stage-timing.sh','end-phase','--rc',task.rsplit('-',1)[0],'--task',task,
                            '--operation-id',end,'--run-id',run,'--sequence',str(sequence),'--status','succeeded']}
    if _encode(intent) != _encode(expected_end): raise ValueError('end intent binding')
    return 'untrusted_consistent'


def publish(path, bundle, fault=lambda _:None):
    validate(bundle)
    path = Path(path)
    if not path.is_absolute() or path.name in ('', '.', '..'): raise ValueError('absolute output path')
    raw = _encode(bundle); parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    temp = None; fd = None
    try:
        temp = '.proof-' + secrets.token_hex(16)
        initial = os.fstat(parent)
        def check_parent():
            named = os.stat(path.parent, follow_symlinks=False)
            if not __import__('stat').S_ISDIR(named.st_mode) or (named.st_dev, named.st_ino) != (initial.st_dev, initial.st_ino):
                raise ValueError('output directory changed')
        check_parent()
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        data = memoryview(raw)
        while data:
            n = os.write(fd, data)
            if n <= 0: raise OSError('short write')
            data = data[n:]
        os.fsync(fd); os.close(fd); fd = None; fault('temp_fsync')
        check_parent()
        os.link(temp, path.name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
        os.fsync(parent); fault('published'); check_parent()
        check = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            before = os.fstat(check)
            if not __import__('stat').S_ISREG(before.st_mode): raise ValueError('unsafe output')
            chunks = []
            while True:
                part = os.read(check, 65536)
                if not part: break
                chunks.append(part)
                if sum(map(len, chunks)) > len(raw): raise ValueError('output size')
            after = os.fstat(check); named = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
            shape = lambda x: (x.st_dev, x.st_ino, x.st_mode, x.st_size, x.st_mtime_ns)
            if shape(before) != shape(after) or shape(after) != shape(named) or b''.join(chunks) != raw: raise ValueError('published bytes changed')
        finally: os.close(check)
        check_parent()
        return hashlib.sha256(raw).hexdigest()
    finally:
        if fd is not None: os.close(fd)
        if temp is not None:
            try: os.unlink(temp, dir_fd=parent); os.fsync(parent)
            except FileNotFoundError: pass
        os.close(parent)
