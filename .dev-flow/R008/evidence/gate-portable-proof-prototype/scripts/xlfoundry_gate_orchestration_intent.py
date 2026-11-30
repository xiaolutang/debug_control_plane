"""Experimental pre-begin intent. Discovery is never authority to invoke gate.

This module captures and stores an observation and begin-phase argv. Callers
must independently establish trusted inputs on recovery and revalidate the live
workspace/timing state before invoking anything. No gate or timing command is
executed here and this module is not wired into the production workflow.
Marker binding is by content and operation identity: replacement with identical
bytes between observations (ABA) is not detected across process restarts.
"""
from xlfoundry_gate_git_environment import isolated_env as _isolated_git_env
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess

from xlfoundry_gate_baseline_store import _Directory, _canonical, _identity, _validate, write_baseline, read_baseline
from xlfoundry_gate_git_provider import _read_stable
from xlfoundry_gate_snapshot_capture import capture_gate_inputs
from xlfoundry_gate_timing_runtime import capture_runtime
from xlfoundry_task_source_resolver import resolve_sources
from xlfoundry_gate_overlay_snapshot_binding import capture_bound
from xlfoundry_gate_overlay_v3 import read as read_overlay


def _baseline_digest(inputs, ledger, runtime, task, run, begin, gate):
    bundle = {'schema':'xlfoundry.execute.gate-baseline/v1', 'task_id':task, 'run_id':run, 'begin_id':begin,
              'gate_id':gate, 'inputs':inputs, 'ledger_base64':base64.b64encode(ledger).decode('ascii'),
              'ledger_sha256':hashlib.sha256(ledger).hexdigest(), 'runtime':runtime}
    return hashlib.sha256(_canonical(bundle) + b'\n').hexdigest()


def _overlay_digest(snapshot, task, gate):
    marker = {'schema':'xlfoundry.execute.gate-index-overlay/v3', 'task':task, 'operation':gate,
              'snapshot_digest':snapshot['digest'], 'head_ref':snapshot['head_ref'], 'head_oid':snapshot['head_oid'],
              'entries':snapshot['overlay_index']}
    return hashlib.sha256(_canonical(marker) + b'\n').hexdigest()


def _verify_overlay(git_dir, inputs, task, gate):
    snapshot = inputs['snapshot']; rc = task.rsplit('-', 1)[0]
    paths = {f'.dev-flow/{rc}/evidence/{task}.md', f'.dev-flow/{rc}/evidence/stage-timing-ledger.json'}
    expected = _overlay_digest(snapshot, task, gate)
    observed = read_overlay(git_dir, task, gate, snapshot['digest'], paths, expected)
    if (observed['head_ref'], observed['head_oid']) != (snapshot['head_ref'], snapshot['head_oid']):
        raise ValueError('overlay head mismatch')
    for item in snapshot['overlay_index']:
        actual = observed['paths'][item['path']]
        if actual['state'] != item['state']: raise ValueError('overlay state mismatch')
        for side in ('index', 'head'):
            data = actual[side + '_bytes']
            metadata = None if data is None else {'mode':actual[side + '_mode'], 'oid':actual[side + '_oid'],
                                                   'sha256':hashlib.sha256(data).hexdigest()}
            if metadata != item[side]: raise ValueError('overlay metadata mismatch')
    return expected


def _intent(task, run, begin, gate, baseline_digest, overlay_digest):
    rc = task.rsplit('-', 1)[0]
    argv = ['bash','scripts/xlfoundry-stage-timing.sh','begin-phase','--rc',rc,'--task',task,
            '--operation-id',begin,'--run-id',run,'--phase','commit_gate']
    return {'schema':'xlfoundry.execute.orchestration-intent/v1', 'task_id':task, 'run_id':run,
            'begin_id':begin, 'gate_id':gate, 'baseline_digest':baseline_digest, 'overlay_digest':overlay_digest, 'argv':argv}


def _read_file(directory, name):
    directory.check()
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory.fd)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > 65536: raise ValueError('intent file')
        parts = []; size = 0
        while True:
            part = os.read(fd, 65536)
            if not part: break
            parts.append(part); size += len(part)
            if size > 65536: raise ValueError('intent too large')
        after = os.fstat(fd); named = os.stat(name, dir_fd=directory.fd, follow_symlinks=False)
        shape = lambda x:(x.st_dev,x.st_ino,x.st_mode,x.st_size,x.st_mtime_ns)
        if shape(before) != shape(after) or shape(after) != shape(named): raise ValueError('intent changed')
        directory.check(); return b''.join(parts)
    finally: os.close(fd)


def _observe(root, rc, task, message):
    inputs = capture_gate_inputs(root, rc, task, message)
    path = Path(root) / f'.dev-flow/{rc}/evidence/stage-timing-ledger.json'
    ledger, mode = _read_stable(Path(root), path, path.lstat())
    if mode not in ('100644', '100755'): raise ValueError('ledger mode')
    runtime = capture_runtime(root)
    return inputs, ledger, runtime


