import os
import base64
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from baseline import BaselineError, capture, same


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'repo'
        self.root.mkdir()
        git(self.root, 'init', '-q')
        git(self.root, 'config', 'user.email', 'test@example.invalid')
        git(self.root, 'config', 'user.name', 'Test')
        (self.root / 'f').write_text('base\n')
        git(self.root, 'add', 'f')
        git(self.root, 'commit', '-qm', 'baseline')
    def tearDown(self):
        self.tmp.cleanup()
    def test_partially_staged_preserved_and_stale_detected(self):
        (self.root / 'f').write_text('staged\n')
        git(self.root, 'add', 'f')
        (self.root / 'f').write_text('unstaged\n')
        (self.root / 'untracked').write_text('new\n')
        before_index = (self.root / '.git/index').read_bytes()
        snap = capture(self.root)
        self.assertEqual(before_index, (self.root / '.git/index').read_bytes())
        self.assertTrue(same(self.root, snap))
        (self.root / 'f').write_text('changed\n')
        self.assertFalse(same(self.root, snap))
        self.assertEqual(before_index, (self.root / '.git/index').read_bytes())
    def test_detect_index_change_even_if_worktree_unchanged(self):
        (self.root / 'f').write_text('updated\n')
        snap = capture(self.root)
        git(self.root, 'add', 'f')
        self.assertFalse(same(self.root, snap))
    def test_untracked_and_symlink_changes_are_detected(self):
        os.symlink('a', self.root / 'link')
        snap = capture(self.root)
        self.assertTrue(same(self.root, snap))
        (self.root / 'link').unlink()
        os.symlink('b', self.root / 'link')
        self.assertFalse(same(self.root, snap))
    def test_linked_worktree_uses_actual_git_dir(self):
        worktree = Path(self.tmp.name) / 'worktree'
        git(self.root, 'worktree', 'add', '-q', '-b', 'other', str(worktree))
        (worktree / 'f').write_text('worktree change\n')
        snap = capture(worktree)
        self.assertNotEqual(str(worktree / '.git'), snap['git_dir'])
        self.assertTrue(same(worktree, snap))
        (worktree / 'f').write_text('different\n')
        self.assertFalse(same(worktree, snap))

    def test_assume_unchanged_is_rejected(self):
        git(self.root, 'update-index', '--assume-unchanged', 'f')
        (self.root / 'f').write_text('hidden\n')
        with self.assertRaises(BaselineError):
            capture(self.root)
    def test_no_clean_filter_execution(self):
        marker = self.root / 'marker'
        (self.root / '.gitattributes').write_text('f filter=trap\n')
        git(self.root, 'config', 'filter.trap.clean', 'touch ' + str(marker) + '; cat')
        git(self.root, 'add', '.gitattributes', 'f')
        if marker.exists(): marker.unlink()
        (self.root / 'f').write_text('changed\n')
        try:
            capture(self.root)
        except BaselineError:
            pass
        self.assertFalse(marker.exists(), 'capture executed a clean filter')

    def test_parent_symlink_swap_is_blocked(self):
        directory = self.root / 'd'
        directory.mkdir()
        (directory / 'child').write_text('tracked')
        git(self.root, 'add', 'd/child')
        outside = Path(self.tmp.name) / 'outside'
        outside.mkdir()
        (outside / 'child').write_text('external')
        original_open = os.open
        swapped = False
        def swap_during_open(path, flags, *args, **kwargs):
            nonlocal swapped
            if path == b'child' and kwargs.get('dir_fd') is not None and not swapped:
                swapped = True
                directory.rename(self.root / 'saved-d')
                os.symlink(outside, directory)
            return original_open(path, flags, *args, **kwargs)
        with patch('baseline.os.open', side_effect=swap_during_open):
            with self.assertRaises((BaselineError, OSError)):
                capture(self.root)
        self.assertTrue(swapped)

    def test_missing_parent_after_ancestor_replacement_is_blocked(self):
        parent = self.root / 'a'
        (parent / 'b').mkdir(parents=True)
        (parent / 'b' / 'file').write_text('tracked')
        git(self.root, 'add', 'a/b/file')
        (parent / 'b' / 'file').unlink()
        (parent / 'b').rmdir()
        original_stat = os.stat
        swapped = False
        def replace_before_missing(path, *args, **kwargs):
            nonlocal swapped
            if path == b'b' and kwargs.get('dir_fd') is not None and not swapped:
                swapped = True
                parent.rename(self.root / 'saved-a')
                (parent / 'b').mkdir(parents=True)
                (parent / 'b' / 'file').write_text('new')
                raise FileNotFoundError('injected missing parent')
            return original_stat(path, *args, **kwargs)
        with patch('baseline.os.stat', side_effect=replace_before_missing):
            with self.assertRaises((BaselineError, OSError)):
                capture(self.root)
        self.assertTrue(swapped)

    def test_large_worktree_file_is_hashed_without_base64_copy(self):
        (self.root / 'large').write_bytes(b'x' * (2 * 1024 * 1024))
        original = base64.b64encode
        sizes = []
        def record(value, *args, **kwargs):
            sizes.append(len(value))
            return original(value, *args, **kwargs)
        with patch('baseline.base64.b64encode', side_effect=record):
            capture(self.root)
        self.assertLess(max(sizes), 2 * 1024 * 1024)

if __name__ == '__main__':
    unittest.main()
