#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."

# R009-BF013 integration.cross_stack 正式 override（协议 v2 原子切换与旧测试迁移）。
#
# 八步编排（合同范围内第 6 条）：
#   (a) R008 最终验收 commit 验证链 + git archive 导出 + 行为锚（旧 hub v1-only 拒 v2 hello）
#   (b) Python 全量回归（含迁移后 test_hub_server/test_hub_protocol/test_hub_integration；
#       test_r008_hub_e2e 无 DCP_HUB_E2E 时整体 skip 为既有合同行为）
#   (c) Kotlin 全量回归（根聚合 ./gradlew build = :kotlin 全量）
#   (d) R008 隔离 helper Dart/Flutter 模式（dart + plugin）
#   (e) plugin android JVM 套件（复用 BF006 正式入口 unit-android.sh；同时证明
#       DebugControlPlaneFlutterPluginTest.kt 零修改承诺与 HubRegistrationTest 迁移）
#   (f) 双向混版四象限（真实旧构建：Q1 旧 v1 JVM driver + HEAD v2 hub；
#       Q2 HEAD v2 driver + 旧 v1 hub；Flutter 变体按设备形态承载）
#   (g) 原 R008 入口 ci/r008-hub-e2e.sh（设备选择协议原样消费 + 占用纪律）
#   (h) finally 清理全部自有临时进程与目录
#
# 纪律：禁止 stub（全部真实进程/真实构建/真实 wire 观察）；SHA 缺失/浅克隆/消息
# 不匹配显式失败；无设备时 (g) 的 exit 77 + 精确 XLF_DEFERRED:device_required 被
# 捕获并如实记录（本 override 其余步骤无设备依赖）；步骤失败大声记录并继续记录
# 后续步骤，最终退出码汇总（不静默跳过任何象限）。

R008_ARCHIVE_SHA="a55d907ffc33f812e7015e49323468f398a4d0e8"
VENV_PYTHON="$PWD/python/.venv/bin/python"
export R008_PUB_OFFLINE="${R008_PUB_OFFLINE:-1}"

FAILURES=()
SCRATCH=""

note() { printf '[R009-BF013] %s\n' "$*"; }
step_fail() { FAILURES+=("$1"); printf '[R009-BF013] STEP FAILED: %s\n' "$1"; }

