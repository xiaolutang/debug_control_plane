"""R009-BF009 跨栈真实动态页面 e2e（真实 v2 Hub + 真实双 FlutterEngine + 双 MCP 会话）。

文件双入口（形态参照 test_r008_hub_e2e.py 先例）：

* **pytest 收集**（文件名 test_ 前缀，被全量套件收集）：开门变量
  ``DCP_R009_FLUTTER_E2E`` 未设时整体 skip（模块级 skipif + 用例内 pytest.skip
  双保险，reason 指向正式路径），不冒充 pass、不在 import 期抛异常。设备缺席
  时 pytest 根本不启动——deferred 语义（精确 ``XLF_DEFERRED:device_required``
  + 退出 77）唯一归 override 层（见
  ``.dev-flow/R009/test-overrides/R009-BF009/integration-cross_stack.sh``）。
  开门变量刻意不复用 R008 的 ``DCP_HUB_E2E``（两任务互不联动）。
* **``--serve`` 子进程入口**（``__main__`` 分支，pytest 收集路径不执行）：
  构造真实中心 ``HubServer`` + BF014 ``install`` 注入本任务自有的真实页面
  provider（按能力声明生成绑定视图工具：``bf009.page.*`` 页面各一工具、
  Kotlin fixture 一工具）→ ``serve_hub(host="127.0.0.1", port=N)``（stderr
  ``HUB_READY host port``，server.py 既有语义）。

编排（R3 裁决＝方案 (a) 设备侧独占 TCP 控制面，evidence 记录）::

    serve 动态端口（HUB_READY）
      → adb reverse tcp:0（测试自有映射）→ 设备自身 127.0.0.1:P_rev 连中心
      → Kotlin/JVM driver（第二实例，gradle runHubTestDriver + HUB_URL 直连）
      → 自选空闲控制端口 P_ctl + adb forward tcp:P_ctl tcp:P_ctl（自有映射）
      → helper example --exec：ANDROID_SERIAL + 镜像 init + gradle
        connectedHubalphaDebugAndroidTest（flavor 变体 = cleartext 通路，BF024
        条件 overlay）+ android.testInstrumentationRunnerArguments 注入
        hubUrl/deviceId/appId/controlPort（端口经 arg 暴露，无 stdout 依赖）
      → androidTest 侧（TwoEngineLifecycleTest.coordinatorDrivenRealHub…）：
        先起 loopback 控制面 → start A（真实 v2 拨号）→ 注册 A/B 初始页面 →
        start B 加入共享连接 → 有界窗口等待协调器
      → 协调器：等 app 实例 list_instances 在线（真实握手 ready 信号）
      → MCP 会话 1（stdio_bridge → ws://127.0.0.1:{hub}/mcp，真实 SDK，
        RecordingClient 记录 tools/list_changed 通知时延）select app 实例
      → MCP 会话 2 select Kotlin 实例（绑定隔离对照组）
      → 控制面 stopHub A（A 注册隐藏＝一次真实变化，通知 ≤3s 可观察）
      → 控制面 hubState B 仍可用（共享连接存活，BF006 真实印证）
      → 控制面 register 新页（B 提交页面变化＝native registry commit →
        capabilitiesChanged → 200ms 合并窗 → list_changed；register 形式，
        合同 "register/close+register" 的两种等价形态之一）
      → 断言：会话 1 在 3s 上界内收到 tools/list_changed 且重列工具面反映
        新页面（select 后重取 tools/list，lowlevel schema 缓存坑先例）；
        会话 2 全程零收到（实例粒度隔离）
      → coordinatorDone{newCapId,newPageId} → androidTest 侧设备面 oracle
        （stale_operation/共享连接存活/revision 前进/能力面精确核对）
      → gradle 进程退出码透传
      → finally 仅清自有资源：进程组（start_new_session=True 不变量）、按
        精确端口移除自有 reverse/forward、自有 applicationId 卸载。

全部超时显式、有界、可环境变量覆盖（DCP_E2E_* 家族）。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import queue
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import ToolListChangedNotification

from debug_control_plane.mcp_plane.capability_mirror import ToolSpec

REPO = Path(__file__).resolve().parents[2]
PYTHON_ROOT = REPO / "python"
HELPER = REPO / "ci" / "r008-local-flutter-test.sh"

GATE_ENV = "DCP_R009_FLUTTER_E2E"
GUARD_REASON = (
    "DCP_R009_FLUTTER_E2E=1 未设置：R009 真机动态页面 e2e 不在全量套件内运行。"
    "正式路径为 bash scripts/run-tests.sh R009-BF009 integration cross_stack"
    "（命中 .dev-flow/R009/test-overrides/R009-BF009/integration-cross_stack.sh）；"
    "设备缺席时由该 override 记 XLF_DEFERRED:device_required（退出 77），"
    "本文件 skip 不冒充通过"
)

pytestmark = pytest.mark.skipif(os.environ.get(GATE_ENV) != "1", reason=GUARD_REASON)

HUB_READY_RE = re.compile(r"^HUB_READY\s+(\S+)\s+(\d+)\s*$")
INSTANCE_ID_RE = re.compile(r"^[0-9a-f]{32}$")

# 设备侧 fixture 身份（与 androidTest coordinatorDrivenRealHubAStopThenBCommit
# 的 arg 默认值一致；协调器经 instrumentation args 显式注入同一组值）。
APP_DEVICE_ID = "r009-two-engine-host"
APP_ID = "r009.flutter.twoengine"
FLAVOR = "hubalpha"
APPLICATION_ID = "com.debugplane.debug_control_plane_acceptance_example.hubalpha"

# Kotlin/JVM driver（第二实例，R008-BF023 固定身份）。
KOTLIN_APP_ID = "com.pantas.fixture"
KOTLIN_DEVICE_ID = "jvm-fixture"
KOTLIN_LABEL = "bf009-kotlin-second-instance"
KOTLIN_FIXTURE_CAP_ID = "fixture"
KOTLIN_FIXTURE_TOOL = "kotlin_fixture_state"

# 页面能力 id 族：androidTest 注册 bf009.page.ax（A）与 bf009.page.one（B
# 初始），协调器提交 bf009.page.two（B 新页）。provider 为每个 bf009.page.*
# 能力生成一个绑定视图工具——工具面随页面集真实变化。REG_B_NEW 是协调器
# 自选的新注册 id（register 形式的页面变化提交；设备侧初始注册 id 由
# androidTest 自持，协调器无需复述）。
PAGE_CAP_PREFIX = "bf009.page."
CAP_A = "bf009.page.ax"
CAP_B_OLD = "bf009.page.one"
CAP_B_NEW = "bf009.page.two"
PAGE_B_OLD = "bf009-page-1"
PAGE_B_NEW = "bf009-page-2"
REG_B_NEW = "e95ab2f009d1c4477e6a2b58c0d13f42"


class ScenarioFailure(Exception):
    """场景失败（显式，不重试）。"""


def page_tool_name(capability_id: str) -> str:
    return capability_id.replace(".", "_") + "_state"


class DynamicPageProvider:
    """测试自有真实 provider：为 bf009.page.* 页面能力与 Kotlin fixture 生成
    绑定视图工具（BF014 install 语义）——工具清单随能力集实时变化。"""

    def matches(self, schema: Any, **_kwargs: Any) -> bool:
        return (
            schema.capability_id == KOTLIN_FIXTURE_CAP_ID
            or schema.capability_id.startswith(PAGE_CAP_PREFIX)
        )

    def build_tools(self, schema: Any) -> list[ToolSpec]:
        if schema.capability_id == KOTLIN_FIXTURE_CAP_ID:
            return [
                ToolSpec(
                    KOTLIN_FIXTURE_TOOL,
                    "Read the Kotlin second-instance fixture state.",
                    {"type": "object", "properties": {}},
                )
            ]
        return [
            ToolSpec(
                page_tool_name(schema.capability_id),
                f"Read the bound instance page state ({schema.capability_id}).",
                {"type": "object", "properties": {}},
            )
        ]


async def _bridge_get(context: Any, segments: list[str]) -> Any:
    result = await context.request("GET", segments, {}, None)
    return result.get("body")


def build_tool_handlers() -> dict[str, Any]:
    async def _fixture(context: Any, args: dict) -> Any:
        return await _bridge_get(context, ["fixture"])

    async def _page(context: Any, args: dict) -> Any:
        # 页面工具声明即验证面：本场景不调用（engine 注册页的 Dart handler
        # 不在进程内，reverse invoke 归 BF010 故障矩阵）。
        raise ScenarioFailure("page tools are asserted via the tool list, not called")

    handlers: dict[str, Any] = {KOTLIN_FIXTURE_TOOL: _fixture}
    for cap in (CAP_A, CAP_B_OLD, CAP_B_NEW):
        handlers[page_tool_name(cap)] = _page
    return handlers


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


def _serve_main(argv: list[str] | None = None) -> int:
    """--serve 子进程入口：真实中心 + 本任务 provider 装配（非 pytest 收集路径）。"""
    parser = argparse.ArgumentParser(description="R009-BF009 hub serve subprocess entry")
    parser.add_argument("--serve", action="store_true", help="mark the subprocess serve entry")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args(argv)

    from debug_control_plane.hub.mcp_transport import install
    from debug_control_plane.hub.server import HubServer, serve_hub

    hub = HubServer()
    install(hub, providers=[DynamicPageProvider()], tool_handlers=build_tool_handlers())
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
    # 与 test_r008_hub_e2e.py 同名同形态（容忍 logcat "flutter: " 前缀与噪声行）。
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
        print(f"[R009-BF009] cleanup: {label} terminated own process group", flush=True)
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
        print(f"[R009-BF009] cleanup: {label} did not reap after SIGKILL", flush=True)


class RecordingClient(ClientSession):
    """记录 tools/list_changed 通知到达时刻的真实 SDK 会话（BF008 消费面）。"""

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.list_changed_events: list[float] = []

    async def _received_notification(self, notification: Any) -> None:
        if isinstance(notification.root, ToolListChangedNotification):
            self.list_changed_events.append(time.monotonic())
            print(
                f"[R009-BF009] tools/list_changed received at "
                f"{self.list_changed_events[-1]:.3f}",
                flush=True,
            )


class SessionPair:
    """两条真实 MCP SDK stdio 会话（各自经一条 stdio bridge 连中心 /mcp）。

    进程组隔离：bridge 子进程由 mcp SDK stdio_client 经 anyio.open_process
    创建，内部已 start_new_session=True（BF024 不变量）。enter/exit 必须同一
    协程（anyio cancel scope 约束）——本协调器全部场景在单一测试协程内驱动。
    """

    def __init__(self, hub_port: str, mcp_timeout: float):
        self.hub_port = hub_port
        self.mcp_timeout = mcp_timeout
        self.stack: contextlib.AsyncExitStack | None = None
        self.a: RecordingClient | None = None
        self.b: RecordingClient | None = None

    async def __aenter__(self) -> SessionPair:
        self.stack = contextlib.AsyncExitStack()
        uri = f"ws://127.0.0.1:{self.hub_port}/mcp"
        sessions: list[RecordingClient] = []
        for _ in range(2):
            params = StdioServerParameters(
                env=dict(os.environ, PYTHONPATH=str(PYTHON_ROOT)),
                command=sys.executable,
                args=["-m", "debug_control_plane.hub.stdio_bridge", "--hub-uri", uri],
            )
            reader, writer = await self.stack.enter_async_context(stdio_client(params))
            session = await self.stack.enter_async_context(RecordingClient(reader, writer))
            await asyncio.wait_for(session.initialize(), self.mcp_timeout)
            sessions.append(session)
        self.a, self.b = sessions
        return self

    async def __aexit__(self, *exc: Any) -> None:
        assert self.stack is not None
        await self.stack.__aexit__(*exc)


class FlutterDynamicE2E:
    """R009-BF009 协调器：真实 hub + Kotlin 第二实例 + 真实双 engine App。"""

    def __init__(self, serial: str):
        if not serial:
            raise ScenarioFailure("DCP_TEST_DEVICE 未设置（正式路径由 override 注入）")
        self.serial = serial
        self.hub_ready_timeout = _env_int("DCP_E2E_HUB_READY_TIMEOUT", 15)
        self.control_timeout = _env_int("DCP_E2E_CONTROL_TIMEOUT", 10)
        self.mcp_timeout = _env_int("DCP_E2E_MCP_TIMEOUT", 60)
        self.list_changed_timeout = _env_int("DCP_E2E_LIST_CHANGED_TIMEOUT", 3)
        self.kotlin_ready_timeout = _env_int("DCP_E2E_KOTLIN_READY_TIMEOUT", 900)
        self.app_online_timeout = _env_int("DCP_E2E_APP_ONLINE_TIMEOUT", 2400)
        self.gradle_timeout = _env_int("DCP_E2E_GRADLE_TIMEOUT", 3600)
        self.scenario_timeout = _env_int("DCP_E2E_SCENARIO_TIMEOUT", 600)
        self.serve_attempts = _env_int("DCP_E2E_SERVE_ATTEMPTS", 5)
        self.serve_proc: subprocess.Popen | None = None
        self.kotlin: subprocess.Popen | None = None
        self.kotlin_reader: LineReader | None = None
        self.kotlin_instance: str | None = None
        self.kotlin_seq = 0
        self.gradle_proc: subprocess.Popen | None = None
        self._gradle_reader: LineReader | None = None
        self._mirror_path: str | None = None
        self.reverse_port: str | None = None
        self.forward_port: str | None = None
        self.checkpoints: list[tuple[str, bool, str]] = []

    # -- 场景记账 -----------------------------------------------------------

    def pass_scenario(self, tag: str, name: str, detail: str) -> None:
        self.checkpoints.append((f"{tag} {name}", True, detail))
        print(f"PASS [{tag}] {name} — {detail}", flush=True)

    def note(self, message: str) -> None:
        print(f"[R009-BF009] {message}", flush=True)

    # -- 进程与设备 ---------------------------------------------------------

    async def _adb(self, args: tuple[str, ...], check: bool = True) -> subprocess.CompletedProcess:
        return await asyncio.to_thread(_adb_run_sync, self.serial, args, check)

    async def _spawn_serve(self) -> str:
        """spawn --serve 子进程并等真实就绪（stderr HUB_READY，port 0 动态端口）。

        有界重试后显式失败（r008 同族）。"""
        last = "no attempt"
        for attempt in range(1, self.serve_attempts + 1):
            command = [
                sys.executable,
                str(Path(__file__).resolve()),
                "--serve",
                "--host",
                "127.0.0.1",
                "--port",
                "0",
            ]
            env = dict(os.environ)
            env["PYTHONPATH"] = str(PYTHON_ROOT) + (
                os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
            )
            # killpg 清理 ⇒ 长命子进程必须独占进程组（BF024 不变量）。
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
                deadline = time.monotonic() + self.hub_ready_timeout
                while True:
                    line = await asyncio.to_thread(stderr.next_line, deadline)
                    if line is None:
                        raise ScenarioFailure(
                            f"HUB_READY not observed within {self.hub_ready_timeout}s "
                            f"(attempt {attempt}/{self.serve_attempts}, "
                            f"alive={self.serve_proc.poll() is None})"
                        )
                    match = HUB_READY_RE.match(line)
                    if match:
                        if match.group(1) != "127.0.0.1":
                            raise ScenarioFailure(f"hub bound unexpected host {match.group(1)}")
                        return match.group(2)
            except ScenarioFailure as failure:
                last = str(failure)
            await asyncio.to_thread(
                _terminate_group_sync, self.serve_proc, f"serve[attempt {attempt}]"
            )
            self.serve_proc = None
            await asyncio.sleep(1.0)
        raise ScenarioFailure(f"serve failed to become ready: {last}")

    async def _make_reverse(self, hub_port: str) -> str:
        proc = await self._adb(("reverse", "tcp:0", f"tcp:{hub_port}"))
        assigned = proc.stdout.strip()
        if not re.fullmatch(r"\d+", assigned):
            raise ScenarioFailure(f"adb reverse tcp:0 did not report a port: {proc.stdout!r}")
        return assigned

    @staticmethod
    def _pick_free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind(("127.0.0.1", 0))
            return int(probe.getsockname()[1])

    def _kotlin_op_sync(self, op: str, args: dict[str, Any] | None, timeout: float) -> dict[str, Any]:
        assert self.kotlin is not None and self.kotlin.stdin is not None
        assert self.kotlin_reader is not None
        self.kotlin_seq += 1
        request_id = f"k-{self.kotlin_seq}"
        self.kotlin.stdin.write(json.dumps({"id": request_id, "op": op, "args": args or {}}) + "\n")
        self.kotlin.stdin.flush()
        deadline = time.monotonic() + timeout
        while True:
            line = self.kotlin_reader.next_line(deadline)
            if line is None:
                raise ScenarioFailure(
                    f"kotlin op {op} ({request_id}) not answered within {timeout:g}s "
                    f"(proc exit={self.kotlin.poll()})"
                )
            frame = _parse_json_line(line)
            if frame is None or frame.get("id") != request_id:
                continue
            if "result" in frame and isinstance(frame["result"], dict):
                return frame["result"]
            if "error" in frame:
                raise ScenarioFailure(f"kotlin op {op} error: {frame['error']}")
            raise ScenarioFailure(f"kotlin op {op}: malformed frame {frame!r}")

    async def kotlin_op(self, op: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        return await asyncio.to_thread(self._kotlin_op_sync, op, args, self.control_timeout)

    async def _start_kotlin(self, hub_port: str) -> None:
        self.note("starting Kotlin/JVM second instance (./gradlew -q :kotlin:runHubTestDriver)")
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
        self.kotlin = proc
        self.kotlin_reader = stdout
        deadline = time.monotonic() + self.kotlin_ready_timeout
        while True:
            line = await asyncio.to_thread(stdout.next_line, deadline)
            if line is None:
                raise ScenarioFailure(
                    f"kotlin ready not observed within {self.kotlin_ready_timeout:g}s "
                    f"(proc exit={proc.poll()})"
                )
            frame = _parse_json_line(line)
            if frame is not None and frame.get("type") == "ready":
                instance = str(frame.get("instanceId"))
                if not INSTANCE_ID_RE.fullmatch(instance):
                    raise ScenarioFailure(f"kotlin ready instanceId {instance!r} not 32 hex")
                self.kotlin_instance = instance
                self.note(f"kotlin second instance ready: instanceId={instance}")
                return

    # -- 设备侧 androidTest 驱动（helper + flavor 变体 connected 任务） -------

    def _gradle_mirror_init(self) -> tuple[str | None, str]:
        """BF025 先例镜像 init（本网络 repo.maven.apache.org TLS 被打断且 UTP
        classpath 是 project 级 detached configuration）；DCP_R009_GRADLE_MIRROR=0
        关闭（直连可达环境）。"""
        if os.environ.get("DCP_R009_GRADLE_MIRROR", "1") == "0":
            return None, ""
        import tempfile

        handle, path = tempfile.mkstemp(prefix="bf009-mirror.", suffix=".init.gradle.kts")
        os.close(handle)
        with open(path, "w", encoding="utf-8") as script:
            script.write(
                """settingsEvaluated {
    dependencyResolutionManagement {
        repositoriesMode.set(org.gradle.api.initialization.resolve.RepositoriesMode.PREFER_PROJECT)
    }
}
allprojects {
    buildscript {
        repositories {
            maven { url = uri("https://maven.aliyun.com/repository/gradle-plugin") }
            maven { url = uri("https://maven.aliyun.com/repository/google") }
            maven { url = uri("https://maven.aliyun.com/repository/central") }
        }
    }
    repositories {
        maven { url = uri("https://maven.aliyun.com/repository/google") }
        maven { url = uri("https://maven.aliyun.com/repository/central") }
        maven { url = uri("https://maven.aliyun.com/repository/public") }
        maven { url = uri("https://jitpack.io") }
    }
}
"""
            )
        self._mirror_path = path
        return path, f"-I {shlex.quote(path)}"

    async def _start_connected_task(self, reverse_port: str, control_port: int) -> None:
        hub_url = f"ws://127.0.0.1:{reverse_port}/app"
        _mirror_path, mirror_args = self._gradle_mirror_init()
        runner_props = " ".join(
            shlex.quote(
                f"-Pandroid.testInstrumentationRunnerArguments.{key}={value}"
            )
            for key, value in (
                ("hubUrl", hub_url),
                ("deviceId", APP_DEVICE_ID),
                ("deviceName", "R009-TwoEngine-real-hub"),
                ("appId", APP_ID),
                ("appName", "R009-BF009-real-hub-host"),
                ("controlPort", str(control_port)),
                ("scenarioTimeoutSeconds", str(self.scenario_timeout)),
            )
        )
        # ABI narrowing (flutter target-platform gradle property, command line
        # only — no build file change): the full multi-ABI debug APK can exceed
        # an AVD's free /data (INSTALL_FAILED_INSUFFICIENT_STORAGE measured on
        # r017_test); the flag must match the device's REAL primary ABI (an
        # Apple-Silicon AVD is an arm64 image — android-arm64, not android-x64:
        # a wrong pick answers MissingLibraryException libflutter.so).
        # DCP_BF009_TARGET_PLATFORM is set by the override for emulator serials;
        # physical devices default to the full multi-ABI APK.
        target_platform = (os.environ.get("DCP_BF009_TARGET_PLATFORM") or "").strip()
        platform_prop = (
            f"-Ptarget-platform={shlex.quote(target_platform)}" if target_platform else ""
        )
        inner = (
            f"cd android && env ANDROID_SERIAL={shlex.quote(self.serial)} "
            f"./gradlew {mirror_args} {platform_prop} "
            f"connectedHubalphaDebugAndroidTest {runner_props}"
        )
        command = ["bash", str(HELPER), "example", "--exec", "bash", "-c", inner]
        self.note(f"launching flavor connected task: {inner}")
        proc = subprocess.Popen(
            command,
            cwd=str(REPO),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        reader = LineReader(proc.stdout, "[connected] ", echo=True)
        reader.start()
        self.gradle_proc = proc
        self._gradle_reader = reader

    async def _await_gradle_exit(self) -> int | None:
        assert self.gradle_proc is not None
        deadline = time.monotonic() + self.gradle_timeout
        while True:
            code = self.gradle_proc.poll()
            if code is not None:
                return code
            if time.monotonic() >= deadline:
                raise ScenarioFailure(
                    f"connected task did not exit within {self.gradle_timeout:g}s"
                )
            await asyncio.sleep(1.0)

    # -- 控制面（BF024 同 id POST 协议，经 adb forward 直达设备侧 host） -------

    def _control_sync(self, port: int, op: str, args: dict[str, Any], timeout: float) -> dict[str, Any]:
        request_id = f"bf009-{op}-{time.monotonic_ns()}"
        body = json.dumps({"id": request_id, "op": op, "args": args}).encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise ScenarioFailure(
                f"control {op} failed within {timeout:g}s (no retry): {error!r}"
            ) from None
        try:
            reply = json.loads(raw or b"{}")
        except ValueError:
            raise ScenarioFailure(f"control {op}: non-JSON reply {raw!r}") from None
        if not isinstance(reply, dict) or reply.get("id") != request_id:
            raise ScenarioFailure(f"control {op}: id mismatch {reply.get('id')!r}")
        has_result = "result" in reply
        has_error = "error" in reply
        if has_result == has_error:
            raise ScenarioFailure(f"control {op}: exactly one of result/error required: {reply!r}")
        if has_error:
            raise ScenarioFailure(f"control {op} error: {reply['error']}")
        result = reply["result"]
        if not isinstance(result, dict):
            raise ScenarioFailure(f"control {op}: result not an object")
        return result

    async def control(
        self, port: int, op: str, args: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._control_sync, port, op, args or {}, self.control_timeout
        )

    # -- MCP 助手（select 后必须重取 tools/list：lowlevel schema 缓存坑） -----

    async def _call(
        self, client: ClientSession, name: str, args: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            result = await asyncio.wait_for(client.call_tool(name, args), self.mcp_timeout)
        except asyncio.TimeoutError:
            raise ScenarioFailure(f"MCP tool {name} not answered within {self.mcp_timeout}s") from None
        payload = json.loads(result.content[0].text)
        if result.isError:
            raise ScenarioFailure(f"MCP tool {name} error: {payload}")
        return payload

    async def _select(self, client: ClientSession, instance_id: str) -> int:
        payload = await self._call(client, "select_instance", {"instance_id": instance_id})
        epoch = payload.get("binding_epoch")
        if type(epoch) is not int:
            raise ScenarioFailure(f"select_instance did not return binding_epoch: {payload!r}")
        # MCP SDK lowlevel 以缓存 schema 校验 tools/call 入参（动态工具携带
        # binding_epoch const），选择后必须重取 tools/list 刷新缓存——r008
        # 协调器注释先例。
        await self._list_tools(client)
        return epoch

    async def _list_instances(self, client: ClientSession) -> dict[str, dict[str, Any]]:
        payload = await self._call(client, "list_instances", {})
        if not isinstance(payload, list):
            raise ScenarioFailure(f"list_instances payload not a list: {payload!r}")
        return {str(item["instance_id"]): item for item in payload}

    async def _list_capabilities(self, client: ClientSession, epoch: int) -> dict[str, Any]:
        return await self._call(client, "list_capabilities", {"binding_epoch": epoch})

    async def _list_tools(self, client: ClientSession) -> dict[str, dict[str, Any]]:
        result = await asyncio.wait_for(client.list_tools(), self.mcp_timeout)
        return {tool.name: tool.inputSchema for tool in result.tools}

    def _page_caps(self, snapshot: dict[str, Any]) -> dict[str, str]:
        return {
            str(cap.get("id")): str(cap.get("pageId"))
            for cap in snapshot.get("capabilities", [])
            if str(cap.get("id", "")).startswith(PAGE_CAP_PREFIX)
        }

    async def _await_list_changed(
        self, client: RecordingClient, since: float, within: float, what: str
    ) -> float:
        """硬断言：since 之后 within 秒内必有 tools/list_changed（AC 上界）。"""
        latency = await self._observe_list_changed(client, since, within)
        if latency is None:
            raise ScenarioFailure(
                f"{what}: no tools/list_changed within {within:g}s of the event "
                f"(recorded={client.list_changed_events!r})"
            )
        return latency

    async def _observe_list_changed(
        self, client: RecordingClient, since: float, within: float
    ) -> float | None:
        """软观察：since 之后 within 秒内的首个 tools/list_changed（无则 None，
        由调用方如实记录——合同对 A stop 隐藏通知的「如到达，如实断言」口径）。"""
        deadline = time.monotonic() + within + 0.5
        while True:
            for stamp in client.list_changed_events:
                if stamp >= since:
                    return stamp - since
            if time.monotonic() >= deadline:
                return None
            await asyncio.sleep(0.02)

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
        print(f"[R009-BF009] summary: {passed} passed, {failures} failed", flush=True)
        # 尾部证据块：pytest -q 吞掉通过用例的捕获 stdout，逐场景数值证据
        # （通知时延等）必须以「输出末尾」形态出现才能落在 run-tests 的 tail
        # 窗口内——正式 evidence 日志因此自含 AC 的可观察数值。
        print("[R009-BF009] evidence-block-begin", flush=True)
        for label, ok, detail in self.checkpoints:
            print(f"[R009-BF009] {'PASS' if ok else 'FAIL'} {label} — {detail}", flush=True)
        print("[R009-BF009] evidence-block-end", flush=True)
        return 1 if failures else 0

    async def _run_scenarios(self) -> None:
        # -- 中心动态端口 + 测试自有 reverse -----------------------------------
        hub_port = await self._spawn_serve()
        self.pass_scenario("s1", "hub-port0-ready", f"serve subprocess HUB_READY on 127.0.0.1:{hub_port}")
        self.reverse_port = await self._make_reverse(hub_port)
        self.note(f"reverse: device tcp:{self.reverse_port} -> host tcp:{hub_port} (own mapping)")
        self.pass_scenario(
            "s1", "adb-reverse", f"device tcp:{self.reverse_port} -> host tcp:{hub_port}"
        )

        # -- 第二实例（Kotlin/JVM driver，真实注册，R6 裁决记录于 evidence） --
        await self._start_kotlin(hub_port)
        assert self.kotlin_instance is not None
        self.pass_scenario("s1", "second-instance-ready", f"kotlin instanceId={self.kotlin_instance}")

        # -- 控制端口（自选 + adb forward，端口经 instrumentation arg 注入） --
        control_port = self._pick_free_port()
        forward = await self._adb(("forward", f"tcp:{control_port}", f"tcp:{control_port}"))
        if forward.stdout.strip() != str(control_port):
            raise ScenarioFailure(f"adb forward did not confirm port: {forward.stdout!r}")
        self.forward_port = str(control_port)
        self.note(f"forward: host tcp:{control_port} -> device tcp:{control_port} (own mapping)")

        # -- 真实链路：flavor 变体 connected 任务（cleartext 通路） ------------
        await self._start_connected_task(self.reverse_port, control_port)

        async with SessionPair(hub_port, self.mcp_timeout) as pair:
            client_app, client_kotlin = pair.a, pair.b

            # Kotlin 会话先绑定（对照组）。注意：select_instance 自身会向被
            # 选会话广播一次 tools/list_changed（r008 注释先例）——隔离断言的
            # 基线在该次自选通知之后起算。
            epoch_kotlin = await self._select(client_kotlin, self.kotlin_instance)
            await asyncio.sleep(0.3)
            kotlin_note_baseline = len(client_kotlin.list_changed_events)

            # 等 App 握手 ready：实例出现在 list_instances 且 online（真实
            # 网络级信号——共享 client 的 ws hello 已被中心受理）。
            app_instance = None
            deadline = time.monotonic() + self.app_online_timeout
            while app_instance is None:
                listing = await self._list_instances(client_app)
                for instance_id, item in listing.items():
                    if (
                        str(item.get("device_id")) == APP_DEVICE_ID
                        and str(item.get("app_id")) == APP_ID
                    ):
                        if item.get("online") is not True:
                            raise ScenarioFailure(f"app instance not online: {item!r}")
                        app_instance = instance_id
                        break
                if app_instance is not None:
                    break
                code = self.gradle_proc.poll() if self.gradle_proc else None
                if code is not None and code != 0:
                    raise ScenarioFailure(f"connected task exited {code} before the app registered")
                if time.monotonic() >= deadline:
                    raise ScenarioFailure(
                        f"app instance ({APP_DEVICE_ID}/{APP_ID}) not online within "
                        f"{self.app_online_timeout:g}s (listing={sorted(listing)})"
                    )
                await asyncio.sleep(1.0)
            self.pass_scenario(
                "s1", "app-handshake-ready",
                f"app instance {app_instance} online via list_instances (shared v2 dial accepted)",
            )

            # 会话 1 绑定 app 实例（此后其会话水位开始跟踪该实例）。
            epoch_app = await self._select(client_app, app_instance)

            # 基线：能力面 + 工具面。
            baseline_caps = await self._list_capabilities(client_app, epoch_app)
            baseline_pages = self._page_caps(baseline_caps)
            if baseline_pages.get(CAP_A) is None or baseline_pages.get(CAP_B_OLD) is None:
                raise ScenarioFailure(f"baseline pages missing A/B: {baseline_pages!r}")
            baseline_revision = baseline_caps.get("registryRevision")
            if type(baseline_revision) is not int:
                raise ScenarioFailure(f"baseline snapshot lacks registryRevision: {baseline_caps!r}")
            baseline_tools = await self._list_tools(client_app)
            expected_baseline_tools = {page_tool_name(CAP_A), page_tool_name(CAP_B_OLD)}
            if not expected_baseline_tools <= set(baseline_tools):
                raise ScenarioFailure(
                    f"baseline tool view missing page tools: {sorted(baseline_tools)}"
                )
            self.pass_scenario(
                "s2", "bound-view-baseline",
                f"app-bound caps={sorted(baseline_pages)} revision={baseline_revision} "
                f"tools include {sorted(expected_baseline_tools)}",
            )

            # -- A stop（经独占控制通道；事件锚＝控制面返回时刻） ---------------
            info_a = (await self.control(control_port, "startInfo", {"engine": "A"})).get("value", {})
            epoch_a = info_a.get("engineEpoch")
            op_a = info_a.get("operationId")
            if not isinstance(epoch_a, int) or not isinstance(op_a, str):
                raise ScenarioFailure(f"startInfo A malformed: {info_a!r}")
            t_astop = time.monotonic()
            await self.control(
                control_port, "stopHub",
                {"engine": "A", "engineEpoch": epoch_a, "operationId": op_a},
            )
            # A stop 本身的注册隐藏亦是一次真实变化——合同口径「如到达，如实
            # 断言不虚构」：软观察其时延并如实记录（硬面是下方能力可见性）。
            astop_latency = await self._observe_list_changed(
                client_app, t_astop, self.list_changed_timeout
            )
            if astop_latency is not None:
                self.pass_scenario(
                    "s3", "a-stop-hide-notified",
                    f"tools/list_changed {astop_latency * 1000:.0f}ms after the A-stop "
                    f"control reply (bound: {self.list_changed_timeout}s)",
                )
            else:
                self.note(
                    "A-stop hide notification not observed within "
                    f"{self.list_changed_timeout}s (recorded as-is; ground truth is the "
                    "capability-visibility assertion below)"
                )
            after_stop = await self._list_capabilities(client_app, epoch_app)
            pages_after_stop = self._page_caps(after_stop)
            if CAP_A in pages_after_stop:
                raise ScenarioFailure(f"A page still visible after A stop: {pages_after_stop!r}")
            self.pass_scenario(
                "s3", "a-stop-hide-visible",
                f"A page {CAP_A} hidden from the bound view (pages={sorted(pages_after_stop)})",
            )

            # 共享连接存活（BF006 语义在真实 hub 上的印证）：B 仍可查询。
            info_b = (await self.control(control_port, "startInfo", {"engine": "B"})).get("value", {})
            epoch_b = info_b.get("engineEpoch")
            op_b = info_b.get("operationId")
            if not isinstance(epoch_b, int) or not isinstance(op_b, str):
                raise ScenarioFailure(f"startInfo B malformed: {info_b!r}")
            state_b = await self.control(
                control_port, "hubState",
                {"engine": "B", "engineEpoch": epoch_b, "operationId": op_b},
            )
            value_b = state_b.get("value", {})
            if value_b.get("operationId") != op_b:
                raise ScenarioFailure(f"B hubState after A stop wrong: {state_b!r}")
            self.pass_scenario(
                "s3", "shared-connection-survives-a-stop",
                f"B hubState still answers under its own operation {op_b[:8]}… "
                f"(phase={value_b.get('phase')!r})",
            )

            # -- B 提交页面变化：register 新页（native commit，唯一生效点） ----
            t0 = time.monotonic()
            await self.control(
                control_port, "register",
                {
                    "engine": "B", "capId": CAP_B_NEW, "pageId": PAGE_B_NEW,
                    "registrationId": REG_B_NEW, "engineEpoch": epoch_b,
                },
            )
            commit_latency = await self._await_list_changed(
                client_app, t0, self.list_changed_timeout, "B new-page commit",
            )
            self.pass_scenario(
                "s4", "b-commit-list-changed",
                f"tools/list_changed {commit_latency * 1000:.0f}ms after the register "
                f"control reply (bound: {self.list_changed_timeout}s, BF008 上界)",
            )

            # 重列（实时 tools/list，非旧缓存）：工具面反映新页面。register 形式
            # 是增量变化——B 旧页工具合法保留，只要求新页工具出现且 A 页工具
            # 不因 stop 后缓存复活。
            tools_after = await self._list_tools(client_app)
            if page_tool_name(CAP_B_NEW) not in tools_after:
                raise ScenarioFailure(
                    f"re-listed tool view missing the new page tool: {sorted(tools_after)}"
                )
            if page_tool_name(CAP_A) in tools_after:
                raise ScenarioFailure(f"re-listed tool view carries stale pages: {sorted(tools_after)}")
            caps_after = await self._list_capabilities(client_app, epoch_app)
            pages_after = self._page_caps(caps_after)
            if pages_after.get(CAP_B_NEW) != PAGE_B_NEW:
                raise ScenarioFailure(f"new page not in capabilities: {pages_after!r}")
            if pages_after.get(CAP_B_OLD) != PAGE_B_OLD:
                raise ScenarioFailure(
                    f"B initial page must survive the additive commit: {pages_after!r}"
                )
            revision_after = caps_after.get("registryRevision")
            if type(revision_after) is not int or revision_after <= baseline_revision:
                raise ScenarioFailure(
                    f"registryRevision did not advance: {baseline_revision} -> {revision_after}"
                )
            self.pass_scenario(
                "s4", "relist-reflects-new-page",
                f"tools={sorted(tools_after)} pages={pages_after} revision "
                f"{baseline_revision}->{revision_after}",
            )

            # -- 隔离断言：绑定 Kotlin 实例的会话 2 零收到 app 实例通知 -------
            # （基线＝其自选通知之后；app 实例的 hide/commit 事件一个都
            # 不得投递到该会话。）
            kotlin_notes_now = len(client_kotlin.list_changed_events)
            if kotlin_notes_now > kotlin_note_baseline:
                raise ScenarioFailure(
                    f"session 2 (kotlin-bound) received "
                    f"{kotlin_notes_now - kotlin_note_baseline} tools/list_changed "
                    "notification(s) for the app instance's changes (isolation broken)"
                )
            kotlin_tools = await self._list_tools(client_kotlin)
            if page_tool_name(CAP_B_NEW) in kotlin_tools or page_tool_name(CAP_B_OLD) in kotlin_tools:
                raise ScenarioFailure(f"kotlin-bound view leaked app pages: {sorted(kotlin_tools)}")
            if KOTLIN_FIXTURE_TOOL not in kotlin_tools:
                raise ScenarioFailure(f"kotlin-bound view missing fixture tool: {sorted(kotlin_tools)}")
            # 会话 2 自身功能面（对照组健康）：归属正确（kotlin 实例）。
            kotlin_state = await self._call(
                client_kotlin, "get_state",
                {"binding_epoch": epoch_kotlin, "device_id": KOTLIN_DEVICE_ID},
            )
            if kotlin_state.get("instance_id") != self.kotlin_instance:
                raise ScenarioFailure(f"kotlin session attribution wrong: {kotlin_state!r}")
            self.pass_scenario(
                "s5", "other-instance-session-unaffected",
                "session 2 (kotlin-bound) zero list_changed over the whole window; its view "
                "carries only the kotlin fixture tool and get_state attributes to the "
                "kotlin instance",
            )

            # -- 释放 androidTest 窗口（携带提交 id 供设备面 oracle 核对） ------
            await self.control(
                control_port, "coordinatorDone",
                {"newCapId": CAP_B_NEW, "newPageId": PAGE_B_NEW},
            )
            gradle_exit = await self._await_gradle_exit()
            if gradle_exit != 0:
                raise ScenarioFailure(
                    f"connectedHubalphaDebugAndroidTest exit {gradle_exit} "
                    "(device-side oracle failed; see [connected] log above)"
                )
            self.pass_scenario(
                "s6", "device-side-oracle-green",
                "connected task exit 0 (5 legacy @Test + coordinatorDriven "
                "real-hub @Test with device-side post-conditions)",
            )

    async def _cleanup(self) -> None:
        self.note("cleanup: releasing only resources owned by this e2e")
        if self.gradle_proc is not None and self.gradle_proc.poll() is None:
            await asyncio.to_thread(_terminate_group_sync, self.gradle_proc, "connected-gradle")
        if self.kotlin is not None:
            if self.kotlin.poll() is None:
                try:
                    await self.kotlin_op("disconnect")
                    await self.kotlin_op("exit")
                except ScenarioFailure:
                    pass
            if self.kotlin.poll() is None:
                await asyncio.to_thread(_terminate_group_sync, self.kotlin, "kotlin-gradle")
        if self.serve_proc is not None:
            await asyncio.to_thread(_terminate_group_sync, self.serve_proc, "serve")
        if self.forward_port is not None:
            await self._adb(("forward", "--remove", f"tcp:{self.forward_port}"), check=False)
            self.note(f"cleanup: removed own forward tcp:{self.forward_port}")
        if self.reverse_port is not None:
            await self._adb(("reverse", "--remove", f"tcp:{self.reverse_port}"), check=False)
            self.note(f"cleanup: removed own reverse tcp:{self.reverse_port}")
        await self._adb(("shell", "am", "force-stop", APPLICATION_ID), check=False)
        uninstall = await self._adb(("uninstall", APPLICATION_ID), check=False)
        state = "removed" if uninstall.returncode == 0 else "absent"
        self.note(f"cleanup: {APPLICATION_ID} {state}")
        mirror = getattr(self, "_mirror_path", None)
        if mirror:
            try:
                os.unlink(mirror)
                self.note(f"cleanup: removed mirror init {mirror}")
            except OSError:
                pass
        self.note("cleanup done (AVD left running; foreign mappings untouched)")


@pytest.mark.asyncio
async def test_real_two_engine_a_stop_b_commit_list_changed():
    """真实 v2 Hub + 真实双 FlutterEngine：A stop 后 B 提交页面变化，绑定该
    实例的真实 MCP 会话在 3 秒上界内收到 tools/list_changed 且重列反映新页
    面；其他实例（Kotlin 第二实例）会话零收到（隔离）。"""
    if os.environ.get(GATE_ENV) != "1":
        pytest.skip(GUARD_REASON)
    coordinator = FlutterDynamicE2E(serial=os.environ.get("DCP_TEST_DEVICE", ""))
    assert await coordinator.run() == 0, "R009-BF009 cross-stack e2e failed (see scenario log above)"
