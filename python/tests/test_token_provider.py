"""Audit the historical token path under an isolated home, present and absent."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("existing", [True, False])
def test_no_token_file_access_in_hub_or_explicit_http(tmp_path, existing):
    path = tmp_path / ".debug-control-plane" / "tokens.json"
    path.parent.mkdir()
    if existing:
        path.write_text("historical token canary")
    program = """
import os, sys
from pathlib import Path
path = Path.home() / ".debug-control-plane" / "tokens.json"
access = []
def audit(event, args):
    if event in {"open", "os.remove", "os.rename", "os.chmod", "os.link", "os.truncate"}:
        if any(isinstance(x, (str, bytes)) and os.path.abspath(os.fsdecode(x)) == str(path)
               for x in args):
            access.append(event)
sys.addaudithook(audit)
from importlib.util import find_spec
from debug_control_plane.mcp_plane import BridgeClient, create_hub, create_hub_session
from debug_control_plane.device_discovery.device_pool import ResolveResult
import httpx
class Pool:
    def resolve_ip(self, ident):
        return ResolveResult(host='127.0.0.1', is_stale=False, found=True)
def reply(req):
    assert req.url.path == '/state' and 'authorization' not in req.headers
    return httpx.Response(200, json={'ok': True})
hub = create_hub()
session = create_hub_session(hub)
with httpx.Client(transport=httpx.MockTransport(reply)) as transport:
    assert BridgeClient(Pool(), client=transport).read('a', ['state']) == {'ok': True}
assert find_spec('debug_control_plane.mcp_plane.token_provider') is None
assert not access, access
"""
    subprocess.run([sys.executable, "-c", program], env=dict(os.environ, HOME=str(tmp_path)),
                   cwd=Path(__file__).resolve().parents[1], check=True, timeout=15)
    if existing:
        assert path.read_text() == "historical token canary"
    else:
        assert not path.exists()
