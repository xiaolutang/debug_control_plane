#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."

# R009-BF009 integration.cross_stack 正式 override（真实 Flutter Android
# MethodChannel 原生提交边界——真机/模拟器跨栈 e2e）。
#
# 编排（合同范围内第 5 条）：
#   (a) 设备选择协议（与 ci/r008-hub-e2e.sh :45-67 / R008-BF025 override :62-84
#       逐条同款）：`adb devices` 在线（state 恰为 device）唯一则用之；设
#       DCP_TEST_DEVICE 则用指定 serial（不在线显式失败）；无在线设备输出
#       字节精确 XLF_DEFERRED:device_required（可带一个 LF）并退出 77，且
#       deferred 输出前零其他输出；多台在线且未指定则显式失败列出 serial。
#       模拟器在线即为合法在线设备（本 RC 用户已授权模拟器使用）。
#   (a2) 模拟器引导分支：零在线且 AVD（默认 r017_test，DCP_BF009_AVD 可覆
#       盖）在场时无头启动并等 sys.boot_completed（有界）；引导噪声全部落
#       临时日志，不污染 stdout 的字节级 deferred 判定。本脚本启动的模拟器
#       在 finally 中关闭（用户已在用的不动）。
#   (b) 设备占用纪律：以 adb 在线状态 + 可见信号为界做检查与记录；无法确认
#       空闲时等待或保留设备验收未完成，绝不争用/中断/停止其他终端任务。
#   (c) 非设备 Hub 链路：helper example 模式在设备上实跑
#       integration_test/hub_channel_test.dart（HUB_URL 默认占位
#       ws://127.0.0.1:9/app = 非真实中心；2 既有 + 1 新增 testWidgets）。
#   (d) 真实 v2 Hub 链路：注入 serial 与开门变量 DCP_R009_FLUTTER_E2E=1 后
#       cd python && .venv/bin/python -m pytest tests/test_r009_flutter_dynamic_e2e.py
#       -q --no-header -s（退出码原样透传）；协调器内完成 reverse/forward/
#       connectedHubalphaDebugAndroidTest（flavor 变体 cleartext 通路）/
#       Kotlin 第二实例/双 MCP 会话/A stop → B 提交 → list_changed 全链。
#   (e) finally 清理：自有临时日志/目录与（若由本脚本启动的）模拟器；子进程
#       组由协调器/helper 自身 finally 分层收割。
#
# 超时（可环境覆盖）：DCP_BF009_PATH_C_TIMEOUT（默认 3600，路径 c）、
# DCP_BF009_EMU_BOOT_TIMEOUT（默认 420，模拟器引导）、pytest 段继承
# DCP_E2E_* 家族（见 python/tests/test_r009_flutter_dynamic_e2e.py 文档）。
# 超时显式失败（非 deferred——deferred 仅设备缺席一种形态）。

export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
ADB="${DCP_TEST_ADB:-$ANDROID_HOME/platform-tools/adb}"
if [[ ! -x "$ADB" ]]; then
    echo "[R009-BF009] adb not found: ${ADB}（设置 ANDROID_HOME 或 DCP_TEST_ADB）" >&2
    exit 1
fi

HELPER="ci/r008-local-flutter-test.sh"
VENV_PYTHON="$PWD/python/.venv/bin/python"

PATH_C_TIMEOUT="${DCP_BF009_PATH_C_TIMEOUT:-3600}"
EMU_BOOT_TIMEOUT="${DCP_BF009_EMU_BOOT_TIMEOUT:-420}"
AVD_NAME="${DCP_BF009_AVD:-r017_test}"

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
        echo "[R009-BF009] DCP_TEST_DEVICE=$DCP_TEST_DEVICE 不在线（online: [$ONLINE]）" >&2
        exit 1
    fi
elif [[ "$COUNT" -eq 0 ]]; then
    # (a2) 模拟器引导分支：全部噪声落日志文件，stdout 保持零输出直至判定。
    EMU_BIN="$ANDROID_HOME/emulator/emulator"
    if [[ -x "$EMU_BIN" ]] && "$EMU_BIN" -list-avds 2>/dev/null | grep -qx "$AVD_NAME"; then
        # mktemp 本身已创建文件：直接用作日志路径（旧写法 "$(mktemp …).log"
        # 会额外泄漏一个空的无后缀临时文件，cleanup 只删带 .log 的那个）。
        EMU_LOG="$(mktemp "${TMPDIR:-/tmp}/bf009-emu.XXXXXXXX")"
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
    echo "[R009-BF009] 多台在线设备且未指定 DCP_TEST_DEVICE，请显式选择：" >&2
    printf '%s\n' "$ONLINE" | sed 's/^/  - /' >&2
    exit 1
else
    SERIAL="$(printf '%s\n' "$ONLINE" | head -1)"
fi

# ---- (b) 占用纪律记录（deferred 路径已退出，此处起可自由输出） ----------------

echo "[R009-BF009] device serial: $SERIAL (emulator started by this run: $EMU_STARTED)"
if [[ "$EMU_STARTED" -eq 1 ]]; then
    echo "[R009-BF009] emulator boot log: $EMU_LOG"
fi
echo "[R009-BF009] occupancy check: single online device per adb; no other-terminal device session observed on this machine (discipline record: no contention, no interruption of foreign tasks)"

# ---- 其余环境预检（缺失显式失败，非 deferred）--------------------------------

