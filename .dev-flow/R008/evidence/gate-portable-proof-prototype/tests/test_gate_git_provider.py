import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import sys
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import xlfoundry_gate_git_provider as provider
from xlfoundry_gate_git_provider import tracked_snapshot, untracked_snapshot


sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_git import run_git
class GitProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Test')
        (self.root / 'tracked').write_bytes(b'base')
        self.git('add', 'tracked'); self.git('commit', '-qm', 'base')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        run_git(self.root, *args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_staged_and_unstaged_are_separate(self):
        p = self.root / 'tracked'; p.write_bytes(b'staged'); self.git('add', 'tracked'); p.write_bytes(b'worktree')
        found = tracked_snapshot(self.root)
        self.assertEqual([e['type'] for e in found], ['index_blob', 'worktree_blob'])
        self.assertEqual(found[0]['sha256'], hashlib.sha256(b'staged').hexdigest())
        self.assertEqual(found[1]['sha256'], hashlib.sha256(b'worktree').hexdigest())

    def test_staged_rename_includes_old_deletion_and_new_file(self):
        self.git('mv', 'tracked', 'renamed')
        entries = tracked_snapshot(self.root)
        index = {item['path']: item for item in entries if item['type'] == 'index_blob'}
        self.assertEqual(set(index), {'tracked', 'renamed'})
        self.assertEqual(index['tracked']['state'], 'deleted')
        self.assertEqual(index['renamed']['state'], 'present')

    def test_deleted_and_symlink(self):
        p = self.root / 'tracked'; p.unlink()
        found = tracked_snapshot(self.root)
        self.assertEqual((found[0]['state'], found[0]['git_mode']), ('deleted', '000000'))
        p.symlink_to('target')
        found = tracked_snapshot(self.root)
        self.assertEqual((found[0]['state'], found[0]['git_mode']), ('present', '120000'))
        self.assertEqual(found[0]['sha256'], hashlib.sha256(b'target').hexdigest())

    def test_staged_deletion(self):
        (self.root / 'tracked').unlink(); self.git('add', '-u')
        found = tracked_snapshot(self.root)
        self.assertEqual((found[0]['type'], found[0]['state'], found[0]['git_mode']), ('index_blob', 'deleted', '000000'))
    def test_untracked_exact_bytes_and_symlink(self):
        (self.root / 'untracked').write_bytes(b'data')
        (self.root / 'link').symlink_to('target')
        found = untracked_snapshot(self.root)
        self.assertEqual([e['path'] for e in found], ['link', 'untracked'])
        self.assertEqual(found[0]['kind'], 'symlink')
        self.assertEqual(found[1]['sha256'], hashlib.sha256(b'data').hexdigest())

    def test_replacement_with_symlink_between_stat_and_read_is_rejected(self):
        for tracked in (True, False):
            path = self.root / ('tracked' if tracked else 'untracked')
            path.write_bytes(b'changed')
            outside = self.root / 'outside'; outside.write_bytes(b'other data')
            original_lstat = Path.lstat; swapped = False
            def raced(target, *args, **kwargs):
                nonlocal swapped
                result = original_lstat(target, *args, **kwargs)
                if target == path and not swapped:
                    swapped = True; target.unlink(); target.symlink_to(outside)
                return result
            with self.subTest(tracked=tracked), patch.object(Path, 'lstat', raced):
                with self.assertRaises((OSError, ValueError)):
                    tracked_snapshot(self.root) if tracked else untracked_snapshot(self.root)
            path.unlink()
            outside.unlink()

    def test_mode_change_detected_when_git_core_filemode_is_disabled(self):
        self.git('config', 'core.filemode', 'false')
        path = self.root / 'tracked'; path.chmod(0o755)
        entries = tracked_snapshot(self.root)
        self.assertEqual([(e['path'], e['git_mode']) for e in entries], [('tracked', '100755')])

    def test_hidden_index_flags_are_rejected(self):
        for option in ('--assume-unchanged', '--skip-worktree'):
            with self.subTest(option=option):
                self.git('update-index', option, 'tracked')
                with self.assertRaises(ValueError): tracked_snapshot(self.root)
                self.git('update-index', '--no-assume-unchanged', '--no-skip-worktree', 'tracked')

    def test_parent_replaced_by_symlink_is_rejected_even_with_same_file_inode(self):
        parent = self.root / 'nested'; parent.mkdir(); path = parent / 'file'; path.write_text('base')
        self.git('add', 'nested/file'); self.git('commit', '-qm', 'nested')
        path.write_text('changed')
        moved = self.root / 'moved'; original_lstat = Path.lstat; swapped = False
        def raced(target, *args, **kwargs):
            nonlocal swapped
            result = original_lstat(target, *args, **kwargs)
            if target == path and not swapped:
                swapped = True; parent.rename(moved); parent.symlink_to(moved, target_is_directory=True)
            return result
        with patch.object(Path, 'lstat', raced):
            with self.assertRaises((OSError, ValueError)): tracked_snapshot(self.root)

    def test_deleted_nested_path_with_missing_parent(self):
        parent = self.root / 'nested'; parent.mkdir(); path = parent / 'file'; path.write_text('base')
        self.git('add', 'nested/file'); self.git('commit', '-qm', 'nested')
        path.unlink(); parent.rmdir()
        found = tracked_snapshot(self.root)
        self.assertEqual([(e['path'], e['state']) for e in found], [('nested/file', 'deleted')])

    def test_deleted_parent_replaced_during_observation_rejected(self):
        parent = self.root / 'nested'; parent.mkdir(); path = parent / 'file'; path.write_text('base')
        self.git('add', 'nested/file'); self.git('commit', '-qm', 'nested'); path.unlink()
        original = provider.os.stat; swapped = False
        def raced(name, *args, **kwargs):
            nonlocal swapped
            if name == 'file' and kwargs.get('dir_fd') is not None and not swapped:
                swapped = True; parent.rename(self.root / 'moved'); parent.mkdir()
            return original(name, *args, **kwargs)
        with patch.object(provider.os, 'stat', side_effect=raced):
            with self.assertRaises((OSError, ValueError)): tracked_snapshot(self.root)
        self.assertTrue(swapped)

    def test_staged_file_with_git_pathspec_metacharacters(self):
        path = self.root / 'literal[1]'; path.write_bytes(b'staged')
        run_git(self.root, '--literal-pathspecs', 'add', '--', path.name, check=True)
        entries = [e for e in tracked_snapshot(self.root) if e['path'] == path.name]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]['state'], 'present')
        self.assertEqual(entries[0]['sha256'], hashlib.sha256(b'staged').hexdigest())
