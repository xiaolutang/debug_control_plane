import json
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts')); sys.path.insert(0,str(ROOT/'tests'))
import test_gate_orchestration_intent as fixtures
from test_gate_end_intent_v3 import die_after_end
from xlfoundry_gate_invocation_v3 import invoke
from xlfoundry_gate_end_intent_v3 import end_phase
from xlfoundry_gate_cold_end import classify_end


def full_original_process(f, queue):
    trusted = f.trusted(); prepared = f.make()
    env = dict(os.environ, XLF_PROJECT_ROOT=str(f.root))
    subprocess.run(prepared['argv'], cwd=f.root, env=env, check=True, stdout=subprocess.PIPE)
    timing = {'before_ledger':trusted[1],'run_id':f.run,'sequence':1,'begin_id':f.begin}
    receipt = invoke(f.root, f.git, trusted[0], f.gate, prepared['overlay_digest'], timing=timing)
    end_phase(root=f.root,git_dir=f.git,task=f.task,gate_id=f.gate,run_id=f.run,sequence=1,begin_id=f.begin,end_id='exec:test:end:0001',
              message=f.f.message,snapshot_digest=receipt['snapshot_digest'],untracked_digest=receipt['untracked_digest'],overlay_digest=receipt['overlay_digest'])
    queue.put(prepared['baseline_digest'])


class ColdEndTests(unittest.TestCase):
    def setUp(self):
        f = fixtures.IntentTests('test_real_timing_begin_only_after_cold_verified_intent'); f.setUp(); self.addCleanup(f.doCleanups); self.f = f
        trusted = f.trusted(); self.prepared = f.make(); self.before = trusted[1]
        env = dict(os.environ, XLF_PROJECT_ROOT=str(f.root))
        subprocess.run(self.prepared['argv'], cwd=f.root, env=env, check=True, stdout=subprocess.PIPE)
        self.begun = (f.root / '.dev-flow/R008/evidence/stage-timing-ledger.json').read_bytes()
        timing = {'before_ledger':self.before,'run_id':f.run,'sequence':1,'begin_id':f.begin}
        receipt = invoke(f.root, f.git, trusted[0], f.gate, self.prepared['overlay_digest'], timing=timing)
        self.kw = dict(root=f.root,git_dir=f.git,task=f.task,gate_id=f.gate,run_id=f.run,sequence=1,begin_id=f.begin,end_id='exec:test:end:0001',
                       message=f.f.message,snapshot_digest=receipt['snapshot_digest'],untracked_digest=receipt['untracked_digest'],overlay_digest=receipt['overlay_digest'])

    def classify_process(self):
        f = self.f
        child = '''import json,sys\nsys.path.insert(0,sys.argv[1])\nfrom xlfoundry_gate_cold_end import classify_end\na=json.loads(sys.argv[2]); print(json.dumps(classify_end(**a)))\n'''
        args = dict(root=str(f.root),git_dir=str(f.git),task=f.task,gate_id=f.gate,run_id=f.run,sequence=1,begin_id=f.begin,end_id='exec:test:end:0001',message=f.f.message,
                    baseline_digest=self.prepared['baseline_digest'])
        result = subprocess.run([sys.executable,'-c',child,str(ROOT/'scripts'),json.dumps(args)], capture_output=True, text=True)
        self.assertEqual(result.returncode,0,result.stderr); return json.loads(result.stdout)

    def test_real_end_death_is_unknown_then_completed_is_untrusted(self):
        child = multiprocessing.get_context('fork').Process(target=die_after_end, args=(self.kw,)); child.start(); child.join(60)
        self.assertEqual(child.exitcode,37)
        self.assertEqual(self.classify_process()['state'],'end_outcome_unknown_untrusted')
        end_phase(**self.kw)
        self.assertEqual(self.classify_process()['state'],'end_completed_pending_validation_untrusted')

    def test_tampered_end_intent_rejected(self):
        end_phase(**self.kw)
        path = self.f.git / 'xlfoundry-gate-receipts-v3' / self.f.task / self.f.gate / 'END_INTENT.json'; path.write_text('{}\n')
        with self.assertRaises(ValueError):
            classify_end(self.f.root,self.f.git,task=self.f.task,gate_id=self.f.gate,run_id=self.f.run,sequence=1,begin_id=self.f.begin,end_id='exec:test:end:0001',
                         message=self.f.f.message,baseline_digest=self.prepared['baseline_digest'])

    def test_not_yet_ended_and_unsupported_ledger(self):
        import xlfoundry_gate_end_intent_v3 as end_module
        original = end_module.subprocess.run
        def stop(argv, *args, **kwargs):
            if argv[:3] == ['bash','scripts/xlfoundry-stage-timing.sh','end-phase']: raise RuntimeError('before invocation')
            return original(argv, *args, **kwargs)
        from unittest.mock import patch
        with patch.object(end_module.subprocess, 'run', side_effect=stop), self.assertRaises(RuntimeError): end_phase(**self.kw)
        result = self.classify_process()
        self.assertEqual(result, {'state':'end_outcome_unknown_untrusted', 'ledger_end_observed':False})
        ledger = self.f.root / '.dev-flow/R008/evidence/stage-timing-ledger.json'
        value = json.loads(ledger.read_bytes()); value['runs'][0]['attempt'] += 1
        ledger.write_text(json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':')))
        with self.assertRaises(ValueError):
            classify_end(self.f.root,self.f.git,task=self.f.task,gate_id=self.f.gate,run_id=self.f.run,sequence=1,begin_id=self.f.begin,end_id='exec:test:end:0001',message=self.f.f.message,baseline_digest=self.prepared['baseline_digest'])

    def test_live_source_index_head_untracked_runtime_drift_rejected(self):
        end_phase(**self.kw)
        f = self.f; path = f.root / '.dev-flow/architecture.md'; original = path.read_bytes()
        def check():
            with self.assertRaises(ValueError):
                classify_end(f.root,f.git,task=f.task,gate_id=f.gate,run_id=f.run,sequence=1,begin_id=f.begin,end_id='exec:test:end:0001',message=f.f.message,baseline_digest=self.prepared['baseline_digest'])
        path.write_bytes(b'changed'); check(); path.write_bytes(original)
        path.write_bytes(b'staged'); f.f.git('add', '.dev-flow/architecture.md'); check()
        f.f.git('reset', '-q', 'HEAD', '--', '.dev-flow/architecture.md'); path.write_bytes(original)
        f.f.git('checkout', '-qb', 'other-branch'); check(); f.f.git('checkout', '-q', '-')
        note = f.root / 'unexpected-untracked'; note.write_text('x'); check(); note.unlink()
        runtime = f.root / 'scripts/xlfoundry-timing.py'; old = runtime.read_bytes(); runtime.write_bytes(old + b'\n'); check(); runtime.write_bytes(old)


