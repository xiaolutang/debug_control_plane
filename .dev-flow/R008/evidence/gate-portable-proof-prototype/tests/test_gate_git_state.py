import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from xlfoundry_gate_git_state import capture_git_state
import xlfoundry_gate_git_state as git_state


sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_git import run_git
class GitStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.git('init', '-q'); self.git('config', 'user.email', 'test@example.invalid'); self.git('config', 'user.name', 'Test')
        for name in ('same', 'modified', 'deleted'):
            (self.root / name).write_text('head-' + name)
        self.git('add', '.'); self.git('commit', '-qm', 'base')

    def git(self, *args):
        return run_git(self.root, *args, check=True, stdout=subprocess.PIPE).stdout

    def test_real_states(self):
        (self.root / 'modified').write_text('changed'); (self.root / 'added').write_text('new')
        self.git('add', 'modified', 'added'); self.git('rm', '-q', 'deleted')
        for pair, expected in [(('same', 'modified'), ('unchanged', 'modified')),
                               (('added', 'deleted'), ('added', 'deleted')),
                               (('same', 'absent'), ('unchanged', 'absent'))]:
            result = capture_git_state(self.root, set(pair))
            self.assertEqual([result['paths'][p]['state'] for p in pair], list(expected))
            self.assertTrue(result['head_oid']); self.assertTrue(result['head_ref'].startswith('refs/heads/'))

    def test_index_or_head_drift_is_rejected(self):
        def mutate():
            (self.root / 'same').write_text('race'); self.git('add', 'same')
        with self.assertRaises(ValueError): capture_git_state(self.root, {'same', 'modified'}, _between_reads=mutate)
        def commit():
            (self.root / 'new').write_text('commit'); self.git('add', 'new'); self.git('commit', '-qm', 'race')
        with self.assertRaises(ValueError): capture_git_state(self.root, {'same', 'modified'}, _between_reads=commit)

    def test_unmerged_rejected(self):
        oid = self.git('rev-parse', 'HEAD:same').decode().strip()
        self.git('update-index', '--force-remove', 'same')
        run_git(self.root, 'update-index', '--index-info', input=f'100644 {oid} 1\tsame\n100644 {oid} 2\tsame\n'.encode(), check=True)
        with self.assertRaises(ValueError): capture_git_state(self.root, {'same', 'modified'})

    def test_unsafe_paths_rejected(self):
        for paths in ({'../escape', 'same'}, {'same'}, {'same', '/absolute'}):
            with self.assertRaises(ValueError): capture_git_state(self.root, paths)

    def test_symlink_mode_rejected_and_detached_head_recorded(self):
        self.git('checkout', '--detach', '-q')
        self.assertIsNone(capture_git_state(self.root, {'same', 'modified'})['head_ref'])
        (self.root / 'link').symlink_to('same'); self.git('add', 'link')
        with self.assertRaises(ValueError): capture_git_state(self.root, {'same', 'link'})

    def test_oversize_blob_rejected_before_content_read(self):
        original = subprocess.run
        def guarded(argv, **kwargs):
            if 'cat-file' in argv and 'blob' in argv:
                self.fail('oversized blob content was read')
            return original(argv, **kwargs)
        with patch.object(git_state, 'MAX_BLOB_BYTES', 1), patch.object(git_state.subprocess, 'run', side_effect=guarded):
            with self.assertRaises(ValueError): capture_git_state(self.root, {'same', 'modified'})
