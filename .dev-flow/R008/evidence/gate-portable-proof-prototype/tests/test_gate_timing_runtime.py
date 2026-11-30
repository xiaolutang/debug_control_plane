import os
import json
import shutil
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from xlfoundry_gate_timing_runtime import capture_runtime


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.base = Path(self.tmp.name)
        self.root = self.base / 'project'; self.root.mkdir(); (self.root / 'scripts').mkdir(); (self.root / 'rules').mkdir()
        self.external = self.base / 'external'; self.external.mkdir()
        for name in ('wrapper', 'python', 'rule'): (self.external / name).write_text(name)
        (self.root / 'scripts/xlfoundry-stage-timing.sh').symlink_to(self.external / 'wrapper')
        (self.root / 'scripts/xlfoundry-timing.py').symlink_to('../../external/link')
        (self.external / 'link').symlink_to('python')
        (self.root / 'rules/xlfoundry-system.json').symlink_to('../../external/rule')

    def test_absolute_relative_and_multihop(self):
        result = capture_runtime(self.root)
        self.assertGreaterEqual(len(result['python']['links']), 2)
        self.assertEqual(result['python']['resolved_path'], str((self.external / 'python').resolve()))
        self.assertEqual(len(result['wrapper']['sha256']), 64)

    def test_missing_loop_and_drift_rejected(self):
        with self.assertRaises(ValueError): capture_runtime(self.root, _between_reads=lambda: (self.external / 'python').write_text('changed'))
        (self.external / 'link').unlink(); (self.external / 'link').symlink_to('link')
        with self.assertRaises(ValueError): capture_runtime(self.root)
        (self.external / 'link').unlink()
        with self.assertRaises((OSError, ValueError)): capture_runtime(self.root)

    def test_parent_symlink_is_recorded(self):
        (self.root / 'scripts/xlfoundry-timing.py').unlink(); (self.root / 'scripts').rename(self.root / 'original-scripts')
        (self.root / 'scripts').symlink_to('original-scripts')
        (self.root / 'original-scripts/xlfoundry-timing.py').symlink_to('../../external/python')
        result = capture_runtime(self.root)
        self.assertTrue(any(Path(x['path']).name == 'scripts' and x['target'] == 'original-scripts' for x in result['python']['links']))

    def test_real_wrapper_system_rule_under_linked_scripts_parent(self):
        shutil.rmtree(self.root / 'scripts')
        target = self.base / 'runtime'; (target / 'scripts').mkdir(parents=True); (target / 'rules').mkdir()
        wrapper = Path(__file__).resolve().parents[1] / 'scripts/xlfoundry-stage-timing.sh'
        shutil.copyfile(wrapper, target / 'scripts/xlfoundry-stage-timing.sh')
        (target / 'scripts/xlfoundry-timing.py').write_text('import sys\np=sys.argv[sys.argv.index("--system-version-file")+1]\nprint(open(p).read())\n')
        (target / 'rules/xlfoundry-system.json').write_text('actual-rule')
        (self.root / 'rules/xlfoundry-system.json').unlink(); (self.root / 'rules/xlfoundry-system.json').write_text('wrong-rule')
        (self.root / 'scripts').symlink_to(target / 'scripts')
        result = subprocess.check_output(['bash', str(self.root / 'scripts/xlfoundry-stage-timing.sh')], cwd=self.root, text=True)
        self.assertEqual(result.strip(), 'actual-rule')
        observed = capture_runtime(self.root)
        self.assertEqual(observed['system_rule']['resolved_path'], str((target / 'rules/xlfoundry-system.json').resolve()))
