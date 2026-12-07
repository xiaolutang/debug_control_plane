"""Fault injection for target-scoped HDC resources and command deadlines."""

from contextlib import ExitStack
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from run_ohos import Device, run


class FakeHdc:
    target = "fixture"

    def __init__(self):
        self.mappings = {("tcp:28081", "tcp:28081", "[Forward]")}
        self.packages = {"dev.existing"}
        self.fail_install = False
        self.command_log = []

    def __call__(self, binary, option, target, *args):
        assert (binary, option, target) == ("hdc", "-t", self.target)
        self.command_log.append(args)
        if args == ("fport", "ls"):
            return "\n".join(" ".join((target, *row)) for row in self.mappings)
        if args == ("shell", "bm", "dump", "-a"):
            return "ID: 100:\n" + "\n".join("\t" + name for name in self.packages)
        if args[0] == "rport":
            self.mappings.add((*args[1:], "[Reverse]"))
            return "Forwardport result:OK"
        if args[:2] == ("fport", "rm"):
            self.mappings.remove((*args[2:], "[Reverse]"))
            return "Remove forward ruler success"
        if args[0] == "install":
            if self.fail_install:
                return "install failed"
            self.packages.add("dev.owned")
            return "install bundle successfully"
        if args[0] == "uninstall":
            self.packages.remove(args[1])
            return "uninstall bundle successfully"
        raise AssertionError(args)


@pytest.fixture
def target():
    fake = FakeHdc()
    return Device(fake.target, fake), fake


def test_port_conflict_then_success_and_cleanup(target):
    device, _ = target
    before = device.snapshot()
    with ExitStack() as cleanup:
        assert device.reverse(40000, cleanup, [28081, 40001]) == 40001
        device.install("dev.owned", "fixture.hap", cleanup)
    assert device.snapshot() == before


def test_exhaustion_releases_partial_acquisition(target):
    device, _ = target
    before = device.snapshot()
    with pytest.raises(RuntimeError, match="exhausted"), ExitStack() as cleanup:
        device.reverse(40000, cleanup, [40000])
        device.reverse(40001, cleanup, [28081, 40000])
    assert device.snapshot() == before


def test_install_error_preserves_existing_target_resources(target):
    device, fake = target
    before = device.snapshot()
    fake.fail_install = True
    with (
        pytest.raises(RuntimeError, match="installation failed"),
        ExitStack() as cleanup,
    ):
        device.reverse(40000, cleanup, [40000])
        device.install("dev.owned", "bad.hap", cleanup)
    assert device.snapshot() == before


def test_preexisting_package_never_reinstalled_or_removed(target):
    device, fake = target
    before = device.snapshot()
    with pytest.raises(RuntimeError, match="pre-existing"), ExitStack() as cleanup:
        device.install("dev.existing", "fixture.hap", cleanup)
    assert not any(call[0] in ("install", "uninstall") for call in fake.command_log)
    assert device.snapshot() == before


def test_timeout_reaps_child_and_releases_owned_resources(target):
    device, _ = target
    before = device.snapshot()
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired), ExitStack() as cleanup:
        device.reverse(40000, cleanup, [40000])
        device.install("dev.owned", "fixture.hap", cleanup)
        run(sys.executable, "-c", "import time; time.sleep(60)", timeout=0.2)
    assert time.monotonic() - started < 5
    assert device.snapshot() == before


def test_absent_target_exits_nonzero_within_deadline(tmp_path, monkeypatch):
    fake = tmp_path / "hdc"
    fake.write_text("#!/bin/sh\necho existing-target\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    result = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).with_name("run_ohos.py")),
            "--target",
            "missing",
        ],
        capture_output=True,
        text=True,
        timeout=5,
    )
    assert result.returncode != 0 and "missing HDC target" in result.stderr


@pytest.mark.parametrize("operation", ["install", "rport"])
@pytest.mark.parametrize("lost_reply", ["timeout", "unexpected reply"])
def test_device_acquisition_survives_lost_acknowledgement(operation, lost_reply):
    fake = FakeHdc()

    def lose_reply(*args):
        reply = fake(*args)
        if args[3] == operation:
            if lost_reply == "timeout":
                raise subprocess.TimeoutExpired(args, 1)
            return lost_reply
        return reply

    device = Device(fake.target, lose_reply)
    before = device.snapshot()
    with (
        pytest.raises((RuntimeError, subprocess.TimeoutExpired)),
        ExitStack() as cleanup,
    ):
        device.reverse(40000, cleanup, [40000])
        device.install("dev.owned", "fixture.hap", cleanup)
    assert device.snapshot() == before


