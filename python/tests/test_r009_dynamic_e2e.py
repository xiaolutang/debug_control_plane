"""R009-BF010 跨语言动态能力 e2e（真实 v2 中心 + 多真实 MCP 会话 + 真实
Kotlin/JVM 与 Flutter Android 原生 driver + 真实旧构建混版）。

文件双入口（形态参照 test_r008_hub_e2e.py / test_r009_flutter_dynamic_e2e.py
双先例）：

* **pytest 收集**（文件名 test_ 前缀，被全量套件收集）：开门变量
  ``DCP_R009_DYNAMIC_E2E`` 未设时整体 skip（模块级 skipif + 用例内
  pytest.skip 双保险，reason 指向正式路径），不冒充 pass、不在 import 期抛
  异。设备缺席时 pytest 根本不启动——deferred 语义（精确
  ``XLF_DEFERRED:device_required`` + 退出 77）唯一归 ci/override 层（见
  ``ci/r009-dynamic-e2e.sh``）。开门变量刻意不复用 R008 的 ``DCP_HUB_E2E``
  与 BF009 的 ``DCP_R009_FLUTTER_E2E``（任务互不联动）。
* **``--serve`` 子进程入口**（``__main__`` 分支，pytest 收集路径不执行）：
  构造真实中心 ``HubServer`` + ``install`` 注入本任务自有的真实页面
  provider（JVM driver 的 ``fixture``/``fixture-page`` 能力与 Flutter driver
  的 ``driver-page`` 能力各生成绑定视图工具，工具名携带 pageId——工具面随
  页面集真实变化）→ ``serve_hub(host="127.0.0.1", port=N)``（stderr
  ``HUB_READY host port``）。该入口同时被 JVM 腿消费
  （HubIntegrationTest.withDynamicHub 经 ``python <本文件> --serve`` 起同
  provider 中心——"重列以实时 tools/list 断言"需要可变工具面；本文件与
  该测试同属本任务写集，耦合在 evidence 记录）。

正式编排（ci/r009-dynamic-e2e.sh 注入 serial/EXPORT_TREE 后运行本文件），
三个自洽组、组间失败隔离（失败大声记录并继续后续组，最终汇总退出码）：

**组 1 主场景（真实 HEAD v2 世界）**::

    serve 动态端口（HUB_READY）→ adb reverse tcp:0（自有映射）
    → Kotlin/JVM driver（他实例隔离对照组，gradle runHubTestDriver）
    → HEAD Flutter driver（helper integration 模式上设备，--flavor hubalpha
       = cleartext 通路，external 模式）→ ready 单行 JSON → adb forward tcp:0
    → 三条 stdio_bridge 真实 MCP 会话（S1/S2 select 同一 Flutter 实例，
       S3 select Kotlin 实例）
    → 场景 1：setPage 提交变化 → S1/S2 各自在 3s 上界内收到
       tools/list_changed（时延实测、latency > bound 即失败）+ 实时重列
       反映新页；S3 零收到、视图零泄漏
    → 场景 2：(a) S1 主动 tools/list 抢先于变化信号（快照不清待发信号，
       S2 仍收到）→ (b) 持续变化 A→B→A（首窗不推迟、合并后重列为最新、
       registryRevision 单调不回退）→ (c) epoch 切换抢进 200ms 合并窗
       （旧实例通知丢弃 + 旧 epoch 调用 binding_changed 拒绝）
    → 场景 3：(a) 静默丢失（客户端忽略通知构造：通知到达可观察但不自动
       更新，主动 tools/list 实时恢复）→ (b) App 同实例重连（driver
       disconnect → restartHub op：同 instanceId 重新在线、绑定会话不失效、
       全量同步；registryRevision 为「同一锁内快照版本」——App 侧会话重建
       即新世系从零基线，世系内单调由 s2b/s3d 承载）→ (c) 中心重启（同端口
       重启：MCP 会话死亡可观察、新会话 target_not_selected 不自动切换、
       driver 侧 RETRYING→CONNECTED 自动重连重登记、App 侧世系延续不重置）→
       (d) lease barrier（pause 挂起
       已获准 handler → 页面关闭 hub 侧生效 → 关闭期间刷新视图后旧工具
       unknown_tool 终端拒绝 → 在途调用 request_timeout/
       outcome_unknown 明确过期无重发 → resume 排空 → 重开同页后旧 const
       调用双层终端拒绝：SDK input 校验层（stale const，工具路径）+ hub 级
       page_capability_gone（meta 路径 stale scope_revision））
    → 场景 4：全程动态端口 + finally 仅清自有资源（进程组/精确端口映射/
       自有安装包/临时目录）

**组 2 混版 Q2'（HEAD v2 App + R008 v1 Hub，设备象限）**：旧 hub 以现
venv + ``PYTHONPATH=<EXPORT_TREE>/python`` 运行（BF013 Q2 已验 websockets
兼容）→ 透明计数代理（真实 wire 保留，连接数即拨号数）→ reverse 指向代
理 → HEAD driver（本文件写集内 dart 扩展的不兼容终态可观察面）连旧 hub →
connect_failed 单行 JSON（nativeTerminal=true）+ 无 ready + 拨号数有界（=1，
不无限重连）+ 旧 hub 对新 v2 hello 稳定拒绝（close 1008
protocol_incompatible 直连探针）。

**组 3 混版 Q1'（R008 v1 App + HEAD v2 Hub，设备象限——BF013 deferred
补全）**：HEAD hub（本文件 --serve 入口进程）→ reverse → 导出树自带
helper 以 hubbeta flavor（applicationId 共存策略，evidence 记录）构建安装
旧 example App（旧 driver BF024 形态）→ HEAD hub 拒绝每次 v1 hello
（``_rejections`` 拒绝记账 ledger 可观察）+ 真实 MCP wire list_instances
零注册 + 旧 App 行为如实记录（有界窗口、无 ready 即记录无 ready）。

全部超时显式、有界、可环境变量覆盖（DCP_E2E_* 家族 + 组内新面）。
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
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.types import ToolListChangedNotification
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

from debug_control_plane.mcp_plane.capability_mirror import ToolSpec

REPO = Path(__file__).resolve().parents[2]
PYTHON_ROOT = REPO / "python"
HELPER = REPO / "ci" / "r008-local-flutter-test.sh"
FLUTTER_TEST_TARGET = "integration_test/hub_native_driver_test.dart"

GATE_ENV = "DCP_R009_DYNAMIC_E2E"
GUARD_REASON = (
    "DCP_R009_DYNAMIC_E2E=1 未设置：R009 跨语言动态能力 e2e 不在全量套件内运行。"
    "正式路径为 bash scripts/run-tests.sh R009-BF010 integration cross_stack"
    "（命中 .dev-flow/R009/test-overrides/R009-BF010/integration-cross_stack.sh →"
    " ci/r009-dynamic-e2e.sh）；设备缺席时由该入口记 XLF_DEFERRED:device_required"
    "（退出 77），本文件 skip 不冒充通过"
)

pytestmark = pytest.mark.skipif(os.environ.get(GATE_ENV) != "1", reason=GUARD_REASON)

HUB_READY_RE = re.compile(r"^HUB_READY\s+(\S+)\s+(\d+)\s*$")
INSTANCE_ID_RE = re.compile(r"^[0-9a-f]{32}$")

# 设备腿 Flutter driver 身份（dart-define 注入；appId/deviceId 与 Kotlin 他
# 实例互异）。flavor=hubalpha（cleartext 通路，BF024 条件 overlay）。
FLAVOR = "hubalpha"
APPLICATION_ID = "com.debugplane.debug_control_plane_acceptance_example.hubalpha"
APP_ID = "r009.bf010.flutter.driver"
APP_NAME = "R009-BF010 flutter driver"

# 旧 App（Q1'）走 hubbeta flavor：新旧 applicationId 并存（共存策略裁决，
# evidence 记录），互不卸载干扰。
OLD_FLAVOR = "hubbeta"
OLD_APPLICATION_ID = "com.debugplane.debug_control_plane_acceptance_example.hubbeta"
OLD_APP_ID = "r008.flutter.e2e.beta"

# Kotlin/JVM driver（他实例隔离对照组，BF009 先例身份形态）。
KOTLIN_APP_ID = "com.pantas.fixture"
KOTLIN_DEVICE_ID = "jvm-fixture"
KOTLIN_LABEL = "bf010-kotlin-other-instance"
KOTLIN_FIXTURE_CAP_ID = "fixture"
KOTLIN_PAGE_CAP_ID = "fixture-page"
FLUTTER_PAGE_CAP_ID = "driver-page"

class ScenarioFailure(Exception):
    """场景失败（显式，不重试）。"""


def _page_tool_name(prefix: str, page_id: str | None) -> str:
    sanitized = re.sub(r"[^0-9A-Za-z_]", "_", (page_id or "none").lower())
    return f"{prefix}_{sanitized}_state"


def kotlin_fixture_tool() -> str:
    return "kotlin_fixture_state"


class DynamicPageProvider:
    """测试自有真实 provider：为 JVM/Flutter driver 的能力声明生成绑定视图
    工具（install 语义）。页面能力按 pageId 生成工具（工具面随页面集真实
    变化——「重列为最新」以实时 tools/list 断言的载体）。"""

    def matches(self, schema: Any, **_kwargs: Any) -> bool:
        return schema.capability_id in (
            KOTLIN_FIXTURE_CAP_ID,
            KOTLIN_PAGE_CAP_ID,
            FLUTTER_PAGE_CAP_ID,
        )

    def build_tools(self, schema: Any) -> list[ToolSpec]:
        if schema.capability_id == KOTLIN_FIXTURE_CAP_ID:
            return [
                ToolSpec(
                    kotlin_fixture_tool(),
                    "Read the JVM driver fixture state (GET /fixture).",
                    {"type": "object", "properties": {}},
                )
            ]
        if schema.capability_id == KOTLIN_PAGE_CAP_ID:
            return [
                ToolSpec(
                    _page_tool_name("kotlin_page", schema.page_id),
                    f"Read the JVM driver page state (page {schema.page_id}).",
                    {"type": "object", "properties": {}},
                )
            ]
        return [
            ToolSpec(
                _page_tool_name("flutter_page", schema.page_id),
                f"Read the Flutter driver page state (page {schema.page_id}).",
                {"type": "object", "properties": {}},
            )
        ]


async def _bridge_get(context: Any, segments: list[str]) -> Any:
    """经 BoundBridge 向绑定实例发真实 GET，返回 App 响应 body。"""
    result = await context.request("GET", segments, {}, None)
    return result.get("body")


def build_tool_handlers() -> dict[str, Any]:
    """handlers 按 tool 名精确匹配——hub 的 list_tools 要求每个 provider 生
    成的工具都有 handler（provider_handler_missing fail-loud）。页面工具名
    携带 pageId，因此场景会用的 pageId 全集在此静态注册（JVM 腿与设备腿
    的 pageId 同属本任务写集，耦合在 evidence 记录；新增场景页须同步本白
    名单，否则 hub 明确报 provider_handler_missing）。"""

    async def _fixture(context: Any, args: dict) -> Any:
        return await _bridge_get(context, ["fixture"])

    async def _kotlin_page(context: Any, args: dict) -> Any:
        return await _bridge_get(context, ["page"])

    async def _flutter_page(context: Any, args: dict) -> Any:
        return await _bridge_get(context, ["driver", "page"])

    handlers: dict[str, Any] = {kotlin_fixture_tool(): _fixture}
    # JVM 腿（HubIntegrationTest）：details + epoch 竞速 ep1..ep3。
    for page in ("details", "ep1", "ep2", "ep3"):
        handlers[_page_tool_name("kotlin_page", page)] = _kotlin_page
    # 设备腿（本协调器）：driver 初始页 + 场景页全集。
    for page in (
        "driver-initial", "p2", "p3", "p4", "p5", "ep1", "ep2", "ep3", "lost1", "lease1",
    ):
        handlers[_page_tool_name("flutter_page", page)] = _flutter_page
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
    parser = argparse.ArgumentParser(description="R009-BF010 hub serve subprocess entry")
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
# 协调器基础设施（仅正式路径运行，收集期零副作用；BF009 家族同形态）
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

    def lines_so_far(self) -> list[str]:
        drained: list[str] = []
        while True:
            try:
                drained.append(self.lines.get_nowait())
            except queue.Empty:
                return drained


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
        print(f"[R009-BF010] cleanup: {label} terminated own process group", flush=True)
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
        print(f"[R009-BF010] cleanup: {label} did not reap after SIGKILL", flush=True)


class RecordingClient(ClientSession):
    """记录 tools/list_changed 通知到达时刻的真实 SDK 会话（BF009 先例）。"""

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.list_changed_events: list[float] = []

    async def _received_notification(self, notification: Any) -> None:
        if isinstance(notification.root, ToolListChangedNotification):
            self.list_changed_events.append(time.monotonic())
            print(
                f"[R009-BF010] tools/list_changed received at {self.list_changed_events[-1]:.3f}",
                flush=True,
            )


class Sessions:
    """N 条真实 MCP SDK stdio 会话（各自经一条 stdio bridge 连中心 /mcp）。

    进程组隔离：bridge 子进程由 mcp SDK stdio_client 经 anyio.open_process
    创建，内部已 start_new_session=True（BF024 不变量）。enter/exit 必须同一
    协程（anyio cancel scope 约束）——全部场景在单一测试协程内驱动。
    """

    def __init__(self, hub_port: str, mcp_timeout: float, count: int):
        self.hub_port = hub_port
        self.mcp_timeout = mcp_timeout
        self.count = count
        self.stack: contextlib.AsyncExitStack | None = None
        self.clients: list[RecordingClient] = []

    async def __aenter__(self) -> Sessions:
        self.stack = contextlib.AsyncExitStack()
        uri = f"ws://127.0.0.1:{self.hub_port}/mcp"
        for _ in range(self.count):
            params = StdioServerParameters(
                env=dict(os.environ, PYTHONPATH=str(PYTHON_ROOT)),
                command=sys.executable,
                args=["-m", "debug_control_plane.hub.stdio_bridge", "--hub-uri", uri],
            )
            reader, writer = await self.stack.enter_async_context(stdio_client(params))
            session = await self.stack.enter_async_context(RecordingClient(reader, writer))
            await asyncio.wait_for(session.initialize(), self.mcp_timeout)
            self.clients.append(session)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        assert self.stack is not None
        await self.stack.__aexit__(*exc)

    def __getitem__(self, index: int) -> RecordingClient:
        return self.clients[index]


class CountingProxy:
    """透明 TCP 转发代理（BF013 Q2 先例）：真实 wire 保留，连接数即拨号数。"""

    def __init__(self, target_port: int):
        self.target = target_port
        self.connections = 0
        self._server: Any = None

    async def start(self) -> int:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        return self._server.sockets[0].getsockname()[1]

    async def _handle(self, reader: Any, writer: Any) -> None:
        self.connections += 1
        upstream_reader, upstream_writer = await asyncio.open_connection("127.0.0.1", self.target)

        async def pump(source: Any, dest: Any) -> None:
            try:
                while True:
                    data = await source.read(65536)
                    if not data:
                        break
                    dest.write(data)
                    await dest.drain()
            except Exception:
                pass
            finally:
                try:
                    dest.close()
                except Exception:
                    pass

        await asyncio.gather(
            pump(reader, upstream_writer), pump(upstream_reader, writer), return_exceptions=True
        )

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()


def _spawn_old_hub_sync(export_tree: Path) -> tuple[subprocess.Popen, int]:
    """旧（R008）v1-only hub：现 venv + PYTHONPATH=<导出树>/python 运行。"""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(export_tree / "python")
    proc = subprocess.Popen(
        [sys.executable, "-m", "debug_control_plane.hub.server", "--host", "127.0.0.1", "--port", "0"],
        cwd=str(export_tree), env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        line = proc.stderr.readline()  # type: ignore[union-attr]
        if line.startswith("HUB_READY"):
            return proc, int(line.split()[2])
        if proc.poll() is not None:
            raise ScenarioFailure(f"old hub exited {proc.returncode}: {proc.stderr.read() if proc.stderr else ''}")
    raise ScenarioFailure("old hub HUB_READY never observed")


class DynamicE2E:
    """R009-BF010 协调器：三组自洽（主场景 / Q2' / Q1'），组间失败隔离。"""

    def __init__(self, serial: str):
        if not serial:
            raise ScenarioFailure("DCP_TEST_DEVICE 未设置（正式路径由 ci/r009-dynamic-e2e.sh 注入）")
        self.serial = serial
        self.export_tree = Path(os.environ["EXPORT_TREE"]) if os.environ.get("EXPORT_TREE") else None
        # DCP_E2E_* 家族（R008/BF009 同名复用）+ 本任务新增面。
        self.hub_ready_timeout = _env_int("DCP_E2E_HUB_READY_TIMEOUT", 15)
        self.control_timeout = _env_int("DCP_E2E_CONTROL_TIMEOUT", 10)
        self.control_short_timeout = _env_int("DCP_E2E_CONTROL_SHORT_TIMEOUT", 3)
        self.mcp_timeout = _env_int("DCP_E2E_MCP_TIMEOUT", 60)
        self.list_changed_timeout = _env_int("DCP_E2E_LIST_CHANGED_TIMEOUT", 3)
        self.kotlin_ready_timeout = _env_int("DCP_E2E_KOTLIN_READY_TIMEOUT", 900)
        self.flutter_ready_timeout = _env_int("DCP_E2E_FLUTTER_READY_TIMEOUT", 2400)
        self.gradle_timeout = _env_int("DCP_E2E_GRADLE_TIMEOUT", 3600)
        self.helper_exit_timeout = _env_int("DCP_E2E_EXIT_TIMEOUT", 600)
        self.reconnect_timeout = _env_int("DCP_E2E_RECONNECT_TIMEOUT", 120)
        self.serve_attempts = _env_int("DCP_E2E_SERVE_ATTEMPTS", 5)
        self.dead_session_probe_timeout = _env_int("DCP_E2E_DEAD_SESSION_PROBE_TIMEOUT", 5)
        self.old_app_window = _env_int("DCP_E2E_OLD_APP_WINDOW", 20)
        self.serve_proc: subprocess.Popen | None = None
        self.kotlin: subprocess.Popen | None = None
        self.kotlin_reader: LineReader | None = None
        self.kotlin_instance: str | None = None
        self.kotlin_seq = 0
        self.helper: subprocess.Popen | None = None
        self._helper_reader: LineReader | None = None

        self.reverse_port: str | None = None
        self.forward_port: str | None = None
        self.proxy: CountingProxy | None = None
        self.old_hub: subprocess.Popen | None = None
        self.checkpoints: list[tuple[str, bool, str]] = []

    # -- 场景记账 -----------------------------------------------------------

    def pass_scenario(self, tag: str, name: str, detail: str) -> None:
        self.checkpoints.append((f"{tag} {name}", True, detail))
        print(f"PASS [{tag}] {name} — {detail}", flush=True)

    def note(self, message: str) -> None:
        print(f"[R009-BF010] {message}", flush=True)

    # -- 进程与设备 ---------------------------------------------------------

    async def _adb(self, args: tuple[str, ...], check: bool = True) -> subprocess.CompletedProcess:
        return await asyncio.to_thread(_adb_run_sync, self.serial, args, check)

    async def _spawn_serve(self, port: int | None = None) -> str:
        """spawn --serve 子进程并等真实就绪（stderr HUB_READY；固定端口用于
        同端口重启，以 TCP 连接探测定就绪——R008 先例）。"""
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
                raise ScenarioFailure(f"port {port} not listening within {self.hub_ready_timeout}s")
            await asyncio.sleep(0.2)

    async def _restart_hub(self, hub_port: str) -> str:
        assert self.serve_proc is not None
        self.note(f"restarting hub on same port {hub_port}")
        await asyncio.to_thread(_terminate_group_sync, self.serve_proc, "serve[restart]")
        self.serve_proc = None
        port = await self._spawn_serve(int(hub_port))
        self.pass_scenario("s3c", "hub-restarted-same-port", f"serve rebound 127.0.0.1:{port}")
        return port

    async def _make_reverse(self, target_port: str | int) -> str:
        proc = await self._adb(("reverse", "tcp:0", f"tcp:{target_port}"))
        assigned = proc.stdout.strip()
        if not re.fullmatch(r"\d+", assigned):
            raise ScenarioFailure(f"adb reverse tcp:0 did not report a port: {proc.stdout!r}")
        return assigned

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
        self.note("starting Kotlin/JVM other-instance driver (./gradlew -q :runHubTestDriver)")
        env = dict(os.environ)
        env["HUB_URL"] = f"ws://127.0.0.1:{hub_port}/app"
        env["HUB_INSTANCE_LABEL"] = KOTLIN_LABEL
        proc = subprocess.Popen(
            ["./gradlew", "-q", ":runHubTestDriver"],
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
                self.note(f"kotlin other-instance ready: instanceId={instance}")
                return

    # -- HEAD Flutter driver（helper integration 模式，R008 单 engine 形态） --

    async def _start_flutter_driver(
        self, hub_url: str, *, flavor: str = FLAVOR, connect_timeout: int = 60,
        helper: Path = HELPER, extra_dart_defines: dict[str, str] | None = None,
    ) -> None:
        """helper integration 模式上设备（R008 _start_host 形态）。"""
        defines = {
            "DRIVER_MODE": "external",
            "HUB_URL": hub_url,
            "DRIVER_APP_ID": APP_ID,
            "DRIVER_APP_NAME": APP_NAME,
            "DRIVER_DEVICE_ID": self.serial,
            "DRIVER_DEVICE_NAME": self.serial,
            "DRIVER_EXTERNAL_TIMEOUT_SECONDS": str(self.helper_exit_timeout + 120),
            "DRIVER_CONNECT_TIMEOUT_SECONDS": str(connect_timeout),
        }
        if extra_dart_defines:
            defines.update(extra_dart_defines)
        command = [
            "bash",
            str(helper),
            "integration",
            self.serial,
            FLUTTER_TEST_TARGET,
            "--flavor",
            flavor,
        ]
        for key, value in defines.items():
            command.append(f"--dart-define={key}={value}")
        proc = subprocess.Popen(
            command,
            cwd=str(REPO),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        reader = LineReader(proc.stdout, f"[{flavor}] ", echo=True)
        reader.start()
        self.helper = proc
        self._helper_reader = reader

    async def _await_helper_ready(self) -> dict[str, Any]:
        assert self.helper is not None and self._helper_reader is not None
        deadline = time.monotonic() + self.flutter_ready_timeout
        while True:
            line = await asyncio.to_thread(self._helper_reader.next_line, deadline)
            if line is None:
                raise ScenarioFailure(
                    f"driver ready not observed within {self.flutter_ready_timeout:g}s "
                    f"(proc exit={self.helper.poll()})"
                )
            frame = _parse_json_line(line)
            if frame is not None and frame.get("type") == "ready":
                if set(frame) != {"type", "appId", "instanceId", "controlPort"}:
                    raise ScenarioFailure(f"ready JSON keys {sorted(frame)} unexpected: {frame!r}")
                if frame["appId"] != APP_ID:
                    raise ScenarioFailure(f"ready appId {frame['appId']!r} != {APP_ID!r}")
                port = frame["controlPort"]
                if not isinstance(port, int) or not 0 < port < 65536:
                    raise ScenarioFailure(f"controlPort invalid: {port!r}")
                self.note(f"flutter driver ready: {json.dumps(frame)}")
                return frame

    async def _await_helper_exit(self, timeout: float) -> int:
        assert self.helper is not None
        deadline = time.monotonic() + timeout
        while True:
            code = self.helper.poll()
            if code is not None:
                return code
            if time.monotonic() >= deadline:
                raise ScenarioFailure(f"helper did not exit within {timeout:g}s")
            await asyncio.sleep(1.0)

    def _helper_lines(self) -> list[str]:
        return self._helper_reader.lines_so_far() if self._helper_reader else []

    # -- 控制面（BF024 同 id POST 协议，经 adb forward 直达设备侧 driver） ----

    def _control_sync(
        self, port: int, op: str, args: dict[str, Any], timeout: float,
        expect_timeout: bool = False,
    ) -> dict[str, Any] | None:
        request_id = f"bf010-{op}-{time.monotonic_ns()}"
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
            if expect_timeout:
                return None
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
        self, port: int, op: str, args: dict[str, Any] | None = None,
        timeout: float | None = None, expect_timeout: bool = False,
    ) -> dict[str, Any] | None:
        return await asyncio.to_thread(
            self._control_sync, port, op, args or {},
            timeout or self.control_timeout, expect_timeout,
        )

    # -- MCP 助手（select 后必须重取 tools/list：lowlevel schema 缓存坑） -----

    async def _call(
        self, client: ClientSession, name: str, args: dict[str, Any], *, expect_error: bool = False,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        bound = timeout or self.mcp_timeout
        try:
            result = await asyncio.wait_for(client.call_tool(name, args), bound)
        except asyncio.TimeoutError:
            raise ScenarioFailure(f"MCP tool {name} not answered within {bound:g}s") from None
        try:
            payload = json.loads(result.content[0].text)
        except ValueError:
            # attempt3 归因（evidence 记录）：provider 工具 inputSchema 的
            # binding_epoch/capability_revision 是 const——SDK server 端
            # input 校验（lowlevel server.py validate_input=True）先于 hub
            # handler 拦截 stale const，返回非 JSON 纯文本错误
            # （"Input validation error: X was not equal to Y"）。这是工具路
            # 径旧 const 调用的真实可观察终端拒绝形态（显式 isError、非静默
            # 执行）；hub 级 page_capability_gone 错误码由 meta 路径
            # （read_resource 的 scope_revision 自由参数）承载。错误文本如实
            # 透传供调用方断言；成功体的非 JSON 文本仍显式失败。
            if not result.isError:
                raise ScenarioFailure(
                    f"MCP tool {name}: non-JSON success body: {result.content[0].text!r}"
                ) from None
            payload = {"error": "tool_input_rejected", "detail": result.content[0].text}
        if result.isError != expect_error:
            state = "expected error, got success" if expect_error else "unexpected error"
            raise ScenarioFailure(f"MCP tool {name} {state}: {payload}")
        return payload

    async def _select(self, client: ClientSession, instance_id: str) -> int:
        payload = await self._call(client, "select_instance", {"instance_id": instance_id})
        epoch = payload.get("binding_epoch")
        if type(epoch) is not int:
            raise ScenarioFailure(f"select_instance did not return binding_epoch: {payload!r}")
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

    @staticmethod
    def _tool_args(schema: dict[str, Any], epoch: int) -> dict[str, Any]:
        args: dict[str, Any] = {"binding_epoch": epoch}
        revision = schema.get("properties", {}).get("capability_revision", {}).get("const")
        if revision is not None:
            args["capability_revision"] = revision
        return args

    def _page_caps(self, snapshot: dict[str, Any]) -> dict[str, str]:
        return {
            str(cap.get("id")): str(cap.get("pageId"))
            for cap in snapshot.get("capabilities", [])
            if cap.get("id") in (FLUTTER_PAGE_CAP_ID, KOTLIN_PAGE_CAP_ID)
        }

    async def _await_list_changed(
        self, client: RecordingClient, since: float, what: str
    ) -> float:
        """硬断言：since 之后 3s 上界内必有 tools/list_changed；时延超界即失败
        （BF009 裁决 e 改进义务——无观察窗余量；等待循环的收帧余量不进入
        断言值）。事件锚＝控制回复返回时刻（BF009 R7 认可口径）。"""
        bound = self.list_changed_timeout
        deadline = time.monotonic() + bound + 1.0
        while True:
            for stamp in client.list_changed_events:
                if stamp >= since:
                    latency = stamp - since
                    if latency > bound:
                        raise ScenarioFailure(
                            f"{what}: tools/list_changed latency {latency * 1000:.0f}ms "
                            f"exceeds the {bound:g}s bound (BF008 upper bound)"
                        )
                    return latency
            if time.monotonic() >= deadline:
                raise ScenarioFailure(
                    f"{what}: no tools/list_changed within {bound:g}s of the event "
                    f"(recorded={client.list_changed_events!r})"
                )
            await asyncio.sleep(0.02)

    async def _observe_list_changed(
        self, client: RecordingClient, since: float, within: float
    ) -> float | None:
        """软观察（无则 None，调用方如实记录）。"""
        deadline = time.monotonic() + within + 0.5
        while True:
            for stamp in client.list_changed_events:
                if stamp >= since:
                    return stamp - since
            if time.monotonic() >= deadline:
                return None
            await asyncio.sleep(0.02)

    def _notifications_since(self, client: RecordingClient, since: float) -> int:
        return sum(1 for stamp in client.list_changed_events if stamp > since)

    async def _poll(self, fn: Any, predicate: Any, timeout: float, what: str) -> Any:
        deadline = time.monotonic() + timeout
        while True:
            value = await fn()
            if predicate(value):
                return value
            if time.monotonic() >= deadline:
                raise ScenarioFailure(f"{what}: condition not reached within {timeout:g}s (last={value!r})")
            await asyncio.sleep(0.1)

    # -- 主流程 -------------------------------------------------------------

    async def run(self) -> int:
        groups: list[tuple[str, Any]] = [
            ("main", self._group_main),
            ("q2-mixed", self._group_q2_mixed),
            ("q1-mixed", self._group_q1_mixed),
        ]
        for name, group in groups:
            try:
                await group()
            except ScenarioFailure as failure:
                self.checkpoints.append((f"group {name} failure", False, str(failure)))
                print(f"FAIL [group {name}]: {failure}", flush=True)
            except Exception as failure:  # noqa: BLE001 — 显式失败并保留清理
                self.checkpoints.append((f"group {name} failure", False, repr(failure)))
                print(f"FAIL [group {name}]: unexpected coordinator failure: {failure!r}", flush=True)
                # attempt2 归因插桩：完整 traceback（含 ExceptionGroup 子树）——
                # repr 只见组壳不见源头行号，evidence 需要 origin 帧。
                traceback.print_exception(
                    type(failure), failure, failure.__traceback__, file=sys.stdout
                )
            finally:
                await self._cleanup_between_groups()
        failures = sum(1 for _, ok, _ in self.checkpoints if not ok)
        passed = sum(1 for _, ok, _ in self.checkpoints if ok)
        print(f"[R009-BF010] summary: {passed} passed, {failures} failed", flush=True)
        print("[R009-BF010] evidence-block-begin", flush=True)
        for label, ok, detail in self.checkpoints:
            print(f"[R009-BF010] {'PASS' if ok else 'FAIL'} {label} — {detail}", flush=True)
        print("[R009-BF010] evidence-block-end", flush=True)
        return 1 if failures else 0

    # -- 组 1：主场景 --------------------------------------------------------

    async def _group_main(self) -> None:
        hub_port = await self._spawn_serve()
        self.pass_scenario("s1", "hub-port0-ready", f"serve HUB_READY on 127.0.0.1:{hub_port}")
        self.reverse_port = await self._make_reverse(hub_port)
        self.note(f"reverse: device tcp:{self.reverse_port} -> host tcp:{hub_port} (own mapping)")
        self.pass_scenario("s4", "adb-reverse-tcp0", f"device tcp:{self.reverse_port} -> host tcp:{hub_port}")

        await self._start_kotlin(hub_port)
        assert self.kotlin_instance is not None
        self.pass_scenario("s1", "other-instance-ready", f"kotlin instanceId={self.kotlin_instance}")

        await self._start_flutter_driver(f"ws://127.0.0.1:{self.reverse_port}/app")
        ready = await self._await_helper_ready()
        control_port = int(ready["controlPort"])
        forward = await self._adb(("forward", "tcp:0", f"tcp:{control_port}"))
        assigned = forward.stdout.strip()
        if not re.fullmatch(r"\d+", assigned):
            raise ScenarioFailure(f"adb forward did not report a port: {forward.stdout!r}")
        self.forward_port = assigned
        self.note(f"forward: host tcp:{assigned} -> device tcp:{control_port} (own mapping)")
        self.pass_scenario("s4", "adb-forward-from-ready", f"forward tcp:{assigned} -> tcp:{control_port}")
        ctl = int(assigned)

        # 旧会话族用 AsyncExitStack 持有：3c 中心重启会杀死 stdio bridge，
        # 探活必须在重启后、上下文退出前进行；随后退出容忍死亡会话的
        # teardown 异常（属可观察面），再开新会话族（s4）。
        stack = contextlib.AsyncExitStack()
        try:
            sessions = await stack.enter_async_context(Sessions(hub_port, self.mcp_timeout, 3))
            s1, s2, s3 = sessions[0], sessions[1], sessions[2]

            # 实例定位：list_instances 按 (device_id, app_id)（dart 侧
            # instanceId 为本地生成，hub 注册身份由原生生成——R008 同口径）。
            listing = await self._poll(
                lambda: self._list_instances(s1),
                lambda rows: any(
                    str(item.get("device_id")) == self.serial and str(item.get("app_id")) == APP_ID
                    for item in rows.values()
                ) and any(str(item.get("app_id")) == KOTLIN_APP_ID for item in rows.values()),
                240, "app+kotlin instances online",
            )
            flutter_instance = next(
                instance_id
                for instance_id, item in listing.items()
                if str(item.get("device_id")) == self.serial and str(item.get("app_id")) == APP_ID
            )
            if listing[flutter_instance].get("online") is not True:
                raise ScenarioFailure(f"flutter instance not online: {listing[flutter_instance]!r}")
            self.pass_scenario(
                "s1", "flutter-instance-online",
                f"flutter driver instance {flutter_instance} online via list_instances",
            )

            await self._select(s3, self.kotlin_instance)
            epoch1 = await self._select(s1, flutter_instance)
            epoch2 = await self._select(s2, flutter_instance)
            await asyncio.sleep(0.5)
            base3 = len(s3.list_changed_events)
            base1 = len(s1.list_changed_events)
            if base1 < 1 or base3 < 1:
                raise ScenarioFailure(
                    f"select hints not observed (s1={base1}, s3={base3}) — delivery machinery unhealthy"
                )

            # -- 场景 1：同实例两会话各获通知 + 他实例隔离 --------------------
            tools_before = await self._list_tools(s1)
            initial_page_tool = _page_tool_name("flutter_page", "driver-initial")
            if initial_page_tool not in tools_before:
                raise ScenarioFailure(f"baseline tool view missing initial page tool: {sorted(tools_before)}")
            t0 = time.monotonic()
            result = await self.control(ctl, "setPage", {"pageId": "p2"})
            self.note(f"setPage p2 -> revision {result.get('revision')}")
            lat1 = await self._await_list_changed(s1, t0, "s1 two-session notify")
            lat2 = await self._await_list_changed(s2, t0, "s2 two-session notify")
            tools_after = await self._list_tools(s1)
            expected_tool = _page_tool_name("flutter_page", "p2")
            if expected_tool not in tools_after or initial_page_tool in tools_after:
                raise ScenarioFailure(f"re-listed view wrong: {sorted(tools_after)}")
            self.pass_scenario(
                "s1", "two-sessions-both-notified",
                f"S1 {lat1 * 1000:.0f}ms / S2 {lat2 * 1000:.0f}ms after the setPage control "
                f"reply (bound {self.list_changed_timeout}s, BF008 upper bound); "
                f"re-list carries {expected_tool}",
            )

            leaked = self._notifications_since(s3, t0)
            if leaked:
                raise ScenarioFailure(f"other-instance session received {leaked} notification(s) (isolation broken)")
            tools3 = await self._list_tools(s3)
            page_tools3 = [name for name in tools3 if name.startswith("flutter_page_")]
            if page_tools3 or kotlin_fixture_tool() not in tools3:
                raise ScenarioFailure(f"other-instance view leaked/misplaced: {sorted(tools3)}")
            self.pass_scenario(
                "s1", "other-instance-isolated",
                "S3 (kotlin-bound) zero list_changed over the whole window; its view carries "
                "only the kotlin fixture tool",
            )

            # -- 场景 2a：主动快照先于事件（快照不清待发信号，DEC-R009-01） --
            await self._list_tools(s1)  # 主动 tools/list（触发 hub→App 全量取）
            t2a = time.monotonic()
            await self.control(ctl, "setPage", {"pageId": "p3"})
            lat2a = await self._await_list_changed(s2, t2a, "s2 after s1 snapshot-preempt")
            fresh1 = await self._list_tools(s1)
            if _page_tool_name("flutter_page", "p3") not in fresh1:
                raise ScenarioFailure(f"s1 fresh query missing p3: {sorted(fresh1)}")
            self.pass_scenario(
                "s2a", "snapshot-preempt-keeps-pending-signal",
                f"s1 active tools/list before the change did not clear the pending signal: "
                f"s2 still notified {lat2a * 1000:.0f}ms after the commit; s1 next active query sees p3",
            )

            # -- 场景 2b：持续变化（首窗不推迟、合并后最新、revision 不回退） --
            caps_before = await self._list_capabilities(s2, epoch2)
            revision_before = caps_before.get("registryRevision")
            if type(revision_before) is not int:
                raise ScenarioFailure(f"snapshot lacks registryRevision: {caps_before!r}")
            t2b = time.monotonic()
            for page in ("p4", "p5", "p4"):
                await self.control(ctl, "setPage", {"pageId": page})
                await asyncio.sleep(0.1)
            lat2b = await self._await_list_changed(s1, t2b, "first window under continuous change")
            await asyncio.sleep(1.2)  # 合并窗 + 排空
            tools2b = await self._list_tools(s2)
            if _page_tool_name("flutter_page", "p4") not in tools2b or \
                    _page_tool_name("flutter_page", "p5") in tools2b:
                raise ScenarioFailure(f"merged re-list is not the latest: {sorted(tools2b)}")
            caps_after = await self._list_capabilities(s2, epoch2)
            revision_after = caps_after.get("registryRevision")
            if type(revision_after) is not int or revision_after < revision_before:
                raise ScenarioFailure(
                    f"registryRevision regressed: {revision_before} -> {revision_after}"
                )
            self.pass_scenario(
                "s2b", "continuous-change-first-window-not-deferred",
                f"first notification {lat2b * 1000:.0f}ms after the first commit; merged re-list "
                f"carries only the latest page (A->B->A -> p4); registryRevision "
                f"{revision_before}->{revision_after} monotonic",
            )

            # -- 场景 2c：切换 epoch（旧通知丢弃 + 旧 epoch 调用拒绝） --------
            captured = False
            for attempt in range(1, 4):
                t2c = time.monotonic()
                await self.control(ctl, "setPage", {"pageId": f"ep{attempt}"})
                old_epoch1 = epoch1
                epoch1 = await self._select(s1, self.kotlin_instance)
                await asyncio.sleep(1.2)
                delivered = self._notifications_since(s1, t2c)
                if delivered > 1:
                    self.note(f"epoch race lost on attempt {attempt}/3 (pre-switch delivery), retrying")
                    # 切回 flutter 实例后再战
                    epoch1 = await self._select(s1, flutter_instance)
                    await asyncio.sleep(0.3)
                    continue
                captured = True
                rejected = await self._call(
                    s1, "list_capabilities", {"binding_epoch": old_epoch1}, expect_error=True
                )
                if rejected.get("error") != "binding_changed":
                    raise ScenarioFailure(f"old-epoch list_capabilities not binding_changed: {rejected!r}")
                fresh_view = await self._list_capabilities(s1, epoch1)
                if type(fresh_view.get("registryRevision")) is not int:
                    raise ScenarioFailure(f"new epoch view malformed: {fresh_view!r}")
                # s2（仍绑定 flutter 实例）不受 s1 切换影响。
                unaffected = await self._list_tools(s2)
                if _page_tool_name("flutter_page", f"ep{attempt}") not in unaffected:
                    raise ScenarioFailure(f"s2 disturbed by s1 reselect: {sorted(unaffected)}")
                self.pass_scenario(
                    "s2c", "epoch-switch-drops-old-notification",
                    f"reselect raced into the 200ms merge window: exactly the select hint "
                    f"({delivered}) delivered, stale old-instance notification dropped; old epoch "
                    f"{old_epoch1} view rejected binding_changed; s2 unaffected",
                )
                break
            if not captured:
                raise ScenarioFailure("epoch merge-window race not captured within 3 attempts")
            # 恢复 s1 绑定 flutter 实例供后续场景使用。
            epoch1 = await self._select(s1, flutter_instance)
            await asyncio.sleep(0.3)

            # -- 场景 3a：静默丢失（客户端忽略通知构造，evidence 记录裁决） --
            cached_view = await self._list_tools(s2)
            t3a = time.monotonic()
            await self.control(ctl, "setPage", {"pageId": "lost1"})
            arrival = await self._observe_list_changed(s2, t3a, self.list_changed_timeout)
            if arrival is None:
                raise ScenarioFailure("silent-loss construction: notification did not even arrive on the wire")
            # 客户端不消费（无自动刷新面）：缓存视图保持旧页，无任何机制更新它。
            await asyncio.sleep(1.0)
            if _page_tool_name("flutter_page", "lost1") in cached_view:
                raise ScenarioFailure("cached view unexpectedly contains the new page (auto-update claimed)")
            fresh2 = await self._list_tools(s2)
            if _page_tool_name("flutter_page", "lost1") not in fresh2:
                raise ScenarioFailure(f"active query did not return the latest: {sorted(fresh2)}")
            self.pass_scenario(
                "s3a", "silent-loss-recovered-only-by-active-query",
                f"notification arrived on the wire ({arrival * 1000:.0f}ms) but the client-side "
                f"cached view stayed at the pre-change page; the active tools/list returned the "
                f"new page (design §2 'client ignores notification' semantics)",
            )

            # -- 场景 3b：App 同实例重连（restartHub op 主动路径） -------------
            caps_pre = await self._list_capabilities(s2, epoch2)
            revision_pre = caps_pre.get("registryRevision")
            await self.control(ctl, "disconnect")
            offline = await self._poll(
                lambda: self._list_instances(s1),
                lambda rows: rows.get(flutter_instance, {}).get("online") is not True,
                30, "flutter instance offline after disconnect",
            )
            self.note(f"after disconnect: online={offline.get(flutter_instance, {}).get('online')}")
            t3b_pre = time.monotonic()
            restarted = await self.control(ctl, "restartHub")
            t3b_post = time.monotonic()
            if restarted.get("phase") != "connected" or not isinstance(restarted.get("generation"), int):
                raise ScenarioFailure(f"restartHub result malformed: {restarted!r}")
            online = await self._poll(
                lambda: self._list_instances(s1),
                lambda rows: rows.get(flutter_instance, {}).get("online") is True,
                self.reconnect_timeout, "flutter instance back online after restartHub",
            )
            if flutter_instance not in online:
                raise ScenarioFailure(f"instance id changed across restartHub: {sorted(online)}")
            # 同一会话（未重选）全量同步：视图可用且反映当前页。
            caps_post = await self._list_capabilities(s2, epoch2)
            revision_post = caps_post.get("registryRevision")
            # attempt1 归因修正（evidence 记录）：restartHub 走 App 侧
            # stopHub→startHub——最后一个 lease 释放时 plugin-owned
            # ControlPlane 一并 stop（NativeControlPlaneBridge.kt :614-637
            # release→plane.stop→finished），下次 prepareHub 建全新
            # ControlPlane（scopeRevision 从 0 起算，ControlPlane.kt :109），
            # hub 侧新 generation 的 CapabilitySync 亦「从零重建」
            # （registry.py :16，BF007/附录 I.2/H.2）。registryRevision 语义
            # 为「同一锁内快照的注册表版本」（PROTOCOL.md :531），跨世系单调
            # 不是协议承诺——断言锚定：新基线合法（int ≥ 1）+ 全量同步视图
            # 正确 + 同会话绑定保持；世系内单调由 s2b（5→11）与 s3d（重开
            # capability_revision 前进）承载；hub 重启不重置 App 世系由 s3c
            # 后的 >= 断言承载（两侧语义对照）。
            if type(revision_post) is not int or revision_post < 1:
                raise ScenarioFailure(
                    f"post-reconnect revision malformed: {revision_pre!r} -> {revision_post!r}"
                )
            self.note(
                f"reconnect rebuilt the app-side registry lineage (last lease release "
                f"stopped the plugin-owned plane): registryRevision {revision_pre} -> "
                f"{revision_post} = fresh per-generation baseline (rebuilds-from-zero)"
            )
            pages_post = self._page_caps(caps_post)
            if pages_post.get(FLUTTER_PAGE_CAP_ID) != "lost1":
                raise ScenarioFailure(f"post-reconnect full sync wrong: {pages_post!r}")
            # 重连提交的通知：重注册提交发生在 restartHub 内部（先于控制回复
            # 返回），锚取窗口存在性断言——[控制发出, 回复+3s] 内必有到达，
            # 双锚偏移如实记录（区别于变化提交场景的回复锚硬上界断言）。
            notify_stamp = None
            deadline3b = t3b_post + self.list_changed_timeout
            while time.monotonic() < deadline3b:
                notify_stamp = next(
                    (stamp for stamp in s2.list_changed_events if stamp >= t3b_pre), None
                )
                if notify_stamp is not None:
                    break
                await asyncio.sleep(0.02)
            if notify_stamp is None:
                raise ScenarioFailure(
                    "restartHub reconnect commit never notified the bound session within "
                    f"{self.list_changed_timeout:g}s of the reply (recorded={s2.list_changed_events!r})"
                )
            lat3b_reply = notify_stamp - t3b_post
            self.pass_scenario(
                "s3b", "same-instance-reconnect-full-sync",
                f"restartHub reconnected generation={restarted['generation']}; same instanceId "
                f"online again; S2 (never reselected, epoch {epoch2}) full-synced (page=lost1; "
                f"registryRevision {revision_pre}->{revision_post} = app-side lineage rebuilt "
                f"with the plugin-owned plane, fresh per-generation baseline); reconnect commit "
                f"notified {'+' if lat3b_reply >= 0 else ''}{lat3b_reply * 1000:.0f}ms off the "
                f"control reply (commit precedes the reply; window anchored at the call)",
            )

            # -- 场景 3c：中心重启（被动重连路径 + MCP 会话死亡 + 显式重选） --
            hub_port = await self._restart_hub(hub_port)
            dead_probe = None
            try:
                await asyncio.wait_for(
                    s2.list_tools(), self.dead_session_probe_timeout
                )
            except Exception as error:  # noqa: BLE001 — 死亡会话的可观察面
                dead_probe = repr(error)
        finally:
            try:
                await stack.__aexit__(None, None, None)
            except Exception as error:  # noqa: BLE001 — 死亡会话 teardown 面如实记录
                self.note(f"dead-session teardown raised (expected family): {error!r}")
        if dead_probe is None:
            raise ScenarioFailure("old MCP session unexpectedly alive across a hub restart")
        self.pass_scenario(
            "s3c", "mcp-sessions-closed-observable",
            f"hub restart closed the MCP sessions: old S2 tools/list failed within "
            f"{self.dead_session_probe_timeout:g}s ({dead_probe[:120]})",
        )
        # driver 侧 RETRYING→CONNECTED 自动重连重登记（同 instanceId）。
        async with Sessions(hub_port, self.mcp_timeout, 1) as fresh:
            s4 = fresh[0]
            rereg = await self._poll(
                lambda: self._list_instances(s4),
                lambda rows: rows.get(flutter_instance, {}).get("online") is True,
                self.reconnect_timeout, "flutter driver auto-reregistered after hub restart",
            )
            if flutter_instance not in rereg:
                raise ScenarioFailure(f"instance id changed across hub restart: {sorted(rereg)}")
            # 不自动切换：新会话未选时调用明确 target_not_selected。
            rejected = await self._call(s4, "list_capabilities", {"binding_epoch": 1}, expect_error=True)
            if rejected.get("error") != "target_not_selected":
                raise ScenarioFailure(f"fresh session not target_not_selected: {rejected!r}")
            epoch4 = await self._select(s4, flutter_instance)
            view4 = await self._list_capabilities(s4, epoch4)
            if type(view4.get("registryRevision")) is not int:
                raise ScenarioFailure(f"post-restart view malformed: {view4!r}")
            # 两侧对照（attempt1 归因修正的另一半）：hub 重停不停 App——
            # plugin 会话/ControlPlane 存活、仅 ws 客户端 RETRYING 重拨，
            # App 侧世系跨越 hub 重启延续（registryRevision 不低于 s3b 重连
            # 后的新基线）；与 s3b「App 侧会话重建 → 世系从零」互为对照。
            revision_after_hub_restart = view4.get("registryRevision")
            if revision_after_hub_restart < revision_post:
                raise ScenarioFailure(
                    "hub restart unexpectedly reset the surviving app-side lineage: "
                    f"{revision_post} -> {revision_after_hub_restart}"
                )
            self.note(
                f"app-side lineage continued across the hub restart: registryRevision "
                f"{revision_post} -> {revision_after_hub_restart} (plane survived; ws client re-dialed)"
            )
            self.pass_scenario(
                "s3c", "hub-restart-reselect-recovers",
                "driver auto-reregistered same instanceId (RETRYING->CONNECTED); fresh "
                "session required explicit select (target_not_selected before), view recovered",
            )

            # -- 场景 3d：lease barrier（pause + 页面关闭 + 终端拒绝） ------
            t3d = time.monotonic()
            await self.control(ctl, "setPage", {"pageId": "lease1"})
            await self._await_list_changed(s4, t3d, "lease page commit")
            tools_lease = await self._list_tools(s4)
            lease_tool = _page_tool_name("flutter_page", "lease1")
            if lease_tool not in tools_lease:
                raise ScenarioFailure(f"lease page tool missing: {sorted(tools_lease)}")
            lease_args = self._tool_args(tools_lease[lease_tool], epoch4)
            # 页能力 scopeRevision（meta 路径 stale 断言的锚，PROTOCOL §3.2：
            # 声明携带 scopeRevision）。
            caps_lease = await self._list_capabilities(s4, epoch4)
            stale_scope_revision = next(
                (
                    cap.get("scopeRevision")
                    for cap in caps_lease.get("capabilities", [])
                    if cap.get("id") == FLUTTER_PAGE_CAP_ID
                ),
                None,
            )
            if type(stale_scope_revision) is not int:
                raise ScenarioFailure(f"lease page scopeRevision missing: {caps_lease!r}")

            await self.control(ctl, "pause")
            stalled = asyncio.create_task(
                self._call(s4, lease_tool, lease_args, expect_error=True, timeout=25)
            )
            waiting = await self._poll(
                lambda: self.control(ctl, "snapshot"),
                lambda snap: snap.get("waitingHandlers") == 1,
                10, "paused handler reached (waitingHandlers==1)",
            )
            self.note(f"paused handler observable: {waiting}")
            await asyncio.sleep(1.0)
            snapshot_again = await self.control(ctl, "snapshot")
            if snapshot_again.get("waitingHandlers") != 1:
                raise ScenarioFailure(
                    f"hub replayed the request during pause: {snapshot_again!r}"
                )
            # 页面关闭（closeBegin 阶段 hub 侧隐藏即生效；closeAwait 因
            # handler 挂起而阻塞——控制面短超时即返回 None，barrier 语义）。
            closing = await self.control(
                ctl, "setPage", {"pageId": None}, timeout=self.control_short_timeout,
                expect_timeout=True,
            )
            if closing is not None:
                raise ScenarioFailure(f"setPage during pause unexpectedly completed: {closing!r}")
            hidden = await self._poll(
                lambda: self._list_capabilities(s4, epoch4),
                lambda caps: FLUTTER_PAGE_CAP_ID not in self._page_caps(caps),
                10, "page hidden hub-side while its handler still gated",
            )
            self.note(f"page hidden while handler gated: pages={self._page_caps(hidden)}")
            # 关闭期间旧工具调用（客户端已刷新视图的形态）：先 relist 刷新
            # 会话 view（tools/list 是 hub 侧聚合，不进 driver，pause 期间可
            # 用），旧工具名不在当前视图 → 明确 unknown_tool 拒绝
            # （mcp_session invoke_provider：binding 缺失即 unknown_tool，不静
            # 默、不旧值返回、不派发到被闸的 handler）。
            tools_during_close = await self._list_tools(s4)
            if lease_tool in tools_during_close:
                raise ScenarioFailure(f"closed page tool still listed: {sorted(tools_during_close)}")
            gone_during_close = await self._call(s4, lease_tool, lease_args, expect_error=True)
            if gone_during_close.get("error") != "unknown_tool":
                raise ScenarioFailure(f"closed-page call not explicitly rejected: {gone_during_close!r}")
            # 已获准操作明确过期：中心 10s request timeout（整段等待）。
            timed_out = await stalled
            if timed_out.get("error") != "request_timeout" or timed_out.get("outcome_unknown") is not True:
                raise ScenarioFailure(f"paused call did not expire explicitly: {timed_out!r}")
            await self.control(ctl, "resume")
            drained = await self._poll(
                lambda: self.control(ctl, "snapshot"),
                lambda snap: snap.get("waitingHandlers") == 0,
                10, "paused handler drained after resume",
            )
            self.note(f"drained: {drained}")
            # 挂起的 closeAwait 排空后落地（driver _revision 前进 +1）——重开
            # 同页前的确定性 settle 信号，避免与 _closePage 尾部竞争。
            revision_before_close = int(waiting["revision"])
            closed_settled = await self._poll(
                lambda: self.control(ctl, "snapshot"),
                lambda snap: snap.get("revision") == revision_before_close + 1,
                10, "pending page close settled (driver revision advanced)",
            )
            self.note(f"close settled: {closed_settled}")
            # 旧工具终端拒绝语义（重开同 pageId）：能力同 id 重注册、
            # scopeRevision 前进，工具名回到视图但 capability_revision const
            # 已换新 → 以旧 const 调用明确 page_capability_gone（revision 失
            # 配错误码），非静默过期。
            t_reopen = time.monotonic()
            await self.control(ctl, "setPage", {"pageId": "lease1"})
            await self._await_list_changed(s4, t_reopen, "lease page reopen commit")
            tools_reopen = await self._list_tools(s4)
            if lease_tool not in tools_reopen:
                raise ScenarioFailure(f"reopened page tool missing: {sorted(tools_reopen)}")
            reopen_args = self._tool_args(tools_reopen[lease_tool], epoch4)
            if reopen_args.get("capability_revision") == lease_args.get("capability_revision"):
                raise ScenarioFailure(
                    f"reopen did not advance capability_revision: {reopen_args!r} vs {lease_args!r}"
                )
            # 旧 const 调用的终端拒绝——两层真实可观察形态（attempt3 归因修正）：
            # (a) 工具路径：SDK server 端 input 校验对 stale capability_revision
            #     const 显式拒绝（isError + 非静默、不派发执行）；
            # (b) meta 路径（read_resource 的 scope_revision 为自由参数，无
            #     const 遮蔽）：hub 级 page_capability_gone 错误码（backend
            #     设计 §7 旧工具终端拒绝语义的 hub 承载面）。
            stale = await self._call(s4, lease_tool, lease_args, expect_error=True)
            if stale.get("error") != "tool_input_rejected" or (
                "Input validation error" not in str(stale.get("detail"))
            ):
                raise ScenarioFailure(f"old-const tool call not explicitly rejected: {stale!r}")
            self.note(f"tool-path stale-const rejection: {stale.get('detail')}")
            meta_stale = await self._call(s4, "read_resource", {
                "binding_epoch": epoch4,
                "device_id": self.serial,
                "capability_id": FLUTTER_PAGE_CAP_ID,
                "resource_path": ["driver", "page"],
                "scope": "page",
                "page_id": "lease1",
                "scope_revision": stale_scope_revision,
            }, expect_error=True)
            if meta_stale.get("error") != "page_capability_gone":
                raise ScenarioFailure(f"stale-scope meta call not page_capability_gone: {meta_stale!r}")
            self.pass_scenario(
                "s3d", "page-close-lease-barrier",
                "paused handler observed (waitingHandlers==1, no replay); page close hid the "
                "capability hub-side while the handler stayed gated; refreshed-view call on the "
                "closed page explicitly unknown_tool; in-flight call expired "
                "request_timeout/outcome_unknown; resume drained to 0 with no duplicate "
                "execution; reopen advanced capability_revision — the old-const tool call was "
                "explicitly rejected by the SDK input-validation layer (stale const, isError), "
                "and the stale-scope meta call was rejected page_capability_gone hub-side",
            )

        # 收尾：driver 有序退出。
        await self.control(ctl, "exit")
        helper_exit = await self._await_helper_exit(self.helper_exit_timeout)
        if helper_exit != 0:
            raise ScenarioFailure(f"flutter driver helper exited {helper_exit}")
        await self.kotlin_op("disconnect")
        await self.kotlin_op("exit")
        self.pass_scenario(
            "s4", "orderly-exit",
            "driver helper exit 0; kotlin disconnect+exit clean",
        )

    # -- 组 2：混版 Q2'（HEAD v2 App + R008 v1 Hub） --------------------------

    async def _group_q2_mixed(self) -> None:
        if self.export_tree is None:
            self.note("q2 skipped: EXPORT_TREE not provided (ci mixed leg must export first)")
            return
        loop = asyncio.get_running_loop()
        self.old_hub, old_port = await loop.run_in_executor(None, _spawn_old_hub_sync, self.export_tree)
        self.note(f"old (R008) v1 hub on 127.0.0.1:{old_port} (PYTHONPATH={self.export_tree}/python)")
        self.proxy = CountingProxy(old_port)
        proxy_port = await self.proxy.start()
        self.reverse_port = await self._make_reverse(proxy_port)
        self.note(f"reverse -> counting proxy tcp:{self.reverse_port} -> tcp:{proxy_port} -> old hub tcp:{old_port}")

        await self._start_flutter_driver(
            f"ws://127.0.0.1:{self.reverse_port}/app", connect_timeout=25
        )
        # 无 ready：helper 以非零退出（driver 有界连接等待失败）。
        exit_code = await self._await_helper_exit(self.flutter_ready_timeout + 60)
        lines = self._helper_lines()
        ready_frames = [
            frame for frame in (
                _parse_json_line(line) for line in lines
            ) if frame is not None and frame.get("type") == "ready"
        ]
        if ready_frames:
            raise ScenarioFailure(f"v2 App against v1 hub unexpectedly reached ready: {ready_frames!r}")
        failed_frames = [
            frame for frame in (
                _parse_json_line(line) for line in lines
            ) if frame is not None and frame.get("type") == "connect_failed"
        ]
        if not failed_frames:
            raise ScenarioFailure("connect_failed frame not observed in the helper output")
        probe = failed_frames[0]
        if probe.get("nativeTerminal") is not True or probe.get("probePhase") != "incompatible":
            raise ScenarioFailure(
                f"connect failure not classified as a native terminal: {probe!r}"
            )
        dials = self.proxy.connections
        if dials != 1:
            raise ScenarioFailure(f"v2 App must not redial after version rejection (saw {dials} connections)")
        if exit_code == 0:
            raise ScenarioFailure("helper unexpectedly exited 0 against the v1 hub")
        # 旧 hub 对新 v2 hello 稳定拒绝（直连探针，close 1008 protocol_incompatible）。
        async with connect(f"ws://127.0.0.1:{old_port}/app") as ws:
            hello = {
                "type": "hello", "hubProtocol": 2, "deviceId": "d", "deviceName": "D",
                "appId": "probe", "appName": "P", "instanceId": "c" * 32,
            }
            await ws.send(json.dumps(hello))
            try:
                await ws.recv()
                raise ScenarioFailure("old hub accepted a v2 hello")
            except ConnectionClosed:
                if ws.close_code != 1008 or ws.close_reason != "protocol_incompatible":
                    raise ScenarioFailure(
                        f"old hub close wrong: {ws.close_code}/{ws.close_reason}"
                    ) from None
        self.pass_scenario(
            "q2", "head-app-vs-old-hub",
            f"HEAD v2 driver vs R008 v1 hub: exit={exit_code}, no ready, connect_failed "
            f"classified nativeTerminal=true (hubState error face), dials=={dials} (no infinite "
            f"reconnect), old hub rejects fresh v2 hello close 1008 protocol_incompatible",
        )

    # -- 组 3：混版 Q1'（R008 v1 App + HEAD v2 Hub；BF013 deferred 补全） ------

    async def _group_q1_mixed(self) -> None:
        if self.export_tree is None:
            self.note("q1 skipped: EXPORT_TREE not provided (ci mixed leg must export first)")
            return
        from debug_control_plane.hub.mcp_transport import install
        from debug_control_plane.hub.server import HubServer

        hub = HubServer()
        install(hub, providers=[DynamicPageProvider()], tool_handlers=build_tool_handlers())
        server = await hub.start("127.0.0.1", 0)
        hub_port = server.sockets[0].getsockname()[1]
        self.note(f"HEAD v2 hub (in-process, provider-backed) on 127.0.0.1:{hub_port}")
        try:
            self.reverse_port = await self._make_reverse(hub_port)
            old_helper = self.export_tree / "ci" / "r008-local-flutter-test.sh"
            if not old_helper.is_file():
                raise ScenarioFailure(f"export-tree helper missing: {old_helper}")
            env = dict(os.environ, R008_PUB_OFFLINE="1")
            hub_url = f"ws://127.0.0.1:{self.reverse_port}/app"
            command = [
                "bash", str(old_helper), "integration", self.serial, FLUTTER_TEST_TARGET,
                "--flavor", OLD_FLAVOR,
                "--dart-define=DRIVER_MODE=external",
                f"--dart-define=HUB_URL={hub_url}",
                f"--dart-define=DRIVER_APP_ID={OLD_APP_ID}",
                "--dart-define=DRIVER_APP_NAME=R009-BF010 old v1 app",
                f"--dart-define=DRIVER_DEVICE_ID={self.serial}",
                f"--dart-define=DRIVER_DEVICE_NAME={self.serial}",
            ]
            self.note(f"launching old-tree helper ({OLD_FLAVOR} flavor, applicationId coexistence)")
            proc = subprocess.Popen(
                command, cwd=str(REPO), env=env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                start_new_session=True,
            )
            reader = LineReader(proc.stdout, "[old-app] ", echo=True)
            reader.start()
            self.helper = proc
            self._helper_reader = reader

            async def rejection_count() -> int:
                return hub._rejections.get(1, [0, 0.0])[0]

            # 等首个 v1 拒绝出现（构建安装分钟级，有界）。
            first_reject = await self._poll(
                rejection_count, lambda count: count >= 1, self.flutter_ready_timeout,
                "old v1 app first rejected hello",
            )
            self.note(f"first v1 rejection observed (ledger={first_reject})")
            # 有界窗口观察旧 App 实际行为（无 ready 即记录无 ready）。
            await asyncio.sleep(self.old_app_window)
            count = await rejection_count()
            ready_frames = [
                frame for frame in (
                    _parse_json_line(line) for line in self._helper_lines()
                ) if frame is not None and frame.get("type") == "ready"
            ]
            # 真实 MCP wire：list_instances 零注册。
            params = StdioServerParameters(
                env=dict(os.environ, PYTHONPATH=str(PYTHON_ROOT)),
                command=sys.executable,
                args=["-m", "debug_control_plane.hub.stdio_bridge", "--hub-uri", f"ws://127.0.0.1:{hub_port}/mcp"],
            )
            async with stdio_client(params) as (reader2, writer2):
                async with ClientSession(reader2, writer2) as client:
                    await asyncio.wait_for(client.initialize(), self.mcp_timeout)
                    result = await asyncio.wait_for(client.call_tool("list_instances", {}), self.mcp_timeout)
                    listing = json.loads(result.content[0].text)
            if listing != []:
                raise ScenarioFailure(f"old v1 app must not register, list_instances={listing}")
            if ready_frames:
                raise ScenarioFailure(f"old v1 app unexpectedly reached ready on the v2 hub: {ready_frames!r}")
            self.pass_scenario(
                "q1", "old-app-vs-head-hub",
                f"R008 v1 app vs HEAD v2 hub: {count} v1 hellos rejected over a "
                f"{self.old_app_window}s window (close 1008 protocol_incompatible, rejection "
                f"ledger), list_instances==[] over the real MCP wire, no ready (recorded as-is)",
            )
        finally:
            if self.helper is not None and self.helper.poll() is None:
                await asyncio.to_thread(_terminate_group_sync, self.helper, "old-app-helper")
            await self._adb(("shell", "am", "force-stop", OLD_APPLICATION_ID), check=False)
            uninstall = await self._adb(("uninstall", OLD_APPLICATION_ID), check=False)
            self.note(
                f"q1 cleanup: {OLD_APPLICATION_ID} "
                f"{'removed' if uninstall.returncode == 0 else 'absent'}"
            )
            server.close()
            await server.wait_closed()

    # -- 组间清理（组内资源在组尾/finally 收割） ------------------------------

    async def _cleanup_between_groups(self) -> None:
        if self.helper is not None and self.helper.poll() is None:
            await asyncio.to_thread(_terminate_group_sync, self.helper, "helper")
        self.helper = None
        self._helper_reader = None
        if self.kotlin is not None:
            if self.kotlin.poll() is None:
                try:
                    await self.kotlin_op("disconnect")
                    await self.kotlin_op("exit")
                except ScenarioFailure:
                    pass
            if self.kotlin.poll() is None:
                await asyncio.to_thread(_terminate_group_sync, self.kotlin, "kotlin-gradle")
        self.kotlin = None
        self.kotlin_reader = None
        self.kotlin_instance = None
        if self.serve_proc is not None:
            await asyncio.to_thread(_terminate_group_sync, self.serve_proc, "serve")
        self.serve_proc = None
        if self.old_hub is not None:
            if self.old_hub.poll() is None:
                await asyncio.to_thread(_terminate_group_sync, self.old_hub, "old-hub")
            self.old_hub = None
        if self.proxy is not None:
            await self.proxy.stop()
            self.proxy = None
        if self.forward_port is not None:
            await self._adb(("forward", "--remove", f"tcp:{self.forward_port}"), check=False)
            self.note(f"cleanup: removed own forward tcp:{self.forward_port}")
            self.forward_port = None
        if self.reverse_port is not None:
            await self._adb(("reverse", "--remove", f"tcp:{self.reverse_port}"), check=False)
            self.note(f"cleanup: removed own reverse tcp:{self.reverse_port}")
            self.reverse_port = None
        for application_id in (APPLICATION_ID, OLD_APPLICATION_ID):
            await self._adb(("shell", "am", "force-stop", application_id), check=False)
            proc = await self._adb(("uninstall", application_id), check=False)
            state = "removed" if proc.returncode == 0 else "absent"
            self.note(f"cleanup: {application_id} {state}")
        self.note("inter-group cleanup done (own process groups/mappings/packages released)")


@pytest.mark.asyncio
async def test_dynamic_e2e_multisession_faults_and_mixed_versions():
    """真实 v2 中心 + 真实多 MCP 会话 + 真实 Kotlin/Flutter driver：通知、
    重列、隔离、重连与混版五面端到端（4 场景 + Q1'/Q2' 设备象限）。"""
    if os.environ.get(GATE_ENV) != "1":
        pytest.skip(GUARD_REASON)
    coordinator = DynamicE2E(serial=os.environ.get("DCP_TEST_DEVICE", ""))
    assert await coordinator.run() == 0, "R009-BF010 cross-stack dynamic e2e failed (see scenario log above)"