class FullyExitedProcessTests(unittest.TestCase):
    def test_original_process_exits_before_cold_classifier(self):
        f = fixtures.IntentTests('test_real_timing_begin_only_after_cold_verified_intent'); f.setUp(); self.addCleanup(f.doCleanups)
        ctx = multiprocessing.get_context('fork'); queue = ctx.Queue()
        child = ctx.Process(target=full_original_process, args=(f, queue)); child.start(); child.join(60)
        self.assertEqual(child.exitcode, 0); digest = queue.get(timeout=2)
        code = 'import json,sys\nsys.path.insert(0,sys.argv[1])\nfrom xlfoundry_gate_cold_end import classify_end\na=json.loads(sys.argv[2]); print(json.dumps(classify_end(**a)))\n'
        args = dict(root=str(f.root),git_dir=str(f.git),task=f.task,gate_id=f.gate,run_id=f.run,sequence=1,begin_id=f.begin,end_id='exec:test:end:0001',message=f.f.message,baseline_digest=digest)
        result = subprocess.check_output([sys.executable,'-c',code,str(ROOT/'scripts'),json.dumps(args)])
        self.assertEqual(json.loads(result)['state'],'end_completed_pending_validation_untrusted')

    def test_executable_staged_ledger_is_replaced_and_mode_drift_rejected(self):
        f = fixtures.IntentTests('test_real_timing_begin_only_after_cold_verified_intent'); f.setUp(); self.addCleanup(f.doCleanups)
        ledger = f.root / '.dev-flow/R008/evidence/stage-timing-ledger.json'; ledger.chmod(0o755)
        f.f.git('add','-f','.dev-flow/R008/evidence/stage-timing-ledger.json')
        ctx = multiprocessing.get_context('fork'); queue = ctx.Queue(); child = ctx.Process(target=full_original_process,args=(f,queue))
        child.start(); child.join(60); self.assertEqual(child.exitcode,0); digest = queue.get(timeout=2)
        self.assertEqual(ledger.stat().st_mode & 0o777,0o600)
        args = dict(task=f.task,gate_id=f.gate,run_id=f.run,sequence=1,begin_id=f.begin,end_id='exec:test:end:0001',message=f.f.message,baseline_digest=digest)
        self.assertEqual(classify_end(f.root,f.git,**args)['state'],'end_completed_pending_validation_untrusted')
        ledger.chmod(0o755)
        with self.assertRaises(ValueError): classify_end(f.root,f.git,**args)
