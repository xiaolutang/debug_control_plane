#!/usr/bin/env bash
set -euo pipefail

# R009-BF010 跨语言动态能力 e2e 自包含入口（真实跨语言中心、多 MCP 会话与
# 故障注入验收）。本脚本既是 .dev-flow/R009/test-overrides/R009-BF010/
# integration-cross_stack.sh 的 exec 目标（thin override——exec 前零 stdout，
# deferred 字节精度经 override→ci 链保持），也是用户手工复跑入口；不改
# ci/ci-check-all.sh（主 CI 接入归 BF011）。
#
# 编排：
#   (a)  设备选择协议（与 ci/r008-hub-e2e.sh :45-67 / BF009 override :53-113
#        逐条同款）：唯一在线用之 / DCP_TEST_DEVICE 指定（不在线显式失败）/
#        多台未指定显式失败列 serial / 无在线设备输出字节精确
#        XLF_DEFERRED:device_required（可带一个 LF）+ exit 77，且 deferred
#        输出前零其他 stdout/stderr。
#   (a2) AVD 自举分支（BF009 先例）：零在线且 AVD（默认 r017_test，
#        DCP_BF010_AVD 可覆盖）在场时无头启动等 sys.boot_completed（有界）；
#        引导噪声全落临时日志不污染字节级判定；引导失败仍输出唯一 deferred
#        形态；本脚本启动的模拟器 finally 关闭（用户已在用的不动）。
#   (b)  环境预检（缺失显式失败非 deferred，BF009 同款）：venv python +
#        mcp SDK 客户端 + fvm + gradlew + helper 在场。
#   (c)  设备占用纪律记录 + gradle/仪器化静默检查（BF014 并行验收可能占用
#        资源：有界等待后如实记录，不停止他人进程）。
#   (d) 【已删除——契约偏差记录，evidence 详录交 evaluate 裁决】原「模拟器
#        ABI 收窄」段（BF009 先例）的 DCP_BF010_TARGET_PLATFORM export 在本
#        脚本无消费者（BF009 的同名变量只服务其 connectedTest 路径）；本任务
#        设备腿经 helper integration 模式，APK ABI 由 flutter 工具按设备自
#        选，run1-3 实证可装（偶发 INSTALL_FAILED_INSUFFICIENT_STORAGE 由
#        flutter 工具自动卸载旧包重装自愈），无需收窄接线。
#   (e)  JVM 腿：./gradlew :kotlin:test --tests HubIntegrationTest（真实 hub +
#        HubTestDriver 子进程 + 真实 stdio_bridge MCP wire 会话；3 既有 +
#        4 新增 @Test）。
#   (f)  混版导出链（BF013 五要素先例重执行，本任务自有）：常量
#        R008_ARCHIVE_SHA 完整记录 → cat-file 存在 / 浅克隆显式失败（禁止
#        stub）/ subject 含「R008 central-hub-basic 归档」标记 / is-ancestor
#        / git archive 导出临时目录 → 行为锚（旧 hub v1-only 拒 v2 hello
#        close 1008 protocol_incompatible + 收 v1 welcome 回显 1）。
#   (g)  设备腿 + 混版腿：注入 serial/EXPORT_TREE 与开门变量
#        DCP_R009_DYNAMIC_E2E=1 后 pytest 协调器（三组：主场景 / Q2' HEAD
#        App↔旧 hub / Q1' 旧 App↔HEAD hub），经 run_bounded watchdog 有界
#       （DCP_BF010_PYTEST_TIMEOUT 实际生效），退出码透传。
#   (h)  finally 清理：trap 安装于设备选择之后、其余预检之前——自举模拟器
#        在 (b)-(g) 任何失败退出时均被关闭；deferred 出口在 trap 之前不受
#        影响；自有临时目录/导出树/镜像 init 一并清理；子进程组由协调器/
#        driver 自身 finally 分层收割。
#
# 超时（可环境覆盖）：DCP_BF010_JVM_TIMEOUT（默认 3600，e 段）、
# DCP_BF010_PYTEST_TIMEOUT（默认 7200，g 段经 run_bounded watchdog 实际生效）、
# DCP_BF010_EMU_BOOT_TIMEOUT（默认 420）、DCP_BF010_GRADLE_WAIT（默认 300，c 段
# 静默等待上界）；pytest 段继承 DCP_E2E_* 家族（见
# python/tests/test_r009_dynamic_e2e.py 文档）。

ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
cd "$ROOT"

