"""R008-BF016 跨栈真实 hub 端到端验收（Kotlin/JVM + Flutter Android + 双 MCP 会话）。

文件双入口：

* **pytest 收集**（文件名 test_ 前缀，被全量套件收集）：开门变量
  ``DCP_HUB_E2E`` 未设时整体 skip（模块级 skipif + 用例内 pytest.skip 双保
  险，reason 指向正式路径），不冒充 pass、不在 import 期抛异常。设备缺席
  时 pytest 根本不启动——deferred 语义（精确 ``XLF_DEFERRED:device_required``
  + 退出 77）唯一归 ci/override 层（见 ``ci/r008-hub-e2e.sh``）。
* **``--serve`` 子进程入口**（``__main__`` 分支，pytest 收集路径不执行）：
  构造真实中心——``HubServer``（ping_interval/pong_timeout 可经环境变量缩
  短以加速断线观测，上限 ping≤10s、pong≤30s，超出截到上限）→ 经 BF014
  装配 ``install(hub, providers=…, tool_handlers=…)`` 注入测试自有的真实
  fixture provider/handler（provider 依能力声明生成绑定视图的工具，
  handler 经 BoundBridge 定向请求真实 driver）→ ``serve_hub(hub=…,
  host="127.0.0.1", port=N)``（stderr 输出 ``HUB_READY host port``，stdout
  无诊断，server.py 既有语义）。重启场景按指定端口重绑（首次 0、重启传
  原端口，由协调器有界重试后显式失败）。

正式运行入口（设备选择 / deferred / pytest 编排单一来源）::

    bash ci/r008-hub-e2e.sh

（经 ``.dev-flow/R008/test-overrides/R008-BF016/integration-cross_stack.sh``
由 ``scripts/run-tests.sh R008-BF016 integration cross_stack`` 触发。）

编排概要（全部长生命周期子进程 start_new_session=True，BF024 进程组隔离
不变量）：spawn --serve 子进程（stderr HUB_READY 取实际端口）→ 校验 serial
在线 → 测试自有 ``adb reverse tcp:0`` → Kotlin driver（``./gradlew -q
:kotlin:runHubTestDriver`` + HUB_URL/HUB_INSTANCE_LABEL，等真实 ready 单行
JSON）→ BF027 helper 顺序构建安装 hubalpha/hubbeta 两宿主（经 reverse 连
中心，等各自 ready JSON，断言 appId/instanceId/controlPort 互异且
instanceId 为 32 位小写十六进制）→ 按 ready 的 controlPort 逐宿主
``adb forward tcp:0`` → 两条 stdio bridge 子进程 + 两个真实 MCP SDK stdio
客户端（中心为每条连接建独立 HubMcpSession）→ 10 场景断言（三实例注册与
身份、双会话不同实例绑定的 provider/get_state/read_resource 状态回调、
registryRevision 前进、epoch 竞态两层（在途固定目标 + 旧 epoch
binding_changed）、事件 subscribed/收集/安静 1s/≤16 上限/确认窗口断线
connection_lost 与重建、pause 超时 request_timeout/outcome_unknown 与迟到
响应丢弃、中心重启恢复、多实例 exit 有序清理与 hub 侧离线）；finally 仅
清自有资源（进程组、精确端口映射、两 applicationId）。

全部超时显式、有界、可环境变量覆盖（DCP_E2E_* 系列）。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from debug_control_plane.mcp_plane.capability_mirror import ToolSpec

REPO = Path(__file__).resolve().parents[2]
PYTHON_ROOT = REPO / "python"
HELPER = REPO / "ci" / "r008-local-flutter-test.sh"
FLUTTER_TEST_TARGET = "integration_test/hub_native_driver_test.dart"

GATE_ENV = "DCP_HUB_E2E"
GUARD_REASON = (
    "DCP_HUB_E2E=1 未设置：跨栈真机 e2e 不在全量套件内运行。正式路径为 "
    "bash ci/r008-hub-e2e.sh（由 scripts/run-tests.sh R008-BF016 integration "
    "cross_stack 经 .dev-flow/R008/test-overrides/R008-BF016/"
    "integration-cross_stack.sh 触发）；设备缺席时由该 runner 记 "
    "XLF_DEFERRED:device_required（退出 77），本文件 skip 不冒充通过"
)

pytestmark = pytest.mark.skipif(os.environ.get(GATE_ENV) != "1", reason=GUARD_REASON)

BASE_APPLICATION_ID = "com.debugplane.debug_control_plane_acceptance_example"
INSTANCE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
HUB_READY_RE = re.compile(r"^HUB_READY\s+(\S+)\s+(\d+)\s*$")

# Kotlin driver 身份固定（BF023 交付，已知约束 8）：appId=com.pantas.fixture、
# deviceId=jvm-fixture、appName=HUB_INSTANCE_LABEL。
KOTLIN_APP_ID = "com.pantas.fixture"
KOTLIN_DEVICE_ID = "jvm-fixture"
KOTLIN_LABEL = "hub-e2e-kotlin-fixture"

FLAVORS: list[dict[str, str]] = [
    {
        "flavor": "hubalpha",
        "application_id": f"{BASE_APPLICATION_ID}.hubalpha",
        "app_id": "r008.flutter.e2e.alpha",
        "app_name": "R008 hub e2e alpha",
    },
    {
        "flavor": "hubbeta",
        "application_id": f"{BASE_APPLICATION_ID}.hubbeta",
        "app_id": "r008.flutter.e2e.beta",
        "app_name": "R008 hub e2e beta",
    },
]

# 测试自有 fixture provider：按能力声明生成绑定视图的工具（BF014 install
# 语义）。Kotlin fixture 能力声明 resource GET ["fixture"]；Flutter driver
# 页面能力声明 resource GET ["driver","page"]。
KOTLIN_FIXTURE_CAP_ID = "fixture"
FLUTTER_PAGE_CAP_ID = "driver-page"
KOTLIN_FIXTURE_TOOL = "kotlin_fixture_state"
FLUTTER_PAGE_TOOL = "flutter_driver_page"
KOTLIN_EVENT_TYPE = "fixture_event"

STATIC_TOOLS = {
    "list_instances",
    "select_instance",
    "list_capabilities",
    "read_resource",
    "invoke_command",
    "get_state",
    "subscribe_events",
}


class ScenarioFailure(Exception):
    """场景失败（显式，不重试）。"""


class CrossStackFixtureProvider:
    """测试自有真实 provider：为两栈 driver 的能力声明生成绑定视图工具。"""

    def __init__(self) -> None:
        self._specs: dict[str, ToolSpec] = {
            KOTLIN_FIXTURE_CAP_ID: ToolSpec(
                KOTLIN_FIXTURE_TOOL,
                "Read the JVM fixture app state (GET /fixture on the bound instance).",
                {"type": "object", "properties": {}},
            ),
            FLUTTER_PAGE_CAP_ID: ToolSpec(
                FLUTTER_PAGE_TOOL,
                "Read the Flutter driver page state (GET /driver/page on the bound instance).",
                {"type": "object", "properties": {}},
            ),
        }

    def matches(self, schema: Any, **_kwargs: Any) -> bool:
        return schema.capability_id in self._specs

    def build_tools(self, schema: Any) -> list[ToolSpec]:
        spec = self._specs.get(schema.capability_id)
        return [spec] if spec is not None else []


async def _bridge_get(context: Any, segments: list[str]) -> Any:
    """经 BoundBridge 向绑定实例发真实 GET，返回 App 响应 body（状态回调）。"""
    result = await context.request("GET", segments, {}, None)
    return result.get("body")


def _tool_args(schema: dict[str, Any], epoch: int) -> dict[str, Any]:
    """按实时工具 schema consts 构造 provider 入参（binding_epoch + 可选 revision）。"""
    args: dict[str, Any] = {"binding_epoch": epoch}
    revision = schema.get("properties", {}).get("capability_revision", {}).get("const")
    if revision is not None:
        args["capability_revision"] = revision
    return args


def build_tool_handlers() -> dict[str, Callable[[Any, dict], Any]]:
    return {
        KOTLIN_FIXTURE_TOOL: lambda context, args: _bridge_get(context, ["fixture"]),
        FLUTTER_PAGE_TOOL: lambda context, args: _bridge_get(context, ["driver", "page"]),
    }


def _clamped_env_int(name: str, default: int, cap: int) -> int:
    """serve 入口专用：环境变量缩短心跳，值必须 >0 且不超过设计上限。"""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SystemExit(f"invalid {name}={raw!r} (integer seconds expected)") from None
    if value <= 0:
        raise SystemExit(f"invalid {name}={raw!r} (must be > 0)")
    return min(value, cap)


def _serve_main(argv: list[str] | None = None) -> int:
    """--serve 子进程入口：真实中心 + 测试扩展装配（非 pytest 收集路径）。"""
    parser = argparse.ArgumentParser(description="R008-BF016 hub serve subprocess entry")
    parser.add_argument("--serve", action="store_true", help="mark the subprocess serve entry")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)

    from debug_control_plane.hub.mcp_transport import install
    from debug_control_plane.hub.server import HubServer, serve_hub

    ping = _clamped_env_int("DCP_E2E_HUB_PING_INTERVAL", 10, 10)
    pong = _clamped_env_int("DCP_E2E_HUB_PONG_TIMEOUT", 30, 30)
    hub = HubServer(ping_interval=ping, pong_timeout=pong)
    install(hub, providers=[CrossStackFixtureProvider()], tool_handlers=build_tool_handlers())
    print(f"[serve] ping_interval={ping}s pong_timeout={pong}s", file=sys.stderr, flush=True)
    try:
        asyncio.run(serve_hub(host=args.host, port=args.port, hub=hub))
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        print("hub listen failed:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_serve_main())


# ---------------------------------------------------------------------------
# 协调器基础设施（仅正式路径运行，收集期零副作用）
# ---------------------------------------------------------------------------


def _env_int(name: str, default: int) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ScenarioFailure(f"invalid {name}={raw!r} (integer seconds expected)") from None
    if value <= 0:
        raise ScenarioFailure(f"invalid {name}={raw!r} (must be > 0)")
    return value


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
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    raise ScenarioFailure("adb not found (set ANDROID_HOME or DCP_TEST_ADB)")


def _adb_run_sync(serial: str, args: tuple[str, ...], check: bool) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [adb_path(), "-s", serial, *args], capture_output=True, text=True, timeout=120
    )
    if check and proc.returncode != 0:
        raise ScenarioFailure(f"adb {' '.join(args)} failed: {proc.stderr.strip() or proc.returncode}")
    return proc


class LineReader(threading.Thread):
    """把流式行推入队列，供带 deadline 的消费循环（BF024 同族）。"""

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


def _parse_json_line(line: str) -> dict[str, Any] | None:
    candidate = line.split("flutter: ", 1)[-1].strip() if "flutter: " in line else line.strip()
    if not candidate.startswith("{"):
        return None
    try:
        frame = json.loads(candidate)
    except ValueError:
        return None
    return frame if isinstance(frame, dict) else None


def _terminate_group_sync(proc: subprocess.Popen, label: str) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        proc.terminate()
    try:
        proc.wait(timeout=15)
        print(f"[R008-BF016] cleanup: {label} terminated own process group", flush=True)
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
        print(f"[R008-BF016] cleanup: {label} did not reap after SIGKILL", flush=True)


class KotlinDriver:
    """Kotlin/JVM driver（gradlew runHubTestDriver，stdin JSON 七 op 协议）。"""

    def __init__(self, proc: subprocess.Popen, stdout: LineReader, default_timeout: float):
        self.proc = proc
        self.stdout = stdout
        self.default_timeout = default_timeout
        self.instance_id: str | None = None
        self._seq = 0

    def _op_sync(self, op: str, args: dict[str, Any] | None, timeout: float) -> dict[str, Any]:
        self._seq += 1
        request_id = f"k-{self._seq}"
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps({"id": request_id, "op": op, "args": args or {}}) + "\n")
        self.proc.stdin.flush()
        deadline = time.monotonic() + timeout
        while True:
            line = self.stdout.next_line(deadline)
            if line is None:
                raise ScenarioFailure(
                    f"kotlin op {op} ({request_id}) not answered within {timeout:g}s "
                    f"(proc exit={self.proc.poll()})"
                )
            frame = _parse_json_line(line)
            if frame is None or frame.get("id") != request_id:
                continue
            has_result = "result" in frame
            has_error = "error" in frame
            if has_result == has_error:
                raise ScenarioFailure(f"kotlin op {op}: exactly one of result/error required: {frame}")
            if has_error:
                raise ScenarioFailure(f"kotlin op {op} error: {frame['error']}")
            result = frame["result"]
            if not isinstance(result, dict):
                raise ScenarioFailure(f"kotlin op {op}: result not an object: {result!r}")
            return result

    async def op(
        self, op: str, args: dict[str, Any] | None = None, timeout: float | None = None
    ) -> dict[str, Any]:
        return await asyncio.to_thread(self._op_sync, op, args, timeout or self.default_timeout)


class FlutterHost:
    """一个 flavor 的 Flutter 宿主（helper 进程 + forward 控制通道）。"""

    def __init__(self, flavor: dict[str, str], proc: subprocess.Popen, stdout: LineReader):
        self.flavor = flavor
        self.proc = proc
        self.stdout = stdout
        self.ready: dict[str, Any] | None = None
        self.forward_port: str | None = None

    @property
    def application_id(self) -> str:
        return self.flavor["application_id"]


class McpSessionPair:
    """两条真实 MCP SDK stdio 会话（各自经一条 stdio bridge 连中心 /mcp）。

    进程组隔离：bridge 子进程由 mcp SDK stdio_client 经 anyio.open_process
    创建，其内部已 start_new_session=True（site-packages/mcp/client/stdio
    核实），满足 BF024 进程组不变量。enter/exit 必须同一协程（anyio cancel
    scope 约束）——本协调器全部场景在单一测试协程内顺序驱动。
    """

    def __init__(self, hub_port: str, mcp_timeout: float):
        self.hub_port = hub_port
        self.mcp_timeout = mcp_timeout
        self.stack: contextlib.AsyncExitStack | None = None
        self.a: ClientSession | None = None
        self.b: ClientSession | None = None

    async def __aenter__(self) -> McpSessionPair:
        self.stack = contextlib.AsyncExitStack()
        uri = f"ws://127.0.0.1:{self.hub_port}/mcp"
        sessions: list[ClientSession] = []
        for _ in range(2):
            params = StdioServerParameters(
                env=dict(os.environ, PYTHONPATH=str(PYTHON_ROOT)),
                command=sys.executable,
                args=["-m", "debug_control_plane.hub.stdio_bridge", "--hub-uri", uri],
            )
            reader, writer = await self.stack.enter_async_context(stdio_client(params))
            session = await self.stack.enter_async_context(ClientSession(reader, writer))
            await asyncio.wait_for(session.initialize(), self.mcp_timeout)
            sessions.append(session)
        self.a, self.b = sessions
        return self

    async def __aexit__(self, *exc: Any) -> None:
        assert self.stack is not None
        await self.stack.__aexit__(*exc)


class HubE2E:
    """跨栈 e2e 协调器：serve + Kotlin driver + 双 Flutter 宿主 + 双 MCP 会话。"""

    def __init__(self, serial: str):
        if not serial:
            raise ScenarioFailure("DCP_TEST_DEVICE 未设置（正式路径由 ci/r008-hub-e2e.sh 注入）")
        self.serial = serial
        self.hub_ready_timeout = _env_int("DCP_E2E_HUB_READY_TIMEOUT", 15)
        self.control_timeout = _env_int("DCP_E2E_CONTROL_TIMEOUT", 10)
        self.mcp_timeout = _env_int("DCP_E2E_MCP_TIMEOUT", 60)
        self.kotlin_ready_timeout = _env_int("DCP_E2E_KOTLIN_READY_TIMEOUT", 600)
        self.flutter_ready_timeout = _env_int("DCP_E2E_FLUTTER_READY_TIMEOUT", 900)
        self.exit_timeout = _env_int("DCP_E2E_EXIT_TIMEOUT", 600)
        self.forced_exit_timeout = _env_int("DCP_E2E_FORCED_EXIT_TIMEOUT", 180)
        self.reconnect_timeout = _env_int("DCP_E2E_RECONNECT_TIMEOUT", 90)
        self.serve_attempts = _env_int("DCP_E2E_SERVE_ATTEMPTS", 5)
        self.waiting_poll_timeout = _env_int("DCP_E2E_WAITING_POLL_TIMEOUT", 5)
        self.event_burst = _env_int("DCP_E2E_EVENT_BURST", 20)
        self.serve_proc: subprocess.Popen | None = None
        self.kotlin: KotlinDriver | None = None
        self.hosts: list[FlutterHost] = []
        self.reverse_port: str | None = None
        self.checkpoints: list[tuple[str, bool, str]] = []

    # -- 场景记账 -----------------------------------------------------------

    def pass_scenario(self, tag: str, name: str, detail: str) -> None:
        self.checkpoints.append((f"{tag} {name}", True, detail))
        print(f"PASS [{tag}] {name} — {detail}", flush=True)

    def note(self, message: str) -> None:
        print(f"[R008-BF016] {message}", flush=True)

    # -- 进程与设备 ---------------------------------------------------------

    async def _adb(self, args: tuple[str, ...], check: bool = True) -> subprocess.CompletedProcess:
        return await asyncio.to_thread(_adb_run_sync, self.serial, args, check)

    async def _spawn_serve(self, port: int | None) -> str:
        """spawn --serve 子进程并等真实就绪：port 0 解析 stderr HUB_READY（server.py
        仅对动态端口输出该标记）；固定端口（重启重绑原端口）以 TCP 连接探测定
        就绪——真实网络级信号，非 sleep 猜测。占用时有界重试后显式失败。"""
        last = "no attempt"
        for attempt in range(1, self.serve_attempts + 1):
            command = [
                sys.executable,
                str(Path(__file__).resolve()),
                "--serve",
                "--host",
                "127.0.0.1",
                "--port",
                str(port if port is not None else 0),
            ]
            env = dict(os.environ)
            env["PYTHONPATH"] = str(PYTHON_ROOT) + (
                os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
            )
            # _terminate_group 按 killpg 清理，所有长生命周期子进程必须独占进程组
            self.serve_proc = subprocess.Popen(
                command,
                cwd=str(PYTHON_ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                start_new_session=True,
            )
            stderr = LineReader(self.serve_proc.stderr, "[serve] ", echo=True)
            stderr.start()
            try:
                if port:
                    await self._wait_port_listening(port)
                    return str(port)
                return await self._wait_hub_ready(stderr, attempt)
            except ScenarioFailure as failure:
                last = str(failure)
            await asyncio.to_thread(_terminate_group_sync, self.serve_proc, f"serve[attempt {attempt}]")
            self.serve_proc = None
            await asyncio.sleep(1.0)
        raise ScenarioFailure(f"serve failed to become ready: {last}")

    async def _wait_hub_ready(self, stderr: LineReader, attempt: int) -> str:
        deadline = time.monotonic() + self.hub_ready_timeout
        while True:
            line = await asyncio.to_thread(stderr.next_line, deadline)
            if line is None:
                raise ScenarioFailure(
                    f"HUB_READY not observed within {self.hub_ready_timeout}s "
                    f"(attempt {attempt}/{self.serve_attempts}, alive="
                    f"{self.serve_proc.poll() is None})"
                )
            match = HUB_READY_RE.match(line)
            if match:
                if match.group(1) != "127.0.0.1":
                    raise ScenarioFailure(f"hub bound unexpected host {match.group(1)}")
                return match.group(2)

    @staticmethod
    def _probe_port_sync(port: int) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                return True
        except OSError:
            return False

    async def _wait_port_listening(self, port: int) -> None:
        assert self.serve_proc is not None
        deadline = time.monotonic() + self.hub_ready_timeout
        while True:
            if await asyncio.to_thread(self._probe_port_sync, port):
                return
            code = self.serve_proc.poll()
            if code is not None:
                raise ScenarioFailure(f"serve exited {code} before binding port {port}")
            if time.monotonic() >= deadline:
                raise ScenarioFailure(
                    f"port {port} not listening within {self.hub_ready_timeout}s "
                    "(restart rebind stuck)"
                )
            await asyncio.sleep(0.2)

    async def _check_serial_online(self) -> None:
        proc = await self._adb(("get-state",), check=False)
        state = proc.stdout.strip()
        if proc.returncode != 0 or state != "device":
            raise ScenarioFailure(f"serial {self.serial} not online (state={state!r})")

    async def _make_reverse(self, hub_port: str) -> str:
        proc = await self._adb(("reverse", "tcp:0", f"tcp:{hub_port}"))
        assigned = proc.stdout.strip()
        if not re.fullmatch(r"\d+", assigned):
            raise ScenarioFailure(f"adb reverse tcp:0 did not report a port: {proc.stdout!r}")
        return assigned

    async def _start_kotlin(self, hub_port: str) -> KotlinDriver:
        self.note("starting Kotlin/JVM driver (./gradlew -q :kotlin:runHubTestDriver)")
        env = dict(os.environ)
        env["HUB_URL"] = f"ws://127.0.0.1:{hub_port}/app"
        env["HUB_INSTANCE_LABEL"] = KOTLIN_LABEL
        proc = subprocess.Popen(
            ["./gradlew", "-q", ":kotlin:runHubTestDriver"],
            cwd=str(REPO),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        stdout = LineReader(proc.stdout, "[kotlin] ", echo=True)
        stderr = LineReader(proc.stderr, "[kotlin-err] ", echo=True)
        stdout.start()
        stderr.start()
        driver = KotlinDriver(proc, stdout, self.control_timeout)
        deadline = time.monotonic() + self.kotlin_ready_timeout
        while True:
            line = await asyncio.to_thread(stdout.next_line, deadline)
            if line is None:
                raise ScenarioFailure(
                    f"kotlin ready not observed within {self.kotlin_ready_timeout:g}s "
                    f"(proc exit={proc.poll()})"
                )
            frame = _parse_json_line(line)
            if frame is None or frame.get("type") != "ready":
                continue
            if set(frame) != {"type", "instanceId"}:
                raise ScenarioFailure(f"kotlin ready JSON keys {sorted(frame)} != [instanceId, type]")
            if not INSTANCE_ID_RE.fullmatch(str(frame["instanceId"])):
                raise ScenarioFailure(
                    f"kotlin ready instanceId {frame['instanceId']!r} not 32 lowercase hex"
                )
            driver.instance_id = str(frame["instanceId"])
            self.note(f"kotlin driver ready: instanceId={driver.instance_id}")
            return driver

    async def _start_host(self, flavor: dict[str, str], reverse_port: str) -> FlutterHost:
        self.note(
            f"launching helper for flavor {flavor['flavor']} "
            f"(applicationId {flavor['application_id']})"
        )
        hub_url = f"ws://127.0.0.1:{reverse_port}/app"
        command = [
            "bash",
            str(HELPER),
            "integration",
            self.serial,
            FLUTTER_TEST_TARGET,
            "--flavor",
            flavor["flavor"],
            "--dart-define=DRIVER_MODE=external",
            f"--dart-define=HUB_URL={hub_url}",
            f"--dart-define=DRIVER_APP_ID={flavor['app_id']}",
            f"--dart-define=DRIVER_APP_NAME={flavor['app_name']}",
            f"--dart-define=DRIVER_DEVICE_ID={self.serial}",
            f"--dart-define=DRIVER_DEVICE_NAME={self.serial}",
            f"--dart-define=DRIVER_EXTERNAL_TIMEOUT_SECONDS={self.exit_timeout + 120}",
        ]
        proc = subprocess.Popen(
            command,
            cwd=str(REPO),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        reader = LineReader(proc.stdout, f"[{flavor['flavor']}] ", echo=True)
        reader.start()
        host = FlutterHost(flavor, proc, reader)
        deadline = time.monotonic() + self.flutter_ready_timeout
        while True:
            line = await asyncio.to_thread(reader.next_line, deadline)
            if line is None:
                raise ScenarioFailure(
                    f"{flavor['flavor']} ready not observed within "
                    f"{self.flutter_ready_timeout:g}s (proc exit={proc.poll()})"
                )
            frame = _parse_json_line(line)
            if frame is None or frame.get("type") != "ready":
                continue
            if set(frame) != {"type", "appId", "instanceId", "controlPort"}:
                raise ScenarioFailure(
                    f"{flavor['flavor']} ready JSON keys {sorted(frame)} != "
                    "[appId, controlPort, instanceId, type]"
                )
            if frame["appId"] != flavor["app_id"]:
                raise ScenarioFailure(
                    f"{flavor['flavor']} ready appId {frame['appId']!r} != {flavor['app_id']!r}"
                )
            if not INSTANCE_ID_RE.fullmatch(str(frame["instanceId"])):
                raise ScenarioFailure(
                    f"{flavor['flavor']} instanceId {frame['instanceId']!r} "
                    "is not 32 lowercase hex digits"
                )
            port = frame["controlPort"]
            if not isinstance(port, int) or not 0 < port < 65536:
                raise ScenarioFailure(f"{flavor['flavor']} controlPort invalid: {port!r}")
            host.ready = frame
            break
        installed = await self._adb(("shell", "pm", "path", flavor["application_id"]), check=False)
        if installed.returncode != 0 or "package:" not in installed.stdout:
            raise ScenarioFailure(
                f"applicationId {flavor['application_id']} not installed on {self.serial}"
            )
        self.note(f"{flavor['flavor']} ready: {json.dumps(host.ready)}")
        return host

    async def _forward(self, host: FlutterHost) -> str:
        assert host.ready is not None
        port = str(host.ready["controlPort"])
        proc = await self._adb(("forward", "tcp:0", f"tcp:{port}"))
        assigned = proc.stdout.strip()
        if not re.fullmatch(r"\d+", assigned):
            raise ScenarioFailure(f"adb forward tcp:0 did not report a port: {proc.stdout!r}")
        host.forward_port = assigned
        return assigned

    def _control_sync(self, host: FlutterHost, op: str, args: dict[str, Any], timeout: float) -> dict[str, Any]:
        assert host.forward_port is not None and host.ready is not None
        request_id = f"f-{host.flavor['flavor']}-{time.monotonic_ns()}"
        body = json.dumps({"id": request_id, "op": op, "args": args}).encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{host.forward_port}/",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ScenarioFailure(
                f"{host.flavor['flavor']} control {op} failed within {timeout:g}s "
                f"(no retry): {error!r}"
            ) from None
        try:
            reply = json.loads(raw or b"{}")
        except ValueError:
            raise ScenarioFailure(
                f"{host.flavor['flavor']} control {op}: non-JSON reply {raw!r}"
            ) from None
        if not isinstance(reply, dict):
            raise ScenarioFailure(f"{host.flavor['flavor']} control {op}: reply not an object")
        if reply.get("id") != request_id:
            raise ScenarioFailure(
                f"{host.flavor['flavor']} control {op}: id mismatch {reply.get('id')!r}"
            )
        has_result = "result" in reply
        has_error = "error" in reply
        if has_result == has_error:
            raise ScenarioFailure(
                f"{host.flavor['flavor']} control {op}: exactly one of result/error required"
            )
        if has_error:
            raise ScenarioFailure(f"{host.flavor['flavor']} control {op} error: {reply['error']}")
        result = reply["result"]
        if not isinstance(result, dict):
            raise ScenarioFailure(f"{host.flavor['flavor']} control {op}: result not an object")
        return result

    async def host_op(
        self, host: FlutterHost, op: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._control_sync, host, op, args or {}, self.control_timeout
        )

    # -- MCP 助手 -----------------------------------------------------------

    async def _call(
        self, client: ClientSession, name: str, args: dict[str, Any], *, expect_error: bool = False
    ) -> dict[str, Any]:
        try:
            result = await asyncio.wait_for(client.call_tool(name, args), self.mcp_timeout)
        except asyncio.TimeoutError:
            raise ScenarioFailure(f"MCP tool {name} not answered within {self.mcp_timeout}s") from None
        payload = json.loads(result.content[0].text)
        if result.isError != expect_error:
            state = "expected error, got success" if expect_error else "unexpected error"
            raise ScenarioFailure(f"MCP tool {name} {state}: {payload}")
        return payload

    async def _select(self, client: ClientSession, instance_id: str) -> int:
        payload = await self._call(client, "select_instance", {"instance_id": instance_id})
        epoch = payload.get("binding_epoch")
        if type(epoch) is not int:
            raise ScenarioFailure(f"select_instance did not return binding_epoch: {payload!r}")
        # select 原子递增 epoch 并广播 tools/list_changed；MCP SDK lowlevel server
        # 以缓存 schema 校验 tools/call 入参（动态工具携带 binding_epoch const），
        # 选择后必须重取 tools/list 刷新服务端缓存与客户端 consts——协议语义
        # 即「绑定视图按需实时刷新」（每次 tools/list 实时请求 App snapshot）。
        await self._list_tools(client)
        return epoch

    async def _list_instances(self, client: ClientSession) -> dict[str, dict[str, Any]]:
        payload = await self._call(client, "list_instances", {})
        if not isinstance(payload, list):
            raise ScenarioFailure(f"list_instances payload not a list: {payload!r}")
        return {str(item["instance_id"]): item for item in payload}

    async def _list_capabilities(
        self, client: ClientSession, epoch: int
    ) -> dict[str, Any]:
        return await self._call(client, "list_capabilities", {"binding_epoch": epoch})

    async def _list_tools(self, client: ClientSession) -> dict[str, dict[str, Any]]:
        result = await asyncio.wait_for(client.list_tools(), self.mcp_timeout)
        return {tool.name: tool.inputSchema for tool in result.tools}

    async def _provider_call(
        self, client: ClientSession, tool: str, epoch: int
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """实时快照后按当前 schema consts 调 provider 工具（返回 payload 与 schema）。"""
        schemas = await self._list_tools(client)
        if tool not in schemas:
            raise ScenarioFailure(f"provider tool {tool} not in live tool list: {sorted(schemas)}")
        schema = schemas[tool]
        payload = await self._call(client, tool, _tool_args(schema, epoch))
        return payload, schema

    async def _get_state(self, client: ClientSession, epoch: int, device_id: str) -> dict[str, Any]:
        return await self._call(client, "get_state", {"binding_epoch": epoch, "device_id": device_id})

    async def _read_resource(
        self,
        client: ClientSession,
        epoch: int,
        device_id: str,
        capability_id: str,
        path: list[str],
    ) -> dict[str, Any]:
        return await self._call(
            client,
            "read_resource",
            {
                "binding_epoch": epoch,
                "device_id": device_id,
                "capability_id": capability_id,
                "resource_path": path,
            },
        )

    async def _subscribe(
        self, client: ClientSession, epoch: int, device_id: str, event_types: list[str]
    ) -> dict[str, Any]:
        return await self._call(
            client,
            "subscribe_events",
            {"binding_epoch": epoch, "device_id": device_id, "event_types": event_types},
        )

    async def _subscribe_error(
        self, client: ClientSession, epoch: int, device_id: str, event_types: list[str]
    ) -> dict[str, Any]:
        return await self._call(
            client,
            "subscribe_events",
            {"binding_epoch": epoch, "device_id": device_id, "event_types": event_types},
            expect_error=True,
        )

    async def _poll(self, fn: Any, predicate: Any, timeout: float, what: str) -> Any:
        deadline = time.monotonic() + timeout
        while True:
            value = await fn()
            if predicate(value):
                return value
            if time.monotonic() >= deadline:
                raise ScenarioFailure(f"{what}: condition not reached within {timeout:g}s (last={value!r})")
            await asyncio.sleep(0.1)

    async def _poll_inflight(
        self, fn: Any, predicate: Any, timeout: float, what: str, inflight: asyncio.Task[Any]
    ) -> Any:
        """poll + 失败时转储在途任务结局（诊断注入点：区分未到达 vs 已失败）。"""
        try:
            return await self._poll(fn, predicate, timeout, what)
        except ScenarioFailure:
            if inflight.done():
                exc = inflight.exception()
                if exc is not None:
                    self.note(f"inflight task already failed: {exc!r}")
                else:
                    self.note(f"inflight task already completed: {inflight.result()!r}")
            else:
                self.note("inflight task still pending at poll timeout")
                try:
                    outcome = await asyncio.wait_for(asyncio.shield(inflight), 5.0)
                    self.note(f"inflight task completed late during diagnosis: {outcome!r}")
                except asyncio.TimeoutError:
                    self.note("inflight task unanswered for another 5s (hub request timeout is 10s)")
                except Exception as exc:  # noqa: BLE001 — 诊断输出
                    self.note(f"inflight task raised during diagnosis: {exc!r}")
            raise

    def _waiting(self, snapshot: dict[str, Any]) -> int:
        value = snapshot.get("waitingHandlers")
        if type(value) is not int:
            raise ScenarioFailure(f"snapshot has no waitingHandlers: {snapshot!r}")
        return value

    # -- 主流程 -------------------------------------------------------------

    async def run(self) -> int:
        try:
            await self._run_scenarios()
        except ScenarioFailure as failure:
            self.checkpoints.append(("failure", False, str(failure)))
            print(f"FAIL: {failure}", flush=True)
            return 1
        except Exception as failure:  # noqa: BLE001 — 显式失败并保留清理
            self.checkpoints.append(("failure", False, repr(failure)))
            print(f"FAIL: unexpected coordinator failure: {failure!r}", flush=True)
            return 1
        finally:
            await self._cleanup()
        failures = sum(1 for _, ok, _ in self.checkpoints if not ok)
        passed = sum(1 for _, ok, _ in self.checkpoints if ok)
        print(f"[R008-BF016] summary: {passed} passed, {failures} failed", flush=True)
        return 1 if failures else 0

    async def _run_scenarios(self) -> None:
        # -- 场景 1/9：中心 port 0 + 实际地址 + 测试自有 reverse -----------------
        hub_port = await self._spawn_serve(None)
        self.pass_scenario(
            "s1", "hub-port0-ready", f"serve subprocess HUB_READY on 127.0.0.1:{hub_port}"
        )
        await self._check_serial_online()
        self.pass_scenario("s1", "serial-online", f"serial {self.serial} state=device")
        self.reverse_port = await self._make_reverse(hub_port)
        self.note(f"reverse: device tcp:{self.reverse_port} -> host tcp:{hub_port} (own mapping)")
        self.pass_scenario(
            "s9", "adb-reverse", f"device tcp:{self.reverse_port} -> host tcp:{hub_port}"
        )

        # -- 场景 1/2：Kotlin driver 真实 ready（stdin JSON 协议） ----------------
        self.kotlin = await self._start_kotlin(hub_port)
        self.pass_scenario(
            "s1", "kotlin-real-ready",
            f"gradle driver connected, ready instanceId={self.kotlin.instance_id}",
        )

        # -- 场景 8：双 applicationId 同设备安装启动 ----------------------------
        for flavor in FLAVORS:
            self.hosts.append(await self._start_host(flavor, self.reverse_port))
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
                raise ScenarioFailure(f"{label} values not distinct: {values}")
        self.pass_scenario(
            "s8", "two-flavors-ready",
            f"two applicationIds installed with distinct appId/instanceId/controlPort "
            f"({instance_ids})",
        )

        # -- 场景 9：controlPort 由 ready 取得后 adb forward tcp:0 ---------------
        for host in self.hosts:
            local = await self._forward(host)
            self.note(
                f"{host.flavor['flavor']} forward tcp:{local} -> "
                f"tcp:{host.ready['controlPort']} (own mapping)"
            )
        self.pass_scenario(
            "s9", "adb-forward-from-ready",
            "forwards " + ", ".join(f"tcp:{h.forward_port}" for h in self.hosts),
        )

        # -- 场景 2：两端 id 关联（未知 op 同 id error，单请求有界） --------------
        assert self.kotlin is not None
        try:
            await self.kotlin.op("nope")
            raise ScenarioFailure("kotlin unknown op unexpectedly succeeded")
        except ScenarioFailure as failure:
            if "unsupported_op" not in str(failure):
                raise
        try:
            await self.host_op(self.hosts[0], "nope")
            raise ScenarioFailure("flutter unknown op unexpectedly succeeded")
        except ScenarioFailure as failure:
            if "unsupported_op" not in str(failure):
                raise
        self.pass_scenario(
            "s2", "same-id-error-paths",
            "kotlin stdin + flutter HTTP control both reply same-id error for unknown op "
            f"within {self.control_timeout:g}s bound",
        )

        # -- 场景 3/8：双会话、三实例、状态回调 ----------------------------------
        async with McpSessionPair(hub_port, self.mcp_timeout) as pair:
            await self._phase_bindings_and_callbacks(pair)
            await self._phase_registry_revision(pair)
            await self._phase_epoch_race(pair)
            await self._phase_events(pair)
            await self._phase_fault_injection(pair)

        # -- 故障注入：中心重启 ---------------------------------------------------
        hub_port = await self._restart_hub(hub_port)

        # -- 场景 10 尾段：重连登记、恢复、多实例 exit 与 hub 侧离线 ---------------
        async with McpSessionPair(hub_port, self.mcp_timeout) as pair:
            await self._phase_restart_recovery_and_exit(pair)

    # -- 场景 3：三实例注册、双会话绑定与状态回调 -------------------------------

    async def _phase_bindings_and_callbacks(self, pair: McpSessionPair) -> None:
        assert self.kotlin is not None and self.kotlin.instance_id is not None
        client_a, client_b = pair.a, pair.b
        listing = await self._list_instances(client_a)
        by_app: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
        for instance_id, item in listing.items():
            by_app[(str(item["device_id"]), str(item["app_id"]))] = (instance_id, item)
        expected = {
            (KOTLIN_DEVICE_ID, KOTLIN_APP_ID),
            (self.serial, FLAVORS[0]["app_id"]),
            (self.serial, FLAVORS[1]["app_id"]),
        }
        if set(by_app) != expected:
            raise ScenarioFailure(f"list_instances identities {sorted(by_app)} != {sorted(expected)}")
        if len(set(listing)) != 3:
            raise ScenarioFailure(f"expected 3 distinct instance ids, got {sorted(listing)}")
        for instance_id, item in listing.items():
            if not INSTANCE_ID_RE.fullmatch(instance_id) or item.get("online") is not True:
                raise ScenarioFailure(f"instance {instance_id} not online/32hex: {item!r}")
        kotlin_id, kotlin_item = by_app[(KOTLIN_DEVICE_ID, KOTLIN_APP_ID)]
        alpha_id, _ = by_app[(self.serial, FLAVORS[0]["app_id"])]
        beta_id, _ = by_app[(self.serial, FLAVORS[1]["app_id"])]
        if kotlin_item.get("app_name") != KOTLIN_LABEL:
            raise ScenarioFailure(
                f"kotlin app_name {kotlin_item.get('app_name')!r} != label {KOTLIN_LABEL!r}"
            )
        if kotlin_id != self.kotlin.instance_id:
            raise ScenarioFailure(
                f"kotlin registry id {kotlin_id} != driver ready instanceId {self.kotlin.instance_id}"
            )
        self.pass_scenario(
            "s1", "three-instances-online",
            f"kotlin={kotlin_id} alpha={alpha_id} beta={beta_id} all online via list_instances",
        )

        epoch_a = await self._select(client_a, kotlin_id)
        epoch_b = await self._select(client_b, alpha_id)
        self.note(f"session A -> kotlin epoch={epoch_a}; session B -> alpha epoch={epoch_b}")

        schemas_a = await self._list_tools(client_a)
        if set(schemas_a) != STATIC_TOOLS | {KOTLIN_FIXTURE_TOOL}:
            raise ScenarioFailure(f"session A (kotlin) tool view unexpected: {sorted(schemas_a)}")
        for name in ("get_state", "subscribe_events"):
            const = schemas_a[name].get("properties", {}).get("binding_epoch", {}).get("const")
            if const != epoch_a:
                raise ScenarioFailure(f"{name} schema binding_epoch const {const!r} != {epoch_a}")
        schemas_b = await self._list_tools(client_b)
        if set(schemas_b) != STATIC_TOOLS | {FLUTTER_PAGE_TOOL}:
            raise ScenarioFailure(f"session B (alpha) tool view unexpected: {sorted(schemas_b)}")
        const_b = schemas_b[FLUTTER_PAGE_TOOL].get("properties", {}).get("binding_epoch", {}).get("const")
        if const_b != epoch_b:
            raise ScenarioFailure(f"flutter tool binding_epoch const {const_b!r} != {epoch_b}")

        state = await self._get_state(client_a, epoch_a, KOTLIN_DEVICE_ID)
        if state.get("instance_id") != kotlin_id or state.get("binding_epoch") != epoch_a:
            raise ScenarioFailure(f"get_state attribution wrong: {state!r}")
        if state.get("result", {}).get("fixtureLabel") != KOTLIN_LABEL:
            raise ScenarioFailure(f"kotlin aggregate state missing identity: {state!r}")

        provider, _ = await self._provider_call(client_a, KOTLIN_FIXTURE_TOOL, epoch_a)
        if provider.get("instance_id") != kotlin_id or provider.get("binding_epoch") != epoch_a:
            raise ScenarioFailure(f"provider attribution wrong: {provider!r}")
        if provider.get("result", {}).get("fixtureLabel") != KOTLIN_LABEL:
            raise ScenarioFailure(f"kotlin provider state missing identity: {provider!r}")

        resource = await self._read_resource(
            client_a, epoch_a, KOTLIN_DEVICE_ID, KOTLIN_FIXTURE_CAP_ID, ["fixture"]
        )
        if resource.get("instance_id") != kotlin_id or resource.get("binding_epoch") != epoch_a:
            raise ScenarioFailure(f"read_resource attribution wrong: {resource!r}")
        if resource.get("result", {}).get("fixtureLabel") != KOTLIN_LABEL:
            raise ScenarioFailure(f"kotlin read_resource state missing identity: {resource!r}")

        beta_baseline = self._waiting(await self.host_op(self.hosts[1], "snapshot"))
        provider_b, _ = await self._provider_call(client_b, FLUTTER_PAGE_TOOL, epoch_b)
        if provider_b.get("instance_id") != alpha_id or provider_b.get("binding_epoch") != epoch_b:
            raise ScenarioFailure(f"session B provider attribution wrong: {provider_b!r}")
        alpha_state = provider_b.get("result", {})
        if alpha_state.get("appId") != FLAVORS[0]["app_id"] or not alpha_state.get("pageId"):
            raise ScenarioFailure(f"alpha page state missing identity: {alpha_state!r}")
        beta_after = self._waiting(await self.host_op(self.hosts[1], "snapshot"))
        if beta_baseline != 0 or beta_after != 0:
            raise ScenarioFailure(
                f"beta waitingHandlers changed while idle (cross-talk): {beta_baseline}->{beta_after}"
            )
        self.pass_scenario(
            "s3", "two-sessions-bound-state-callbacks",
            "A(kotlin)/B(alpha) provider+get_state+read_resource return per-instance "
            "instance_id/binding_epoch with identity-bearing state; B-side waitingHandlers==0",
        )
        self._ids = (kotlin_id, alpha_id, beta_id)

    # -- 场景 3 尾：registryRevision 随注册/注销前进 ----------------------------

    async def _phase_registry_revision(self, pair: McpSessionPair) -> None:
        assert self.kotlin is not None
        kotlin_id, alpha_id, _beta_id = self._ids
        client_a, client_b = pair.a, pair.b
        epoch_a = await self._select(client_a, kotlin_id)
        epoch_b = await self._select(client_b, alpha_id)

        before_b = await self._list_capabilities(client_b, epoch_b)
        revision_before = before_b.get("registryRevision")
        page_before = [
            cap
            for cap in before_b.get("capabilities", [])
            if cap.get("id") == FLUTTER_PAGE_CAP_ID
        ]
        if type(revision_before) is not int or not page_before:
            raise ScenarioFailure(f"alpha snapshot lacks registryRevision/page cap: {before_b!r}")

        await self.host_op(self.hosts[0], "setPage", {"pageId": "e2e-page-2"})
        after_b = await self._list_capabilities(client_b, epoch_b)
        revision_after = after_b.get("registryRevision")
        page_after = [
            cap for cap in after_b.get("capabilities", []) if cap.get("id") == FLUTTER_PAGE_CAP_ID
        ]
        if type(revision_after) is not int or revision_after <= revision_before:
            raise ScenarioFailure(
                f"alpha registryRevision did not advance over setPage: "
                f"{revision_before} -> {revision_after}"
            )
        if not page_after or page_after[0].get("pageId") != "e2e-page-2":
            raise ScenarioFailure(f"alpha page capability not swapped: {after_b!r}")

        before_a = await self._list_capabilities(client_a, epoch_a)
        kotlin_rev_before = before_a.get("registryRevision")
        if type(kotlin_rev_before) is not int:
            raise ScenarioFailure(f"kotlin snapshot lacks registryRevision: {before_a!r}")
        await self.kotlin.op("setPage", {"pageId": "k-e2e-page"})
        after_a = await self._list_capabilities(client_a, epoch_a)
        kotlin_rev_after = after_a.get("registryRevision")
        if type(kotlin_rev_after) is not int or kotlin_rev_after <= kotlin_rev_before:
            raise ScenarioFailure(
                f"kotlin registryRevision did not advance over setPage: "
                f"{kotlin_rev_before} -> {kotlin_rev_after}"
            )
        self.pass_scenario(
            "s3", "registry-revision-advances",
            f"registryRevision (snapshotResult via MCP) advanced on re-register: "
            f"alpha {revision_before}->{revision_after}, kotlin {kotlin_rev_before}->{kotlin_rev_after}",
        )

    # -- 场景 4：epoch 竞态两层 --------------------------------------------------

    async def _phase_epoch_race(self, pair: McpSessionPair) -> None:
        assert self.kotlin is not None
        kotlin_id, alpha_id, beta_id = self._ids
        client_a = pair.a

        # (a) 旋转 1（合同原文：pause Kotlin 挂起 state 处理，调用在途）
        epoch_a1 = await self._select(client_a, kotlin_id)
        await self.kotlin.op("pause")
        inflight = asyncio.create_task(self._get_state(client_a, epoch_a1, KOTLIN_DEVICE_ID))
        await self._poll_inflight(
            lambda: self.kotlin.op("snapshot"),
            lambda snap: self._waiting(snap) >= 1,
            self.waiting_poll_timeout,
            "kotlin in-flight get_state never reached the paused handler", inflight,
        )
        epoch_a2 = await self._select(client_a, beta_id)
        await self.kotlin.op("resume")
        late = await inflight
        if late.get("instance_id") != kotlin_id or late.get("binding_epoch") != epoch_a1:
            raise ScenarioFailure(f"late result not pinned to kotlin/old epoch: {late!r}")
        if late.get("result", {}).get("fixtureLabel") != KOTLIN_LABEL:
            raise ScenarioFailure(f"late result state wrong: {late!r}")
        beta_waiting = self._waiting(await self.host_op(self.hosts[1], "snapshot"))
        if beta_waiting != 0:
            raise ScenarioFailure(f"new target (beta) received mis-delivered call: {beta_waiting}")
        await self._poll(
            lambda: self.kotlin.op("snapshot"),
            lambda snap: self._waiting(snap) == 0,
            self.waiting_poll_timeout,
            "kotlin paused handler did not drain after resume",
        )
        self.pass_scenario(
            "s4", "inflight-pinned-kotlin",
            f"paused kotlin get_state returned late with instance_id=kotlin binding_epoch={epoch_a1} "
            f"after reselect to beta (epoch={epoch_a2}); beta waitingHandlers==0",
        )

        # (a) 旋转 2（评估方约束：无错投观察侧排 Kotlin 实例）
        await self.host_op(self.hosts[1], "pause")
        inflight2 = asyncio.create_task(self._provider_call(client_a, FLUTTER_PAGE_TOOL, epoch_a2))
        await self._poll_inflight(
            lambda: self.host_op(self.hosts[1], "snapshot"),
            lambda snap: self._waiting(snap) >= 1,
            self.waiting_poll_timeout,
            "beta in-flight provider call never reached the paused handler", inflight2,
        )
        epoch_a3 = await self._select(client_a, kotlin_id)
        await self.host_op(self.hosts[1], "resume")
        late2, _schema = await inflight2
        if late2.get("instance_id") != beta_id or late2.get("binding_epoch") != epoch_a2:
            raise ScenarioFailure(f"late result not pinned to beta/old epoch: {late2!r}")
        kotlin_waiting = self._waiting(await self.kotlin.op("snapshot"))
        if kotlin_waiting != 0:
            raise ScenarioFailure(f"new target (kotlin) received mis-delivered call: {kotlin_waiting}")
        await self._poll(
            lambda: self.host_op(self.hosts[1], "snapshot"),
            lambda snap: self._waiting(snap) == 0,
            self.waiting_poll_timeout,
            "beta paused handler did not drain after resume",
        )
        self.pass_scenario(
            "s4", "inflight-pinned-flutter",
            f"paused beta provider call returned late with instance_id=beta binding_epoch={epoch_a2} "
            f"after reselect to kotlin (epoch={epoch_a3}); kotlin waitingHandlers==0",
        )

        # (b) 旧视图失效：旧 epoch 查询/调用被拒（binding_changed），新 epoch 得新数据
        await self._list_capabilities(client_a, epoch_a3)
        epoch_a4 = await self._select(client_a, alpha_id)
        rejected = await self._call(
            client_a, "list_capabilities", {"binding_epoch": epoch_a3}, expect_error=True
        )
        if rejected.get("error") != "binding_changed":
            raise ScenarioFailure(f"old-epoch list_capabilities not binding_changed: {rejected!r}")
        rejected_tool = await self._call(
            client_a, KOTLIN_FIXTURE_TOOL, {"binding_epoch": epoch_a3}, expect_error=True
        )
        if rejected_tool.get("error") != "binding_changed":
            raise ScenarioFailure(f"old-epoch provider call not binding_changed: {rejected_tool!r}")
        fresh, _ = await self._provider_call(client_a, FLUTTER_PAGE_TOOL, epoch_a4)
        if fresh.get("instance_id") != alpha_id or fresh.get("binding_epoch") != epoch_a4:
            raise ScenarioFailure(f"fresh alpha call attribution wrong: {fresh!r}")
        if fresh.get("result", {}).get("pageId") != "e2e-page-2":
            raise ScenarioFailure(f"fresh alpha call returned stale data: {fresh!r}")
        epoch_b_check = await self._select(pair.b, alpha_id)
        unaffected, _ = await self._provider_call(pair.b, FLUTTER_PAGE_TOOL, epoch_b_check)
        if unaffected.get("instance_id") != alpha_id:
            raise ScenarioFailure(f"session B disturbed by session A reselect: {unaffected!r}")
        self.pass_scenario(
            "s4", "old-epoch-rejected",
            f"epoch {epoch_a3} view rejected binding_changed after reselect to {epoch_a4}; "
            "fresh epoch returns alpha data; session B unaffected",
        )

    # -- 场景 5：事件 ack、收集、安静 1s、≤16、断线释放 -------------------------

    async def _phase_events(self, pair: McpSessionPair) -> None:
        assert self.kotlin is not None
        kotlin_id, alpha_id, beta_id = self._ids
        client_a, client_b = pair.a, pair.b
        epoch_a = await self._select(client_a, kotlin_id)

        # 真实 subscribed + emit 收集（payload 归属正确），有界重试
        collected: list[Any] = []
        for attempt in range(3):
            task = asyncio.create_task(
                self._subscribe(client_a, epoch_a, KOTLIN_DEVICE_ID, [KOTLIN_EVENT_TYPE])
            )
            await asyncio.sleep(0.3)
            observed = await self.kotlin.op("emit")
            if observed.get("type") != KOTLIN_EVENT_TYPE:
                raise ScenarioFailure(f"kotlin emit not observed upstream: {observed!r}")
            payload = await task
            if payload.get("instance_id") != kotlin_id or payload.get("binding_epoch") != epoch_a:
                raise ScenarioFailure(f"subscribe attribution wrong: {payload!r}")
            collected = payload.get("result") or []
            if collected:
                break
            self.note(f"emit race lost on attempt {attempt + 1}/3, retrying")
        if not collected or any(e.get("type") != KOTLIN_EVENT_TYPE for e in collected):
            raise ScenarioFailure(f"event collection wrong: {collected!r}")

        quiet = await self._subscribe(client_a, epoch_a, KOTLIN_DEVICE_ID, [KOTLIN_EVENT_TYPE])
        if quiet.get("result") != []:
            raise ScenarioFailure(f"quiet window did not return empty: {quiet!r}")

        # ≤16 上限：窗口内连发 burst 数量事件，单次收集不得超过 16（或队列打满
        # 显式 subscription_overflow——两者都证明上限遵守）。
        detail = ""
        for _attempt in range(2):
            burst_task = asyncio.create_task(
                self._subscribe(client_a, epoch_a, KOTLIN_DEVICE_ID, [KOTLIN_EVENT_TYPE])
            )
            for _ in range(self.event_burst):
                await self.kotlin.op("emit")
            try:
                burst = await burst_task
                events = burst.get("result") or []
                if len(events) < 1:
                    self.note("burst window fully missed the emit train, retrying once")
                    continue
                if len(events) > 16:
                    raise ScenarioFailure(f"burst collection exceeded the 16 cap: {len(events)}")
                detail = f"{len(events)} events collected"
            except ScenarioFailure as failure:
                if "subscription_overflow" not in str(failure):
                    raise
                detail = "subscription_overflow raised (queue cap hit)"
            break
        if not detail:
            raise ScenarioFailure("burst subscription never observed an event within two attempts")
        self.pass_scenario(
            "s5", "event-ack-collect-quiet-cap",
            f"subscribed confirmed, emit collected ({KOTLIN_EVENT_TYPE}), quiet 1s empty, "
            f"burst of {self.event_burst} capped: {detail}",
        )

        # 确认窗口内断开目标实例：connection_lost 明确失败并释放，后续可重建
        epoch_b = await self._select(client_b, beta_id)
        dying = asyncio.create_task(
            self._subscribe_error(client_b, epoch_b, self.serial, ["driver_event"])
        )
        await asyncio.sleep(0.3)
        await self._adb(("shell", "am", "force-stop", FLAVORS[1]["application_id"]))
        broken = await dying
        if broken.get("error") != "connection_lost":
            raise ScenarioFailure(f"subscription over dead socket not connection_lost: {broken!r}")
        if broken.get("outcome_unknown") is not True:
            raise ScenarioFailure(f"connection_lost must be outcome_unknown: {broken!r}")
        rebuilt = await self._subscribe(client_a, epoch_a, KOTLIN_DEVICE_ID, [KOTLIN_EVENT_TYPE])
        if rebuilt.get("result") != []:
            raise ScenarioFailure(f"rebuilt subscription not clean: {rebuilt!r}")
        beta_exit = await self._await_host_exit(self.hosts[1], self.forced_exit_timeout, expect_zero=False)
        self.pass_scenario(
            "s5", "connection-lost-released-rebuilt",
            f"subscribe over force-stopped beta -> connection_lost/outcome_unknown; fresh "
            f"subscription rebuilt cleanly; beta helper exited {beta_exit}",
        )
        # subscription_timeout 错误码语义归属：hub 既有单元测试与协议 fixtures 固化
        #（已知约束 6：原生客户端同步回 subscribed，跨栈无注入通道）。

    # -- 场景 10 跨栈投影：未确认 handler 超时、迟到丢弃、多实例退出 -------------

    async def _phase_fault_injection(self, pair: McpSessionPair) -> None:
        _kotlin_id, alpha_id, _beta_id = self._ids
        client_b = pair.b

        # pause 挂起已获准 handler（未确认）→ 调用超时 request_timeout/outcome_unknown
        epoch_b = await self._select(client_b, alpha_id)
        schemas = await self._list_tools(client_b)
        args = _tool_args(schemas[FLUTTER_PAGE_TOOL], epoch_b)
        await self.host_op(self.hosts[0], "pause")
        stalled = asyncio.create_task(
            self._call(client_b, FLUTTER_PAGE_TOOL, args, expect_error=True)
        )
        await self._poll_inflight(
            lambda: self.host_op(self.hosts[0], "snapshot"),
            lambda snap: self._waiting(snap) >= 1,
            self.waiting_poll_timeout,
            "alpha stalled provider call never reached the paused handler", stalled,
        )
        timed_out = await stalled  # 中心 10s request timeout（设计值，整段等待）
        if timed_out.get("error") != "request_timeout":
            raise ScenarioFailure(f"paused handler call did not time out: {timed_out!r}")
        if timed_out.get("outcome_unknown") is not True:
            raise ScenarioFailure(f"request_timeout must be outcome_unknown: {timed_out!r}")
        await self.host_op(self.hosts[0], "resume")
        await self._poll(
            lambda: self.host_op(self.hosts[0], "snapshot"),
            lambda snap: self._waiting(snap) == 0,
            self.waiting_poll_timeout,
            "alpha paused handler did not drain after resume",
        )
        await asyncio.sleep(1.0)  # 迟到响应帧到达并被中心丢弃（expected 键已失）
        fresh = await self._call(client_b, FLUTTER_PAGE_TOOL, args)
        if fresh.get("instance_id") != alpha_id or fresh.get("binding_epoch") != epoch_b:
            raise ScenarioFailure(f"post-timeout fresh call attribution wrong: {fresh!r}")
        if fresh.get("result", {}).get("pageId") != "e2e-page-2":
            raise ScenarioFailure(f"post-timeout fresh call stale/corrupted: {fresh!r}")
        self.pass_scenario(
            "s10", "unconfirmed-handler-timeout-drop",
            "paused handler call -> request_timeout/outcome_unknown (no replay); late response "
            "dropped after resume; fresh call with new requestId completes correctly",
        )

    # -- 中心重启 + 场景 1/10 尾段：重连登记、恢复、有序退出 ----------------------

    async def _restart_hub(self, hub_port: str) -> str:
        assert self.serve_proc is not None
        self.note(f"restarting hub on same port {hub_port}")
        await asyncio.to_thread(_terminate_group_sync, self.serve_proc, "serve[restart]")
        self.serve_proc = None
        port = await self._spawn_serve(int(hub_port))
        self.pass_scenario("s1", "hub-restarted-same-port", f"serve rebound 127.0.0.1:{port}")
        return port

    async def _phase_restart_recovery_and_exit(self, pair: McpSessionPair) -> None:
        assert self.kotlin is not None and self.kotlin.instance_id is not None
        kotlin_id, alpha_id, beta_id = self._ids
        client_a, client_b = pair.a, pair.b

        async def wait_online() -> dict[str, dict[str, Any]]:
            deadline = time.monotonic() + self.reconnect_timeout
            while True:
                listing = await self._list_instances(client_a)
                online = {item["instance_id"] for item in listing.values() if item.get("online")}
                if {kotlin_id, alpha_id} <= online:
                    return listing
                if time.monotonic() >= deadline:
                    raise ScenarioFailure(
                        f"instances did not re-register within {self.reconnect_timeout}s: {listing!r}"
                    )
                await asyncio.sleep(1.0)

        listing = await wait_online()
        if listing.get(beta_id, {}).get("online"):
            raise ScenarioFailure("force-stopped beta unexpectedly online after restart")
        # 重启后的注册表是全新进程内的空表：只有重连重登记的实例出现——
        # beta 进程已在重启前死亡，不得残留任何条目。
        if set(listing) != {kotlin_id, alpha_id} or beta_id in listing:
            raise ScenarioFailure(f"unexpected instance set after restart: {sorted(listing)}")
        self.pass_scenario(
            "s1", "auto-reregister-after-restart",
            "kotlin+alpha re-registered with same instance_ids after hub restart; beta offline",
        )

        epoch_a = await self._select(client_a, kotlin_id)
        state = await self._get_state(client_a, epoch_a, KOTLIN_DEVICE_ID)
        if state.get("result", {}).get("fixtureLabel") != KOTLIN_LABEL:
            raise ScenarioFailure(f"post-restart kotlin state wrong: {state!r}")
        epoch_b = await self._select(client_b, alpha_id)
        fresh, _ = await self._provider_call(client_b, FLUTTER_PAGE_TOOL, epoch_b)
        if fresh.get("instance_id") != alpha_id or fresh.get("result", {}).get("pageId") != "e2e-page-2":
            raise ScenarioFailure(f"post-restart alpha provider call wrong: {fresh!r}")
        quiet = await self._subscribe(client_a, epoch_a, KOTLIN_DEVICE_ID, [KOTLIN_EVENT_TYPE])
        if quiet.get("result") != []:
            raise ScenarioFailure(f"post-restart subscription not clean: {quiet!r}")
        self.pass_scenario(
            "s1", "sessions-reselect-recover",
            "new sessions reselected kotlin/alpha; state + provider + subscription recovered",
        )

        # 多实例 exit：有序清理 + hub 侧离线（beta 已因 force-stop 离线）
        await self.host_op(self.hosts[0], "exit")
        alpha_exit = await self._await_host_exit(self.hosts[0], self.exit_timeout, expect_zero=True)
        listing = await self._list_instances(client_a)
        if listing.get(alpha_id, {}).get("online"):
            raise ScenarioFailure("alpha still online after orderly exit")
        await self.kotlin.op("disconnect")
        listing = await self._list_instances(client_a)
        if listing.get(kotlin_id, {}).get("online"):
            raise ScenarioFailure("kotlin still online after disconnect op")
        await self.kotlin.op("exit")
        kotlin_exit = await self._await_proc_exit(
            self.kotlin.proc, self.exit_timeout, "kotlin gradle"
        )
        if kotlin_exit != 0:
            raise ScenarioFailure(f"kotlin gradle exit code {kotlin_exit}")
        listing = await self._list_instances(client_a)
        if listing.get(kotlin_id, {}).get("online") or listing.get(beta_id, {}).get("online"):
            raise ScenarioFailure(f"instances not offline after exits: {listing!r}")
        self.pass_scenario(
            "s10", "multi-instance-exit-offline",
            f"alpha exit (helper {alpha_exit}) -> offline; kotlin disconnect -> offline, "
            f"exit (gradle {kotlin_exit}) -> offline; beta offline since force-stop",
        )

    async def _await_host_exit(self, host: FlutterHost, timeout: float, *, expect_zero: bool) -> int | None:
        code = await self._await_proc_exit(host.proc, timeout, host.flavor["flavor"])
        if expect_zero and code != 0:
            raise ScenarioFailure(f"{host.flavor['flavor']} flutter test exit code {code}")
        self.note(f"{host.flavor['flavor']} helper exited {code}")
        return code

    async def _await_proc_exit(
        self, proc: subprocess.Popen, timeout: float, label: str
    ) -> int | None:
        deadline = time.monotonic() + timeout
        while True:
            code = proc.poll()
            if code is not None:
                return code
            if time.monotonic() >= deadline:
                raise ScenarioFailure(f"{label} did not exit within {timeout:g}s")
            await asyncio.sleep(0.5)

    # -- finally：仅清理自有资源 ----------------------------------------------

    async def _cleanup(self) -> None:
        self.note("cleanup: releasing only resources owned by this e2e")
        for host in self.hosts:
            if host.proc.poll() is None:
                await asyncio.to_thread(
                    _terminate_group_sync, host.proc, f"helper[{host.flavor['flavor']}]"
                )
        if self.kotlin is not None and self.kotlin.proc.poll() is None:
            await asyncio.to_thread(_terminate_group_sync, self.kotlin.proc, "kotlin-gradle")
        if self.serve_proc is not None:
            await asyncio.to_thread(_terminate_group_sync, self.serve_proc, "serve")
        removed_forwards: list[str] = []
        for host in self.hosts:
            if host.forward_port is not None:
                await self._adb(("forward", "--remove", f"tcp:{host.forward_port}"), check=False)
                removed_forwards.append(host.forward_port)
        if self.reverse_port is not None:
            await self._adb(("reverse", "--remove", f"tcp:{self.reverse_port}"), check=False)
            self.note(f"cleanup: removed own reverse tcp:{self.reverse_port}")
        if removed_forwards:
            self.note(
                "cleanup: removed own forwards " + ", ".join(f"tcp:{p}" for p in removed_forwards)
            )
        for flavor in FLAVORS:
            await self._adb(("shell", "am", "force-stop", flavor["application_id"]), check=False)
            proc = await self._adb(("uninstall", flavor["application_id"]), check=False)
            state = "removed" if proc.returncode == 0 else "absent"
            self.note(f"cleanup: {flavor['application_id']} {state}")
        self.note("cleanup done (AVD left running; foreign mappings untouched)")


@pytest.mark.asyncio
async def test_two_sessions_two_apps_and_binding_epoch():
    """Kotlin/JVM + Flutter Android 双宿主同场注册，双 MCP 会话绑定、状态回调、
    epoch 竞态、事件 ack 与故障清理端到端贯通（10 场景）。"""
    if os.environ.get(GATE_ENV) != "1":
        pytest.skip(GUARD_REASON)
    coordinator = HubE2E(serial=os.environ.get("DCP_TEST_DEVICE", ""))
    assert await coordinator.run() == 0, "cross-stack hub e2e failed (see scenario log above)"