@pytest.mark.parametrize(
    "interrupt_at,signum",
    [
        ("rport", signal.SIGTERM),
        ("install", signal.SIGINT),
        ("remove", signal.SIGTERM),
    ],
    ids=["term-rport", "int-install", "term-cleanup"],
)
def test_parent_signal_reaps_group_and_restores_target(tmp_path, interrupt_at, signum):
    # The command deliberately mutates target state before acknowledging it.
    # Both the HDC stand-in and its descendant inherit the new command group.
    fake = tmp_path / "hdc"
    fake.write_text(
        "#!"
        + sys.executable
        + "\n"
        + r"""
import fcntl, os, signal, subprocess, sys, time
from pathlib import Path
root = Path(os.environ["FIXTURE_TARGET"])
args = sys.argv[1:]
target = "fixture"
def stall(stage):
    if os.environ["INTERRUPT_AT"] != stage or (root / "ready").exists():
        return
    lock = (root / "command.lock").open("w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                             pass_fds=(lock.fileno(),))
    (root / "ready").write_text(f"{os.getpid()} {child.pid}")
    if stage == "remove":
        time.sleep(.3)
        child.terminate()
        child.wait()
    else:
        time.sleep(60)
if args == ["list", "targets"]:
    print(target)
    sys.exit(0)
assert args[:2] == ["-t", target]
args = args[2:]
if args == ["fport", "ls"]:
    print("fixture tcp:28081 tcp:28081 [Forward]")
    for f in root.glob("map-*"):
        print("fixture", f.read_text(), "[Reverse]")
elif args == ["shell", "bm", "dump", "-a"]:
    print("ID: 100:\n\tpre.existing")
    if (root / "pkg").exists(): print("\t" + (root / "pkg").read_text())
elif args[0] == "shell":
    print("fixture")
elif args[0] == "rport":
    (root / ("map-" + args[1])).write_text(" ".join(args[1:]))
    stall("rport")
    print("Forwardport result:OK")
elif args[:2] == ["fport", "rm"]:
    stall("remove")
    (root / ("map-" + args[2])).unlink()
    print("Remove forward ruler success")
elif args[0] == "uninstall":
    assert (root / "pkg").read_text() == args[1]
    (root / "pkg").unlink()
    print("uninstall bundle successfully")
elif args[0] == "install":
    if os.environ["INTERRUPT_AT"] == "install":
        (root / "pkg").write_text(Path(args[1]).stem)
    stall("install")
    print("installation failed")
else:
    sys.exit(1)
"""
    )
    fake.chmod(0o755)
    ready = tmp_path / "ready"
    driver = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).with_name("run_ohos.py")),
            "--target",
            "fixture",
        ],
        env={
            **os.environ,
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "FIXTURE_TARGET": str(tmp_path),
            "INTERRUPT_AT": interrupt_at,
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    group = None
    try:
        deadline = time.monotonic() + 6
        while (
            not ready.exists() and time.monotonic() < deadline and driver.poll() is None
        ):
            time.sleep(0.02)
        assert ready.exists()
        group = int(ready.read_text().split()[0])
        driver.send_signal(signum)
        output, _ = driver.communicate(timeout=6)
        assert driver.returncode != 0 and signal.Signals(signum).name in output, output
        assert not list(tmp_path.glob("map-*")) and not (tmp_path / "pkg").exists()
        # The file lock is shared by the command and its descendant. A live
        # orphan keeps it held even after its direct parent has been reaped.
        with (tmp_path / "command.lock").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(ProcessLookupError):
            os.kill(group, 0)
        group = None
    finally:
        if driver.poll() is None:
            driver.kill()
        driver.wait()
        if group is not None:
            try:
                os.killpg(group, signal.SIGKILL)
            except ProcessLookupError:
                pass


REQUIRED = {
    "test_port_conflict_then_success_and_cleanup",
    "test_exhaustion_releases_partial_acquisition",
    "test_install_error_preserves_existing_target_resources",
    "test_preexisting_package_never_reinstalled_or_removed",
    "test_timeout_reaps_child_and_releases_owned_resources",
    "test_absent_target_exits_nonzero_within_deadline",
    *(
        f"test_device_acquisition_survives_lost_acknowledgement[{reply}-{operation}]"
        for reply in ("timeout", "unexpected reply")
        for operation in ("install", "rport")
    ),
    *(
        f"test_parent_signal_reaps_group_and_restores_target[{case}]"
        for case in ("term-rport", "int-install", "term-cleanup")
    ),
    *(
        f"test_fault_gate_rejects_incomplete_execution[{case}]"
        for case in ("deselected", "skip", "xfail", "xpass")
    ),
}


class RequiredFaults:
    def __init__(self, required):
        self.required = required
        self.passed = set()
        self.invalid = set()

    def pytest_runtest_logreport(self, report):
        name = report.nodeid.rsplit("::", 1)[-1]
        if report.skipped or report.failed or hasattr(report, "wasxfail"):
            self.invalid.add(name)
        elif report.when == "call" and report.passed:
            self.passed.add(name)

    def pytest_sessionfinish(self, session):
        missing = self.required - (self.passed - self.invalid)
        if missing:
            print("Missing required passing tests:", ", ".join(sorted(missing)))
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.mark.parametrize("case", ["deselected", "skip", "xfail", "xpass"])
def test_fault_gate_rejects_incomplete_execution(tmp_path, case):
    suite = tmp_path / "test_sample.py"
    marker = {
        "skip": "@pytest.mark.skip",
        "xfail": "@pytest.mark.xfail",
        "xpass": "@pytest.mark.xfail",
        "deselected": "",
    }[case]
    suite.write_text(
        f"import pytest\ndef test_present(): pass\n{marker}\n"
        f"def test_required(): assert {case != 'xfail'}\n"
    )
    env = {
        **os.environ,
        "PYTEST_ADDOPTS": "-k present" if case == "deselected" else "",
        "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import pytest, sys; from test_host import RequiredFaults; "
            "sys.exit(pytest.main([sys.argv[1], '-q'], plugins=[RequiredFaults({'test_required'})]))",
            str(suite),
        ],
        cwd=Path(__file__).parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert (
        result.returncode == 1
        and "Missing required passing tests: test_required" in result.stdout
    )


if __name__ == "__main__":
    sys.exit(
        pytest.main(
            [
                __file__,
                "-v",
                "--no-header",
                "-o",
                "asyncio_default_fixture_loop_scope=function",
            ],
            plugins=[RequiredFaults(REQUIRED)],
        )
    )