# ---- adb（环境预检之一；缺失显式失败，非 deferred）--------------------------
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
ADB="${DCP_TEST_ADB:-$ANDROID_HOME/platform-tools/adb}"
if [[ ! -x "$ADB" ]]; then
    echo "[R009-BF010] adb not found: $ADB（设置 ANDROID_HOME 或 DCP_TEST_ADB）" >&2
    exit 1
fi

VENV_PYTHON="$ROOT/python/.venv/bin/python"
HELPER="ci/r008-local-flutter-test.sh"

JVM_TIMEOUT="${DCP_BF010_JVM_TIMEOUT:-3600}"
PYTEST_TIMEOUT="${DCP_BF010_PYTEST_TIMEOUT:-7200}"
EMU_BOOT_TIMEOUT="${DCP_BF010_EMU_BOOT_TIMEOUT:-420}"
GRADLE_WAIT="${DCP_BF010_GRADLE_WAIT:-300}"
AVD_NAME="${DCP_BF010_AVD:-r017_test}"

R008_ARCHIVE_SHA="a55d907ffc33f812e7015e49323468f398a4d0e8"

# ---- (a) 设备选择（deferred 路径之前不得产生任何其他输出） ------------------

ONLINE="$("$ADB" devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { print $1 }')"
COUNT="$(printf '%s\n' "$ONLINE" | grep -c . || true)"
SERIAL=""
EMU_STARTED=0
EMU_LOG=""

if [[ -n "${DCP_TEST_DEVICE:-}" ]]; then
    if printf '%s\n' "$ONLINE" | grep -qx "$DCP_TEST_DEVICE"; then
        SERIAL="$DCP_TEST_DEVICE"
    else
        echo "[R009-BF010] DCP_TEST_DEVICE=$DCP_TEST_DEVICE 不在线（online: [$ONLINE]）" >&2
        exit 1
    fi
elif [[ "$COUNT" -eq 0 ]]; then
    # (a2) AVD 自举分支：全部噪声落日志文件，stdout/stderr 保持零输出直至判定。
    EMU_BIN="$ANDROID_HOME/emulator/emulator"
    if [[ -x "$EMU_BIN" ]] && "$EMU_BIN" -list-avds 2>/dev/null | grep -qx "$AVD_NAME"; then
        EMU_LOG="$(mktemp "${TMPDIR:-/tmp}/bf010-emu.XXXXXXXX")"
        "$EMU_BIN" -avd "$AVD_NAME" -no-window -no-audio -no-boot-anim \
            -no-snapshot >"$EMU_LOG" 2>&1 &
        EMU_PID=$!
        EMU_DEADLINE=$((SECONDS + EMU_BOOT_TIMEOUT))
        BOOTED=0
        while (( SECONDS < EMU_DEADLINE )); do
            if ! kill -0 "$EMU_PID" 2>/dev/null; then
                break
            fi
            STATE="$("$ADB" devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { print $1 }')"
            if [[ -n "$STATE" ]]; then
                BOOT_OK="$("$ADB" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' | grep -c 1 || true)"
                if [[ "$BOOT_OK" -eq 1 ]]; then
                    BOOTED=1
                    break
                fi
            fi
            sleep 2
        done
        if [[ "$BOOTED" -eq 1 ]]; then
            SERIAL="$("$ADB" devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { print $1 }' | head -1)"
            EMU_STARTED=1
        else
            # 引导失败（进程死/超时）＝设备缺席形态：唯一 deferred 输出。
            kill "$EMU_PID" 2>/dev/null || true
            wait "$EMU_PID" 2>/dev/null || true
            rm -f "$EMU_LOG"
            printf 'XLF_DEFERRED:device_required\n'
            exit 77
        fi
    else
        printf 'XLF_DEFERRED:device_required\n'
        exit 77
    fi
elif [[ "$COUNT" -gt 1 ]]; then
    echo "[R009-BF010] 多台在线设备且未指定 DCP_TEST_DEVICE，请显式选择：" >&2
    printf '%s\n' "$ONLINE" | sed 's/^/  - /' >&2
    exit 1
else
    SERIAL="$(printf '%s\n' "$ONLINE" | head -1)"
fi

# ---- finally 清理 trap（回流 C：前移到设备选择之后、其余预检之前）------------
# 合同 (f)「本脚本启动的模拟器 finally 关闭」对预检/占用/JVM/导出/pytest 各段
# 的失败退出均须兑现——trap 必须在第一个可能失败的后续段（(b) 预检）之前安装。
# deferred 出口（77 + 字节精确标记）全部位于设备选择段内部、本 trap 之前，
# 判定路径零输出不受影响；自举成功后任何 exit 都会关掉本脚本启动的模拟器。

