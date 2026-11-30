"""Read-only Git gate baseline collector; not wired into recovery orchestration."""
from xlfoundry_gate_git_environment import isolated_env as _isolated_git_env
import hashlib
import os
from pathlib import Path
import subprocess

MAX_BLOB_BYTES = 64 * 1024 * 1024


def capture_git_state(root, paths, *, _between_reads=None):
    """Capture two paths' stage-0 index and HEAD blobs, rejecting observed drift.

    Returned bytes and identities are an observation, not a lock on Git writers.
    """
    if (type(paths) is not set or len(paths) != 2 or any(type(p) is not str or not p or
            p.startswith('/') or '\0' in p or any(x in ('', '.', '..') for x in p.split('/')) for p in paths)):
        raise ValueError('unsafe paths')
    root = str(Path(root).resolve())
    env = _isolated_git_env()
    env['GIT_NO_REPLACE_OBJECTS'] = '1'

    def git(*args, allow_failure=False):
        result = subprocess.run(['git', '--no-lazy-fetch', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=/dev/null', '-c', 'core.attributesfile=/dev/null', '-c', 'init.templateDir=', '-C', root, '--literal-pathspecs', *args], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode and not allow_failure: raise ValueError('git command failed')
        return result

    def read_once():
        oid = git('rev-parse', '--verify', 'HEAD^{commit}').stdout.decode('ascii').strip()
        ref_result = git('symbolic-ref', '-q', 'HEAD', allow_failure=True)
        if ref_result.returncode not in (0, 1): raise ValueError('HEAD ref')
        ref = ref_result.stdout.decode('utf-8').strip() if ref_result.returncode == 0 else None
        entries = {}
        def blob_bytes(blob):
            size_text = git('cat-file', '-s', blob).stdout.strip()
            if not size_text.isdigit() or int(size_text) > MAX_BLOB_BYTES: raise ValueError('blob too large')
            data = git('cat-file', 'blob', blob).stdout
            if len(data) != int(size_text): raise ValueError('blob size changed')
            return data
        for path in sorted(paths, key=lambda x: x.encode()):
            index = [x for x in git('ls-files', '--stage', '-z', '--', path).stdout.split(b'\0') if x]
            if len(index) > 1: raise ValueError('unmerged index')
            indexed = None
            if index:
                meta, name = index[0].split(b'\t', 1)
                mode, blob, stage = meta.decode('ascii').split()
                if name != path.encode() or stage != '0' or mode not in ('100644', '100755'):
                    raise ValueError('invalid index entry')
                data = blob_bytes(blob)
                indexed = {'mode': mode, 'oid': blob, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': data}
            tree = [x for x in git('ls-tree', '-z', oid, '--', path).stdout.split(b'\0') if x]
            if len(tree) > 1: raise ValueError('ambiguous HEAD')
            head = None
            if tree:
                meta, name = tree[0].split(b'\t', 1)
                mode, kind, blob = meta.decode('ascii').split()
                if name != path.encode() or kind != 'blob' or mode not in ('100644', '100755'):
                    raise ValueError('invalid HEAD entry')
                data = blob_bytes(blob)
                head = {'mode': mode, 'oid': blob, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': data}
            state = ('absent' if head is None and indexed is None else
                     'added' if head is None else 'deleted' if indexed is None else
                     'unchanged' if (head['mode'], head['oid']) == (indexed['mode'], indexed['oid']) else 'modified')
            entries[path] = {'state': state, 'index': indexed, 'head': head}
        return {'head_ref': ref, 'head_oid': oid, 'paths': entries}

    first = read_once()
    if _between_reads is not None: _between_reads()
    if read_once() != first: raise ValueError('git state changed during capture')
    return first
