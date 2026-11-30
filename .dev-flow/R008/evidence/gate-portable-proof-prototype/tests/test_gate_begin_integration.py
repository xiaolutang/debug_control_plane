import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts')); sys.path.insert(0, str(ROOT / 'tests'))
import test_gate_invocation_v3 as fixtures
from xlfoundry_gate_begin_integration import run_gate
import xlfoundry_gate_begin_integration as integration


class GateBeginIntegrationTests(unittest.TestCase):
    def setUp(self):
        f = fixtures.RealGateTests('test_actual_gate_and_durable_sidecar'); f.setUp(); self.addCleanup(f.doCleanups); self.f = f
        for name in ('xlfoundry-stage-timing.sh', 'xlfoundry-timing.py'):
            shutil.copyfile(ROOT / 'scripts' / name, f.root / 'scripts' / name)
        ledger = f.root / '.dev-flow/R008/evidence/stage-timing-ledger.json'; ledger.unlink()
        env = dict(os.environ, XLF_PROJECT_ROOT=str(f.root))
        result = subprocess.check_output(['bash', 'scripts/xlfoundry-stage-timing.sh', 'begin-run', '--rc', 'R008', '--task', f.task, '--operation-id', 'exec:test:run:0001'], cwd=f.root, env=env)
        self.run_id = json.loads(result)['data']['run_id']
        f.git('add', '-f', '.dev-flow/R008/evidence/stage-timing-ledger.json')

    def test_begin_receipt_rejects_duplicate_and_nonfinite_json(self):
        for raw in (b'{"result_code":"phase_started","result_code":"other"}', b'{"data":NaN}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError): integration._strict_response(raw)

    def test_real_begin_gate_and_sidecar(self):
        f = self.f
        receipt = run_gate(f.root, f.root / '.git', 'R008', f.task, f.message, self.run_id, 'exec:test:begin:0001', f.op)
        self.assertEqual(receipt['run_id'], self.run_id)
        self.assertEqual(receipt['sequence'], 1)
        self.assertEqual(receipt['begin_id'], 'exec:test:begin:0001')
        sidecar = f.root / '.git/xlfoundry-gate-receipts-v3' / f.task / f.op / 'INVOCATION.json'
        self.assertEqual(json.loads(sidecar.read_bytes()), receipt)
        ledger = json.loads((f.root / '.dev-flow/R008/evidence/stage-timing-ledger.json').read_bytes())
        record = next(r for r in ledger['runs'] if r['run_id'] == self.run_id)['records'][-1]
        self.assertEqual((record['phase'], record['status']), ('commit_gate', 'incomplete'))

    def test_real_begin_gate_then_end_updates_ledger(self):
        f = self.f
        receipt = run_gate(f.root, f.root / '.git', 'R008', f.task, f.message, self.run_id, 'exec:test:begin:0001', f.op)
        env = dict(os.environ, XLF_PROJECT_ROOT=str(f.root))
        result = subprocess.check_output(['bash', 'scripts/xlfoundry-stage-timing.sh', 'end-phase', '--rc', 'R008',
            '--task', f.task, '--operation-id', 'exec:test:end:0001', '--run-id', self.run_id,
            '--sequence', str(receipt['sequence']), '--status', 'succeeded'], cwd=f.root, env=env)
        response = json.loads(result)
        self.assertEqual(response['result_code'], 'phase_succeeded')
        self.assertEqual(response['data']['run_id'], self.run_id)
        self.assertEqual(response['data']['sequence'], receipt['sequence'])
        ledger = json.loads((f.root / '.dev-flow/R008/evidence/stage-timing-ledger.json').read_bytes())
        ops = [item for item in ledger['operations'] if item['operation_id'] == 'exec:test:end:0001']
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0]['result']['result_code'], 'phase_succeeded')
        ledger = json.loads((f.root / '.dev-flow/R008/evidence/stage-timing-ledger.json').read_bytes())
        record = next(r for r in ledger['runs'] if r['run_id'] == self.run_id)['records'][-1]
        self.assertEqual((record['phase'], record['status']), ('commit_gate', 'succeeded'))

    def test_source_drift_after_real_begin_blocks_gate(self):
        f = self.f; original = integration.subprocess.run
        def run_then_change(argv, *args, **kwargs):
            result = original(argv, *args, **kwargs)
            if argv[:3] == ['bash', 'scripts/xlfoundry-stage-timing.sh', 'begin-phase']:
                (f.root / '.dev-flow/architecture.md').write_text('unexpected change')
            if argv[:2] == ['bash', 'scripts/xlfoundry-commit-gate.sh']:
                self.fail('gate must not run after source drift')
            return result
        with patch.object(integration.subprocess, 'run', side_effect=run_then_change):
            with self.assertRaises(ValueError):
                run_gate(f.root, f.root / '.git', 'R008', f.task, f.message, self.run_id, 'exec:test:begin:0001', f.op)
