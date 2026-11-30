import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from xlfoundry_gate_baseline_store import write_baseline, read_baseline
from xlfoundry_gate_snapshot_capture import capture_gate_inputs
from xlfoundry_gate_timing_runtime import capture_runtime


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def example():
    task, run, begin, gate = 'R008-BF099', 'run-99', 'exec:test:begin:0001', 'exec:test:gate:0001'
    ledger = canonical({'runs': [{'task_id': task, 'run_id': run, 'attempt': 1, 'run_status': 'in_progress', 'records': []}], 'operations': []})
    snapshot = {'schema': 'xlfoundry.execute.gate-snapshot/v3', 'task_id': task, 'system_version': '5.15.0',
                'planned_message': 'chore: R008-BF099 xlfoundry:v5.15.0', 'head_ref': 'refs/heads/main',
                'head_oid': 'a'*40, 'overlay_index': [
                    {'path':'.dev-flow/R008/evidence/R008-BF099.md', 'state':'absent', 'index':None, 'head':None},
                    {'path':'.dev-flow/R008/evidence/stage-timing-ledger.json', 'state':'absent', 'index':None, 'head':None}],
                'entries': [{'type': 'ledger_pre_gate', 'path': '.dev-flow/R008/evidence/stage-timing-ledger.json',
                             'git_mode': 'none', 'state': 'present', 'sha256': hashlib.sha256(ledger).hexdigest()}]}
    snapshot['digest'] = hashlib.sha256(canonical(snapshot)).hexdigest()
    runtime = {key: {'logical_path': '/tmp/' + key, 'resolved_path': '/tmp/' + key, 'links': [],
                     'sha256': 'b'*64, 'mode': 420, 'identity': [1, 2, 0o100644, 4, 5, 6]}
               for key in ('wrapper', 'python', 'system_rule')}
    return {'snapshot': snapshot, 'preexisting_untracked': []}, ledger, runtime, task, run, begin, gate


