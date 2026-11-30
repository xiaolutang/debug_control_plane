#!/usr/bin/env bash
set -eu

runner="$(cd "$(dirname "$0")/.." && pwd)/scripts/run-tests.sh"
exec python3 - "$runner" <<'PY'
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

runner = sys.argv[1]
marker = "XLF_DEFERRED:device_required"
null_domain = {"unit": {"backend": None}}
passed_count = 0


def check(name, script, code, status, *, tests=null_domain, output=None, rc="Fixture", version=2):
    global passed_count
    with tempfile.TemporaryDirectory(prefix="xlf runner ") as directory:
        root = Path(directory)
        task = f"{rc}-BF001"
        flow = root / ".dev-flow"
        override = flow / rc / "test-overrides" / task / "unit-backend.sh"
        override.parent.mkdir(parents=True)
        if script is not None:
            override.write_text(script)
        # 每个夹具都放一个旁边任务的 override，验证选择精确到 task。
        sibling = override.parent.with_name(f"{rc}-BF002")
        sibling.mkdir()
        (sibling / override.name).write_text("exit 9")
        config = {"active_rc": rc, "project_capabilities": {"schema_version": version, "tests": tests}}
        (flow / "config.json").write_text(json.dumps(config))

        args = [runner, task, "unit", "backend"] if version == 2 else [runner, task, "backend"]
        result = subprocess.run(args, env={**os.environ, "CLAUDE_PROJECT_DIR": directory},
                                capture_output=True, text=True)
        assert result.returncode == code, (name, result.returncode, result.stderr)
        log = flow / rc / "evidence" / f"{task}-unit-backend-test.log"
        if status is None:
            assert not log.exists(), name
            assert "隐式缺失" in result.stderr, result.stderr
        else:
            start, header, body = log.read_text().split("---\n", 2)
            assert start == "", name
            fields = dict(line.split(": ", 1) for line in header.splitlines())
            assert fields["task_id"] == task and fields["exit_code"] == str(code), (name, fields)
            assert fields["status"] == status, (name, fields)
            reason = "device_required" if status == "deferred" else ""
            assert fields["deferred_reason"] == reason, (name, fields)
            if output is not None:
                raw = body.split("## Raw Output (tail)\n```\n", 1)[1]
                assert raw == f"{output}\n```\n", (name, raw)
                source = override.relative_to(root) if script else "project_capabilities.tests.unit.backend"
                assert f"## Test Command Source\n- path: {source}\n" in body, (name, body)
        print(f"PASS {name}")
        passed_count += 1


check("null selects the task override", "echo override-ran", 0, "pass", output="override-ran")
check("null skips without matching override", None, 0, "skipped_explicit_null")
check("missing keys still fail", "echo unexpected", 1, None, tests={"unit": {}})
for script in (f"echo {marker}", f"printf %s {marker}"):
    check("device-required marker with exit 77", script + "\nexit 77", 77, "deferred", output=marker)
for label, script in (
    ("missing marker", "true"),
    ("other reason", "echo XLF_DEFERRED:needs_secrets"),
    ("prefixed marker", f"echo prefix{marker}"),
    ("additional diagnostic", f"echo diagnostic >&2\necho {marker}"),
    ("trailing blank line", f"echo {marker}\necho"),
    ("embedded NUL", "printf 'XLF_DEFERRED:\\0device_required\\n'"),
):
    check(label, script + "\nexit 77", 77, "fail")
check("wrong exit with exact marker", f"echo {marker}\nexit 1", 1, "fail", output=marker)
check("marker cannot change success", f"echo {marker}", 0, "pass", output=marker)
for step in ("setup", "teardown"):
    check(f"{step} failure prevents deferral", f"echo {marker}\nexit 77", 77, "fail",
          tests={"unit": {"backend": {"command": "exit 9", step: "false"}}})
check("other RC uses configured command", None, 0, "pass", rc="FixtureOther",
      tests={"unit": {"backend": {"command": "echo configured"}}}, output="configured")
check("configured command keeps failure", None, 77, "fail",
      tests={"unit": {"backend": {"command": f"echo {marker}; exit 77"}}}, output=marker)
check("whole tests null still skips", "exit 9", 0, "skipped_explicit_null", tests=None)
check("whole layer null still skips", "exit 9", 0, "skipped_explicit_null", tests={"unit": None})
check("v1 flat null still skips", "exit 9", 0, "skipped_explicit_null", tests={"backend": None}, version=1)
check("v1 configured command still runs", None, 0, "pass", version=1,
      tests={"backend": {"command": "echo legacy"}}, output="legacy")
print(f"{passed_count} passed")
PY
