"""Git commands for disposable test repositories; never use as a production tool."""
import os
from pathlib import Path
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from xlfoundry_gate_git_environment import isolated_env


def run_git(root, *args, **kwargs):
    if 'env' in kwargs:
        raise ValueError('fixture Git environment cannot be overridden')
    argv = ['git', '--no-lazy-fetch', '-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=' + os.devnull,
            '-c', 'core.attributesfile=' + os.devnull, '-c', 'init.templateDir=', '-C', str(root), *args]
    return subprocess.run(argv, env=isolated_env(), **kwargs)
