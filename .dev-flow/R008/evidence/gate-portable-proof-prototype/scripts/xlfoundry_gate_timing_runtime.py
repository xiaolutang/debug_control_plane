"""Experimental read-only observation of timing runtime source chains."""
import hashlib
import os
from pathlib import Path
import stat


def _shape(info): return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _observe(path):
    pending = list(Path(path).parts[1:]); resolved = Path('/'); links = []; directories = []
    while pending:
        part = pending.pop(0)
        if part in ('', '.'): continue
        if part == '..': resolved = resolved.parent; continue
        current = resolved / part
        info = current.lstat()
        if stat.S_ISLNK(info.st_mode):
            if len(links) >= 40: raise ValueError('symlink cycle or depth')
            target = os.readlink(current)
            if _shape(current.lstat()) != _shape(info): raise ValueError('symlink changed')
            links.append({'path':str(current), 'target':target, 'identity':_shape(info)})
            target_path = Path(target)
            if target_path.is_absolute(): resolved = Path('/'); pending = list(target_path.parts[1:]) + pending
            else: pending = list(target_path.parts) + pending
            continue
        if pending:
            if not stat.S_ISDIR(info.st_mode): raise ValueError('non-directory parent')
            directories.append((str(current), _shape(info))); resolved = current; continue
        if not stat.S_ISREG(info.st_mode) or info.st_size > 64 * 1024 * 1024: raise ValueError('invalid runtime file')
        fd = os.open(current, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            opened = os.fstat(fd)
            if _shape(opened) != _shape(info): raise ValueError('runtime changed')
            digest = hashlib.sha256()
            while True:
                data = os.read(fd, 65536)
                if not data: break
                digest.update(data)
            if _shape(opened) != _shape(os.fstat(fd)) or _shape(opened) != _shape(current.lstat()): raise ValueError('runtime changed')
        finally: os.close(fd)
        for name, shape in directories:
            if _shape(os.lstat(name)) != shape: raise ValueError('directory changed')
        return {'logical_path':str(path), 'resolved_path':str(current), 'links':links,
                'sha256':digest.hexdigest(), 'mode':stat.S_IMODE(info.st_mode), 'identity':_shape(info)}
    raise ValueError('missing runtime file')


def capture_runtime(root, *, _between_reads=None):
    root = Path(root)
    if not root.is_absolute(): raise ValueError('root must be absolute')
    paths = {'wrapper':root / 'scripts/xlfoundry-stage-timing.sh', 'python':root / 'scripts/xlfoundry-timing.py',
             'system_rule':root / 'scripts/../rules/xlfoundry-system.json'}
    first = {key:_observe(path) for key, path in paths.items()}
    if _between_reads is not None: _between_reads()
    if {key:_observe(path) for key, path in paths.items()} != first: raise ValueError('runtime changed')
    return first
