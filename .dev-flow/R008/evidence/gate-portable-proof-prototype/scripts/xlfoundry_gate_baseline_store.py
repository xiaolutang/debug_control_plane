"""Experimental gate baseline persistence, not a gate or provenance verifier.

Callers must independently obtain and verify the sources and keep the returned
digest in a trusted durable record. This module does not invoke the gate, read
the real ledger, resolve the Git directory or prove timing of any operation.
"""
import base64
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat

_TASK = re.compile(r'R[0-9]+(?:-PATCH[0-9]{2})?-(?:BF|BB|FF|FB)[0-9]{3}')
_OP = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{7,127}')
_HASH = re.compile(r'[0-9a-f]{64}')
_MAX = 64 * 1024 * 1024


def _canonical(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError('noncanonical input') from exc


def _loads(raw):
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError('duplicate key')
            result[k] = v
        return result
    try:
        return json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('invalid number')))
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ValueError('invalid JSON') from exc


def _identity(task_id, run_id, begin_id, gate_id):
    if type(task_id) is not str or not _TASK.fullmatch(task_id): raise ValueError('task')
    if type(run_id) is not str or not run_id or len(run_id) > 512: raise ValueError('run')
    if any(type(x) is not str or not _OP.fullmatch(x) for x in (begin_id, gate_id)) or begin_id == gate_id:
        raise ValueError('operation')


def _path(path):
    return type(path) is str and bool(path) and '\x00' not in path and not path.startswith('/') and all(x not in ('', '.', '..') for x in path.split('/'))


