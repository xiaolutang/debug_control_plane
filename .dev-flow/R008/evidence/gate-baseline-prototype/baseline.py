"""Read-only change detector. This is not a commit authorization or restore tool.

Captures two matching observations; no claim is made against uncooperative
concurrent ABA changes. The caller must treat a mismatch/error as blocked.
"""
import base64
import hashlib
import os
import stat
import subprocess
from pathlib import Path


class BaselineError(RuntimeError):
    pass


def _git(root, *args):
    env = os.environ.copy()
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR', 'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES'):
        env.pop(key, None)
    env['GIT_OPTIONAL_LOCKS'] = '0'
    result = subprocess.run(['git', '--no-optional-locks', '-C', str(root), '-c', 'core.fsmonitor=false', *args], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise BaselineError('git command failed: ' + repr(args) + ': ' + result.stderr.decode('utf-8', 'replace'))
    return result.stdout


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _read(root, relative, include_content=False):
    """Open every component relative to held directory fds without symlinks."""
    parts = relative.split(b'/')
    if not parts or any(part in (b'', b'.', b'..') for part in parts):
        raise BaselineError('unsafe path')
    opened = []
    chain = []
    try:
        parent = os.open(os.fsencode(root), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        opened.append(parent)
        root_fd = parent
        root_id = _identity(os.fstat(root_fd))
        if _identity(os.stat(os.fsencode(root), follow_symlinks=False)) != root_id:
            raise BaselineError('root changed during open')
        def verify_chain():
            if _identity(os.fstat(root_fd)) != root_id or _identity(os.stat(os.fsencode(root), follow_symlinks=False)) != root_id:
                raise BaselineError('root changed during read')
            for directory, component, child, before in chain:
                if _identity(os.fstat(child)) != before or _identity(os.stat(component, dir_fd=directory, follow_symlinks=False)) != before:
                    raise BaselineError('parent changed during read')
        for part in parts[:-1]:
            try:
                info = os.stat(part, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                verify_chain()
                try:
                    os.stat(part, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    verify_chain()
                    return {'kind': 'absent'}
                raise BaselineError('missing parent appeared during read')
            if not stat.S_ISDIR(info.st_mode):
                raise BaselineError('unsafe parent directory')
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            opened.append(child)
            if _identity(info) != _identity(os.fstat(child)):
                raise BaselineError('parent changed during open')
            chain.append((parent, part, child, _identity(info)))
            parent = child
        name = parts[-1]
        try:
            initial = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            result = {'kind': 'absent'}
        else:
            if stat.S_ISLNK(initial.st_mode):
                target = os.fsencode(os.readlink(name, dir_fd=parent))
                if _identity(initial) != _identity(os.stat(name, dir_fd=parent, follow_symlinks=False)):
                    raise BaselineError('symlink changed during read')
                result = {'kind': 'symlink', 'mode': initial.st_mode & 0o7777, 'sha256': hashlib.sha256(target).hexdigest()}
            else:
                if not stat.S_ISREG(initial.st_mode):
                    raise BaselineError('special or directory path unsupported')
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                try:
                    before = os.fstat(fd)
                    if _identity(initial) != _identity(before) or not stat.S_ISREG(before.st_mode):
                        raise BaselineError('path changed during open')
                    digest = hashlib.sha256()
                    chunks = [] if include_content else None
                    while True:
                        chunk = os.read(fd, 1024 * 1024)
                        if not chunk:
                            break
                        digest.update(chunk)
                        if chunks is not None:
                            chunks.append(chunk)
                    after = os.fstat(fd)
                    if _identity(before) != _identity(after) or _identity(after) != _identity(os.stat(name, dir_fd=parent, follow_symlinks=False)):
                        raise BaselineError('file changed during read')
                    result = {'kind': 'file', 'mode': before.st_mode & 0o7777, 'sha256': digest.hexdigest()}
                    if chunks is not None:
                        result['content'] = base64.b64encode(b''.join(chunks)).decode('ascii')
                finally:
                    os.close(fd)
        verify_chain()
        return result
    finally:
        for fd in reversed(opened):
            os.close(fd)


def _paths(root, arguments):
    result = _git(root, *arguments)
    if result and not result.endswith(b'\0'):
        raise BaselineError('malformed NUL-terminated git output')
    return result.split(b'\0')[:-1] if result else []


def _safe_path(path):
    if not path or path.startswith(b'/') or any(part in (b'', b'.', b'..', b'.git') for part in path.split(b'/')):
        raise BaselineError('unsafe path')
    return path


def _once(root):
    root = Path(root).resolve(strict=True)
    top = os.fsdecode(_git(root, 'rev-parse', '--show-toplevel').strip())
    if Path(top).resolve(strict=True) != root:
        raise BaselineError('root must be the worktree root')
    git_dir = Path(os.fsdecode(_git(root, 'rev-parse', '--absolute-git-dir').strip())).resolve(strict=True)
    raw_index = os.fsdecode(_git(root, 'rev-parse', '--git-path', 'index').strip())
    index = Path(raw_index) if os.path.isabs(raw_index) else root / raw_index
    index_entry = _read(b"/", os.fsencode(os.path.abspath(index)).lstrip(b"/"), include_content=True)
    if index_entry['kind'] not in ('file', 'absent'):
        raise BaselineError('index is not regular')
    head = os.fsdecode(_git(root, 'rev-parse', '--verify', 'HEAD').strip())
    symbolic = _git(root, 'rev-parse', '--symbolic-full-name', 'HEAD').decode().strip()
    # Enumerate index entries directly. Git diff/status may execute arbitrary
    # clean/process filters; do not invoke either from this read-only tool.
    staged = _paths(root, ('ls-files', '--stage', '-z'))
    tracked = set()
    for item in staged:
        try:
            meta, path = item.split(b'\t', 1)
            mode, oid, stage = meta.split(b' ')
        except ValueError as exc:
            raise BaselineError('malformed stage record') from exc
        if stage != b'0' or mode not in (b'100644', b'100755', b'120000'):
            raise BaselineError('unmerged or unsupported index entry')
        tracked.add(path)
    flags = _paths(root, ('ls-files', '-v', '-z'))
    if any(len(item) < 3 or item[:2] != b'H ' for item in flags):
        raise BaselineError('unsupported index flags')
    changed = tracked
    changed.update(_paths(root, ('ls-files', '--others', '--exclude-standard', '-z')))
    entries = []
    for path in sorted(changed):
        value = _read(root, _safe_path(path))
        value.pop('content', None)  # preserve hash, not arbitrary worktree contents
        entries.append({'path_b64': base64.b64encode(path).decode('ascii'), **value})
    return {'version': 1, 'root': str(root), 'git_dir': str(git_dir), 'index_path': str(index), 'index': index_entry, 'head': head, 'symbolic_head': symbolic, 'tracked_and_untracked': entries}


def capture(root):
    first = _once(root)
    second = _once(root)
    if first != second:
        raise BaselineError('repository changed during capture')
    return first


def same(root, snapshot):
    return capture(root) == snapshot
