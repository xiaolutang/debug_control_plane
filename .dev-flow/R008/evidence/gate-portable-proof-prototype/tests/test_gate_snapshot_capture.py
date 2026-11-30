import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'tests'))
import test_task_source_resolver as fixtures
from xlfoundry_gate_snapshot_capture import capture_snapshot, capture_gate_inputs


sys.path.insert(0, str(Path(__file__).resolve().parent))
from fixture_git import run_git
class SnapshotCaptureTests(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.ResolveTests('test_ui_paths_and_source_cardinality')
        fixture.setUp(); self.addCleanup(fixture.doCleanups)
        self.root, self.task = fixture.root, fixture.task
        (self.root / 'rules/xlfoundry-system.json').write_text('{"system_version":"5.15.0"}')
        (self.root / 'one.py').write_text('one')
        self.git('init', '-q'); self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'test'); self.git('add', '.'); self.git('commit', '-qm', 'base')
        self.message = 'chore: R008-BF099 example xlfoundry:v5.15.0'

    def git(self, *args):
        run_git(self.root, *args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_full_observation_changes_on_staged_or_source_change(self):
        before = capture_snapshot(self.root, 'R008', self.task, self.message)
        (self.root / 'one.py').write_text('staged'); self.git('add', 'one.py')
        after = capture_snapshot(self.root, 'R008', self.task, self.message)
        self.assertNotEqual(before['digest'], after['digest'])
        self.assertIn('index_blob', [e['type'] for e in after['entries']])
        (self.root / 'reports/visual_inspection_report.md').write_text('changed')
        self.assertNotEqual(after['digest'], capture_snapshot(self.root, 'R008', self.task, self.message)['digest'])

    def test_intervening_mutation_and_wrong_message_are_rejected(self):
        with self.assertRaises(ValueError):
            capture_snapshot(self.root, 'R008', self.task, 'unrelated')
        def mutate(): (self.root / 'reports/visual_inspection_report.md').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'changed during capture'):
            capture_snapshot(self.root, 'R008', self.task, self.message, _between_reads=mutate)

    def test_unrelated_staged_path_is_rejected(self):
        (self.root / 'unrelated').write_text('outside allowlist')
        self.git('add', 'unrelated')
        with self.assertRaisesRegex(ValueError, 'outside allowlist'):
            capture_snapshot(self.root, 'R008', self.task, self.message)

    def test_untracked_baseline_records_files_and_detects_change(self):
        path = self.root / 'untracked-note'; path.write_text('first')
        result = capture_gate_inputs(self.root, 'R008', self.task, self.message)
        self.assertEqual([entry['path'] for entry in result['preexisting_untracked']], ['untracked-note'])
        def mutate(): path.write_text('changed')
        with self.assertRaisesRegex(ValueError, 'untracked baseline changed'):
            capture_gate_inputs(self.root, 'R008', self.task, self.message, _between_reads=mutate)