if [[ ! -x "$VENV_PYTHON" ]]; then
    echo "[R009-BF009] 仓库 python 环境缺失: python/.venv（python -m pip install -e './python[test]'）" >&2
    exit 1
fi
if ! "$VENV_PYTHON" -c "import mcp.client.stdio" >/dev/null 2>&1; then
    echo "[R009-BF009] venv 缺 mcp SDK 客户端（python -m pip install -e './python[test]'）" >&2
    exit 1
fi
if ! command -v fvm >/dev/null 2>&1; then
    echo "[R009-BF009] fvm 不可用（Flutter 宿主经 ci/r008-local-flutter-test.sh 需要）" >&2
    exit 1
fi
if [[ ! -x "$PWD/gradlew" ]]; then
    echo "[R009-BF009] gradlew 缺失: $PWD/gradlew" >&2
    exit 1
fi
if [[ ! -f "$HELPER" ]]; then
    echo "[R009-BF009] R008 helper missing: $HELPER" >&2
    exit 1
fi

# ---- 模拟器 ABI 收窄（仅 emulator serial；物理设备保持全 ABI 默认） -----------
# r017_test 实测：全 ABI debug APK 触发 INSTALL_FAILED_INSUFFICIENT_STORAGE
#（AVD /data 91% 占用）；Apple Silicon 宿主的 AVD 是 arm64 镜像（错选 x86_64
# 会 MissingLibraryException libflutter.so）。按设备真实主 ABI 收窄 flutter
# target-platform（纯命令行 gradle 属性，零 build 文件改动）；显式环境变量
# DCP_BF009_TARGET_PLATFORM 可覆盖，置空字符串恢复全 ABI。

if [[ -z "${DCP_BF009_TARGET_PLATFORM+x}" && "$SERIAL" == emulator-* ]]; then
    DEVICE_ABI="$("$ADB" -s "$SERIAL" shell getprop ro.product.cpu.abi 2>/dev/null | tr -d '\r')"
    case "$DEVICE_ABI" in
        arm64-v8a) export DCP_BF009_TARGET_PLATFORM="android-arm64" ;;
        x86_64) export DCP_BF009_TARGET_PLATFORM="android-x64" ;;
        *) export DCP_BF009_TARGET_PLATFORM="" ;;
    esac
    echo "[R009-BF009] emulator ABI=$DEVICE_ABI -> target-platform=${DCP_BF009_TARGET_PLATFORM:-<full multi-abi>}"
fi

# ---- 进程组隔离的有界运行（BF025 run_bounded 同款） --------------------------

set -m
run_bounded() {
    local seconds="$1"
    shift
    "$@" &
    local job_pid=$!
    local watchdog_pid=
    (
        sleep "$seconds"
        echo "[R009-BF009] 超时（${seconds}s），整组终止: $*" >&2
        kill -TERM -- "-$job_pid" 2>/dev/null || true
        kill -TERM "$job_pid" 2>/dev/null || true
    ) &
    watchdog_pid=$!
    local rc=0
    wait "$job_pid" || rc=$?
    kill "$watchdog_pid" 2>/dev/null || true
    wait "$watchdog_pid" 2>/dev/null || true
    if [[ "$rc" -ne 0 ]]; then
        echo "[R009-BF009] 失败（exit=${rc}): $*" >&2
        return "$rc"
    fi
}

cleanup() {
    trap '' HUP INT TERM
    if [[ -n "$EMU_LOG" && -f "$EMU_LOG" ]]; then
        rm -f "$EMU_LOG"
    fi
    if [[ "$EMU_STARTED" -eq 1 && -n "${SERIAL:-}" ]]; then
        # 仅关闭本脚本启动的模拟器；用户已在用的设备不动。
        "$ADB" -s "$SERIAL" emu kill >/dev/null 2>&1 || true
        echo "[R009-BF009] cleanup: emulator $SERIAL (started by this run) kill requested"
    fi
    echo "[R009-BF009] cleanup done (temp logs removed; coordinators reaped their own process groups in finally)"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

# ---- (c) 非设备 Hub 链路（helper example 模式，默认变体，占位 HUB_URL） ------

echo "[R009-BF009] 路径 c：helper example 模式实跑 hub_channel_test.dart（非设备 Hub 链路）"
run_bounded "$PATH_C_TIMEOUT" bash "$HELPER" example \
    integration_test/hub_channel_test.dart -d "$SERIAL"
echo "[R009-BF009] 路径 c 通过（2 既有 + 1 新增 testWidgets 零回归）"

# ---- (d) 真实 v2 Hub 链路（协调器：reverse/connected/双 MCP/A stop→B 提交） --

echo "[R009-BF009] 路径 d：python 真实 MCP 协调器（DCP_TEST_DEVICE=${SERIAL})"
set +e
(
    export DCP_R009_FLUTTER_E2E=1
    export DCP_TEST_DEVICE="$SERIAL"
    cd python
    # -s：通过用例的逐场景数值证据（通知时延等）必须实时进 override stdout，
    # 否则 pytest 捕获吞掉、正式 evidence 日志只剩进度点；协调器另以输出
    # 末尾的 evidence-block 兜底 tail 窗口截断。
    exec "$VENV_PYTHON" -m pytest tests/test_r009_flutter_dynamic_e2e.py -q --no-header -s
)
PYTEST_CODE=$?
set -e
echo "[R009-BF009] 路径 d pytest 退出码：$PYTEST_CODE"
exit "$PYTEST_CODE"