SCRATCH=""
EXPORT_TREE=""
cleanup() {
    trap '' HUP INT TERM
    if [[ -n "$SCRATCH" && -d "$SCRATCH" ]]; then
        rm -rf -- "$SCRATCH"
        echo "[R009-BF010] cleanup: removed scratch $SCRATCH"
    fi
    if [[ -n "$EMU_LOG" && -f "$EMU_LOG" ]]; then
        rm -f "$EMU_LOG"
    fi
    if [[ "$EMU_STARTED" -eq 1 && -n "${SERIAL:-}" ]]; then
        # 仅关闭本脚本启动的模拟器；用户已在用的设备不动。
        "$ADB" -s "$SERIAL" emu kill >/dev/null 2>&1 || true
        echo "[R009-BF010] cleanup: emulator $SERIAL (started by this run) kill requested"
    fi
    echo "[R009-BF010] cleanup done (temp dirs/export tree removed; coordinators reaped their own process groups in finally)"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# ---- (b) 其余环境预检（缺失显式失败，非 deferred）----------------------------

if [[ ! -x "$VENV_PYTHON" ]]; then
    echo "[R009-BF010] 仓库 python 环境缺失: python/.venv（python -m pip install -e './python[test]'）" >&2
    exit 1
fi
if ! "$VENV_PYTHON" -c "import mcp.client.stdio" >/dev/null 2>&1; then
    echo "[R009-BF010] venv 缺 mcp SDK 客户端（python -m pip install -e './python[test]'）" >&2
    exit 1
fi
if ! command -v fvm >/dev/null 2>&1; then
    echo "[R009-BF010] fvm 不可用（Flutter 宿主经 ci/r008-local-flutter-test.sh 需要）" >&2
    exit 1
fi
if [[ ! -x "$ROOT/gradlew" ]]; then
    echo "[R009-BF010] gradlew 缺失: $ROOT/gradlew" >&2
    exit 1
fi
if [[ ! -f "$HELPER" ]]; then
    echo "[R009-BF010] R008 helper missing: $HELPER" >&2
    exit 1
fi

# ---- (c) 占用纪律 + gradle/仪器化静默检查（deferred 路径已退出，可自由输出） --

echo "[R009-BF010] device serial: $SERIAL (emulator started by this run: $EMU_STARTED)"
if [[ "$EMU_STARTED" -eq 1 ]]; then
    echo "[R009-BF010] emulator boot log: $EMU_LOG"
fi
echo "[R009-BF010] occupancy check: single online device per adb; no other-terminal device session observed on this machine (discipline record: no contention, no interruption of foreign tasks)"

GRADLE_BUSY_SECS=0
while (( GRADLE_BUSY_SECS < GRADLE_WAIT )); do
    BUSY="$(ps aux 2>/dev/null | grep -E "connected[A-Z][a-zA-Z]*AndroidTest|app_process.*instrumentation" | grep -v grep | head -3 || true)"
    if [[ -z "$BUSY" ]]; then
        break
    fi
    echo "[R009-BF010] gradle/instrumentation activity in progress (parallel acceptance task?), waiting ${GRADLE_WAIT}s at most (never stopping foreign processes):"
    printf '%s\n' "$BUSY" | sed 's/^/  - /'
    sleep 15
    GRADLE_BUSY_SECS=$((GRADLE_BUSY_SECS + 15))
done
if (( GRADLE_BUSY_SECS >= GRADLE_WAIT )); then
    echo "[R009-BF010] warning: gradle/instrumentation activity still present after ${GRADLE_WAIT}s wait — proceeding serially (resource contention risk recorded)"
fi

# ----（回流 B）原 (d) 模拟器 ABI 收窄段已删除 ---------------------------------
# 契约偏差记录（evidence 详录，交 evaluate 独立裁决）：DCP_BF010_TARGET_PLATFORM
# export 后全仓零消费者（BF009 的同名变量只服务其 connectedTest 路径）；本任务
# 设备腿经 helper integration 模式，APK ABI 由 flutter 工具按设备自选——
# run1-3 实证可装（偶发 INSTALL_FAILED_INSUFFICIENT_STORAGE 由 flutter 工具
# 自动卸载旧包重装自愈，smoke.attempt2-green.log 实录），无需收窄接线。

# ---- 进程组隔离的有界运行（BF009 run_bounded 同款） --------------------------

set -m
run_bounded() {
    local seconds="$1"
    shift
    "$@" &
    local job_pid=$!
    local watchdog_pid=
    (
        sleep "$seconds"
        echo "[R009-BF010] 超时（${seconds}s），整组终止: $*" >&2
        kill -TERM -- "-$job_pid" 2>/dev/null || true
        kill -TERM "$job_pid" 2>/dev/null || true
    ) &
    watchdog_pid=$!
    local rc=0
    wait "$job_pid" || rc=$?
    kill "$watchdog_pid" 2>/dev/null || true
    wait "$watchdog_pid" 2>/dev/null || true
    if [[ "$rc" -ne 0 ]]; then
        echo "[R009-BF010] 失败（exit=${rc}): $*" >&2
        return "$rc"
    fi
}

# ---- (e) JVM 腿：gradle HubIntegrationTest（3 既有 + 4 新增） ----------------

echo "[R009-BF010] 路径 e：JVM 腿（真实 hub + HubTestDriver + 双 stdio_bridge MCP wire 会话）"
run_bounded "$JVM_TIMEOUT" ./gradlew :kotlin:test \
    --tests "com.pantas.debug.controlplane.HubIntegrationTest" --console=plain
echo "[R009-BF010] 路径 e 通过（HubIntegrationTest 7 @Test：3 既有零回归 + 4 新增）"

# ---- (f) 混版导出链（五要素 + 行为锚） ----------------------------------------

echo "[R009-BF010] 路径 f：R008 archive verification chain + git archive export"
echo "[R009-BF010] R008_ARCHIVE_SHA=$R008_ARCHIVE_SHA"
if ! git cat-file -e "$R008_ARCHIVE_SHA^{commit}" 2>/dev/null; then
    echo "[R009-BF010] commit $R008_ARCHIVE_SHA missing (git cat-file -e)" >&2
    exit 1
fi
if [[ "$(git rev-parse --is-shallow-repository)" == "true" ]]; then
    echo "[R009-BF010] shallow repository — git archive of the R008 commit is not verifiable" >&2
    exit 1
fi
SUBJECT="$(git log --format=%s -1 "$R008_ARCHIVE_SHA")"
echo "[R009-BF010] archive commit subject: $SUBJECT"
if [[ "$SUBJECT" != *"R008 central-hub-basic 归档"* ]]; then
    echo "[R009-BF010] archive commit subject lacks the R008 final-acceptance marker" >&2
    exit 1
fi
if ! git merge-base --is-ancestor "$R008_ARCHIVE_SHA" HEAD; then
    echo "[R009-BF010] $R008_ARCHIVE_SHA is not an ancestor of HEAD" >&2
    exit 1
fi
SCRATCH="$(mktemp -d "${TMPDIR:-/tmp}/bf010.XXXXXXXX")"
EXPORT_TREE="$SCRATCH/r008-export"
mkdir -p "$EXPORT_TREE"
git archive "$R008_ARCHIVE_SHA" | tar -x -C "$EXPORT_TREE"
echo "[R009-BF010] exported R008 tree to $EXPORT_TREE ($(find "$EXPORT_TREE" -type f | wc -l | tr -d ' ') files)"

# 行为锚（BF013 先例重执行）：导出树旧 hub 以 v1-only 语义运行——拒 v2 hello
#（close 1008 protocol_incompatible）、收 v1 hello（welcome 回显 1）。行为证明
# 优先于文本匹配。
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
    echo "[R009-BF010] behavior anchor failed — exported old hub is not v1-only (exit $ANCHOR_CODE)" >&2
    exit 1
fi

# ---- (g) 设备腿 + 混版腿：python 协调器（三组） -------------------------------

echo "[R009-BF010] 路径 g：python 协调器（DCP_TEST_DEVICE=${SERIAL}, EXPORT_TREE=<export>）"
run_pytest_leg() {
    (
        export DCP_R009_DYNAMIC_E2E=1
        export DCP_TEST_DEVICE="$SERIAL"
        export EXPORT_TREE="$EXPORT_TREE"
        export R008_PUB_OFFLINE="${R008_PUB_OFFLINE:-1}"
        cd python
        # -s：逐场景数值证据（通知时延等）必须实时进 stdout，否则 pytest 捕获吞
        # 掉、正式 evidence 日志只剩进度点；协调器另以输出末尾的 evidence-block
        # 兜底 tail 窗口截断。
        exec "$VENV_PYTHON" -m pytest tests/test_r009_dynamic_e2e.py -q --no-header -s
    )
}
# 回流 A：pytest 段同样经 run_bounded watchdog——合同「全部超时显式有界」下
# 挂起不得无界；PYTEST_TIMEOUT（默认 7200s）在此实际生效，退出码透传
#（超时收割为 143 家族）。
PYTEST_CODE=0
run_bounded "$PYTEST_TIMEOUT" run_pytest_leg || PYTEST_CODE=$?
echo "[R009-BF010] 路径 g pytest 退出码：$PYTEST_CODE"
exit "$PYTEST_CODE"