def expected_digest(inputs, ledger, runtime, task, run, begin, gate):
    bundle = {'schema':'xlfoundry.execute.gate-baseline/v1', 'task_id':task, 'run_id':run, 'begin_id':begin,
              'gate_id':gate, 'inputs':inputs, 'ledger_base64':base64.b64encode(ledger).decode('ascii'),
              'ledger_sha256':hashlib.sha256(ledger).hexdigest(), 'runtime':runtime}
    return hashlib.sha256(canonical(bundle) + b'\n').hexdigest()


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.git = Path(self.tmp.name) / 'git'; self.git.mkdir()
        self.inputs, self.ledger, self.runtime, self.task, self.run, self.begin, self.gate = example()
    def write(self, **kwargs):
        return write_baseline(self.git, self.inputs, self.ledger, self.runtime, task_id=self.task, run_id=self.run,
                              begin_id=self.begin, gate_id=self.gate, **kwargs)
    def read(self, digest, **kwargs):
        values = dict(task_id=self.task, run_id=self.run, begin_id=self.begin, gate_id=self.gate, expected_digest=digest); values.update(kwargs)
        return read_baseline(self.git, **values)
    def path(self): return self.git / 'xlfoundry-gate-baselines-v3' / self.task / (self.gate + '.json')
    def test_roundtrip_and_no_overwrite(self):
        digest = self.write(); saved = self.read(digest)
        self.assertEqual(saved['inputs'], self.inputs)
        self.assertEqual(base64.b64decode(saved['ledger_base64']), self.ledger)
        self.assertEqual(saved['runtime'], self.runtime)
        with self.assertRaises((OSError, ValueError)): self.write()
        self.assertEqual(self.read(digest), saved)
    def test_wrong_binding_missing_and_tamper_rejected(self):
        digest = self.write()
        for kw in ({'run_id': 'different'}, {'begin_id': 'exec:other:begin:0001'}, {'expected_digest': '0'*64}):
            with self.subTest(kw=kw), self.assertRaises((OSError, ValueError)): self.read(digest, **kw)
        path = self.path(); data = path.read_bytes(); path.write_bytes(data.replace(b'run-99', b'run-98'))
        with self.assertRaises((OSError, ValueError)): self.read(digest)
        path.unlink()
        with self.assertRaises((OSError, ValueError)): self.read(digest)
    def test_git_oid_length_must_match_supported_object_format(self):
        self.inputs['snapshot']['head_oid'] = 'a' * 41
        snapshot = self.inputs['snapshot']
        snapshot['digest'] = hashlib.sha256(canonical({k:v for k,v in snapshot.items() if k != 'digest'})).hexdigest()
        with self.assertRaises(ValueError): self.write()
    def test_source_digest_and_timing_identity_checked(self):
        for mutate in ('ledger', 'snapshot', 'run', 'operation', 'runtime', 'already_started'):
            inputs, ledger, runtime, task, run, begin, gate = example()
            if mutate == 'ledger': ledger += b' '
            if mutate == 'snapshot': inputs['snapshot']['planned_message'] = 'altered'
            if mutate == 'run': run = 'wrong-run'
            if mutate == 'operation': gate = begin
            if mutate == 'runtime': runtime['python']['sha256'] = 'invalid'
            if mutate == 'already_started':
                obj = json.loads(ledger); obj['runs'][0]['records'].append({'phase':'commit_gate','status':'incomplete','superseded_by_sequence':None})
                ledger = canonical(obj); inputs['snapshot']['entries'][0]['sha256'] = hashlib.sha256(ledger).hexdigest()
                snap = inputs['snapshot']; snap['digest'] = hashlib.sha256(canonical({k:v for k,v in snap.items() if k != 'digest'})).hexdigest()
            with self.subTest(mutate=mutate), self.assertRaises((OSError, ValueError)):
                write_baseline(self.git, inputs, ledger, runtime, task_id=task, run_id=run, begin_id=begin, gate_id=gate)
    def test_symlink_target_and_directory_rejected(self):
        target = self.git / 'external'; target.mkdir()
        (self.git / 'xlfoundry-gate-baselines-v3').symlink_to(target)
        with self.assertRaises((OSError, ValueError)): self.write()
        self.assertEqual(list(target.iterdir()), [])
    def test_directory_replacement_before_publish_rejected(self):
        def swap(point):
            if point == 'after_temp_fsync':
                parent = self.git / 'xlfoundry-gate-baselines-v3'
                (parent / self.task).rename(parent / 'displaced')
                (parent / self.task).mkdir()
        with self.assertRaises((OSError, ValueError)): self.write(_fault=swap)
        self.assertFalse(self.path().exists())
    def test_real_capture_inputs_and_runtime_roundtrip(self):
        from tests.test_gate_snapshot_capture import SnapshotCaptureTests
        fixture = SnapshotCaptureTests('test_full_observation_changes_on_staged_or_source_change')
        fixture.setUp(); self.addCleanup(fixture.doCleanups)
        root, task = fixture.root, fixture.task; run = 'run-99'
        ledger = canonical({'runs': [{'task_id':task,'run_id':run,'attempt':1,'run_status':'in_progress','records':[]}], 'operations':[]})
        (root / '.dev-flow/R008/evidence/stage-timing-ledger.json').write_bytes(ledger)
        for name in ('xlfoundry-stage-timing.sh','xlfoundry-timing.py'):
            (root / 'scripts' / name).write_text('fixture runtime ' + name)
        inputs = capture_gate_inputs(root, 'R008', task, fixture.message); runtime = capture_runtime(root)
        digest = write_baseline(root / '.git', inputs, ledger, runtime, task_id=task, run_id=run, begin_id=self.begin, gate_id=self.gate)
        saved = read_baseline(root / '.git', task_id=task, run_id=run, begin_id=self.begin, gate_id=self.gate, expected_digest=digest)
        self.assertEqual(canonical(saved['runtime']), canonical(runtime))
        self.assertEqual(saved['inputs'], inputs)
    def test_subprocess_crash_before_and_after_publish(self):
        for point in ('after_temp_fsync', 'after_publish'):
            with self.subTest(point=point):
                git = self.git / point; git.mkdir()
                script = '''import os,sys\nsys.path[:0]=[sys.argv[1],sys.argv[2]]\nfrom test_gate_baseline_store import example\nfrom xlfoundry_gate_baseline_store import write_baseline\na,b,c,t,r,i,g=example()\nwrite_baseline(sys.argv[3],a,b,c,task_id=t,run_id=r,begin_id=i,gate_id=g,_fault=lambda p: os._exit(71) if p==sys.argv[4] else None)\n'''
                tests = str(Path(__file__).resolve().parent); scripts = str(Path(tests).parent / 'scripts')
                result = subprocess.run([sys.executable, '-c', script, tests, scripts, str(git), point], capture_output=True)
                self.assertEqual(result.returncode, 71, result.stderr)
                file = git / 'xlfoundry-gate-baselines-v3' / self.task / (self.gate + '.json')
                expected = expected_digest(self.inputs, self.ledger, self.runtime, self.task, self.run, self.begin, self.gate)
                if point == 'after_temp_fsync':
                    self.assertFalse(file.exists())
                    self.assertEqual(write_baseline(git, self.inputs, self.ledger, self.runtime, task_id=self.task,
                                                    run_id=self.run, begin_id=self.begin, gate_id=self.gate), expected)
                else:
                    self.assertTrue(file.is_file())
                saved = read_baseline(git, task_id=self.task, run_id=self.run, begin_id=self.begin, gate_id=self.gate, expected_digest=expected)
                self.assertEqual(saved['inputs'], self.inputs)
                with self.assertRaises((OSError, ValueError)):
                    write_baseline(git, self.inputs, self.ledger, self.runtime, task_id=self.task,
                                   run_id=self.run, begin_id=self.begin, gate_id=self.gate)