def _verify_staged(root, rc, task, inputs):
    allowlist = set(resolve_sources(Path(root), rc, task)['allowlist'])
    if any(entry['type'] == 'worktree_blob' and entry['path'] in allowlist for entry in inputs['snapshot']['entries']):
        raise ValueError('allowlist has unstaged changes')
    if any(entry['path'] in allowlist for entry in inputs['preexisting_untracked']):
        raise ValueError('allowlist has unstaged untracked files')
    if any(entry['state'] != 'present' or entry['index'] is None for entry in inputs['snapshot']['overlay_index']):
        raise ValueError('overlay must be staged')


def prepare(root, git_dir, rc, task, message, run, begin, gate, *, _fault=lambda _: None):
    """Persist baseline then immutable intent; does not begin a phase."""
    _identity(task, run, begin, gate)
    if rc != task.rsplit('-',1)[0] or not Path(root).is_absolute() or not Path(git_dir).is_absolute(): raise ValueError('root/rc')
    env = _isolated_git_env()
    actual = subprocess.check_output(['git', '--no-lazy-fetch', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.attributesfile=/dev/null', '-c', 'init.templateDir=','-C',str(root),'rev-parse','--absolute-git-dir'], env=env).decode().strip()
    if not os.path.samefile(actual, git_dir): raise ValueError('git dir')
    observed = _observe(Path(root), rc, task, message)
    inputs, ledger, runtime = observed
    _verify_staged(root, rc, task, inputs)
    digest = write_baseline(git_dir, inputs, ledger, runtime, task_id=task, run_id=run, begin_id=begin, gate_id=gate)
    if digest != _baseline_digest(inputs, ledger, runtime, task, run, begin, gate): raise ValueError('baseline digest')
    _fault('after_baseline')
    if _observe(Path(root), rc, task, message) != observed:
        raise ValueError('source drift after baseline')
    marker_digest = capture_bound(Path(root), git_dir, inputs, gate)
    if marker_digest != _verify_overlay(git_dir, inputs, task, gate): raise ValueError('overlay digest')
    _fault('after_marker')
    if _observe(Path(root), rc, task, message) != observed: raise ValueError('source drift after marker')
    data = _canonical(_intent(task, run, begin, gate, digest, marker_digest)) + b'\n'
    directory = _Directory(git_dir, task, False); temporary = '.intent-' + secrets.token_hex(16); fd = None
    try:
        directory.check()
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory.fd)
        pending = memoryview(data)
        while pending:
            n = os.write(fd, pending)
            if not n: raise OSError('short intent write')
            pending = pending[n:]
        os.fsync(fd); os.close(fd); fd = None; _fault('after_intent_fsync'); directory.check()
        if _verify_overlay(git_dir, inputs, task, gate) != marker_digest: raise ValueError('overlay changed')
        os.link(temporary, gate + '.intent.json', src_dir_fd=directory.fd, dst_dir_fd=directory.fd, follow_symlinks=False)
        os.fsync(directory.fd); _fault('after_intent_publish'); directory.check()
        if _read_file(directory, gate + '.intent.json') != data or _verify_overlay(git_dir, inputs, task, gate) != marker_digest: raise ValueError('intent reread')
        return {'state':'intent_published', 'baseline_digest':digest, 'intent_digest':hashlib.sha256(data).hexdigest(),
                'overlay_digest':marker_digest, 'argv':_intent(task, run, begin, gate, digest, marker_digest)['argv']}
    finally:
        if fd is not None: os.close(fd)
        try: os.unlink(temporary, dir_fd=directory.fd); os.fsync(directory.fd)
        except FileNotFoundError: pass
        directory.close()


def discover(git_dir, task_id, gate_id):
    """Return untrusted presence only: none of these states authorizes begin."""
    if type(task_id) is not str or not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}', task_id): raise ValueError('task')
    if type(gate_id) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{7,127}', gate_id): raise ValueError('gate')
    try: directory = _Directory(git_dir, task_id, False)
    except FileNotFoundError: return 'absent'
    try:
        present = []
        for name in (gate_id + '.json', gate_id + '.intent.json'):
            try: st = os.stat(name, dir_fd=directory.fd, follow_symlinks=False)
            except FileNotFoundError: present.append(False); continue
            if not stat.S_ISREG(st.st_mode): raise ValueError('unsafe stored object')
            present.append(True)
        directory.check()
        if present == [False, False]: return 'absent'
        if present == [True, False]: return 'baseline_only'
        if present == [True, True]: return 'intent_present_unverified'
        raise ValueError('intent without baseline')
    finally: directory.close()


def load_verified(git_dir, *, task_id, run_id, begin_id, gate_id, inputs, ledger_raw, runtime):
    """Compare disk to independently supplied observations; does not authorize begin."""
    _validate(inputs, ledger_raw, runtime, task_id, run_id, begin_id, gate_id)
    digest = _baseline_digest(inputs, ledger_raw, runtime, task_id, run_id, begin_id, gate_id)
    read_baseline(git_dir, task_id=task_id, run_id=run_id, begin_id=begin_id, gate_id=gate_id, expected_digest=digest)
    overlay_digest = _verify_overlay(git_dir, inputs, task_id, gate_id)
    expected = _intent(task_id, run_id, begin_id, gate_id, digest, overlay_digest)
    directory = _Directory(git_dir, task_id, False)
    try: raw = _read_file(directory, gate_id + '.intent.json')
    finally: directory.close()
    if raw != _canonical(expected) + b'\n': raise ValueError('intent mismatch')
    return expected