def _validate(inputs, ledger_raw, runtime, task_id, run_id, begin_id, gate_id):
    _identity(task_id, run_id, begin_id, gate_id)
    if type(ledger_raw) is not bytes or len(ledger_raw) > _MAX: raise ValueError('ledger bytes')
    if type(inputs) is not dict or set(inputs) != {'snapshot', 'preexisting_untracked'}: raise ValueError('inputs')
    snap, untracked = inputs['snapshot'], inputs['preexisting_untracked']
    keys = {'schema', 'task_id', 'system_version', 'planned_message', 'head_ref', 'head_oid', 'overlay_index', 'entries', 'digest'}
    if type(snap) is not dict or set(snap) != keys or snap['schema'] != 'xlfoundry.execute.gate-snapshot/v3' or snap['task_id'] != task_id:
        raise ValueError('snapshot identity')
    if type(snap['digest']) is not str or not _HASH.fullmatch(snap['digest']) or hashlib.sha256(_canonical({k:v for k,v in snap.items() if k != 'digest'})).hexdigest() != snap['digest']:
        raise ValueError('snapshot digest')
    if (type(snap['system_version']) is not str or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', snap['system_version']) or
            type(snap['planned_message']) is not str or not snap['planned_message'].endswith('xlfoundry:v' + snap['system_version']) or
            not re.search(r'(?<![A-Za-z0-9])' + re.escape(task_id) + r'(?![A-Za-z0-9])', snap['planned_message']) or
            type(snap['head_ref']) is not str or not snap['head_ref'].startswith('refs/') or
            '\n' in snap['head_ref'] or type(snap['head_oid']) is not str or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', snap['head_oid'])):
        raise ValueError('snapshot metadata')
    overlays = snap['overlay_index']
    if type(overlays) is not list or len(overlays) != 2: raise ValueError('snapshot overlays')
    expected_paths = {f'.dev-flow/{task_id.rsplit("-", 1)[0]}/evidence/{task_id}.md',
                      f'.dev-flow/{task_id.rsplit("-", 1)[0]}/evidence/stage-timing-ledger.json'}
    overlay_paths = []
    for item in overlays:
        if type(item) is not dict or set(item) != {'path','state','index','head'} or not _path(item['path']): raise ValueError('overlay entry')
        overlay_paths.append(item['path'])
        for side in ('index','head'):
            part = item[side]
            if part is not None and (type(part) is not dict or set(part) != {'mode','oid','sha256'} or
                    part['mode'] not in ('100644','100755') or type(part['oid']) is not str or not re.fullmatch(r'(?:[0-9a-f]{40}|[0-9a-f]{64})', part['oid']) or len(part['oid']) != len(snap['head_oid']) or
                    type(part['sha256']) is not str or not _HASH.fullmatch(part['sha256'])): raise ValueError('overlay metadata')
        if item['state'] != ('present' if item['index'] else ('deleted' if item['head'] else 'absent')): raise ValueError('overlay state')
    if set(overlay_paths) != expected_paths or overlay_paths != sorted(set(overlay_paths), key=lambda x:x.encode()): raise ValueError('overlay paths')
    if type(snap['entries']) is not list: raise ValueError('snapshot entries')
    ledger_path = f'.dev-flow/{task_id.rsplit("-", 1)[0]}/evidence/stage-timing-ledger.json'
    found = [x for x in snap['entries'] if type(x) is dict and x.get('type') == 'ledger_pre_gate']
    if len(found) != 1 or found[0] != {'type':'ledger_pre_gate', 'path':ledger_path, 'state':'present', 'git_mode':'none', 'sha256':hashlib.sha256(ledger_raw).hexdigest()}:
        raise ValueError('ledger snapshot binding')
    if type(untracked) is not list: raise ValueError('untracked')
    names = []
    for item in untracked:
        if (type(item) is not dict or set(item) != {'path', 'kind', 'sha256'} or not _path(item['path']) or
                item['kind'] not in ('regular', 'symlink') or type(item['sha256']) is not str or not _HASH.fullmatch(item['sha256'])):
            raise ValueError('untracked entry')
        names.append(item['path'])
    if names != sorted(set(names), key=lambda x: x.encode()): raise ValueError('untracked ordering')
    ledger = _loads(ledger_raw)
    if type(ledger) is not dict or type(ledger.get('runs')) is not list or type(ledger.get('operations')) is not list: raise ValueError('ledger')
    runs = [x for x in ledger['runs'] if type(x) is dict and x.get('task_id') == task_id]
    if not runs or any(type(x.get('attempt')) is not int or x['attempt'] < 1 for x in runs): raise ValueError('runs')
    if len({x['attempt'] for x in runs}) != len(runs) or len([x for x in ledger['runs'] if type(x) is dict and x.get('run_id') == run_id]) != 1: raise ValueError('run ambiguity')
    latest = max(runs, key=lambda x: x['attempt'])
    if latest.get('run_id') != run_id or latest.get('run_status') != 'in_progress': raise ValueError('latest run')
    records = latest.get('records')
    if type(records) is not list or any(type(r) is not dict or (r.get('phase') == 'commit_gate' and r.get('superseded_by_sequence') is None) for r in records):
        raise ValueError('gate already started')
    if any(type(o) is not dict or o.get('operation_id') in (begin_id, gate_id) for o in ledger['operations']): raise ValueError('operation already exists')
    if type(runtime) is not dict or set(runtime) != {'wrapper', 'python', 'system_rule'}: raise ValueError('runtime')
    def safe_path(value, *, absolute=False, normalized=False):
        if type(value) is not str or not value or (absolute and not value.startswith('/')): return False
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in value): return False
        try: encoded = value.encode('utf-8')
        except UnicodeError: return False
        if len(encoded) > 4096 or b'\\' in encoded: return False
        if normalized and (value == '/' or os.path.normpath(value) != value): return False
        return True
    def identity(value, expected_kind, max_size):
        if type(value) not in (list, tuple) or len(value) != 6 or any(type(x) is not int for x in value):
            raise ValueError('runtime identity')
        dev, ino, mode, size, modified, changed = value
        if (not 0 <= dev < 2**64 or not 0 <= ino < 2**64 or not 0 <= mode < 2**32 or
                not 0 <= size <= max_size or not -(2**63) <= modified < 2**63 or not -(2**63) <= changed < 2**63):
            raise ValueError('runtime identity range')
        if expected_kind == 'regular' and not stat.S_ISREG(mode): raise ValueError('runtime identity type')
        if expected_kind == 'symlink' and not stat.S_ISLNK(mode): raise ValueError('runtime identity type')
        return mode, size
    for role, item in runtime.items():
        if type(item) is not dict or set(item) != {'logical_path', 'resolved_path', 'links', 'sha256', 'mode', 'identity'}:
            raise ValueError('runtime entry')
        if (not safe_path(item['logical_path'], absolute=True) or
                not safe_path(item['resolved_path'], absolute=True, normalized=True) or
                type(item['links']) is not list or len(item['links']) > 40 or
                type(item['sha256']) is not str or not _HASH.fullmatch(item['sha256']) or
                type(item['mode']) is not int or not 0 <= item['mode'] <= 0o7777):
            raise ValueError('runtime entry')
        logical = item['logical_path']
        if os.path.normpath(logical) != logical:
            suffix = '/scripts/../rules/xlfoundry-system.json'
            prefix = logical[:-len(suffix)] if logical.endswith(suffix) else ''
            if role != 'system_rule' or not safe_path(prefix, absolute=True, normalized=True):
                raise ValueError('runtime logical path')
        file_mode, _ = identity(item['identity'], 'regular', _MAX)
        if stat.S_IMODE(file_mode) != item['mode']: raise ValueError('runtime mode mismatch')
        seen_links = {}
        for link in item['links']:
            if (type(link) is not dict or set(link) != {'path', 'target', 'identity'} or
                    not safe_path(link['path'], absolute=True, normalized=True) or not safe_path(link['target'])):
                raise ValueError('runtime link')
            prior = seen_links.get(link['path'])
            if prior is not None and _canonical(prior) != _canonical(link): raise ValueError('runtime link changed')
            seen_links[link['path']] = link
            _, size = identity(link['identity'], 'symlink', 4096)
            if len(os.fsencode(link['target'])) != size: raise ValueError('runtime link size')
        # Replay the ordered link metadata without touching the filesystem. This
        # proves only that the described chain is internally coherent.
        pending = deque(Path(item['logical_path']).parts[1:])
        resolved = Path('/')
        known_directories = {'/'}
        regular_leaf_seen = False
        position = 0
        steps = 0
        while pending:
            steps += 1
            if steps > 131072: raise ValueError('runtime link path too complex')
            part = pending.popleft()
            if part in ('', '.'): continue
            if part == '..':
                resolved = resolved.parent
                continue
            current = resolved / part
            if str(current) in seen_links:
                if position >= len(item['links']) or item['links'][position]['path'] != str(current):
                    raise ValueError('runtime link visit omitted or out of order')
                target = Path(item['links'][position]['target'])
                position += 1
                if target.is_absolute():
                    resolved = Path('/')
                    components = target.parts[1:]
                else:
                    components = target.parts
                pending.extendleft(reversed(components))
            else:
                current_name = str(current)
                if pending:
                    known_directories.add(current_name)
                else:
                    if current_name in known_directories:
                        raise ValueError('runtime leaf was observed as a directory')
                    regular_leaf_seen = True
                resolved = current
        if not regular_leaf_seen or position != len(item['links']) or str(resolved) != item['resolved_path']:
            raise ValueError('runtime link path mismatch')
    _canonical({'inputs':inputs, 'runtime':runtime})


