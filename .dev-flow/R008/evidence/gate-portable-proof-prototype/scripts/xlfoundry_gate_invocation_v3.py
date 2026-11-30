"""Experimental real-gate invocation; not a timing or recovery orchestrator."""
from xlfoundry_gate_git_environment import isolated_env as _isolated_git_env
import hashlib
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess

from xlfoundry_gate_overlay_v3 import read as read_overlay
from xlfoundry_gate_overlay_store import _Directory
from xlfoundry_gate_snapshot_capture import capture_gate_inputs
from xlfoundry_gate_git_provider import _read_stable
from xlfoundry_gate_inputs_begin import verify_inputs_begin


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def _receipt_dir(git_dir, task, operation):
    if not Path(git_dir).is_absolute() or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{7,127}', operation): raise ValueError('identity')
    fd = os.open(git_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW); fds = [fd]; names = []
    try:
        for name in ('xlfoundry-gate-receipts-v3', task, operation):
            try: os.mkdir(name, 0o700, dir_fd=fd); made = True
            except FileExistsError: made = False
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            fds.append(child); names.append(name)
            if made: os.fsync(child); os.fsync(fd)
            fd = child
        result = _Directory(str(git_dir), fds, names); result.check(); return result
    except BaseException:
        for item in reversed(fds): os.close(item)
        raise


