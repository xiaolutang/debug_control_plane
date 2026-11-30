"""Experimental Git snapshot provider for isolated tests only."""
from xlfoundry_gate_git_environment import isolated_env as _isolated_git_env
import hashlib
import os
from pathlib import Path
import stat
import subprocess


def git(root, *args):
    env = _isolated_git_env()
    env['GIT_NO_REPLACE_OBJECTS'] = '1'
    env['GIT_NO_LAZY_FETCH'] = '1'
    env['GIT_OPTIONAL_LOCKS'] = '0'
    return subprocess.check_output(['git', '--no-lazy-fetch', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.attributesfile=/dev/null', '-c', 'init.templateDir=', '-C', str(root), *args], env=env)


def entry(path, kind, data, mode, state='present'):
    return {'path': path, 'type': kind, 'sha256': hashlib.sha256(data).hexdigest(),
            'git_mode': mode, 'state': state}


def _read_stable(root, path, initial):
    def shape(st): return st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns
    parts = path.relative_to(root).parts
    if not parts or any(p in ('', '.', '..') for p in parts): raise ValueError('unsafe path')
    fds = [os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)]
    try:
        for component in parts[:-1]:
            fds.append(os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fds[-1]))
        def check_directories():
            actual = os.stat(root, follow_symlinks=False); held = os.fstat(fds[0])
            if not stat.S_ISDIR(actual.st_mode) or (actual.st_dev, actual.st_ino) != (held.st_dev, held.st_ino):
                raise ValueError('root changed')
            for parent, child, component in zip(fds, fds[1:], parts[:-1]):
                actual = os.stat(component, dir_fd=parent, follow_symlinks=False); held = os.fstat(child)
                if not stat.S_ISDIR(actual.st_mode) or (actual.st_dev, actual.st_ino) != (held.st_dev, held.st_ino):
                    raise ValueError('parent changed')
        check_directories()
        name = parts[-1]; parent = fds[-1]
        if shape(initial) != shape(os.stat(name, dir_fd=parent, follow_symlinks=False)):
            raise ValueError('file changed')
        if stat.S_ISLNK(initial.st_mode):
            data = os.readlink(name, dir_fd=parent).encode()
            if shape(initial) != shape(os.stat(name, dir_fd=parent, follow_symlinks=False)): raise ValueError('symlink changed')
            check_directories()
            return data, '120000'
        if not stat.S_ISREG(initial.st_mode): raise ValueError('unsupported worktree object')
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            opened = os.fstat(fd)
            if shape(initial) != shape(opened): raise ValueError('file changed')
            chunks = []
            while True:
                chunk = os.read(fd, 65536)
                if not chunk: break
                chunks.append(chunk)
            if shape(opened) != shape(os.fstat(fd)) or shape(opened) != shape(os.stat(name, dir_fd=parent, follow_symlinks=False)):
                raise ValueError('file changed')
            check_directories()
            return b''.join(chunks), '100755' if initial.st_mode & 0o111 else '100644'
        finally: os.close(fd)
    finally:
        for directory_fd in reversed(fds): os.close(directory_fd)


def _verify_deleted(root, path):
    """Verify an absent component while holding and rechecking its parent chain."""
    parts = path.relative_to(root).parts
    if not parts or any(p in ('', '.', '..') for p in parts): raise ValueError('unsafe path')
    fds = [os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)]
    names = []
    try:
        missing = None
        for index, component in enumerate(parts):
            try:
                os.stat(component, dir_fd=fds[-1], follow_symlinks=False)
            except FileNotFoundError:
                missing = component
                break
            if index == len(parts) - 1: raise ValueError('deleted path reappeared')
            fds.append(os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fds[-1]))
            names.append(component)
        if missing is None: raise ValueError('deleted path reappeared')
        named = os.stat(root, follow_symlinks=False); held = os.fstat(fds[0])
        if not stat.S_ISDIR(named.st_mode) or (named.st_dev, named.st_ino) != (held.st_dev, held.st_ino): raise ValueError('root changed')
        for parent, child, component in zip(fds, fds[1:], names):
            named = os.stat(component, dir_fd=parent, follow_symlinks=False); held = os.fstat(child)
            if not stat.S_ISDIR(named.st_mode) or (named.st_dev, named.st_ino) != (held.st_dev, held.st_ino): raise ValueError('parent changed')
        try: os.stat(missing, dir_fd=fds[-1], follow_symlinks=False)
        except FileNotFoundError: pass
        else: raise ValueError('deleted path reappeared')
    finally:
        for fd in reversed(fds): os.close(fd)


def tracked_snapshot(root):
    """Compare raw index/HEAD/worktree; never invoke diff or clean filters.

    EOL or encoding conversions may appear as unstaged drift. Failing closed
    is intentional; this experimental comparison does not emulate Git filters.
    """
    root = Path(root)
    for record in git(root, 'ls-files', '-v', '-z').split(b'\0'):
        if record and (len(record) < 3 or record[:2] != b'H '):
            raise ValueError('unsupported hidden or unmerged index entry')
    index = {}
    for raw in git(root, 'ls-files', '--stage', '-z').split(b'\0'):
        if not raw: continue
        metadata, name = raw.split(b'\t', 1)
        mode, blob, stage = metadata.decode('ascii').split()
        if name in index or stage != '0' or mode not in ('100644', '100755', '120000'):
            raise ValueError('unsupported or unmerged index')
        index[name] = (mode, blob)
    head = {}
    for raw in git(root, 'ls-tree', '-r', '-z', '--full-tree', 'HEAD').split(b'\0'):
        if not raw: continue
        metadata, name = raw.split(b'\t', 1)
        mode, kind, blob = metadata.decode('ascii').split()
        if name in head or kind != 'blob' or mode not in ('100644', '100755', '120000'):
            raise ValueError('unsupported HEAD entry')
        head[name] = (mode, blob)
    blobs = {}
    def blob(oid):
        if oid not in blobs:
            if git(root, 'cat-file', '-t', oid).strip() != b'blob': raise ValueError('non-blob index object')
            blobs[oid] = git(root, 'cat-file', 'blob', oid)
        return blobs[oid]
    result = []
    for raw in sorted(set(index) | set(head)):
        path = raw.decode('utf-8')
        value = index.get(raw)
        if value != head.get(raw):
            if value is None: result.append(entry(path, 'index_blob', b'xlfoundry:deleted/v1', '000000', 'deleted'))
            else: result.append(entry(path, 'index_blob', blob(value[1]), value[0]))
        if value is None: continue
        p = root / path
        try: st = p.lstat()
        except FileNotFoundError:
            _verify_deleted(root, p)
            result.append(entry(path, 'worktree_blob', b'xlfoundry:deleted/v1', '000000', 'deleted'))
            continue
        data, mode = _read_stable(root, p, st)
        if mode != value[0] or data != blob(value[1]):
            result.append(entry(path, 'worktree_blob', data, mode))
    return sorted(result, key=lambda e: (e['path'].encode(), e['type'].encode()))


def untracked_snapshot(root):
    root = Path(root)
    result = []
    for raw in git(root, 'ls-files', '--others', '--exclude-standard', '-z').split(b'\0'):
        if not raw:
            continue
        path = raw.decode('utf-8'); p = root / path; st = p.lstat()
        data, mode = _read_stable(root, p, st)
        kind = 'symlink' if mode == '120000' else 'regular'
        result.append({'kind': kind, 'path': path, 'sha256': hashlib.sha256(data).hexdigest()})
    return sorted(result, key=lambda e: e['path'].encode())