class _Directory:
    def __init__(self, path, task, create):
        self.fds = []; self.links = []; self.path = str(path)
        if not Path(path).is_absolute(): raise ValueError('absolute git dir required')
        try:
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            self.fds.append(fd)
            root = os.fstat(fd); self.root_identity = (root.st_dev, root.st_ino)
            for part in ('xlfoundry-gate-baselines-v3', task):
                made = False
                if create:
                    try: os.mkdir(part, 0o700, dir_fd=fd); made = True
                    except FileExistsError: pass
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                self.fds.append(child)
                identity = os.fstat(child); self.links.append((fd, part, identity.st_dev, identity.st_ino))
                if made: os.fsync(child); os.fsync(fd)
                fd = child
            self.fd = fd
            self.check()
        except BaseException:
            self.close(); raise
    def close(self):
        for fd in reversed(self.fds): os.close(fd)
        self.fds.clear()
    def check(self):
        root = os.stat(self.path, follow_symlinks=False)
        if not stat.S_ISDIR(root.st_mode) or (root.st_dev, root.st_ino) != self.root_identity:
            raise ValueError('git directory changed')
        for parent, name, dev, ino in self.links:
            item = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(item.st_mode) or (item.st_dev, item.st_ino) != (dev, ino):
                raise ValueError('baseline directory changed')


