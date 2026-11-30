import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts')); sys.path.insert(0, str(ROOT / 'tests'))
from xlfoundry_gate_orchestration_intent import prepare, discover, load_verified
from xlfoundry_gate_snapshot_capture import capture_gate_inputs
from xlfoundry_gate_timing_runtime import capture_runtime
import test_gate_begin_integration as fixtures
import xlfoundry_gate_orchestration_intent as intent_module


class IntentTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.GateBeginIntegrationTests('test_real_begin_gate_and_sidecar')
        self.fixture.setUp(); self.addCleanup(self.fixture.doCleanups)
        self.f = self.fixture.f; self.root = self.f.root; self.git = self.root / '.git'
        self.task = self.f.task; self.run = self.fixture.run_id
        self.begin = 'exec:test:begin:0001'; self.gate = self.f.op

    def trusted(self):
        inputs = capture_gate_inputs(self.root, 'R008', self.task, self.f.message)
        ledger = (self.root / '.dev-flow/R008/evidence/stage-timing-ledger.json').read_bytes()
        return inputs, ledger, capture_runtime(self.root)

    def make(self, **kw):
        return prepare(self.root, self.git, 'R008', self.task, self.f.message,
                       self.run, self.begin, self.gate, **kw)

    def load(self, trusted):
        return load_verified(self.git, task_id=self.task, run_id=self.run, begin_id=self.begin,
                             gate_id=self.gate, inputs=trusted[0], ledger_raw=trusted[1], runtime=trusted[2])

    def test_real_timing_begin_only_after_cold_verified_intent(self):
        trusted = self.trusted(); self.assertEqual(discover(self.git, self.task, self.gate), 'absent')
        published = self.make(); self.assertEqual(discover(self.git, self.task, self.gate), 'intent_present_unverified')
        intent = self.load(trusted); self.assertEqual(intent['baseline_digest'], published['baseline_digest'])
        env = dict(os.environ, XLF_PROJECT_ROOT=str(self.root))
        result = subprocess.run(intent['argv'], cwd=self.root, env=env, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)['result_code'], 'phase_started')
        ledger = json.loads((self.root / '.dev-flow/R008/evidence/stage-timing-ledger.json').read_bytes())
        self.assertEqual(ledger['runs'][-1]['records'][-1]['phase'], 'commit_gate')
        self.assertFalse((self.git / 'xlfoundry-gate-receipts-v3').exists())

    def test_real_git_marker_then_intent_then_real_begin(self):
        trusted = self.trusted(); events = []
        marker = self.git / 'xlfoundry-gate-blobs-v3' / self.task / self.gate / 'COMPLETE.json'
        intent = self.git / 'xlfoundry-gate-baselines-v3' / self.task / (self.gate + '.intent.json')
        original = intent_module.capture_bound
        def capture(*args, **kwargs):
            digest = original(*args, **kwargs)
            self.assertTrue(marker.is_file()); self.assertFalse(intent.exists())
            events.append('marker'); return digest
        with patch.object(intent_module, 'capture_bound', side_effect=capture):
            published = self.make()
        self.assertEqual(events, ['marker']); self.assertTrue(intent.is_file())
        self.assertEqual(hashlib.sha256(marker.read_bytes()).hexdigest(), published['overlay_digest'])
        loaded = self.load(trusted); self.assertEqual(loaded['overlay_digest'], published['overlay_digest'])
        events.append('intent')
        env = dict(os.environ, XLF_PROJECT_ROOT=str(self.root))
        self.assertEqual(json.loads(subprocess.run(loaded['argv'], cwd=self.root, env=env, capture_output=True, check=True).stdout)['result_code'], 'phase_started')
        events.append('begin'); self.assertEqual(events, ['marker', 'intent', 'begin'])

    def test_missing_or_replaced_marker_rejected(self):
        trusted = self.trusted(); self.make()
        marker = self.git / 'xlfoundry-gate-blobs-v3' / self.task / self.gate / 'COMPLETE.json'
        original = marker.read_bytes(); marker.unlink()
        with self.assertRaises((OSError, ValueError)): self.load(trusted)
        marker.write_bytes(original + b' ')
        with self.assertRaises((OSError, ValueError)): self.load(trusted)
        marker.unlink(); marker.write_bytes(original)
        self.assertEqual(self.load(trusted)['run_id'], self.run)

    def test_unstaged_allowlist_change_rejected_before_baseline(self):
        architecture = self.root / '.dev-flow/architecture.md'
        architecture.write_text(architecture.read_text() + '\nunstaged drift\n')
        with self.assertRaisesRegex(ValueError, 'allowlist.*unstaged'):
            self.make()
        self.assertEqual(discover(self.git, self.task, self.gate), 'absent')

    def test_unstaged_ledger_cannot_begin(self):
        ledger = self.root / '.dev-flow/R008/evidence/stage-timing-ledger.json'
        self.f.git('reset', '-q', 'HEAD', '--', '.dev-flow/R008/evidence/stage-timing-ledger.json')
        ledger.write_bytes(ledger.read_bytes() + b' ')
        with self.assertRaises(ValueError): self.make()
        self.assertEqual(discover(self.git, self.task, self.gate), 'absent')

    def test_marker_published_before_intent_is_not_authorization(self):
        class Crash(BaseException): pass
        with self.assertRaises(Crash): self.make(_fault=lambda p: (_ for _ in ()).throw(Crash()) if p == 'after_marker' else None)
        marker = self.git / 'xlfoundry-gate-blobs-v3' / self.task / self.gate / 'COMPLETE.json'
        self.assertTrue(marker.is_file())
        self.assertEqual(discover(self.git, self.task, self.gate), 'baseline_only')
        with self.assertRaises((OSError, ValueError)): self.load(self.trusted())

    def test_marker_changed_before_intent_prevents_publication(self):
        marker = self.git / 'xlfoundry-gate-blobs-v3' / self.task / self.gate / 'COMPLETE.json'
        def replace(point):
            if point == 'after_marker':
                replacement = marker.with_name('replacement')
                replacement.write_bytes(marker.read_bytes() + b' ')
                os.replace(replacement, marker)
        with self.assertRaises((OSError, ValueError)): self.make(_fault=replace)
        self.assertEqual(discover(self.git, self.task, self.gate), 'baseline_only')

    def test_missing_wrong_binding_and_overwrite(self):
        trusted = self.trusted()
        with self.assertRaises((OSError, ValueError)): self.load(trusted)
        self.make()
        with self.assertRaises((OSError, ValueError)): self.make()
        bad = (trusted[0], trusted[1] + b' ', trusted[2])
        with self.assertRaises((OSError, ValueError)): self.load(bad)
        with self.assertRaises((OSError, ValueError)):
            load_verified(self.git, task_id=self.task, run_id='wrong', begin_id=self.begin,
                          gate_id=self.gate, inputs=trusted[0], ledger_raw=trusted[1], runtime=trusted[2])

    def test_tampered_intent_and_baseline_not_self_authenticated(self):
        trusted = self.trusted(); self.make()
        path = self.git / 'xlfoundry-gate-baselines-v3' / self.task / (self.gate + '.intent.json')
        data = json.loads(path.read_bytes()); data['baseline_digest'] = '0'*64
        path.write_text(json.dumps(data))
        with self.assertRaises((OSError, ValueError)): self.load(trusted)

    def test_forged_baseline_and_matching_intent_digest_rejected(self):
        trusted = self.trusted(); self.make()
        directory = self.git / 'xlfoundry-gate-baselines-v3' / self.task
        baseline = directory / (self.gate + '.json'); intent = directory / (self.gate + '.intent.json')
        forged = json.loads(baseline.read_bytes()); forged['runtime']['python']['sha256'] = 'e'*64
        raw = (json.dumps(forged, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode()
        baseline.write_bytes(raw)
        body = json.loads(intent.read_bytes()); body['baseline_digest'] = hashlib.sha256(raw).hexdigest()
        intent.write_bytes((json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(',', ':')) + '\n').encode())
        self.assertEqual(discover(self.git, self.task, self.gate), 'intent_present_unverified')
        with self.assertRaises((OSError, ValueError)): self.load(trusted)

    def test_real_process_crash_on_intent_publication(self):
        trusted = self.trusted()
        child = '''import os,sys\nsys.path.insert(0,sys.argv[1])\nfrom xlfoundry_gate_orchestration_intent import prepare\nprepare(sys.argv[2],sys.argv[3],"R008",sys.argv[4],sys.argv[5],sys.argv[6],sys.argv[7],sys.argv[8],_fault=lambda p: os._exit(79) if p=="after_intent_publish" else None)\n'''
        result = subprocess.run([sys.executable, '-c', child, str(ROOT / 'scripts'), str(self.root), str(self.git),
                                 self.task, self.f.message, self.run, self.begin, self.gate], capture_output=True)
        self.assertEqual(result.returncode, 79, result.stderr)
        self.assertEqual(discover(self.git, self.task, self.gate), 'intent_present_unverified')
        self.assertEqual(self.load(trusted)['run_id'], self.run)
        with self.assertRaises((OSError, ValueError)): self.make()

    def test_real_process_crash_before_intent_publication(self):
        trusted = self.trusted()
        child = '''import os,sys\nsys.path.insert(0,sys.argv[1])\nfrom xlfoundry_gate_orchestration_intent import prepare\nprepare(sys.argv[2],sys.argv[3],"R008",sys.argv[4],sys.argv[5],sys.argv[6],sys.argv[7],sys.argv[8],_fault=lambda p: os._exit(78) if p=="after_baseline" else None)\n'''
        result = subprocess.run([sys.executable, '-c', child, str(ROOT / 'scripts'), str(self.root), str(self.git),
                                 self.task, self.f.message, self.run, self.begin, self.gate], capture_output=True)
        self.assertEqual(result.returncode, 78, result.stderr)
        self.assertEqual(discover(self.git, self.task, self.gate), 'baseline_only')
        with self.assertRaises((OSError, ValueError)): self.load(trusted)

    def test_crash_after_baseline_no_intent_and_after_intent(self):
        trusted = self.trusted()
        class Crash(BaseException): pass
        with self.assertRaises(Crash): self.make(_fault=lambda p: (_ for _ in ()).throw(Crash()) if p == 'after_baseline' else None)
        self.assertEqual(discover(self.git, self.task, self.gate), 'baseline_only')
        with self.assertRaises((OSError, ValueError)): self.load(trusted)

    def test_changed_source_after_baseline_prevents_intent(self):
        def mutate(point):
            if point == 'after_baseline': (self.root / '.dev-flow/architecture.md').write_text('changed')
        with self.assertRaises((OSError, ValueError)): self.make(_fault=mutate)
        self.assertEqual(discover(self.git, self.task, self.gate), 'baseline_only')
