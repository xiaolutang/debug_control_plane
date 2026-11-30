import os
import fcntl
import json
import multiprocessing
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from xlfoundry_gate_snapshot_capture import capture_gate_inputs
from xlfoundry_gate_overlay_snapshot_binding import capture_bound
from xlfoundry_gate_invocation_v3 import invoke
import xlfoundry_gate_invocation_v3 as invocation
from xlfoundry_gate_overlay_v3 import read

SOURCE = ROOT / 'fixture_source'


sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_git import run_git
def invoke_child(root, inputs, operation, digest, timing, count_path, die):
    original = subprocess.run
    def counting(argv, *args, **kwargs):
        if argv[:2] == ['bash', 'scripts/xlfoundry-commit-gate.sh']:
            fd = os.open(count_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try: os.write(fd, b'gate\n'); os.fsync(fd)
            finally: os.close(fd)
            result = original(argv, *args, **kwargs)
            if die: os._exit(37)
            return result
        return original(argv, *args, **kwargs)
    invocation.subprocess.run = counting
    try: invoke(root, root / '.git', inputs, operation, digest, timing=timing)
    except (ValueError, OSError): pass


class RealGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root = Path(self.tmp.name)
        for name in ('scripts/xlfoundry-commit-gate.sh', 'rules/xlfoundry-system.json', '.dev-flow/config.json',
                     '.dev-flow/architecture.md', '.dev-flow/R008/central-hub-basic-tasks.md',
                     '.dev-flow/R008/evidence/R008-BF018.md', '.dev-flow/R008/evidence/R008-BF018-unit-backend-test.log',
                     '.dev-flow/R008/evidence/execute-checkpoint.md', '.dev-flow/R008/evidence/stage-timing-ledger.json'):
            target = self.root / name; target.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(SOURCE / name, target)
        self.git('init', '-q'); self.git('config', 'user.name', 'Test'); self.git('config', 'user.email', 'test@example.invalid')
        self.git('add', '-f', '.'); self.git('commit', '-qm', 'base')
        self.task = 'R008-BF018'; self.op = 'exec:gate:0001'
        version = __import__('json').loads((self.root / 'rules/xlfoundry-system.json').read_text())['system_version']
        self.message = f'chore(architecture): {self.task} 更新中心调试架构 [impl:direct_subagent eval:direct_subagent] xlfoundry:v{version}'

    def git(self, *args): run_git(self.root, *args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def prepare_timing(self):
        ledger = self.root / '.dev-flow/R008/evidence/stage-timing-ledger.json'; ledger.unlink()
        env = dict(os.environ, XLF_PROJECT_ROOT=str(self.root))
        def call(action, op, *args):
            return json.loads(subprocess.check_output(['bash', str(ROOT / 'scripts/xlfoundry-stage-timing.sh'), action, '--rc', 'R008', '--task', self.task, '--operation-id', op, *args], env=env))
        run = call('begin-run', 'exec:test:run:0001')['data']['run_id']
        self.git('add', '-f', '.dev-flow/R008/evidence/stage-timing-ledger.json')
        before = ledger.read_bytes(); inputs = capture_gate_inputs(self.root, 'R008', self.task, self.message)
        digest = capture_bound(self.root, self.root / '.git', inputs, self.op)
        seq = call('begin-phase', 'exec:test:begin:0001', '--run-id', run, '--phase', 'commit_gate')['data']['sequence']
        return inputs, digest, {'before_ledger':before, 'run_id':run, 'sequence':seq, 'begin_id':'exec:test:begin:0001'}

    def test_actual_gate_and_durable_sidecar(self):
        inputs, digest, timing = self.prepare_timing()
        receipt = invoke(self.root, self.root / '.git', inputs, self.op, digest, timing=timing)
        self.assertEqual(receipt['exit_code'], 0)
        path = self.root / '.git/xlfoundry-gate-receipts-v3' / self.task / self.op / 'INVOCATION.json'
        self.assertTrue(path.is_file())
        read(self.root / '.git', self.task, self.op, inputs['snapshot']['digest'],
             {f'.dev-flow/R008/evidence/{self.task}.md', '.dev-flow/R008/evidence/stage-timing-ledger.json'}, digest)
        with self.assertRaises(ValueError): invoke(self.root, self.root / '.git', inputs, self.op, digest, timing=timing)

    def test_missing_timing_is_rejected(self):
        with self.assertRaises(TypeError): invoke(self.root, self.root / '.git', {}, self.op, '0'*64)
        with self.assertRaises(ValueError): invoke(self.root, self.root / '.git', {}, self.op, '0'*64, timing=None)

    def test_busy_operation_lock_fails_without_calling_gate(self):
        inputs, digest, timing = self.prepare_timing()
        directory = self.root / '.git/xlfoundry-gate-receipts-v3' / self.task / self.op
        directory.mkdir(parents=True)
        fd = os.open(directory, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                invoke(self.root, self.root / '.git', inputs, self.op, digest, timing=timing)
            self.assertFalse((directory / 'INTENT.json').exists())
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN); os.close(fd)

    def test_real_gate_rejection_does_not_publish_receipt(self):
        evidence = self.root / '.dev-flow/R008/evidence/R008-BF018.md'
        evidence.write_text(evidence.read_text().replace('evaluate_status: pass', 'evaluate_status: fail'))
        inputs, digest, timing = self.prepare_timing()
        with self.assertRaisesRegex(ValueError, 'real gate rejected'):
            invoke(self.root, self.root / '.git', inputs, self.op, digest, timing=timing)
        path = self.root / '.git/xlfoundry-gate-receipts-v3' / self.task / self.op / 'INVOCATION.json'
        self.assertFalse(path.exists())

    def test_cross_process_same_operation_invokes_gate_once(self):
        inputs, digest, timing = self.prepare_timing()
        with tempfile.TemporaryDirectory() as counter:
            count = str(Path(counter) / 'count'); ctx = multiprocessing.get_context('fork')
            workers = [ctx.Process(target=invoke_child, args=(self.root, inputs, self.op, digest, timing, count, False)) for _ in range(2)]
            for worker in workers: worker.start()
            for worker in workers: worker.join(60); self.assertEqual(worker.exitcode, 0)
            self.assertEqual(Path(count).read_text().splitlines(), ['gate'])

    def test_process_death_after_gate_blocks_retry(self):
        inputs, digest, timing = self.prepare_timing()
        with tempfile.TemporaryDirectory() as counter:
            count = str(Path(counter) / 'count'); ctx = multiprocessing.get_context('fork')
            worker = ctx.Process(target=invoke_child, args=(self.root, inputs, self.op, digest, timing, count, True))
            worker.start(); worker.join(60); self.assertEqual(worker.exitcode, 37)
            retry = ctx.Process(target=invoke_child, args=(self.root, inputs, self.op, digest, timing, count, False))
            retry.start(); retry.join(60); self.assertEqual(retry.exitcode, 0)
            self.assertEqual(Path(count).read_text().splitlines(), ['gate'])
            directory = self.root / '.git/xlfoundry-gate-receipts-v3' / self.task / self.op
            self.assertTrue((directory / 'INTENT.json').exists()); self.assertFalse((directory / 'INVOCATION.json').exists())