def invoke(root, git_dir, inputs, operation, overlay_digest, *, timing):
    """Run the actual gate once and return only after sidecar fsync and reread.

    The caller must establish timing provenance and must not treat this as a
    complete authorization to commit. Existing operations fail closed.
    """
    if type(timing) is not dict or set(timing) != {'before_ledger','run_id','sequence','begin_id'} or timing['begin_id'] == operation:
        raise ValueError('timing identity')
    if type(inputs) is not dict or set(inputs) != {'snapshot', 'preexisting_untracked'} or type(inputs['preexisting_untracked']) is not list:
        raise ValueError('gate inputs')
    snapshot = inputs['snapshot']
    if type(snapshot) is not dict or snapshot.get('schema') != 'xlfoundry.execute.gate-snapshot/v3': raise ValueError('snapshot')
    task = snapshot.get('task_id')
    if type(task) is not str or not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}', task): raise ValueError('task')
    rc = task.rsplit('-', 1)[0]; message = snapshot.get('planned_message')
    git_env = _isolated_git_env()
    actual_dir = subprocess.check_output(['git', '--no-lazy-fetch', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.attributesfile=/dev/null', '-c', 'init.templateDir=', '-C', str(root), 'rev-parse', '--absolute-git-dir'], env=git_env).decode().strip()
    if not os.path.samefile(actual_dir, git_dir): raise ValueError('git directory mismatch')
    paths = {f'.dev-flow/{rc}/evidence/{task}.md', f'.dev-flow/{rc}/evidence/stage-timing-ledger.json'}
    def recheck():
        current = capture_gate_inputs(Path(root), rc, task, message)
        ledger = Path(root) / f'.dev-flow/{rc}/evidence/stage-timing-ledger.json'
        raw, mode = _read_stable(Path(root), ledger, ledger.lstat())
        if mode not in ('100644', '100755'): raise ValueError('ledger mode')
        verify_inputs_begin(inputs, timing['before_ledger'], current, raw, task_id=task,
                            run_id=timing['run_id'], sequence=timing['sequence'], begin_id=timing['begin_id'])
    recheck()
    observed = read_overlay(git_dir, task, operation, snapshot['digest'], paths, overlay_digest)
    if (observed['head_ref'], observed['head_oid']) != (snapshot['head_ref'], snapshot['head_oid']): raise ValueError('head mismatch')
    if type(snapshot['overlay_index']) is not list or len(snapshot['overlay_index']) != 2 or {x.get('path') for x in snapshot['overlay_index']} != paths: raise ValueError('overlay paths')
    for expected in snapshot['overlay_index']:
        actual = observed['paths'][expected['path']]
        if actual['state'] != expected['state']: raise ValueError('overlay state')
        for side in ('head', 'index'):
            data = actual[side + '_bytes']
            metadata = None if data is None else {'mode':actual[side + '_mode'], 'oid':actual[side + '_oid'], 'sha256':hashlib.sha256(data).hexdigest()}
            if metadata != expected[side]: raise ValueError('overlay mismatch')
    directory = _receipt_dir(git_dir, task, operation)
    try:
        fcntl.flock(directory.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        directory.check()
        try: os.stat('INVOCATION.json', dir_fd=directory.fd, follow_symlinks=False)
        except FileNotFoundError: pass
        else: raise ValueError('invocation exists')
        try: os.stat('INTENT.json', dir_fd=directory.fd, follow_symlinks=False)
        except FileNotFoundError: pass
        else: raise ValueError('invocation outcome unknown')
        recheck()
        argv = ['bash', 'scripts/xlfoundry-commit-gate.sh', task, '--message', message]
        intent = _canonical({'schema':'xlfoundry.execute.gate-intent/v3', 'task':task, 'operation':operation,
                             'snapshot_digest':snapshot['digest'], 'overlay_digest':overlay_digest,
                             'untracked_digest':hashlib.sha256(_canonical(inputs['preexisting_untracked'])).hexdigest(), 'argv':argv,
                             'timing':{k:timing[k] for k in ('run_id','sequence','begin_id')}}) + b'\n'
        fd = os.open('INTENT.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory.fd)
        try:
            pending = memoryview(intent)
            while pending:
                n = os.write(fd, pending)
                if not n: raise OSError('short intent write')
                pending = pending[n:]
            os.fsync(fd)
        finally: os.close(fd)
        os.fsync(directory.fd); directory.check()
        env = _isolated_git_env()
        env['XLF_PROJECT_ROOT'] = str(Path(root).resolve())
        result = subprocess.run(argv, cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        expected = f'[xlfoundry-commit-gate] ALLOWED: {task}\n'.encode()
        if result.returncode != 0 or result.stdout != expected or result.stderr != b'': raise ValueError('real gate rejected')
        recheck()
        receipt = {'schema':'xlfoundry.execute.gate-invocation/v3', 'task':task, 'operation':operation,
                   'argv':argv, 'exit_code':result.returncode, 'stdout':result.stdout.decode(), 'stderr':'',
                   'snapshot_digest':snapshot['digest'], 'untracked_digest':hashlib.sha256(_canonical(inputs['preexisting_untracked'])).hexdigest(),
                   'overlay_digest':overlay_digest}
        receipt.update({k:timing[k] for k in ('run_id','sequence','begin_id')})
        raw = _canonical(receipt) + b'\n'; name = '.invocation-' + secrets.token_hex(16)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory.fd)
        try:
            data = memoryview(raw)
            while data:
                n = os.write(fd, data)
                if not n: raise OSError('short write')
                data = data[n:]
            os.fsync(fd)
        finally: os.close(fd)
        try:
            directory.check(); os.link(name, 'INVOCATION.json', src_dir_fd=directory.fd, dst_dir_fd=directory.fd, follow_symlinks=False)
            os.fsync(directory.fd); directory.check()
        finally:
            os.unlink(name, dir_fd=directory.fd); os.fsync(directory.fd)
        fd = os.open('INVOCATION.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory.fd)
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode): raise ValueError('unsafe receipt')
            reread = b''
            while True:
                chunk = os.read(fd, 65536)
                if not chunk: break
                reread += chunk
                if len(reread) > 65536: raise ValueError('receipt size')
            after = os.fstat(fd); named = os.stat('INVOCATION.json', dir_fd=directory.fd, follow_symlinks=False)
            shape = lambda s: (s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns)
            if shape(before) != shape(after) or shape(after) != shape(named): raise ValueError('receipt changed')
        finally: os.close(fd)
        if reread != raw: raise ValueError('receipt reread')
        directory.check()
        return receipt
    finally:
        try: fcntl.flock(directory.fd, fcntl.LOCK_UN)
        finally: directory.close()
