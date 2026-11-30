"""Experimental v3 overlay capture. Not connected to the commit gate."""
from xlfoundry_gate_git_environment import isolated_env as _isolated_git_env
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

from xlfoundry_gate_git_state import capture_git_state
from xlfoundry_gate_overlay_store import _Directory, _publish

MAX_MARKER_BYTES = 65536
MAX_BLOB_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BLOB_BYTES = 128 * 1024 * 1024


def _dir(git_dir, task, operation, create):
    if not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}', task): raise ValueError('task')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{7,127}', operation): raise ValueError('operation')
    if not Path(git_dir).is_absolute(): raise ValueError('git directory')
    fd = os.open(git_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW); fds = [fd]; names = []
    try:
        for name in ('xlfoundry-gate-blobs-v3', task, operation):
            if create:
                try: os.mkdir(name, 0o700, dir_fd=fd); made = True
                except FileExistsError:
                    if name == operation: raise ValueError('operation exists')
                    made = False
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            fds.append(child); names.append(name)
            if create and made: os.fsync(child); os.fsync(fd)
            fd = child
        directory = _Directory(str(git_dir), fds, names); directory.check(); return directory
    except BaseException:
        for item in reversed(fds): os.close(item)
        raise


def _canonical(value): return (json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')) + '\n').encode()


def capture(root, git_dir, task, operation, snapshot_digest, paths):
    if not isinstance(snapshot_digest, str) or not re.fullmatch('[0-9a-f]{64}', snapshot_digest): raise ValueError('snapshot digest')
    env = _isolated_git_env()
    actual = subprocess.check_output(['git', '--no-lazy-fetch', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.attributesfile=/dev/null', '-c', 'init.templateDir=', '-C', str(root), 'rev-parse', '--absolute-git-dir'], env=env).decode().strip()
    if not os.path.samefile(actual, git_dir): raise ValueError('git directory mismatch')
    state = capture_git_state(root, paths)
    blobs = {}; entries = []
    for path, item in state['paths'].items():
        result = {'path': path, 'state': 'present' if item['index'] else ('deleted' if item['head'] else 'absent')}
        for side in ('index', 'head'):
            obj = item[side]
            if obj is None: result[side] = None; continue
            if len(obj['bytes']) > MAX_BLOB_BYTES: raise ValueError('blob too large')
            blobs[obj['sha256']] = obj['bytes']
            result[side] = {k: obj[k] for k in ('mode', 'oid', 'sha256')}
        entries.append(result)
    marker = _canonical({'schema':'xlfoundry.execute.gate-index-overlay/v3', 'task':task, 'operation':operation,
                         'snapshot_digest':snapshot_digest, 'head_ref':state['head_ref'], 'head_oid':state['head_oid'], 'entries':entries})
    if len(marker) > MAX_MARKER_BYTES: raise ValueError('marker too large')
    if sum(map(len, blobs.values())) > MAX_TOTAL_BLOB_BYTES: raise ValueError('total blobs too large')
    directory = _dir(git_dir, task, operation, True)
    try:
        for digest, data in blobs.items():
            fd = os.open(digest + '.blob', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory.fd)
            try:
                view = memoryview(data)
                while view:
                    n = os.write(fd, view)
                    if not n: raise OSError('short write')
                    view = view[n:]
                os.fsync(fd)
            finally: os.close(fd)
        os.fsync(directory.fd); directory.check()
        if capture_git_state(root, paths) != state: raise ValueError('git state changed during capture')
        _publish(directory, marker)
        return hashlib.sha256(marker).hexdigest()
    finally: directory.close()


def read(git_dir, task, operation, snapshot_digest, paths, expected_digest):
    if not isinstance(expected_digest, str) or not re.fullmatch('[0-9a-f]{64}', expected_digest): raise ValueError('digest')
    directory = _dir(git_dir, task, operation, False)
    try:
        def file(name, limit):
            directory.check(); fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory.fd)
            try:
                before = os.fstat(fd)
                if not stat.S_ISREG(before.st_mode) or before.st_size > limit: raise ValueError('unsafe file')
                chunks = []; size = 0
                while True:
                    part = os.read(fd, 65536)
                    if not part: break
                    size += len(part)
                    if size > limit: raise ValueError('file exceeds limit during read')
                    chunks.append(part)
                after = os.fstat(fd); named = os.stat(name, dir_fd=directory.fd, follow_symlinks=False)
                shape = lambda x: (x.st_dev, x.st_ino, x.st_mode, x.st_size, x.st_mtime_ns)
                if shape(before) != shape(after) or shape(after) != shape(named): raise ValueError('file changed')
                return b''.join(chunks)
            finally: os.close(fd)
        raw = file('COMPLETE.json', MAX_MARKER_BYTES)
        if hashlib.sha256(raw).hexdigest() != expected_digest: raise ValueError('marker digest')
        marker = json.loads(raw)
        if (_canonical(marker) != raw or set(marker) != {'schema','task','operation','snapshot_digest','head_ref','head_oid','entries'} or
            marker['schema'] != 'xlfoundry.execute.gate-index-overlay/v3' or marker['task'] != task or
            marker['operation'] != operation or marker['snapshot_digest'] != snapshot_digest or
            not isinstance(marker['head_oid'], str) or not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', marker['head_oid']) or
            (marker['head_ref'] is not None and (not isinstance(marker['head_ref'], str) or not marker['head_ref'].startswith('refs/'))) or
            type(paths) is not set or len(paths) != 2 or type(marker['entries']) is not list): raise ValueError('marker')
        output = {}; names = {'COMPLETE.json'}; cache = {}; total = 0
        for entry in marker['entries']:
            if type(entry) is not dict or set(entry) != {'path','state','index','head'} or entry['path'] in output or entry['path'] not in paths: raise ValueError('entry')
            result = {'state': entry['state']}
            for side in ('index', 'head'):
                obj = entry[side]
                if obj is None:
                    result[side + '_bytes'] = None
                    result[side + '_mode'] = None
                    result[side + '_oid'] = None
                    continue
                if (type(obj) is not dict or set(obj) != {'mode','oid','sha256'} or obj['mode'] not in ('100644','100755') or
                    not isinstance(obj['oid'], str) or not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', obj['oid']) or
                    not isinstance(obj['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', obj['sha256'])): raise ValueError('blob metadata')
                name = obj['sha256'] + '.blob'; names.add(name)
                if name not in cache:
                    data = file(name, min(MAX_BLOB_BYTES, MAX_TOTAL_BLOB_BYTES - total))
                    total += len(data); cache[name] = data
                data = cache[name]
                if hashlib.sha256(data).hexdigest() != obj['sha256']: raise ValueError('blob digest')
                git_object = b'blob ' + str(len(data)).encode('ascii') + b'\0' + data
                actual_oid = (hashlib.sha1(git_object) if len(obj['oid']) == 40 else hashlib.sha256(git_object)).hexdigest()
                if actual_oid != obj['oid']: raise ValueError('git blob oid')
                result[side + '_bytes'] = data
                result[side + '_mode'] = obj['mode']
                result[side + '_oid'] = obj['oid']
            expected = 'present' if entry['index'] else ('deleted' if entry['head'] else 'absent')
            if entry['state'] != expected: raise ValueError('state')
            output[entry['path']] = result
        if set(output) != paths or set(os.listdir(directory.fd)) != names: raise ValueError('contents')
        directory.check()
        return {'head_ref':marker['head_ref'], 'head_oid':marker['head_oid'], 'paths':output}
    finally: directory.close()
