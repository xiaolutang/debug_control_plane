"""The test harness must not consume or execute ambient Git configuration."""
import os
from pathlib import Path
import tempfile
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import unittest
from unittest.mock import patch
from fixture_git import run_git, isolated_env

class FixtureIsolationTests(unittest.TestCase):
    def test_git_env_removes_untrusted_injection(self):
        with patch.dict(os.environ, {'GIT_CONFIG_COUNT':'1','GIT_CONFIG_KEY_0':'core.hooksPath',
                                     'GIT_CONFIG_VALUE_0':'/tmp/unsafe', 'GIT_DIR':'/tmp/not-a-repo',
                                     'GIT_EXEC_PATH':'/tmp/fake', 'GIT_CONFIG_PARAMETERS':'unsafe',
                                     'GIT_CONFIG_SYSTEM':'/tmp/hostile-system', 'GIT_TEMPLATE_DIR':'/tmp/hostile'}, clear=False):
            env = isolated_env()
        for key in ('GIT_CONFIG_COUNT','GIT_CONFIG_KEY_0','GIT_CONFIG_VALUE_0','GIT_DIR','GIT_EXEC_PATH','GIT_CONFIG_PARAMETERS','GIT_CONFIG_SYSTEM'):
            self.assertNotIn(key, env)
        self.assertEqual(env['GIT_CONFIG_GLOBAL'], os.devnull)
        self.assertEqual(env['GIT_CONFIG_NOSYSTEM'], '1')
        self.assertEqual(env['GIT_TEMPLATE_DIR'], '')
    def test_hostile_global_system_template_hooks_and_filters_never_run(self):
        with tempfile.TemporaryDirectory(prefix='fixture-git-isolation-') as temporary:
            root = Path(temporary); repo=root/'repo'; repo.mkdir()
            marker = root/'marker'; hookdir=root/'hooks'; hookdir.mkdir()
            hook=hookdir/'pre-commit'; hook.write_text('#!/bin/sh\necho hook >> "'+str(marker)+'"\n'); hook.chmod(0o755)
            monitor=root/'monitor'; monitor.write_text('#!/bin/sh\necho monitor >> "'+str(marker)+'"\nprintf "\\000"\n'); monitor.chmod(0o755)
            cleaner=root/'cleaner'; cleaner.write_text('#!/bin/sh\necho filter >> "'+str(marker)+'"\ncat\n'); cleaner.chmod(0o755)
            attrs=root/'attrs'; attrs.write_text('* filter=evil\n')
            template=root/'template'; (template/'hooks').mkdir(parents=True)
            (template/'hooks/pre-commit').write_text(hook.read_text()); (template/'hooks/pre-commit').chmod(0o755)
            config=root/'hostile.gitconfig'; config.write_text('[core]\n  hooksPath = '+str(hookdir)+'\n  fsmonitor = '+str(monitor)+'\n  attributesFile = '+str(attrs)+'\n[filter "evil"]\n  clean = '+str(cleaner)+'\n[init]\n  templateDir = '+str(template)+'\n')
            with patch.dict(os.environ, {'GIT_CONFIG_GLOBAL':str(config),'GIT_CONFIG_SYSTEM':str(config),'GIT_CONFIG_NOSYSTEM':'0',
                                         'GIT_TEMPLATE_DIR':str(template),'GIT_CONFIG_COUNT':'1','GIT_CONFIG_KEY_0':'core.hooksPath',
                                         'GIT_CONFIG_VALUE_0':str(hookdir)}, clear=False):
                run_git(repo,'init','-q',check=True)
                run_git(repo,'config','user.email','test@example.invalid',check=True)
                run_git(repo,'config','user.name','Test',check=True)
                (repo/'f').write_text('hello\n')
                run_git(repo,'add','f',check=True)
                run_git(repo,'commit','-qm','initial',check=True)
                run_git(repo,'ls-files','--stage',check=True)
            self.assertFalse(marker.exists())
            self.assertFalse((repo/'.git/hooks/pre-commit').exists())

    def test_full_portable_fixture_does_not_run_ambient_hooks(self):
        import test_gate_portable_proof as proof_tests
        from xlfoundry_gate_portable_proof import collect, validate
        with tempfile.TemporaryDirectory(prefix='fixture-full-isolation-') as temporary:
            root=Path(temporary); marker=root/'marker'; hookdir=root/'hooks'; hookdir.mkdir()
            hook=hookdir/'pre-commit'; hook.write_text('#!/bin/sh\necho hook >> "'+str(marker)+'"\n'); hook.chmod(0o755)
            monitor=root/'monitor'; monitor.write_text('#!/bin/sh\necho monitor >> "'+str(marker)+'"\nprintf "\\000"\n'); monitor.chmod(0o755)
            cleaner=root/'cleaner'; cleaner.write_text('#!/bin/sh\necho filter >> "'+str(marker)+'"\ncat\n'); cleaner.chmod(0o755)
            attrs=root/'attrs'; attrs.write_text('* filter=evil\n')
            template=root/'template'; (template/'hooks').mkdir(parents=True)
            (template/'hooks/pre-commit').write_text(hook.read_text()); (template/'hooks/pre-commit').chmod(0o755)
            config=root/'hostile.gitconfig'; config.write_text('[core]\n  hooksPath = '+str(hookdir)+'\n  fsmonitor = '+str(monitor)+'\n  attributesFile = '+str(attrs)+'\n[filter "evil"]\n  clean = '+str(cleaner)+'\n[init]\n  templateDir = '+str(template)+'\n')
            values={'GIT_CONFIG_GLOBAL':str(config),'GIT_CONFIG_SYSTEM':str(config),'GIT_CONFIG_NOSYSTEM':'0',
                    'GIT_TEMPLATE_DIR':str(template),'GIT_CONFIG_COUNT':'1','GIT_CONFIG_KEY_0':'core.hooksPath','GIT_CONFIG_VALUE_0':str(hookdir),
                    'GIT_CONFIG_PARAMETERS':'malformed-injection', 'GIT_DIR':str(root/'bad-git'),
                    'GIT_WORK_TREE':str(root/'bad-worktree'), 'GIT_INDEX_FILE':str(root/'bad-index'), 'GIT_EXEC_PATH':str(root/'bad-exec')}
            with patch.dict(os.environ, values, clear=False):
                case=proof_tests.PortableProofTests('test_real_gate_lineage_export_is_offline_replayable')
                try:
                    case.setUp()
                    self.assertEqual(validate(collect(**case.args)), 'untrusted_consistent')
                finally: case.doCleanups()
            self.assertFalse(marker.exists(), 'fixture or candidate read ambient Git hooks or filters')

if __name__ == '__main__': unittest.main()
