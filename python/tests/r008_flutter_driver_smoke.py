#!/usr/bin/env python3
"""R008-BF024 真实 Flutter Android 宿主 smoke 协调器（非 pytest 收集）。

文件名不带 test_ 前缀，仅由 .dev-flow/R008/test-overrides/R008-BF024/
integration-flutter.sh 显式调用。按合同七步编排：

  1) 启动自有子进程 python -m debug_control_plane.hub.server --port 0，
     从 stderr 的 ``HUB_READY host port`` 解析实际端口（有界）；
  2) 校验传入 serial 在线；
  3) 建立专属 adb reverse tcp:0→tcp:<hub 端口>（动态分配并记录）；
  4) 经 BF027 helper（integration 分支）顺序构建、安装并启动两个 flavor
     的真实 integration_test，等待各自单行 ready JSON
     {type,appId,instanceId,controlPort}（有界），断言 applicationId、
     appId、instanceId、controlPort 互不相同且 instanceId 为 32 位小写
     十六进制；
  5) 对每宿主 adb forward tcp:0 tcp:<controlPort>，POST {id,op,args}
     依次 setPage、snapshot、exit，校验同 id 回复与 snapshot 内容；
     单请求有界超时，超时显式失败不重试；
  6) 有界等待两个 flutter test 进程以成功码退出；
  7) finally 仅清理自有资源：自有子进程（hub、helper 及其 flutter test
     进程组）、按精确端口移除本次 forward 与 reverse、卸载本测试两个
     applicationId。

七步之后追加 in-test selftest 场景（DRIVER_MODE=selftest 单宿主自驱全部
控制 op），与 external 场景共用同一中心与 reverse；仍处于同一 try/finally
边界内。全部超时默认值显式且可由环境变量覆盖。
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
HELPER = REPO / "ci" / "r008-local-flutter-test.sh"
TEST_TARGET = "integration_test/hub_native_driver_test.dart"
BASE_APPLICATION_ID = "com.debugplane.debug_control_plane_acceptance_example"
INSTANCE_ID_RE = re.compile(r"^[0-9a-f]{32}$")

FLAVORS: list[dict[str, str]] = [
    {
        "flavor": "hubalpha",
        "application_id": f"{BASE_APPLICATION_ID}.hubalpha",
        "app_id": "r008.flutter.driver.alpha",
        "app_name": "R008 Flutter driver alpha",
    },
    {
        "flavor": "hubbeta",
        "application_id": f"{BASE_APPLICATION_ID}.hubbeta",
        "app_id": "r008.flutter.driver.beta",
        "app_name": "R008 Flutter driver beta",
    },
]


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SystemExit(f"invalid {name}={raw!r} (integer seconds expected)")
    if value <= 0:
        raise SystemExit(f"invalid {name}={raw!r} (must be > 0)")
    return value


HUB_READY_TIMEOUT = _env_int("DCP_HUB_READY_TIMEOUT", 15)
CONTROL_TIMEOUT = _env_int("DCP_CONTROL_TIMEOUT", 10)
READY_TIMEOUT = _env_int("DCP_READY_TIMEOUT", 900)
EXIT_TIMEOUT = _env_int("DCP_EXIT_TIMEOUT", 600)
SELFTEST_READY_TIMEOUT = _env_int("DCP_SELFTEST_READY_TIMEOUT", READY_TIMEOUT)
SELFTEST_EXIT_TIMEOUT = _env_int("DCP_SELFTEST_EXIT_TIMEOUT", EXIT_TIMEOUT)


class Fail(Exception):
    """场景失败（显式，不重试）。"""


def adb_path() -> str:
    candidates = [
        os.environ.get("DCP_TEST_ADB", ""),
        shutil.which("adb") or "",
        os.path.join(
            os.environ.get("ANDROID_HOME", os.path.expanduser("~/Library/Android/sdk")),
            "platform-tools",
            "adb",
        ),
    ]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise Fail("adb not found (set ANDROID_HOME or DCP_TEST_ADB)")


def _adb_run(serial: str, args: tuple[str, ...], check: bool) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [adb_path(), "-s", serial, *args], capture_output=True, text=True, timeout=120
    )
    if check and proc.returncode != 0:
        raise Fail(f"adb {' '.join(args)} failed: {proc.stderr.strip() or proc.returncode}")
    return proc


class LineReader(threading.Thread):
    """把流式行推入队列，供带 deadline 的消费循环。"""

    def __init__(self, stream: Any, prefix: str, echo: bool):
        super().__init__(daemon=True)
        self.stream = stream
        self.prefix = prefix
        self.echo = echo
        self.lines: queue.Queue[str] = queue.Queue()
        self.eof = threading.Event()

    def run(self) -> None:
        for raw in self.stream:
            line = raw.rstrip("\r\n")
            self.lines.put(line)
            if self.echo:
                print(f"{self.prefix}{line}", flush=True)
        self.eof.set()

    def next_line(self, deadline: float) -> str | None:
        while True:
            if self.eof.is_set() and self.lines.empty():
                return None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                return self.lines.get(timeout=min(remaining, 1.0))
            except queue.Empty:
                continue


class HostProcess:
    """一个 flavor 的 helper 进程（含其 flutter test 子进程）。"""

    def __init__(self, flavor: dict[str, str], proc: subprocess.Popen,
                 stdout: LineReader):
        self.flavor = flavor
        self.proc = proc
        self.stdout = stdout
        self.ready: dict[str, Any] | None = None
        self.forward_port: str | None = None

    @property
    def application_id(self) -> str:
        return self.flavor["application_id"]

    def wait(self, timeout: float) -> int | None:
        try:
            return self.proc.wait(timeout=max(0.1, timeout))
        except subprocess.TimeoutExpired:
            return None


class Smoke:
    def __init__(self, serial: str):
        self.serial = serial
        self.hub_proc: subprocess.Popen | None = None
        self.hosts: list[HostProcess] = []
        self.selftest_proc: subprocess.Popen | None = None
        self.selftest_stdout: LineReader | None = None
        self.reverse_port: str | None = None
        self.scenarios: list[tuple[str, bool, str]] = []
        self._control_seq = 0

    # -- 场景记账 -----------------------------------------------------------

    def pass_scenario(self, name: str, detail: str) -> None:
        self.scenarios.append((name, True, detail))
        print(f"PASS: {name} — {detail}", flush=True)

    def note(self, message: str) -> None:
        print(f"[R008-BF024] {message}", flush=True)

    # -- 七步编排 -----------------------------------------------------------

    def run(self) -> int:
        try:
            hub_port = self._start_hub()
            self._check_serial_online()
            self._make_reverse(hub_port)
            self._start_hosts()
            self._drive_hosts()
            self._await_hosts_exit()
            self._run_selftest()
        except Fail as failure:
            self.scenarios.append(("failure", False, str(failure)))
            print(f"FAIL: {failure}", flush=True)
            return self._summary(failed=True)
        except Exception as failure:  # noqa: BLE001 — 显式失败并保留清理
            self.scenarios.append(("failure", False, repr(failure)))
            print(f"FAIL: unexpected coordinator failure: {failure!r}", flush=True)
            return self._summary(failed=True)
        finally:
            self._cleanup()
        return self._summary(failed=False)

    def _start_hub(self) -> str:
        self.note("starting hub subprocess (python -m debug_control_plane.hub.server --port 0)")
        env = dict(os.environ)
        python_root = str(REPO / "python")
        env["PYTHONPATH"] = python_root + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        self.hub_proc = subprocess.Popen(
            [sys.executable, "-m", "debug_control_plane.hub.server",
             "--host", "127.0.0.1", "--port", "0"],
            cwd=python_root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            # _terminate_group 按 killpg 清理，所有长生命周期子进程必须独占进程组
            start_new_session=True,
        )
        stderr = LineReader(self.hub_proc.stderr, "[hub] ", echo=True)
        stderr.start()
        deadline = time.monotonic() + HUB_READY_TIMEOUT
        port: str | None = None
        while True:
            line = stderr.next_line(deadline)
            if line is None:
                raise Fail(
                    f"HUB_READY not observed within {HUB_READY_TIMEOUT}s "
                    f"(hub alive={self.hub_proc.poll() is None})"
                )
            match = re.match(r"^HUB_READY\s+(\S+)\s+(\d+)\s*$", line)
            if match:
                if match.group(1) != "127.0.0.1":
                    raise Fail(f"hub bound unexpected host {match.group(1)}")
                port = match.group(2)
                break
        self.pass_scenario(
            "hub-ready",
            f"hub listening on 127.0.0.1:{port} (HUB_READY within "
            f"{HUB_READY_TIMEOUT}s bound)",
        )
        return port

    def _check_serial_online(self) -> None:
        proc = subprocess.run(
            [adb_path(), "devices"], capture_output=True, text=True, timeout=60
        )
        if proc.returncode != 0:
            raise Fail(f"adb devices failed: {proc.stderr.strip()}")
        states: dict[str, str] = {}
        for line in proc.stdout.splitlines()[1:]:
            fields = line.split()
            if len(fields) >= 2:
                states[fields[0]] = fields[1]
        if states.get(self.serial) != "device":
            raise Fail(f"serial {self.serial} not online (states={states})")
        self.pass_scenario(
            "serial-online", f"serial {self.serial} state=device"
        )

    def _make_reverse(self, hub_port: str) -> None:
        proc = _adb_run(self.serial, ("reverse", "tcp:0", f"tcp:{hub_port}"), check=True)
        assigned = proc.stdout.strip()
        if not re.fullmatch(r"\d+", assigned):
            raise Fail(f"adb reverse tcp:0 did not report a port: {proc.stdout!r}")
        self.reverse_port = assigned
        self.pass_scenario(
            "adb-reverse",
            f"device tcp:{assigned} -> host tcp:{hub_port} (own mapping)",
        )

    def _helper_command(self, flavor: dict[str, str], mode: str,
                        external_timeout: int) -> list[str]:
        hub_url = f"ws://127.0.0.1:{self.reverse_port}/app"
        return [
            "bash", str(HELPER), "integration", self.serial, TEST_TARGET,
            "--flavor", flavor["flavor"],
            f"--dart-define=DRIVER_MODE={mode}",
            f"--dart-define=HUB_URL={hub_url}",
            f"--dart-define=DRIVER_APP_ID={flavor['app_id']}",
            f"--dart-define=DRIVER_APP_NAME={flavor['app_name']}",
            f"--dart-define=DRIVER_DEVICE_ID={self.serial}",
            f"--dart-define=DRIVER_DEVICE_NAME={self.serial}",
            f"--dart-define=DRIVER_EXTERNAL_TIMEOUT_SECONDS={external_timeout}",
        ]

    def _start_host(self, flavor: dict[str, str], timeout: float) -> HostProcess:
        self.note(
            f"launching helper for flavor {flavor['flavor']} "
            f"(applicationId {flavor['application_id']})"
        )
        proc = subprocess.Popen(
            self._helper_command(flavor, "external", EXIT_TIMEOUT + 120),
            cwd=str(REPO),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        reader = LineReader(proc.stdout, f"[{flavor['flavor']}] ", echo=True)
        reader.start()
        host = HostProcess(flavor, proc, reader)
        deadline = time.monotonic() + timeout
        ready_line: str | None = None
        while True:
            line = reader.next_line(deadline)
            if line is None:
                code = proc.poll()
                raise Fail(
                    f"{flavor['flavor']} ready not observed within {timeout:g}s "
                    f"(proc exit={code})"
                )
            candidate = line.split("flutter: ", 1)[-1].strip()
            if not candidate.startswith("{"):
                continue
            try:
                frame = json.loads(candidate)
            except ValueError:
                continue
            if isinstance(frame, dict) and frame.get("type") == "ready":
                ready_line = candidate
                host.ready = frame
                break
        self._validate_ready(host, ready_line)
        self._verify_installed(flavor)
        return host

    def _validate_ready(self, host: HostProcess, ready_line: str) -> None:
        ready = host.ready
        assert ready is not None
        expected_keys = {"type", "appId", "instanceId", "controlPort"}
        if set(ready) != expected_keys:
            raise Fail(
                f"{host.flavor['flavor']} ready JSON keys {sorted(ready)} "
                f"!= {sorted(expected_keys)}"
            )
        if ready["appId"] != host.flavor["app_id"]:
            raise Fail(
                f"{host.flavor['flavor']} ready appId {ready['appId']!r} != "
                f"declared {host.flavor['app_id']!r}"
            )
        if not INSTANCE_ID_RE.fullmatch(str(ready["instanceId"])):
            raise Fail(
                f"{host.flavor['flavor']} instanceId {ready['instanceId']!r} "
                "is not 32 lowercase hex digits"
            )
        port = ready["controlPort"]
        if not isinstance(port, int) or not 0 < port < 65536:
            raise Fail(f"{host.flavor['flavor']} controlPort invalid: {port!r}")
        self.note(
            f"{host.flavor['flavor']} ready: {ready_line}"
        )

    def _verify_installed(self, flavor: dict[str, str]) -> None:
        proc = _adb_run(self.serial, ("shell", "pm", "path", flavor["application_id"]),
                        check=False)
        if proc.returncode != 0 or "package:" not in proc.stdout:
            raise Fail(
                f"applicationId {flavor['application_id']} not installed on "
                f"{self.serial} (pm path rc={proc.returncode})"
            )

    def _start_hosts(self) -> None:
        for flavor in FLAVORS:
            self.hosts.append(self._start_host(flavor, READY_TIMEOUT))
        # 互不相同断言：applicationId / appId / instanceId / controlPort 两两互异。
        application_ids = [h.application_id for h in self.hosts]
        app_ids = [str(h.ready["appId"]) for h in self.hosts]
        instance_ids = [str(h.ready["instanceId"]) for h in self.hosts]
        control_ports = [int(h.ready["controlPort"]) for h in self.hosts]
        for label, values in (
            ("applicationId", application_ids),
            ("appId", app_ids),
            ("instanceId", instance_ids),
            ("controlPort", control_ports),
        ):
            if len(set(values)) != len(values):
                raise Fail(f"{label} values not distinct: {values}")
        self.pass_scenario(
            "two-flavors-ready",
            "two applicationIds installed, both native-ready with distinct "
            f"appId/instanceId/controlPort ({instance_ids})",
        )

    def _forward(self, host: HostProcess) -> str:
        port = str(host.ready["controlPort"])
        proc = _adb_run(self.serial, ("forward", "tcp:0", f"tcp:{port}"), check=True)
        assigned = proc.stdout.strip()
        if not re.fullmatch(r"\d+", assigned):
            raise Fail(f"adb forward tcp:0 did not report a port: {proc.stdout!r}")
        host.forward_port = assigned
        return assigned

    def _control(self, host: HostProcess, op: str,
                 args: dict[str, Any]) -> dict[str, Any]:
        if host.forward_port is None:
            raise Fail(f"{host.flavor['flavor']} has no forward port")
        self._control_seq += 1
        request_id = f"req-{self._control_seq}"
        body = json.dumps({"id": request_id, "op": op, "args": args}).encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{host.forward_port}/",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=CONTROL_TIMEOUT) as response:
                raw = response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise Fail(
                f"{host.flavor['flavor']} control {op} failed within "
                f"{CONTROL_TIMEOUT}s (no retry): {error!r}"
            ) from None
        try:
            reply = json.loads(raw or b"{}")
        except ValueError:
            raise Fail(f"{host.flavor['flavor']} control {op}: non-JSON reply {raw!r}")
        if not isinstance(reply, dict):
            raise Fail(f"{host.flavor['flavor']} control {op}: reply not an object")
        has_result = "result" in reply
        has_error = "error" in reply
        if reply.get("id") != request_id:
            raise Fail(
                f"{host.flavor['flavor']} control {op}: id mismatch "
                f"{reply.get('id')!r} != {request_id!r}"
            )
        if has_result == has_error:
            raise Fail(
                f"{host.flavor['flavor']} control {op}: exactly one of "
                f"result/error required, got {reply!r}"
            )
        if has_error:
            raise Fail(f"{host.flavor['flavor']} control {op} error: {reply['error']}")
        return reply["result"]

    def _drive_hosts(self) -> None:
        for host in self.hosts:
            local = self._forward(host)
            self.note(
                f"{host.flavor['flavor']} forward tcp:{local} -> "
                f"tcp:{host.ready['controlPort']} (own mapping)"
            )
        for host in self.hosts:
            page_id = f"driver-external-{host.flavor['flavor']}"
            self._control(host, "setPage", {"pageId": page_id})
            snapshot = self._control(host, "snapshot", {})
            capabilities = snapshot.get("capabilities")
            if not isinstance(capabilities, list) or not capabilities:
                raise Fail(
                    f"{host.flavor['flavor']} snapshot: no capabilities "
                    f"after setPage ({snapshot!r})"
                )
            if capabilities[0].get("pageId") != page_id:
                raise Fail(
                    f"{host.flavor['flavor']} snapshot: pageId "
                    f"{capabilities[0].get('pageId')!r} != {page_id!r}"
                )
            revision = snapshot.get("revision")
            if not isinstance(revision, int) or revision < 3:
                raise Fail(
                    f"{host.flavor['flavor']} snapshot revision {revision!r} "
                    "did not advance past the initial declaration"
                )
            self._control(host, "exit", {})
        self.pass_scenario(
            "external-control",
            f"per-host forward + same-id setPage/snapshot/exit with "
            f"{CONTROL_TIMEOUT}s single-request bound; snapshot declarations "
            "and revision verified",
        )

    def _await_hosts_exit(self) -> None:
        for host in self.hosts:
            code = host.wait(EXIT_TIMEOUT)
            if code is None:
                raise Fail(
                    f"{host.flavor['flavor']} flutter test did not exit within "
                    f"{EXIT_TIMEOUT}s after exit op"
                )
            if code != 0:
                raise Fail(f"{host.flavor['flavor']} flutter test exit code {code}")
        self.pass_scenario(
            "flutter-test-exit",
            f"both flutter test processes exited 0 within {EXIT_TIMEOUT}s",
        )

    def _run_selftest(self) -> None:
        flavor = FLAVORS[0]
        self.note("launching selftest host (DRIVER_MODE=selftest)")
        self.selftest_proc = subprocess.Popen(
            self._helper_command(flavor, "selftest", SELFTEST_EXIT_TIMEOUT + 120),
            cwd=str(REPO),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        reader = LineReader(self.selftest_proc.stdout, "[selftest] ", echo=True)
        reader.start()
        self.selftest_stdout = reader
        deadline = time.monotonic() + SELFTEST_READY_TIMEOUT
        ready_seen = False
        while True:
            line = reader.next_line(deadline)
            if line is None:
                raise Fail(
                    f"selftest ready not observed within "
                    f"{SELFTEST_READY_TIMEOUT:g}s (proc exit="
                    f"{self.selftest_proc.poll()})"
                )
            candidate = line.split("flutter: ", 1)[-1].strip()
            if not candidate.startswith("{"):
                continue
            try:
                frame = json.loads(candidate)
            except ValueError:
                continue
            if isinstance(frame, dict) and frame.get("type") == "ready":
                host = HostProcess(flavor, self.selftest_proc, reader)
                host.ready = frame
                self._validate_ready(host, candidate)
                ready_seen = True
                break
        code = self.selftest_proc.wait(timeout=SELFTEST_EXIT_TIMEOUT)
        if code != 0:
            raise Fail(f"selftest flutter test exit code {code}")
        self.pass_scenario(
            "in-test-selftest",
            "selftest host self-drove all ops (register/close/pause/disconnect/"
            "resume/emit/snapshot + unknown-op error) and exited 0; ready_seen="
            f"{ready_seen}",
        )

    # -- finally：仅清理自有资源 --------------------------------------------

    def _terminate_group(self, proc: subprocess.Popen, label: str) -> None:
        if proc.poll() is not None:
            return
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            proc.terminate()
        try:
            proc.wait(timeout=15)
            return
        except subprocess.TimeoutExpired:
            pass
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.note(f"{label}: process did not reap after SIGKILL")
        self.note(f"{label}: terminated own process group")

    def _cleanup(self) -> None:
        self.note("cleanup: releasing only resources owned by this smoke")
        for host in self.hosts:
            self._terminate_group(host.proc, f"helper[{host.flavor['flavor']}]")
        if self.selftest_proc is not None:
            self._terminate_group(self.selftest_proc, "helper[selftest]")
        if self.hub_proc is not None:
            self._terminate_group(self.hub_proc, "hub")
        removed_forwards: list[str] = []
        for host in self.hosts:
            if host.forward_port is not None:
                _adb_run(self.serial, ("forward", "--remove",
                                       f"tcp:{host.forward_port}"), check=False)
                removed_forwards.append(host.forward_port)
        if self.reverse_port is not None:
            _adb_run(self.serial, ("reverse", "--remove",
                                   f"tcp:{self.reverse_port}"), check=False)
            self.note(f"cleanup: removed own reverse tcp:{self.reverse_port}")
        if removed_forwards:
            self.note(
                "cleanup: removed own forwards "
                + ", ".join(f"tcp:{p}" for p in removed_forwards)
            )
        for flavor in FLAVORS:
            _adb_run(self.serial, ("shell", "am", "force-stop",
                                   flavor["application_id"]), check=False)
            proc = _adb_run(self.serial, ("uninstall", flavor["application_id"]),
                            check=False)
            state = "removed" if proc.returncode == 0 else "absent"
            self.note(f"cleanup: {flavor['application_id']} {state}")
        self.note("cleanup done (AVD left running; foreign mappings untouched)")

    def _summary(self, *, failed: bool) -> int:
        passed = sum(1 for _, ok, _ in self.scenarios if ok)
        failures = sum(1 for _, ok, _ in self.scenarios if not ok)
        print(f"[R008-BF024] summary: {passed} passed, {failures} failed")
        return 1 if failed or failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True, help="target adb device serial")
    args = parser.parse_args()
    if not HELPER.is_file():
        raise SystemExit(f"BF027 helper missing: {HELPER}")
    smoke = Smoke(args.serial)
    return smoke.run()


if __name__ == "__main__":
    raise SystemExit(main())