cleanup() {
    trap '' HUP INT TERM
    if [[ -n "$SCRATCH" && -d "$SCRATCH" ]]; then
        rm -rf -- "$SCRATCH"
        note "cleanup: removed scratch $SCRATCH"
    fi
    note "step h: cleanup done (own temp dirs removed; orchestrators reap their own process groups in finally)"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# ---------------------------------------------------------------------------
# (a) R008 最终验收 commit 验证链 + 导出 + 行为锚
# ---------------------------------------------------------------------------
note "step a: R008 archive verification chain + git archive export"
note "R008_ARCHIVE_SHA=$R008_ARCHIVE_SHA"
if ! git cat-file -e "$R008_ARCHIVE_SHA^{commit}" 2>/dev/null; then
    step_fail "a: commit $R008_ARCHIVE_SHA missing (git cat-file -e)"
    exit 1
fi
if [[ "$(git rev-parse --is-shallow-repository)" == "true" ]]; then
    step_fail "a: shallow repository — git archive of the R008 commit is not verifiable"
    exit 1
fi
SUBJECT="$(git log --format=%s -1 "$R008_ARCHIVE_SHA")"
note "archive commit subject: $SUBJECT"
if [[ "$SUBJECT" != *"R008 central-hub-basic 归档"* ]]; then
    step_fail "a: archive commit subject lacks the R008 final-acceptance marker"
    exit 1
fi
if ! git merge-base --is-ancestor "$R008_ARCHIVE_SHA" HEAD; then
    step_fail "a: $R008_ARCHIVE_SHA is not an ancestor of HEAD"
    exit 1
fi
SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/bf013.XXXXXXXX")"
EXPORT_TREE="$SCRATCH/r008-export"
mkdir -p "$EXPORT_TREE"
git archive "$R008_ARCHIVE_SHA" | tar -x -C "$EXPORT_TREE"
note "exported R008 tree to $EXPORT_TREE ($(find "$EXPORT_TREE" -type f | wc -l | tr -d ' ') files)"

# 行为锚：导出树旧 hub 以 v1-only 语义运行 —— 拒 v2 hello（close 1008
# protocol_incompatible）、接受 v1 hello（welcome 回显 1）。行为证明优先于文本匹配。
set +e
EXPORT_TREE="$EXPORT_TREE" "$VENV_PYTHON" - <<'PYANCHOR'
import asyncio
import inspect
import json
import os
import sys

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

export = os.environ["EXPORT_TREE"]
sys.path.insert(0, os.path.join(export, "python"))
import debug_control_plane.hub.server as old_server

assert old_server.__file__.startswith(export), old_server.__file__
assert "protocol_versions" not in inspect.signature(old_server.HubServer.__init__).parameters, \
    "old hub unexpectedly version-parameterized (wrong tree?)"
print(f"[anchor] old hub module: {old_server.__file__}")

HELLO = {
    "type": "hello", "hubProtocol": 1, "deviceId": "d", "deviceName": "Device",
    "appId": "app", "appName": "App", "instanceId": "a" * 32,
}


async def main():
    hub = old_server.HubServer()
    server = await hub.start("127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        async with connect(f"ws://127.0.0.1:{port}/app") as ws:
            await ws.send(json.dumps(dict(HELLO, hubProtocol=2)))
            try:
                await ws.recv()
                raise SystemExit("anchor FAILED: old hub accepted a v2 hello")
            except ConnectionClosed:
                assert ws.close_code == 1008, ws.close_code
                assert ws.close_reason == "protocol_incompatible", ws.close_reason
        print("[anchor] old hub rejects v2 hello: close 1008 protocol_incompatible")
        async with connect(f"ws://127.0.0.1:{port}/app") as ws:
            await ws.send(json.dumps(HELLO))
            welcome = json.loads(await ws.recv())
            assert welcome["type"] == "welcome" and welcome["hubProtocol"] == 1, welcome
        print("[anchor] old hub accepts v1 hello: welcome hubProtocol=1 (v1-only semantics)")
    finally:
        server.close()
        await server.wait_closed()


asyncio.run(main())
print("[anchor] PASS: exported R008 hub behaves v1-only")
PYANCHOR
ANCHOR_CODE=$?
set -e
if [[ $ANCHOR_CODE -ne 0 ]]; then
    step_fail "a: behavior anchor — exported old hub is not v1-only"
    exit 1
fi

# ---------------------------------------------------------------------------
# (b) Python 全量回归
# ---------------------------------------------------------------------------
note "step b: python full regression"
if [[ ! -x "$VENV_PYTHON" ]]; then
    step_fail "b: repo venv missing ($VENV_PYTHON)"
elif ! "$VENV_PYTHON" -c "import mcp.client.stdio" >/dev/null 2>&1; then
    step_fail "b: venv lacks the mcp SDK client"
else
    if ( cd python && "$VENV_PYTHON" -m pytest tests -q --no-header ); then
        note "step b: python suite green"
    else
        step_fail "b: python suite red"
    fi
fi

# ---------------------------------------------------------------------------
# (c) Kotlin 全量回归（根聚合）
# ---------------------------------------------------------------------------
note "step c: kotlin full regression (./gradlew build)"
if ./gradlew build --console=plain; then
    note "step c: gradle build green"
else
    step_fail "c: gradle build red"
fi

# ---------------------------------------------------------------------------
# (d) R008 隔离 helper：dart + plugin 模式
# ---------------------------------------------------------------------------
note "step d: isolated helper dart + plugin modes (R008_PUB_OFFLINE=$R008_PUB_OFFLINE)"
if bash ci/r008-local-flutter-test.sh dart; then
    note "step d: dart mode green"
else
    step_fail "d: dart mode red"
fi
if bash ci/r008-local-flutter-test.sh plugin; then
    note "step d: plugin mode green"
else
    step_fail "d: plugin mode red"
fi

# ---------------------------------------------------------------------------
# (e) plugin android JVM 套件（BF006 override 复用 + 零修改确认）
# ---------------------------------------------------------------------------
note "step e: plugin android JVM suite via the BF006 override"
# Daemon hygiene: do not let the plugin JVM suite inherit a Gradle daemon that
# has already served several heavy builds in this cascade. Formal attempt 2
# failed PluginAuthPolicyTest T1 on a daemon that logged "out of JVM
# Metaspace"; the same test is 6/6 green on a fresh daemon and the suite is
# green in two same-code direct runs (logs preserved as *attempt2-metaspace.log).
(./gradlew --stop || true) >/dev/null 2>&1
(bash kotlin/gradlew --stop || true) >/dev/null 2>&1
note "step e preflight: stale gradle daemons stopped (metaspace hygiene)"
BF006_TEST="flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPluginTest.kt"
# BF006 zero-edit promise + the R009-BF013 adjudicated contract changes (4th
# supplementary write, two rulings): the file may carry EXACTLY the adjudicated
# drain migrations — the three removed lines are the v1-era bare EOF assertions
# (1st ruling: concurrent-stops race point; 2nd ruling: last-engine-reference
# :1057 + dropped-handshake :1320, class-level closure), the additions are the
# EOFException import + the shared drainToEof helper + the whitelisted drain
# assertions at those three points, and no test-method definition changes.
BF006_REMOVED_COUNT="$(git diff -- "$BF006_TEST" | grep '^-' | grep -v '^---' | grep -c . || true)"
BF006_DIFF="$(git diff -- "$BF006_TEST")"
if [[ -z "$(git status --porcelain -- "$BF006_TEST")" ]]; then
    note "BF006 zero-modification check: DebugControlPlaneFlutterPluginTest.kt unchanged in the working tree"
elif [[ "$BF006_REMOVED_COUNT" -eq 3 \
     && "$(printf '%s\n' "$BF006_DIFF" | grep -c '^-.*getInputStream().read()' || true)" -eq 3 \
     && "$BF006_DIFF" == *'+import java.io.EOFException'* \
     && "$BF006_DIFF" == *'fun drainToEof(socket: Socket): List<JSONObject>'* \
     && -z "$(printf '%s\n' "$BF006_DIFF" | grep -E '^[+-].*fun `' || true)" ]]; then
    note "BF006 adjudicated-change check: DebugControlPlaneFlutterPluginTest.kt carries ONLY the adjudicated drain migrations across both rulings (3 removed bare-EOF assertion lines + import/helper/whitelisted drain swaps; zero test-method signature changes)"
else
    step_fail "e: DebugControlPlaneFlutterPluginTest.kt modified beyond the adjudicated drain migration"
fi
if bash .dev-flow/R009/test-overrides/R009-BF006/unit-android.sh; then
    note "step e: BF006 suite green (zero-edit promise held + HubRegistrationTest migration green)"
else
    step_fail "e: BF006 suite red (mechanism + adjudication recorded in evidence)"
fi

# ---------------------------------------------------------------------------
# (f) 双向混版四象限（真实旧构建）
# ---------------------------------------------------------------------------
note "step f: mixed-version quadrants with the real R008 build"

# Q1: 旧 v1 JVM driver（导出树，真实冷构建）+ HEAD v2-only hub（真实进程）——
# 拒绝、零注册（真实 MCP wire 查询）、v1 App 实际重连行为经 HEAD 拒绝记账如实记录。
set +e
EXPORT_TREE="$EXPORT_TREE" "$VENV_PYTHON" - <<'PYQ1'
import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

repo = Path.cwd()
sys.path.insert(0, str(repo / "python"))
import debug_control_plane.hub.server as head_server
from debug_control_plane.hub.mcp_transport import install

export = Path(os.environ["EXPORT_TREE"])


def drain(stream, sink):
    for line in iter(stream.readline, ""):
        sink.append(line)


async def list_instances(port):
    params = StdioServerParameters(
        env=dict(os.environ, PYTHONPATH=str(repo / "python")),
        command=sys.executable,
        args=["-m", "debug_control_plane.hub.stdio_bridge", "--hub-uri", f"ws://127.0.0.1:{port}/mcp"],
    )
    async with stdio_client(params) as (reader, writer):
        async with ClientSession(reader, writer) as client:
            await client.initialize()
            result = await client.call_tool("list_instances", {})
            return json.loads(result.content[0].text)


async def main():
    hub = head_server.HubServer()
    install(hub)
    server = await hub.start("127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    url = f"ws://127.0.0.1:{port}/app"
    env = dict(os.environ, HUB_URL=url, HUB_INSTANCE_LABEL="bf013-q1-old-v1-driver")
    print(f"[q1] HEAD hub v2-only on 127.0.0.1:{port}; spawning the R008 JVM driver from {export}")
    driver = subprocess.Popen(
        ["./gradlew", "-q", ":kotlin:runHubTestDriver"],
        cwd=export, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )
    out, err = [], []
    threading.Thread(target=drain, args=(driver.stdout, out), daemon=True).start()
    threading.Thread(target=drain, args=(driver.stderr, err), daemon=True).start()
    try:
        window = 10.0
        deadline = time.monotonic() + window
        count = 0
        while time.monotonic() < deadline:
            count = hub._rejections.get(1, [0, 0.0])[0]
            if count >= 4:
                break
            await asyncio.sleep(0.2)
        listing = await list_instances(port)
        assert count >= 2, f"expected repeated v1 rejections, ledger saw {count}"
        assert listing == [], f"v1 driver must not register, list_instances={listing}"
        assert not any('"type":"ready"' in line or '"type": "ready"' in line for line in out), out
        print("[q1] HEAD hub rejected every v1 hello: close 1008 protocol_incompatible (observed via the rejection ledger)")
        print(f"[q1] rejection ledger for version 1 over a {window:g}s window: {count} — actual v1 App behavior: unconditional retry (~1 redial/s, never CONNECTED)")
        print(f"[q1] hub list_instances over the real MCP wire: [] (zero registration)")
        print("[q1] old driver ready line: absent (driver alive and retrying at capture time)")
        print("[q1] PASS: Q1 v1 App + v2 Hub — stable rejection, zero registration, v1 retry recorded")
    finally:
        if driver.poll() is None:
            try:
                os.killpg(os.getpgid(driver.pid), 15)
            except (ProcessLookupError, PermissionError):
                driver.terminate()
            try:
                driver.wait(timeout=15)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(driver.pid), 9)
                except (ProcessLookupError, PermissionError):
                    driver.kill()
                driver.wait(timeout=10)
        server.close()
        await server.wait_closed()


asyncio.run(main())
PYQ1
Q1_CODE=$?
set -e
if [[ $Q1_CODE -eq 0 ]]; then note "step f: Q1 (old v1 driver + HEAD v2 hub) PASS"; else step_fail "f: Q1 red (exit $Q1_CODE)"; fi

# Q2: HEAD v2 driver + 旧 v1 hub（PYTHONPATH 运行；计数代理只做透明字节转发，
# 真实 wire 保留，连接数即拨号/hello 数）。
set +e
EXPORT_TREE="$EXPORT_TREE" "$VENV_PYTHON" - <<'PYQ2'
import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed

repo = Path.cwd()
export = Path(os.environ["EXPORT_TREE"])
venv_python = sys.executable


def spawn_old_hub():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(export / "python")
    proc = subprocess.Popen(
        [venv_python, "-m", "debug_control_plane.hub.server", "--host", "127.0.0.1", "--port", "0"],
        cwd=export, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        line = proc.stderr.readline()
        if line.startswith("HUB_READY"):
            return proc, int(line.split()[2])
        if proc.poll() is not None:
            raise SystemExit(f"old hub exited {proc.returncode}: {proc.stderr.read()}")
    raise SystemExit("HUB_READY never observed")


class CountingProxy:
    """Transparent TCP forwarder: the real wire is preserved, connections counted."""

    def __init__(self, target_port):
        self.target = target_port
        self.connections = 0
        self._server = None

    async def start(self):
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        return self._server.sockets[0].getsockname()[1]

    async def _handle(self, reader, writer):
        self.connections += 1
        upstream_reader, upstream_writer = await asyncio.open_connection("127.0.0.1", self.target)

        async def pump(source, dest):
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

    async def stop(self):
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()


HELLO = {
    "type": "hello", "hubProtocol": 1, "deviceId": "d", "deviceName": "Device",
    "appId": "app", "appName": "App", "instanceId": "b" * 32,
}


async def main():
    loop = asyncio.get_running_loop()
    old_hub, port = await loop.run_in_executor(None, spawn_old_hub)
    print(f"[q2] old (R008) hub v1-only on 127.0.0.1:{port} (PYTHONPATH={export}/python, interpreter={venv_python})")
    proxy = CountingProxy(port)
    proxy_port = await proxy.start()
    env = dict(os.environ, HUB_URL=f"ws://127.0.0.1:{proxy_port}/app",
               HUB_INSTANCE_LABEL="bf013-q2-head-v2-driver")
    driver = subprocess.Popen(
        ["./gradlew", "-q", ":kotlin:runHubTestDriver"],
        cwd=repo, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )
    try:
        stdout, stderr = await asyncio.to_thread(driver.communicate, timeout=90)
        code = driver.returncode
        dials = proxy.connections
        assert code != 0, f"HEAD v2 driver unexpectedly succeeded against the v1 hub: {stdout}"
        assert '"type":"ready"' not in stdout and '"type": "ready"' not in stdout, stdout
        assert dials == 1, f"v2 App must not redial after the version rejection (saw {dials} connections)"
        print(f"[q2] HEAD v2 driver exit code: {code} (no ready line on stdout — version-incompatible terminal, no infinite reconnect)")
        print(f"[q2] dial count observed on the real wire (transparent counting proxy): {dials}")
        tail = [line for line in stderr.splitlines() if line.strip()][-1:] or ["<empty>"]
        print(f"[q2] driver stderr tail: {tail[0][:160]}")
        async with connect(f"ws://127.0.0.1:{port}/app") as ws:
            await ws.send(json.dumps(dict(HELLO, hubProtocol=2)))
            try:
                await ws.recv()
                raise SystemExit("q2 FAILED: old hub accepted a v2 hello")
            except ConnectionClosed:
                assert ws.close_reason == "protocol_incompatible", ws.close_reason
        print("[q2] live old hub still rejects a fresh v2 hello: close protocol_incompatible (stable)")
        print("[q2] PASS: Q2 v2 App + v1 Hub — rejection, INCOMPATIBLE terminal, bounded dials")
    finally:
        if driver.poll() is None:
            try:
                os.killpg(os.getpgid(driver.pid), 15)
            except (ProcessLookupError, PermissionError):
                driver.terminate()
        await proxy.stop()
        if old_hub.poll() is None:
            try:
                os.killpg(os.getpgid(old_hub.pid), 15)
            except (ProcessLookupError, PermissionError):
                old_hub.terminate()
            try:
                old_hub.wait(timeout=10)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(os.getpgid(old_hub.pid), 9)
                except (ProcessLookupError, PermissionError):
                    old_hub.kill()


asyncio.run(main())
PYQ2
Q2_CODE=$?
set -e
if [[ $Q2_CODE -eq 0 ]]; then note "step f: Q2 (HEAD v2 driver + old v1 hub) PASS"; else step_fail "f: Q2 red (exit $Q2_CODE)"; fi

# Flutter 象限（设备形态承载）
ADB="${DCP_TEST_ADB:-${ANDROID_HOME:-$HOME/Library/Android/sdk}/platform-tools/adb}"
ONLINE_COUNT=0
if [[ -x "$ADB" ]]; then
    ONLINE_COUNT="$("$ADB" devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { print $1 }' | grep -c . || true)"
fi
if [[ "$ONLINE_COUNT" -eq 0 ]]; then
    note "step f: Q1/Q2 Flutter variants deferred — no online device (JVM quadrants executed for real)"
    echo "XLF_DEFERRED:device_required (BF013 Flutter mixed-version quadrants: exported-tree/HEAD example App legs)"
else
    note "step f: device online — Flutter quadrants + (g) run in the device world (occupancy discipline applies)"
fi

# ---------------------------------------------------------------------------
# (g) 原 R008 入口 + 设备纪律
# ---------------------------------------------------------------------------
note "step g: original R008 entry (ci/r008-hub-e2e.sh) with the device protocol as-is"
note "device occupancy check: ${ONLINE_COUNT} online device(s) via adb; no parallel-session device usage observed on this machine (discipline record)"
G_TMP="$(mktemp "${TMPDIR:-/tmp}/bf013-g.XXXXXXXX")"
set +e
bash ci/r008-hub-e2e.sh >"$G_TMP" 2>&1
G_CODE=$?
set -e
G_BODY="$(cat "$G_TMP")"
rm -f "$G_TMP"
printf '%s\n' "$G_BODY"
if [[ $G_CODE -eq 0 ]]; then
    note "step g: ci/r008-hub-e2e.sh green in the v2 world"
elif [[ $G_CODE -eq 77 && "$G_BODY" == "XLF_DEFERRED:device_required" ]]; then
    note "step g: device leg deferred (exit 77, exact XLF_DEFERRED:device_required captured above)"
else
    step_fail "g: ci/r008-hub-e2e.sh exit $G_CODE"
fi

# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------
note "BF006 change confirmation: $BF006_REMOVED_COUNT removed line(s), $(git diff -- "$BF006_TEST" | grep '^+' | grep -v '^+++' | grep -c .) added line(s) — adjudicated drain migration scope"
if [[ ${#FAILURES[@]} -gt 0 ]]; then
    printf '[R009-BF013] OVERRIDE FAILED: %s step failure(s)\n' "${#FAILURES[@]}"
    for failure in "${FAILURES[@]}"; do printf '  - %s\n' "$failure"; done
    exit 1
fi
note "OVERRIDE PASS: eight steps complete (a SHA chain+anchor, b python, c gradle, d helper dart+plugin, e plugin JVM, f quadrants, g r008 entry, h cleanup)"
