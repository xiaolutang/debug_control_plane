"""Experimental durable end-phase intent and identical timing CLI replay."""
from xlfoundry_gate_git_environment import isolated_env as _isolated_git_env
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from xlfoundry_gate_overlay_store import _Directory


def _encode(value): return (json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode()


def _write_bytes(fd, data):
    remaining = memoryview(data)
    while remaining:
        n = os.write(fd, remaining)
        if not n: raise OSError('short write')
        remaining = remaining[n:]


def _atomic_publish(directory, name, data):
    """Publish without replacement; abandoned temp files cause fail-closed."""
    parent = directory.fd; temporary = '.' + name + '.pending'
    obj = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent)
    try:
        _write_bytes(obj, data); os.fsync(obj)
    finally: os.close(obj)
    directory.check()
    os.link(temporary, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
    os.fsync(parent); directory.check()
    os.unlink(temporary, dir_fd=parent); os.fsync(parent); directory.check()


def end_phase(*, root, git_dir, task, gate_id, run_id, sequence, begin_id, end_id, message, snapshot_digest, untracked_digest, overlay_digest):
    if (not Path(root).is_absolute() or not Path(git_dir).is_absolute() or type(task) is not str or not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}', task) or
        any(type(x) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{7,127}', x) for x in (gate_id, begin_id, end_id)) or len({gate_id, begin_id, end_id}) != 3 or
        type(run_id) is not str or not run_id or type(sequence) is not int or sequence < 1 or type(message) is not str or not message or
        any(type(x) is not str or not re.fullmatch(r'[0-9a-f]{64}', x) for x in (snapshot_digest, untracked_digest, overlay_digest))): raise ValueError('identity')
    env = _isolated_git_env(); env['XLF_PROJECT_ROOT'] = str(root)
    actual = subprocess.check_output(['git', '--no-lazy-fetch', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.attributesfile=/dev/null', '-c', 'init.templateDir=','-C',str(root),'rev-parse','--absolute-git-dir'], env=env).decode().strip()
    if not os.path.samefile(actual, git_dir): raise ValueError('git dir')
    fd = os.open(git_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW); fds = [fd]; names = []
    try:
        for name in ('xlfoundry-gate-receipts-v3', task, gate_id):
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd); fds.append(fd); names.append(name)
        directory = _Directory(str(git_dir), fds, names); fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); directory.check()
        def read(name):
            obj = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            try:
                before = os.fstat(obj)
                if not stat.S_ISREG(before.st_mode) or before.st_size > 65536: raise ValueError('sidecar')
                out = b''
                while True:
                    chunk = os.read(obj, 65536)
                    if not chunk: break
                    out += chunk
                    if len(out) > 65536: raise ValueError('sidecar size')
                after = os.fstat(obj); named = os.stat(name, dir_fd=fd, follow_symlinks=False)
                shape = lambda s:(s.st_dev,s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns)
                if shape(before) != shape(after) or shape(after) != shape(named): raise ValueError('sidecar changed')
                return out
            finally: os.close(obj)
        gate_argv = ['bash','scripts/xlfoundry-commit-gate.sh',task,'--message',message]
        identity = {'task':task,'operation':gate_id,'snapshot_digest':snapshot_digest,'untracked_digest':untracked_digest,'overlay_digest':overlay_digest,'argv':gate_argv}
        gate_intent = dict(identity, schema='xlfoundry.execute.gate-intent/v3', timing={'run_id':run_id,'sequence':sequence,'begin_id':begin_id})
        receipt = dict(identity, schema='xlfoundry.execute.gate-invocation/v3', run_id=run_id, sequence=sequence, begin_id=begin_id,
                       exit_code=0, stdout=f'[xlfoundry-commit-gate] ALLOWED: {task}\n', stderr='')
        if read('INTENT.json') != _encode(gate_intent): raise ValueError('gate intent')
        receipt_bytes = read('INVOCATION.json')
        if receipt_bytes != _encode(receipt): raise ValueError('gate receipt')
        rc = task.rsplit('-',1)[0]
        argv = ['bash','scripts/xlfoundry-stage-timing.sh','end-phase','--rc',rc,'--task',task,'--operation-id',end_id,'--run-id',run_id,'--sequence',str(sequence),'--status','succeeded']
        intent = _encode({'schema':'xlfoundry.execute.end-intent/v3','task':task,'gate_id':gate_id,'run_id':run_id,'sequence':sequence,
                          'begin_id':begin_id,'end_id':end_id,'gate_receipt_sha256':hashlib.sha256(receipt_bytes).hexdigest(),'argv':argv})
        for pending_name in ('.END_INTENT.json.pending', '.END_RESULT.json.pending'):
            try: os.stat(pending_name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError: pass
            else: raise ValueError('incomplete sidecar publication')
        try: existing = read('END_INTENT.json')
        except FileNotFoundError: _atomic_publish(directory, 'END_INTENT.json', intent); existing = read('END_INTENT.json')
        if existing != intent: raise ValueError('end intent mismatch')
        directory.check()
        completed = subprocess.run(argv, cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        if completed.returncode != 0 or completed.stderr: raise ValueError('timing end failed')
        def unique(pairs):
            output = {}
            for k,v in pairs:
                if k in output: raise ValueError('duplicate json')
                output[k] = v
            return output
        try: result = json.loads(completed.stdout, object_pairs_hook=unique, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('constant')))
        except (ValueError, UnicodeError) as exc: raise ValueError('end response') from exc
        if (type(result) is not dict or set(result) != {'result_code','data','warnings'} or result['result_code'] != 'phase_succeeded' or result['warnings'] != [] or
            type(result['data']) is not dict or set(result['data']) != {'run_id','sequence','phase','status','duration_ms'} or
            result['data']['run_id'] != run_id or type(result['data']['sequence']) is not int or result['data']['sequence'] != sequence or
            result['data']['phase'] != 'commit_gate' or result['data']['status'] != 'succeeded' or type(result['data']['duration_ms']) is not int or result['data']['duration_ms'] < 0): raise ValueError('end response')
        raw = _encode(result)
        try: old = read('END_RESULT.json')
        except FileNotFoundError: _atomic_publish(directory, 'END_RESULT.json', raw); old = read('END_RESULT.json')
        if old != raw or read('END_INTENT.json') != intent or read('INVOCATION.json') != receipt_bytes: raise ValueError('end evidence changed')
        directory.check(); return result
    finally:
        for item in reversed(fds): os.close(item)
