"""Actual gate and timing fixtures; this test cannot prove independent subagent provenance."""
import json
import multiprocessing
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'tests')]
import test_gate_cold_end as fixtures
from xlfoundry_gate_end_intent_v3 import end_phase
from xlfoundry_gate_portable_proof import collect, validate, publish


sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_git import run_git
def killed_publish(path, bundle, point):
    def die(stage):
        if stage == point:
            os._exit(47)
    publish(path, bundle, fault=die)


class PortableProofTests(unittest.TestCase):
    def setUp(self):
        f = fixtures.ColdEndTests('test_real_end_death_is_unknown_then_completed_is_untrusted')
        f.setUp(); self.addCleanup(f.doCleanups); self.f = f
        end_phase(**f.kw)
        parent = f.f
        self.args = dict(root=parent.root, git_dir=parent.git, task=parent.task, gate_id=parent.gate,
                         run_id=parent.run, sequence=1, begin_id=parent.begin, end_id='exec:test:end:0001',
                         message=parent.f.message, baseline_digest=f.prepared['baseline_digest'])

    def test_real_gate_lineage_export_is_offline_replayable(self):
        bundle = collect(**self.args)
        self.assertEqual(validate(bundle), 'untrusted_consistent')
        path = self.f.f.root / 'portable-proof.json'
        digest = publish(path, bundle)
        loaded = json.loads(path.read_bytes())
        self.assertEqual(validate(loaded, expected_digest=digest), 'untrusted_consistent')
        self.assertNotIn('authorizes_commit', loaded)

    def test_tampered_gate_and_end_evidence_rejected(self):
        import copy
        bundle = collect(**self.args)
        invalid = copy.deepcopy(bundle)
        invalid['gate_receipt']['stdout'] = 'fabricated'
        with self.assertRaises(ValueError): validate(invalid)
        invalid = copy.deepcopy(bundle)
        invalid['gate_receipt']['exit_code'] = False
        with self.assertRaises(ValueError): validate(invalid)
        invalid = copy.deepcopy(bundle)
        invalid['end_intent']['end_id'] = 'exec:test:end:9999'
        with self.assertRaises(ValueError): validate(invalid)
        invalid = copy.deepcopy(bundle)
        invalid['end_result']['data']['sequence'] = True
        with self.assertRaises(ValueError): validate(invalid)

    def test_publish_crash_never_yields_partial_final_file(self):
        bundle = collect(**self.args)
        ctx = multiprocessing.get_context('fork')
        for point in ('temp_fsync', 'published'):
            path = self.f.f.root / ('portable-' + point + '.json')
            process = ctx.Process(target=killed_publish, args=(path, bundle, point))
            process.start(); process.join(30); self.assertEqual(process.exitcode, 47)
            if point == 'temp_fsync': self.assertFalse(path.exists())
            else: self.assertEqual(validate(json.loads(path.read_bytes())), 'untrusted_consistent')

    def test_no_overwrite_and_changed_source_rejected(self):
        bundle = collect(**self.args)
        path = self.f.f.root / 'fixed.json'; path.write_bytes(b'original')
        with self.assertRaises(FileExistsError): publish(path, bundle)
        self.assertEqual(path.read_bytes(), b'original')
        evidence = self.f.f.root / '.dev-flow/architecture.md'
        evidence.write_text('drift')
        with self.assertRaises(ValueError): collect(**self.args)

    def test_output_directory_replacement_never_writes_to_redirected_location(self):
        bundle = collect(**self.args)
        root = self.f.f.root
        directory = root / 'output'; directory.mkdir()
        other = root / 'other'; other.mkdir()
        def swap(stage):
            if stage == 'temp_fsync':
                directory.rename(root / 'moved-output')
                directory.symlink_to(other, target_is_directory=True)
        with self.assertRaises((ValueError, OSError)):
            publish(directory / 'proof.json', bundle, fault=swap)
        self.assertFalse((other / 'proof.json').exists())
        self.assertFalse((root / 'moved-output' / 'proof.json').exists())

    def test_clean_filter_never_runs_on_collect(self):
        import subprocess
        parent = self.f.f
        marker = parent.root / 'side-effect-marker'
        architecture = parent.root / '.dev-flow/architecture.md'
        architecture.write_bytes(architecture.read_bytes() + b'\nchanged-for-filter\n')
        attrs = parent.git / 'info' / 'attributes'
        attrs.parent.mkdir(exist_ok=True)
        attrs.write_text('.dev-flow/architecture.md filter=reviewprobe\n')
        run_git(parent.root,'config','filter.reviewprobe.clean',
                        "sh -c 'printf invoked > " + str(marker) + "; cat'",check=True)
        try: collect(**self.args)
        except (ValueError, OSError): pass
        self.assertFalse(marker.exists(), 'collect must not execute clean filters')

    def test_rejects_malformed_snapshot_even_if_digest_recomputed(self):
        import copy, hashlib
        from xlfoundry_gate_baseline_store import _canonical
        from xlfoundry_gate_end_intent_v3 import _encode
        bundle = copy.deepcopy(collect(**self.args))
        snap = bundle['baseline']['inputs']['snapshot']
        snap['entries'].append({'invalid': True})
        snap['digest'] = hashlib.sha256(_canonical({k:v for k,v in snap.items() if k != 'digest'})).hexdigest()
        bundle['baseline_digest'] = hashlib.sha256(_encode(bundle['baseline'])).hexdigest()
        for key in ('gate_intent','gate_receipt'): bundle[key]['snapshot_digest'] = snap['digest']
        bundle['end_intent']['gate_receipt_sha256'] = hashlib.sha256(_encode(bundle['gate_receipt'])).hexdigest()
        with self.assertRaises(ValueError): validate(bundle)

    def test_parent_fd_closed_when_initial_identity_check_fails(self):
        import xlfoundry_gate_portable_proof as proof
        bundle = collect(**self.args)
        output = self.f.f.root / 'fd-output'; output.mkdir()
        original_open, original_stat = os.open, os.stat
        descriptors = []
        def recording_open(*args, **kwargs):
            fd = original_open(*args, **kwargs)
            if args[0] == output: descriptors.append(fd)
            return fd
        def failing_stat(path, *args, **kwargs):
            if path == output: raise OSError('injected parent stat failure')
            return original_stat(path, *args, **kwargs)
        with patch.object(proof.os, 'open', side_effect=recording_open), patch.object(proof.os, 'stat', side_effect=failing_stat):
            with self.assertRaises(OSError): publish(output / 'proof.json', bundle)
        self.assertTrue(descriptors)
        for fd in descriptors:
            with self.assertRaises(OSError): os.fstat(fd)

    def test_collect_never_runs_fsmonitor_hook(self):
        import subprocess
        parent = self.f.f
        marker = parent.root / 'fsmonitor-marker'
        hook = parent.root / 'fsmonitor-hook.sh'
        hook.write_text('#!/bin/sh\necho ran >> "' + str(marker) + '"\nprintf "\\000"\n')
        hook.chmod(0o755)
        run_git(parent.root,'config','core.fsmonitor',str(hook),check=True)
        try: collect(**self.args)
        except (ValueError, OSError): pass
        self.assertFalse(marker.exists(), 'collect must not execute fsmonitor')

    def test_parent_fd_closed_when_initial_fstat_fails(self):
        import xlfoundry_gate_portable_proof as proof
        bundle = collect(**self.args)
        output = self.f.f.root / 'fd-fstat-output'; output.mkdir()
        original_open, original_fstat = os.open, os.fstat
        descriptors = []
        def recording_open(*args, **kwargs):
            fd = original_open(*args, **kwargs)
            if args[0] == output: descriptors.append(fd)
            return fd
        def failing_fstat(fd, *args, **kwargs):
            if fd in descriptors: raise OSError('injected parent fstat failure')
            return original_fstat(fd, *args, **kwargs)
        with patch.object(proof.os, 'open', side_effect=recording_open), patch.object(proof.os, 'fstat', side_effect=failing_fstat):
            with self.assertRaises(OSError): publish(output / 'proof.json', bundle)
        self.assertTrue(descriptors)
        for fd in descriptors:
            with self.assertRaises(OSError): original_fstat(fd)

    def test_collect_never_lazy_fetches_missing_object(self):
        import subprocess, tempfile
        from xlfoundry_gate_source_capture import capture_sources
        parent = self.f.f
        sources = capture_sources(parent.root, parent.task.rsplit('-', 1)[0], parent.task)['sources']
        def git(*args):
            return run_git(parent.root,*args,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE).stdout
        with tempfile.TemporaryDirectory(prefix='portable-fake-remote-') as tmp:
            remote = Path(tmp); hook = remote / 'remote.sh'; marker = remote / 'marker'
            hook.write_text('#!/bin/sh\necho ran >> "' + str(marker) + '"\nexit 1\n'); hook.chmod(0o755)
            chosen = None
            for path in (sources['evidence'], sources['ledger']):
                fields = git('ls-files','--stage','--',path).decode().split()
                if len(fields) >= 3:
                    oid = fields[1]; blob = parent.git / 'objects' / oid[:2] / oid[2:]
                    if blob.exists(): chosen = blob; break
            self.assertIsNotNone(chosen, 'fixture requires loose blob')
            git('config','extensions.partialclone','origin')
            git('config','remote.origin.promisor','true')
            git('config','remote.origin.partialclonefilter','blob:none')
            git('config','remote.origin.url','ext::'+str(hook))
            git('config','protocol.ext.allow','always')
            chosen.unlink()
            try: collect(**self.args)
            except (ValueError, OSError, subprocess.CalledProcessError): pass
            self.assertFalse(marker.exists(), 'collect must not invoke lazy-fetch helper')

    def test_parent_fd_closed_if_token_generation_fails(self):
        import xlfoundry_gate_portable_proof as proof
        bundle = collect(**self.args)
        output = self.f.f.root / 'fd-token-output'; output.mkdir()
        original_open, original_fstat = os.open, os.fstat
        descriptors = []
        def recording_open(*args, **kwargs):
            fd = original_open(*args, **kwargs)
            if args[0] == output: descriptors.append(fd)
            return fd
        with patch.object(proof.os, 'open', side_effect=recording_open), patch.object(proof.secrets, 'token_hex', side_effect=OSError('injected randomness failure')):
            with self.assertRaises(OSError): publish(output / 'proof.json', bundle)
        self.assertTrue(descriptors)
        for fd in descriptors:
            with self.assertRaises(OSError): original_fstat(fd)

    def test_rejects_malformed_runtime_even_with_recomputed_digest(self):
        import copy, hashlib
        from xlfoundry_gate_end_intent_v3 import _encode
        original = collect(**self.args)
        bad_values = [
            ('identity', [{}, None, False, 'x', [], {'bad':True}]),
            ('identity', [1,2,True,4,5,6]),
            ('identity', [1,2,0o040755,4,5,6]),
            ('links', [{'malformed':True}]),
            ('links', [{'path':'/tmp/link','target':'target','identity':[1,2,0o120777,6,False,6]}]),
            ('links', [{'path':'/tmp/link','target':'bad\x00target','identity':[1,2,0o120777,10,5,6]}]),
            ('resolved_path', '/tmp/../escape'),
        ]
        for key, value in bad_values:
            bundle = copy.deepcopy(original)
            bundle['baseline']['runtime']['wrapper'][key] = value
            bundle['baseline_digest'] = hashlib.sha256(_encode(bundle['baseline'])).hexdigest()
            with self.subTest(key=key,value=value), self.assertRaises(ValueError): validate(bundle)
        for changed in (
            {'logical_path':'/tmp/a','resolved_path':'/tmp/a','links':[{'path':'/tmp/a','target':'a','identity':[1,2,0o120777,1,5,6]}]},
            {'logical_path':'/tmp/a','resolved_path':'/tmp','links':[{'path':'/tmp/a','target':'.','identity':[1,2,0o120777,1,5,6]}]},
            {'resolved_path':'/tmp/unrelated-file','links':[]},
            {'links':[{'path':'/tmp/unrelated-link','target':'x','identity':[1,2,0o120777,1,1,1]}]},
        ):
            bundle = copy.deepcopy(original)
            bundle['baseline']['runtime']['wrapper'].update(changed)
            bundle['baseline_digest'] = hashlib.sha256(_encode(bundle['baseline'])).hexdigest()
            with self.subTest(changed=changed), self.assertRaises(ValueError): validate(bundle)

if __name__ == '__main__': unittest.main()
