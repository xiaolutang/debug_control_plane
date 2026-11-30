import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts')); sys.path.insert(0, str(ROOT / 'tests'))
import test_gate_begin_integration as fixtures
from xlfoundry_gate_begin_integration import run_gate
from xlfoundry_gate_end_intent_v3 import end_phase
import xlfoundry_gate_end_intent_v3 as end_module


def die_after_end(kwargs):
    original = subprocess.run
    def run(argv, *args, **options):
        result = original(argv, *args, **options)
        if argv[:3] == ['bash','scripts/xlfoundry-stage-timing.sh','end-phase']: os._exit(37)
        return result
    end_module.subprocess.run = run
    end_phase(**kwargs)


def die_during_publish(kwargs, target, point):
    original_publish = end_module._atomic_publish
    def interrupted(directory, name, data):
        if name == target:
            if point == 'write':
                def partial(fd, value): os.write(fd, value[:1]); os._exit(41)
                end_module._write_bytes = partial
            else:
                original_link = os.link
                def link(*args, **options):
                    if point == 'before': os._exit(42)
                    result = original_link(*args, **options); os._exit(43)
                end_module.os.link = link
        return original_publish(directory, name, data)
    end_module._atomic_publish = interrupted
    end_phase(**kwargs)


class EndIntentTests(unittest.TestCase):
    def setUp(self):
        f = fixtures.GateBeginIntegrationTests('test_real_begin_gate_and_sidecar'); f.setUp(); self.addCleanup(f.doCleanups); self.f = f
        self.receipt = run_gate(f.f.root, f.f.root / '.git', 'R008', f.f.task, f.f.message, f.run_id, 'exec:test:begin:0001', f.f.op)
        self.kw = dict(root=f.f.root, git_dir=f.f.root / '.git', task=f.f.task, gate_id=f.f.op, run_id=f.run_id, sequence=1,
                       begin_id='exec:test:begin:0001', end_id='exec:test:end:0001', message=f.f.message,
                       snapshot_digest=self.receipt['snapshot_digest'], untracked_digest=self.receipt['untracked_digest'], overlay_digest=self.receipt['overlay_digest'])

    def test_crash_then_replay_real_timing_same_operation(self):
        ctx = multiprocessing.get_context('fork'); child = ctx.Process(target=die_after_end, args=(self.kw,)); child.start(); child.join(60)
        self.assertEqual(child.exitcode, 37)
        result = end_phase(**self.kw); self.assertEqual(result['result_code'], 'phase_succeeded')
        result2 = end_phase(**self.kw); self.assertEqual(result2, result)
        ledger = __import__('json').loads((self.f.f.root / '.dev-flow/R008/evidence/stage-timing-ledger.json').read_bytes())
        self.assertEqual(sum(o['operation_id'] == self.kw['end_id'] for o in ledger['operations']), 1)
        with self.assertRaises(ValueError): end_phase(**dict(self.kw, end_id='exec:test:end:0002'))

    def test_tampered_intent_and_receipt_fail_closed(self):
        end_phase(**self.kw)
        directory = self.f.f.root / '.git/xlfoundry-gate-receipts-v3' / self.f.f.task / self.f.f.op
        receipt = directory / 'INVOCATION.json'; original = receipt.read_bytes(); receipt.write_text('{}\n')
        with self.assertRaises(ValueError): end_phase(**self.kw)
        receipt.write_bytes(original)
        (directory / 'END_INTENT.json').write_text('{}\n')
        with self.assertRaises(ValueError): end_phase(**self.kw)

    def test_interrupted_publication_fails_closed_after_restart(self):
        ctx = multiprocessing.get_context('fork')
        child = ctx.Process(target=die_during_publish, args=(self.kw, 'END_INTENT.json', 'write'))
        child.start(); child.join(60); self.assertEqual(child.exitcode, 41)
        with self.assertRaises(ValueError): end_phase(**self.kw)

    def test_interrupted_result_after_atomic_link_fails_closed(self):
        ctx = multiprocessing.get_context('fork')
        child = ctx.Process(target=die_during_publish, args=(self.kw, 'END_RESULT.json', 'after'))
        child.start(); child.join(60); self.assertEqual(child.exitcode, 43)
        with self.assertRaises(ValueError): end_phase(**self.kw)

    def test_interrupted_before_intent_link_fails_closed(self):
        ctx = multiprocessing.get_context('fork')
        child = ctx.Process(target=die_during_publish, args=(self.kw, 'END_INTENT.json', 'before'))
        child.start(); child.join(60); self.assertEqual(child.exitcode, 42)
        with self.assertRaises(ValueError): end_phase(**self.kw)