def write_baseline(git_dir, inputs, ledger_raw, runtime, *, task_id, run_id, begin_id, gate_id, _fault=lambda _: None):
    _validate(inputs, ledger_raw, runtime, task_id, run_id, begin_id, gate_id)
    bundle = {'schema':'xlfoundry.execute.gate-baseline/v1', 'task_id':task_id, 'run_id':run_id, 'begin_id':begin_id,
              'gate_id':gate_id, 'inputs':inputs, 'ledger_base64':base64.b64encode(ledger_raw).decode('ascii'),
              'ledger_sha256':hashlib.sha256(ledger_raw).hexdigest(), 'runtime':runtime}
    raw = _canonical(bundle) + b'\n'
    if len(raw) > _MAX: raise ValueError('baseline too large')
    digest = hashlib.sha256(raw).hexdigest()
    directory = _Directory(git_dir, task_id, True); name = '.baseline-' + secrets.token_hex(16); fd = None
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory.fd)
        data = memoryview(raw)
        while data:
            n = os.write(fd, data)
            if not n: raise OSError('short write')
            data = data[n:]
        os.fsync(fd); os.close(fd); fd = None; _fault('after_temp_fsync'); directory.check()
        os.link(name, gate_id + '.json', src_dir_fd=directory.fd, dst_dir_fd=directory.fd, follow_symlinks=False)
        os.fsync(directory.fd); _fault('after_publish'); directory.check()
        reread = read_baseline(git_dir, task_id=task_id, run_id=run_id, begin_id=begin_id, gate_id=gate_id, expected_digest=digest)
        if _canonical(reread) + b'\n' != raw: raise ValueError('baseline reread')
        return digest
    finally:
        if fd is not None: os.close(fd)
        try: os.unlink(name, dir_fd=directory.fd); os.fsync(directory.fd)
        except FileNotFoundError: pass
        directory.close()


def read_baseline(git_dir, *, task_id, run_id, begin_id, gate_id, expected_digest):
    _identity(task_id, run_id, begin_id, gate_id)
    if type(expected_digest) is not str or not _HASH.fullmatch(expected_digest): raise ValueError('expected digest')
    directory = _Directory(git_dir, task_id, False)
    try:
        fd = os.open(gate_id + '.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory.fd)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > _MAX: raise ValueError('baseline file')
            chunks = []; total = 0
            while True:
                chunk = os.read(fd, 65536)
                if not chunk: break
                total += len(chunk)
                if total > _MAX: raise ValueError('baseline too large')
                chunks.append(chunk)
            after = os.fstat(fd); named = os.stat(gate_id + '.json', dir_fd=directory.fd, follow_symlinks=False)
            shape = lambda x:(x.st_dev, x.st_ino, x.st_mode, x.st_size, x.st_mtime_ns)
            if shape(st) != shape(after) or shape(st) != shape(named): raise ValueError('baseline changed')
            directory.check()
        finally: os.close(fd)
    finally: directory.close()
    raw = b''.join(chunks)
    if hashlib.sha256(raw).hexdigest() != expected_digest: raise ValueError('baseline digest')
    bundle = _loads(raw)
    keys = {'schema','task_id','run_id','begin_id','gate_id','inputs','ledger_base64','ledger_sha256','runtime'}
    if type(bundle) is not dict or set(bundle) != keys or bundle['schema'] != 'xlfoundry.execute.gate-baseline/v1': raise ValueError('baseline schema')
    if (bundle['task_id'], bundle['run_id'], bundle['begin_id'], bundle['gate_id']) != (task_id, run_id, begin_id, gate_id): raise ValueError('baseline binding')
    try: ledger = base64.b64decode(bundle['ledger_base64'], validate=True)
    except (ValueError, TypeError) as exc: raise ValueError('ledger encoding') from exc
    if hashlib.sha256(ledger).hexdigest() != bundle['ledger_sha256']: raise ValueError('ledger digest')
    _validate(bundle['inputs'], ledger, bundle['runtime'], task_id, run_id, begin_id, gate_id)
    if _canonical(bundle) + b'\n' != raw: raise ValueError('noncanonical baseline')
    return bundle
