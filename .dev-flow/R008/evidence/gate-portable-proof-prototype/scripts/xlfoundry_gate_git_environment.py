"""Conservative Git environment for isolated, disposable evidence fixtures only.

This does not attest source identity, prevent non-Git side effects, or authorize
any command against a real workspace.
"""
import os


def isolated_env():
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith('GIT_') and key != 'XLF_PROJECT_ROOT'}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM='1',
               GIT_TEMPLATE_DIR='', GIT_NO_LAZY_FETCH='1', GIT_NO_REPLACE_OBJECTS='1', GIT_OPTIONAL_LOCKS='0')
    return env
