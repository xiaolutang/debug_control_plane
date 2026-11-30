import json
from pathlib import Path
import tempfile
import unittest
import hashlib

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from xlfoundry_task_source_resolver import parse_task, resolve_sources


SOURCE = Path(__file__).resolve().parents[1] / 'fixture_source/.dev-flow/R008/central-hub-basic-tasks.md'


class ParseTests(unittest.TestCase):
    def setUp(self): self.text = SOURCE.read_text(encoding='utf-8')

    def test_actual_direct_and_negotiated_tasks(self):
        direct = parse_task(self.text, 'R008', 'R008-BF018')
        self.assertEqual((direct['mode'], direct['domain'], direct['test_pairs']), ('mode2', 'backend', [('unit', 'backend')]))
        self.assertEqual(direct['files'], ['.dev-flow/architecture.md'])
        negotiated = parse_task(self.text, 'R008', 'R008-BF004')
        self.assertEqual((negotiated['mode'], negotiated['domain'], negotiated['test_pairs']), ('mode1', 'backend', [('unit', 'backend')]))
        self.assertEqual(len(negotiated['files']), 2)

    def test_actual_multiple_test_domains(self):
        task = parse_task(self.text, 'R008', 'R008-BF011')
        self.assertEqual(task['test_pairs'], [('unit', 'android'), ('unit', 'flutter')])

    def test_actual_r009_mode1(self):
        path = SOURCE.parents[1] / 'R009/dynamic-page-capabilities-tasks.md'
        task = parse_task(path.read_text(encoding='utf-8'), 'R009', 'R009-BF001')
        self.assertEqual(task['mode'], 'mode1')
        self.assertIn('PROTOCOL.md', task['files'])
        self.assertTrue(task['test_pairs'])

    def test_missing_fields_default_and_risk_upgrade(self):
        text = '## R008-BF099：Example\n- 文件: `one.py`\n- domain: integration\n- test_tasks:\n  - type: unit\n'
        task = parse_task(text, 'R008', 'R008-BF099')
        self.assertEqual((task['mode'], task['test_pairs']), ('mode1', [('unit', 'backend')]))
        text = text.replace('domain: integration', 'domain: backend\n- risk_tags: ["network"]')
        self.assertEqual(parse_task(text, 'R008', 'R008-BF099')['mode'], 'mode1')
        self.assertEqual(parse_task(text.replace('risk_tags:', 'riskTags:'), 'R008', 'R008-BF099')['mode'], 'mode1')
        with self.assertRaises(ValueError):
            parse_task(text.replace('- risk_tags:', '- riskTags: [network]\n- risk_tags:'), 'R008', 'R008-BF099')

    def test_duplicate_heading_fenced_example_and_duplicate_field(self):
        section = '## R008-BF099：Example\n- 文件: `one.py`\n- domain: backend\n- test_tasks: []\n'
        self.assertEqual(parse_task('```text\n' + section + '```\n' + section, 'R008', 'R008-BF099')['files'], ['one.py'])
        with self.assertRaises(ValueError): parse_task(section + section, 'R008', 'R008-BF099')
        with self.assertRaises(ValueError): parse_task(section.replace('- domain: backend', '- domain: backend\n- domain: ui'), 'R008', 'R008-BF099')

    def test_unsafe_malformed_and_duplicate_declarations_fail(self):
        base = '## R008-BF099：Example\n- 文件: `one.py`\n- domain: backend\n- test_tasks:\n  - type: unit\n    layer: unit\n    domain: backend\n'
        cases = [base.replace('`one.py`', '`../escape`'), base.replace('- domain: backend', '- domain: '),
                 base.replace('layer: unit', 'layer: ../oops'), base.replace('test_tasks:', 'test_tasks: broken'),
                 base + '  - type: unit\n    layer: unit\n    domain: backend\n',
                 base.replace('- domain: backend\n- test_tasks', '- domain: backend\n- mode: mystery\n- test_tasks')]
        for case in cases:
            with self.subTest(case=case), self.assertRaises(ValueError): parse_task(case, 'R008', 'R008-BF099')
        with self.assertRaises(ValueError): parse_task(base, 'R009', 'R008-BF099')

    def test_malformed_test_list_cannot_disappear_as_zero_logs(self):
        base = '## R008-BF099：Example\n- 文件: `one.py`\n- domain: backend\n- test_tasks:\n'
        for suffix in ('  type: unit\n', '    layer: unit\n', '  - broken: unit\n', ''):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                parse_task(base + suffix, 'R008', 'R008-BF099')

    def test_blocked_files_are_preserved_and_unsafe_values_rejected(self):
        text = '## R008-BF099：Example\n- 文件: `one.py`\n- domain: backend\n- blocked_files: ["one.py", "sub/two.py"]\n- test_tasks: []\n'
        self.assertEqual(parse_task(text, 'R008', 'R008-BF099')['blocked_files'], ['one.py', 'sub/two.py'])
        self.assertEqual(parse_task(text.replace('["one.py", "sub/two.py"]', '`one.py`'), 'R008', 'R008-BF099')['blocked_files'], ['one.py'])
        self.assertEqual(parse_task(text.replace('["one.py", "sub/two.py"]', '[one.py]'), 'R008', 'R008-BF099')['blocked_files'], ['one.py'])
        with self.assertRaises(ValueError): parse_task(text.replace('sub/two.py', '../outside'), 'R008', 'R008-BF099')


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root = Path(self.tmp.name)
        self.rcdir = self.root / '.dev-flow/R008'; self.rcdir.mkdir(parents=True)
        self.task = 'R008-BF099'
        self.taskfile = self.rcdir / 'feature-tasks.md'
        self.taskfile.write_text('## R008-BF099：Example\n- 文件: `one.py`\n- domain: ui\n- mode: direct\n- test_tasks:\n  - type: unit\n    layer: unit\n    domain: flutter\n')
        for name in (f'evidence/{self.task}.md', 'evidence/execute-checkpoint.md', 'evidence/stage-timing-ledger.json',
                     f'evidence/{self.task}-unit-flutter-test.log'):
            path = self.rcdir / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('ok')
        for name in ('scripts/xlfoundry-commit-gate.sh', 'rules/xlfoundry-system.json', 'reports/visual_inspection_report.md'):
            path = self.root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('ok')

    def test_ui_paths_and_source_cardinality(self):
        result = resolve_sources(self.root, 'R008', self.task)
        self.assertEqual(result['mode'], 'mode2')
        self.assertEqual(result['logs'], [f'.dev-flow/R008/evidence/{self.task}-unit-flutter-test.log'])
        self.assertEqual(result['overrides'], [f'.dev-flow/R008/test-overrides/{self.task}/unit-flutter.sh'])
        self.assertEqual(result['visual'], 'reports/visual_inspection_report.md')
        self.assertIsNone(result['contract'])
        self.assertIn('one.py', result['allowlist'])
        self.assertNotIn(result['logs'][0], result['allowlist'])

    def test_blocked_allowlist_is_rejected(self):
        self.taskfile.write_text(self.taskfile.read_text().replace('- domain: ui', '- blocked_files: [one.py]\n- domain: ui'))
        with self.assertRaises(ValueError): resolve_sources(self.root, 'R008', self.task)

    def test_declared_formal_log_cannot_enter_allowlist(self):
        log = f'.dev-flow/R008/evidence/{self.task}-unit-flutter-test.log'
        self.taskfile.write_text(self.taskfile.read_text().replace('`one.py`', f'`{log}`'))
        with self.assertRaisesRegex(ValueError, 'formal log in allowlist'):
            resolve_sources(self.root, 'R008', self.task)

    def test_missing_extra_ambiguous_symlink_sources_fail(self):
        log = self.rcdir / f'evidence/{self.task}-unit-flutter-test.log'
        log.unlink()
        with self.assertRaises(ValueError): resolve_sources(self.root, 'R008', self.task)
        log.symlink_to(self.root / 'rules/xlfoundry-system.json')
        with self.assertRaises(ValueError): resolve_sources(self.root, 'R008', self.task)
        log.unlink(); log.write_text('ok')
        extra = self.rcdir / f'evidence/{self.task}-unit-backend-test.log'; extra.write_text('extra')
        with self.assertRaises(ValueError): resolve_sources(self.root, 'R008', self.task)
        extra.unlink()
        extra = self.rcdir / f'evidence/{self.task}-extra-test.log'; extra.write_text('extra')
        with self.assertRaises(ValueError): resolve_sources(self.root, 'R008', self.task)
        extra.unlink()
        (self.rcdir / 'other-tasks.md').write_text(self.taskfile.read_text())
        with self.assertRaises(ValueError): resolve_sources(self.root, 'R008', self.task)

    def test_negotiated_requires_contract_and_first_visual_candidate(self):
        self.taskfile.write_text(self.taskfile.read_text().replace('- mode: direct', '- mode: negotiated'))
        with self.assertRaises(ValueError): resolve_sources(self.root, 'R008', self.task)
        contract = self.rcdir / f'contracts/{self.task}.md'; contract.parent.mkdir(); contract.write_text('ok')
        backup = self.root / 'ai_artifacts/reports/visual_inspection_report.md'; backup.parent.mkdir(parents=True); backup.write_text('ok')
        self.assertEqual(resolve_sources(self.root, 'R008', self.task)['visual'], 'reports/visual_inspection_report.md')
        (self.root / 'reports/visual_inspection_report.md').unlink()
        self.assertEqual(resolve_sources(self.root, 'R008', self.task)['visual'], 'ai_artifacts/reports/visual_inspection_report.md')



if __name__ == '__main__': unittest.main()
