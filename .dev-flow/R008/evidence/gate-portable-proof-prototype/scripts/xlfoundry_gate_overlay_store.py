"""Experimental durable gate-index overlay byte store; not production code."""
from xlfoundry_gate_git_environment import isolated_env as _isolated_git_env
import hashlib
import os
from pathlib import Path
import re
import stat
import json
import subprocess
import secrets
import fcntl


def _entries(snapshot, paths):
    if type(snapshot) is not dict or type(snapshot.get('entries')) is not list or type(paths) is not set or len(paths) != 2:
        raise ValueError('snapshot')
    found = [e for e in snapshot['entries'] if type(e) is dict and e.get('type') == 'index_blob' and e.get('path') in paths]
    if len(found) != len(paths) or {e['path'] for e in found} != paths:
        raise ValueError('overlay cardinality')
    for e in found:
        if (e.get('state') != 'present' or e.get('git_mode') not in ('100644', '100755') or
                type(e.get('sha256')) is not str or not re.fullmatch('[0-9a-f]{64}', e['sha256'])):
            raise ValueError('overlay metadata')
    return {e['path']: e['sha256'] for e in found}


class _Directory:
    def __init__(self, root, fds, components):
        self.root, self.fds, self.components = root, fds, components

    @property
    def fd(self): return self.fds[-1]

    def check(self):
        first = os.fstat(self.fds[0]); named = os.stat(self.root, follow_symlinks=False)
        if not stat.S_ISDIR(named.st_mode) or (first.st_dev, first.st_ino) != (named.st_dev, named.st_ino):
            raise ValueError('git directory changed')
        for parent, child, name in zip(self.fds, self.fds[1:], self.components):
            before = os.fstat(child); after = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(after.st_mode) or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                raise ValueError('store directory changed')

    def close(self):
        for fd in reversed(self.fds): os.close(fd)


