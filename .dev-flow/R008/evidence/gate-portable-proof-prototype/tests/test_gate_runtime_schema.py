"""Runtime metadata schema: structural validation only, no authenticity claim."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'tests')]
from test_gate_baseline_store import example
from xlfoundry_gate_baseline_store import _validate

class RuntimeSchemaTests(unittest.TestCase):
    def check(self, runtime):
        inputs, ledger, _, task, run, begin, gate = example()
        _validate(inputs, ledger, runtime, task, run, begin, gate)
    def test_valid_realistic_regular_and_symlink(self):
        _, _, runtime, *_ = example()
        runtime['wrapper'].update(logical_path='/tmp/link', resolved_path='/tmp/target', links=[{'path':'/tmp/link','target':'target', 'identity':[1,2,0o120777,6,5,6]}])
        self.check(runtime)
    def test_real_absolute_symlink_chain_may_visit_same_link_twice(self):
        from xlfoundry_gate_timing_runtime import capture_runtime
        with tempfile.TemporaryDirectory(prefix='runtime-repeat-', dir='/private/tmp') as temporary:
            base = Path(temporary); actual = base / 'real'; actual.mkdir()
            for directory in ('scripts', 'rules', 'shared'): (actual / directory).mkdir()
            for name in ('wrapper.sh', 'runtime.py', 'system.json'): (actual / 'shared' / name).write_text(name)
            alias = base / 'alias'; alias.symlink_to(actual, target_is_directory=True)
            (actual / 'scripts/xlfoundry-stage-timing.sh').symlink_to(alias / 'shared/wrapper.sh')
            (actual / 'scripts/xlfoundry-timing.py').symlink_to(alias / 'shared/runtime.py')
            (actual / 'rules/xlfoundry-system.json').symlink_to(alias / 'shared/system.json')
            runtime = capture_runtime(alias)
            self.assertEqual(sum(x['path'] == str(alias) for x in runtime['wrapper']['links']), 2)
            self.check(runtime)
    def test_paths_and_links_must_form_one_ordered_chain(self):
        _, _, original, *_ = example()
        for mutation in (
            {'resolved_path':'/tmp/unrelated-file','links':[]},
            {'links':[{'path':'/tmp/unrelated-link','target':'x','identity':[1,2,0o120777,1,1,1]}]},
        ):
            runtime=copy.deepcopy(original); runtime['wrapper'].update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError): self.check(runtime)
    def test_known_symlink_must_not_be_omitted_when_revisited(self):
        _, _, original, *_ = example()
        cases = [
            {'logical_path':'/tmp/a', 'resolved_path':'/tmp/a', 'links':[{'path':'/tmp/a','target':'a','identity':[1,2,0o120777,1,5,6]}]},
            {'logical_path':'/tmp/a', 'resolved_path':'/tmp/a', 'links':[{'path':'/tmp/a','target':'b','identity':[1,2,0o120777,1,5,6]}, {'path':'/tmp/b','target':'a','identity':[1,3,0o120777,1,5,6]}]},
        ]
        for changed in cases:
            runtime = copy.deepcopy(original); runtime['wrapper'].update(changed)
            with self.subTest(changed=changed), self.assertRaises(ValueError): self.check(runtime)
    def test_known_directory_cannot_be_runtime_file_leaf(self):
        _, _, original, *_ = example()
        cases = [
            {'logical_path':'/tmp/a', 'resolved_path':'/tmp', 'links':[{'path':'/tmp/a','target':'.','identity':[1,2,0o120777,1,5,6]}]},
            {'logical_path':'/tmp/dir/a', 'resolved_path':'/tmp', 'links':[{'path':'/tmp/dir/a','target':'..','identity':[1,2,0o120777,2,5,6]}]},
            {'logical_path':'/tmp/a', 'resolved_path':'/tmp', 'links':[{'path':'/tmp/a','target':'/tmp','identity':[1,2,0o120777,4,5,6]}]},
        ]
        for changed in cases:
            runtime = copy.deepcopy(original); runtime['wrapper'].update(changed)
            with self.subTest(changed=changed), self.assertRaises(ValueError): self.check(runtime)
    def test_directory_link_with_remaining_file_path_is_valid(self):
        _, _, runtime, *_ = example()
        runtime['wrapper'].update(logical_path='/tmp/a/wrapper', resolved_path='/tmp/wrapper',
            links=[{'path':'/tmp/a','target':'.','identity':[1,2,0o120777,1,5,6]}])
        self.check(runtime)
    def test_invalid_file_metadata_is_rejected(self):
        _, _, original, *_ = example()
        cases = [
            ('identity', [1,2,True,4,5,6]), ('identity', [1,2,0o100644,-1,5,6]),
            ('identity', [1,2,0o040755,4,5,6]), ('identity', [1,2,0o100644,4,5]),
            ('identity', [1,2,0o100644,4,2**100,6]), ('identity', [{},None,False,'x',[],{}]),
            ('mode', True), ('mode', 0o755), ('logical_path', '/tmp/evil\x00file'), ('logical_path', '/../../etc/passwd'),
            ('resolved_path', '/tmp/../escape'), ('resolved_path', 'relative'),
            ('resolved_path', '/' + 'x'*4096),
        ]
        for key,value in cases:
            runtime = copy.deepcopy(original); runtime['wrapper'][key] = value
            with self.subTest(key=key,value=value), self.assertRaises(ValueError): self.check(runtime)
    def test_invalid_links_are_rejected(self):
        _, _, original, *_ = example()
        link = {'path':'/tmp/link','target':'target', 'identity':[1,2,0o120777,6,5,6]}
        cases = [
            [{'malformed':True}], [dict(link, identity=[1,2,0o120777,6,False,6])],
            [dict(link, identity=[1,2,0o100644,6,5,6])], [dict(link, identity=[1,2,0o120777,3,5,6])],
            [dict(link, path='/tmp/../escape')], [dict(link, target='bad\x00target')],
            [dict(link, target='')], [link,link], [link]*41,
        ]
        for links in cases:
            runtime=copy.deepcopy(original); runtime['wrapper']['links']=links
            with self.subTest(links=links), self.assertRaises(ValueError): self.check(runtime)

if __name__ == '__main__': unittest.main()