def _directory(git_dir, task, operation, create):
    if not re.fullmatch(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}', task): raise ValueError('task')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{7,127}', operation): raise ValueError('operation')
    if not Path(git_dir).is_absolute(): raise ValueError('git dir')
    fd = os.open(git_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    fds = [fd]; components = []
    try:
        for component in ('xlfoundry-gate-blobs', task, operation):
            if create:
                try:
                    os.mkdir(component, 0o700, dir_fd=fd)
                except FileExistsError:
                    if component == operation: raise ValueError('operation already exists')
                    child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                else:
                    child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                    try:
                        os.fsync(child); os.fsync(fd)
                    except BaseException:
                        os.close(child)
                        raise
            else:
                child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            fd = child; fds.append(child); components.append(component)
        directory = _Directory(git_dir, fds, components)
        directory.check()
        return directory
    except BaseException:
        for open_fd in reversed(fds): os.close(open_fd)
        raise


def _marker(task, operation, snapshot, hashes):
    snapshot_bytes = json.dumps({k:v for k,v in snapshot.items() if k != 'digest'}, ensure_ascii=False,
                                sort_keys=True, separators=(',', ':')).encode()
    digest = hashlib.sha256(snapshot_bytes).hexdigest()
    if 'digest' in snapshot and snapshot['digest'] != digest: raise ValueError('snapshot digest')
    entries = [{'path': path, 'state': 'present', 'git_mode': next(e['git_mode'] for e in snapshot['entries'] if e.get('type') == 'index_blob' and e.get('path') == path), 'sha256': hashes[path]} for path in sorted(hashes, key=lambda p: p.encode())]
    return (json.dumps({'schema':'xlfoundry.execute.gate-index-overlay/v2', 'task':task, 'operation':operation, 'snapshot_digest':digest, 'entries':entries},
                       ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()


def _publish(directory, marker):
    name = '.complete-' + secrets.token_hex(16)
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory.fd)
    try:
        view = memoryview(marker)
        while view:
            count = os.write(fd, view)
            if not count: raise OSError('short marker write')
            view = view[count:]
        os.fsync(fd)
    finally: os.close(fd)
    try:
        directory.check()
        os.link(name, 'COMPLETE.json', src_dir_fd=directory.fd, dst_dir_fd=directory.fd, follow_symlinks=False)
        os.fsync(directory.fd)
        directory.check()
    finally:
        os.unlink(name, dir_fd=directory.fd)
        os.fsync(directory.fd)


def capture_overlays(git_dir, task, operation, snapshot, contents, *, _defer_publish=False):
    if type(contents) is not dict: raise ValueError('content')
    hashes = _entries(snapshot, set(contents))
    for path, value in contents.items():
        if type(value) is not bytes or hashlib.sha256(value).hexdigest() != hashes[path]: raise ValueError('index drift')
    try:
        directory = _directory(git_dir, task, operation, True)
    except ValueError as error:
        if str(error) != 'operation already exists': raise
        directory = _directory(git_dir, task, operation, False)
        try:
            fcntl.flock(directory.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            directory.check()
            if read_overlays(git_dir, task, operation, snapshot, set(contents)) != contents: raise ValueError('replay mismatch')
            for name in {'COMPLETE.json'} | {digest + '.blob' for digest in hashes.values()}:
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory.fd)
                try:
                    if not stat.S_ISREG(os.fstat(fd).st_mode): raise ValueError('unsafe replay file')
                    os.fsync(fd)
                finally: os.close(fd)
            for fd in reversed(directory.fds): os.fsync(fd)
            directory.check()
            if read_overlays(git_dir, task, operation, snapshot, set(contents)) != contents: raise ValueError('replay drift')
            return 'already_complete'
        finally:
            try: fcntl.flock(directory.fd, fcntl.LOCK_UN)
            finally: directory.close()
    keep_open = False
    try:
        fcntl.flock(directory.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        written = set()
        for path in sorted(contents, key=lambda p:p.encode()):
            directory.check()
            digest = hashes[path]
            if digest in written: continue
            fd = os.open(digest + '.blob', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory.fd)
            try:
                view = memoryview(contents[path])
                while view:
                    n = os.write(fd, view)
                    if not n: raise OSError('short write')
                    view = view[n:]
                os.fsync(fd)
            finally: os.close(fd)
            written.add(digest)
        os.fsync(directory.fd)
        directory.check()
        if _defer_publish:
            keep_open = True
            return directory
        _publish(directory, _marker(task, operation, snapshot, hashes))
    finally:
        if not keep_open:
            try: fcntl.flock(directory.fd, fcntl.LOCK_UN)
            finally: directory.close()
    return 'captured'


def capture_index_overlays(root, git_dir, task, operation, snapshot, paths):
    """Read staged blobs from a real Git index; orchestration remains external."""
    if type(snapshot) is not dict or snapshot.get('task_id') != task:
        raise ValueError('snapshot task')
    canonical = json.dumps({k:v for k,v in snapshot.items() if k != 'digest'}, ensure_ascii=False,
                           sort_keys=True, separators=(',', ':')).encode()
    if snapshot.get('digest') != hashlib.sha256(canonical).hexdigest(): raise ValueError('snapshot digest')
    hashes = _entries(snapshot, paths)
    if any(type(p) is not str or not p or p.startswith('/') or '\x00' in p or
           any(part in ('', '.', '..') for part in p.split('/')) for p in paths):
        raise ValueError('unsafe path')
    root = Path(root).resolve()
    git_env = _isolated_git_env()
    git_env['GIT_NO_REPLACE_OBJECTS'] = '1'
    def git(*args): return subprocess.check_output(['git', '--no-lazy-fetch', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.attributesfile=/dev/null', '-c', 'init.templateDir=', '-C', str(root), '--literal-pathspecs', *args], env=git_env)
    actual_dir = Path(git('rev-parse', '--path-format=absolute', '--git-dir').decode().strip())
    if not os.path.samefile(actual_dir, git_dir): raise ValueError('git dir mismatch')
    def staged():
        found = {}
        for path in paths:
            records = [r for r in git('ls-files', '--stage', '-z', '--', path).split(b'\0') if r]
            if len(records) != 1: raise ValueError('ambiguous index')
            meta, name = records[0].split(b'\t', 1)
            mode, oid, stage = meta.decode('ascii').split()
            if name != path.encode() or stage != '0': raise ValueError('ambiguous index')
            expected = next(e for e in snapshot['entries'] if e.get('type') == 'index_blob' and e.get('path') == path)
            if mode != expected['git_mode']: raise ValueError('index mode drift')
            contents = git('cat-file', 'blob', oid)
            if hashlib.sha256(contents).hexdigest() != hashes[path]: raise ValueError('index content drift')
            found[path] = (mode, oid, contents)
        return found
    first = staged()
    contents = {p: data[2] for p, data in first.items()}
    try:
        state = capture_overlays(git_dir, task, operation, snapshot, contents, _defer_publish=True)
    except FileNotFoundError:
        # Only a complete set of identical, durable blobs can be resumed. A
        # partial or unexpected directory remains blocked and untouched.
        directory = _directory(git_dir, task, operation, False)
        try:
            fcntl.flock(directory.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            directory.check()
            expected_names = {digest + '.blob' for digest in hashes.values()}
            if not set(os.listdir(directory.fd)) <= expected_names: raise ValueError('unexpected capture file')
            for path, data in contents.items():
                name = hashes[path] + '.blob'
                try:
                    fd = os.open(name, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory.fd)
                except FileNotFoundError:
                    fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory.fd)
                    try:
                        pending = memoryview(data)
                        while pending:
                            count = os.write(fd, pending)
                            if not count: raise OSError('short recovery write')
                            pending = pending[count:]
                        os.fsync(fd)
                        os.lseek(fd, 0, os.SEEK_SET)
                    except BaseException:
                        os.close(fd)
                        raise
                try:
                    before = os.fstat(fd)
                    if not stat.S_ISREG(before.st_mode): raise ValueError('unsafe blob')
                    pieces = []
                    while True:
                        part = os.read(fd, 65536)
                        if not part: break
                        pieces.append(part)
                    after = os.fstat(fd)
                    named = os.stat(name, dir_fd=directory.fd, follow_symlinks=False)
                    shape = lambda s:(s.st_dev,s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns)
                    existing = b''.join(pieces)
                    if shape(before) != shape(after) or shape(before) != shape(named) or not data.startswith(existing):
                        raise ValueError('incomplete capture drift')
                    if len(existing) < len(data):
                        if before.st_nlink != 1 or stat.S_IMODE(before.st_mode) != 0o600:
                            raise ValueError('unsafe partial blob')
                        os.lseek(fd, 0, os.SEEK_END)
                        pending = memoryview(data)[len(existing):]
                        while pending:
                            count = os.write(fd, pending)
                            if not count: raise OSError('short recovery write')
                            pending = pending[count:]
                        os.fsync(fd)
                        final = os.fstat(fd); named = os.stat(name, dir_fd=directory.fd, follow_symlinks=False)
                        if shape(final) != shape(named) or (final.st_dev, final.st_ino) != (before.st_dev, before.st_ino):
                            raise ValueError('partial blob changed')
                        os.lseek(fd, 0, os.SEEK_SET)
                        pieces = []
                        while True:
                            piece = os.read(fd, 65536)
                            if not piece: break
                            pieces.append(piece)
                        if b''.join(pieces) != data or shape(final) != shape(os.fstat(fd)):
                            raise ValueError('partial blob mismatch')
                    os.fsync(fd)
                finally: os.close(fd)
            for ancestor_fd in reversed(directory.fds): os.fsync(ancestor_fd)
            if staged() != first: raise ValueError('index changed during capture')
            _publish(directory, _marker(task, operation, snapshot, hashes))
            return 'recovered'
        finally:
            try: fcntl.flock(directory.fd, fcntl.LOCK_UN)
            finally: directory.close()
    if isinstance(state, _Directory):
        try:
            if staged() != first: raise ValueError('index changed during capture')
            _publish(state, _marker(task, operation, snapshot, hashes))
            return 'captured'
        finally:
            try: fcntl.flock(state.fd, fcntl.LOCK_UN)
            finally: state.close()
    if staged() != first: raise ValueError('index changed during capture')
    return state


def read_overlays(git_dir, task, operation, snapshot, paths):
    hashes = _entries(snapshot, paths)
    directory = _directory(git_dir, task, operation, False)
    try:
        directory.check()
        marker_fd = os.open('COMPLETE.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory.fd)
        try:
            st = os.fstat(marker_fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > 65536: raise ValueError('marker')
            marker = b''
            while True:
                chunk = os.read(marker_fd, 65536)
                if not chunk: break
                marker += chunk
                if len(marker) > 65536: raise ValueError('marker size')
            final = os.fstat(marker_fd); named = os.stat('COMPLETE.json', dir_fd=directory.fd, follow_symlinks=False)
            shape = lambda s:(s.st_dev,s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns)
            if shape(st) != shape(final) or shape(st) != shape(named): raise ValueError('marker changed')
            if marker != _marker(task, operation, snapshot, hashes): raise ValueError('marker mismatch')
        finally: os.close(marker_fd)
        expected_names = {'COMPLETE.json'} | {digest + '.blob' for digest in hashes.values()}
        if set(os.listdir(directory.fd)) != expected_names: raise ValueError('unexpected store file')
        output = {}
        for path, digest in hashes.items():
            directory.check()
            name = digest + '.blob'
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory.fd)
            try:
                before = os.fstat(fd)
                if not stat.S_ISREG(before.st_mode): raise ValueError('unsafe blob')
                parts = []
                while True:
                    part = os.read(fd, 65536)
                    if not part: break
                    parts.append(part)
                after = os.fstat(fd); current = os.stat(name, dir_fd=directory.fd, follow_symlinks=False)
                shape = lambda s:(s.st_dev,s.st_ino,s.st_mode,s.st_size,s.st_mtime_ns)
                if shape(before) != shape(after) or shape(before) != shape(current): raise ValueError('blob changed')
                content = b''.join(parts)
                if hashlib.sha256(content).hexdigest() != digest: raise ValueError('blob digest')
                output[path] = content
            finally: os.close(fd)
        directory.check()
        return output
    finally: directory.close()


def verified_overlay_digest(git_dir, task, operation, snapshot, paths):
    """Digest the canonical v2 marker only after revalidating stored blobs."""
    read_overlays(git_dir, task, operation, snapshot, paths)
    hashes = _entries(snapshot, paths)
    return hashlib.sha256(_marker(task, operation, snapshot, hashes)).hexdigest()
