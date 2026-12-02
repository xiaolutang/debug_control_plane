#!/usr/bin/env bash
set -euo pipefail

# R008-BF016 跨栈真实 hub e2e runner（设备选择 / deferred / pytest 编排单一来源）。
#
# 本脚本既是 .dev-flow/R008/test-overrides/R008-BF016/integration-cross_stack.sh
# 的调用目标，也是用户手工复跑入口；不修改 ci/ci-check-all.sh（BF017 职责）。
#
# R009-BF013 后的世界：中心（python server.py 默认 v2-only）与原生客户端
#（HubClient 默认 2，plugin 共享 client / HubTestDriver 零改动自动 v2）已原子
# 切换，本入口整体运行在 v2 wire 上——脚本逻辑零改动（设备选择协议、环境
# 预检、DCP_HUB_E2E 开门变量语义不变），互通性由翻转本身保证，回归证明归
# .dev-flow/R009/test-overrides/R009-BF013/integration-cross_stack.sh 步骤 (g)。
#
# 设备选择协议（R008-BF026，与 BF024 逐条一致）：
#   * `adb devices` 在线（state 恰为 device）唯一则用之；
#   * 设 DCP_TEST_DEVICE 则用指定 serial（不在线显式失败）；
#   * 无在线设备输出精确 XLF_DEFERRED:device_required（可带一个 LF）并退出 77，
#     由正式 runner 记 deferred（deferred 输出前不得有任何其他输出）；
#   * 多台在线且未指定则显式失败并列出 serial，不记 deferred。
#
# 环境预检（缺失显式失败，非 deferred）：仓库 python 环境（python/.venv）存在
# 且装好 [test] 依赖（mcp SDK 客户端）、ANDROID_HOME/adb、fvm、gradlew。
#
# 有设备时：注入 serial 与开门变量 DCP_HUB_E2E=1 后显式执行
#   cd python && .venv/bin/python -m pytest tests/test_r008_hub_e2e.py -q --no-header
# pytest 退出码原样透传。开门变量未设而被全量套件收集时，该文件整体 skip
# （reason 指向本脚本），不冒充 pass。
#
# 超时可经 DCP_E2E_* 系列环境变量覆盖（见 python/tests/test_r008_hub_e2e.py
# 文档）；中心心跳可经 DCP_E2E_HUB_PING_INTERVAL / DCP_E2E_HUB_PONG_TIMEOUT
# 缩短（上限 ping≤10s、pong≤30s）。

ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
cd "$ROOT"

# ---- adb（环境预检之一；缺失显式失败，非 deferred）--------------------------
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
ADB="${DCP_TEST_ADB:-$ANDROID_HOME/platform-tools/adb}"
if [[ ! -x "$ADB" ]]; then
    echo "[R008-BF016] adb not found: $ADB（设置 ANDROID_HOME 或 DCP_TEST_ADB）" >&2
    exit 1
fi

# ---- 设备选择（deferred 输出前不得有任何其他输出）----------------------------
# adb stderr 静默：daemon 自启噪声不得混入正式 runner 的字节级 deferred 判定。
ONLINE="$("$ADB" devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { print $1 }')"
COUNT="$(printf '%s\n' "$ONLINE" | grep -c . || true)"
SERIAL=""

if [[ -n "${DCP_TEST_DEVICE:-}" ]]; then
    if printf '%s\n' "$ONLINE" | grep -qx "$DCP_TEST_DEVICE"; then
        SERIAL="$DCP_TEST_DEVICE"
    else
        echo "[R008-BF016] DCP_TEST_DEVICE=$DCP_TEST_DEVICE 不在线（online: [$ONLINE]）" >&2
        exit 1
    fi
elif [[ "$COUNT" -eq 0 ]]; then
    printf 'XLF_DEFERRED:device_required\n'
    exit 77
elif [[ "$COUNT" -gt 1 ]]; then
    echo "[R008-BF016] 多台在线设备且未指定 DCP_TEST_DEVICE，请显式选择：" >&2
    printf '%s\n' "$ONLINE" | sed 's/^/  - /' >&2
    exit 1
else
    SERIAL="$(printf '%s\n' "$ONLINE" | head -1)"
fi

# ---- 其余环境预检（缺失显式失败，非 deferred）--------------------------------
VENV_PYTHON="$ROOT/python/.venv/bin/python"
if [[ ! -x "$VENV_PYTHON" ]]; then
    echo "[R008-BF016] 仓库 python 环境缺失: python/.venv（python -m pip install -e './python[test]'）" >&2
    exit 1
fi
if ! "$VENV_PYTHON" -c "import mcp.client.stdio" >/dev/null 2>&1; then
    echo "[R008-BF016] venv 缺 mcp SDK 客户端（python -m pip install -e './python[test]'）" >&2
    exit 1
fi
if ! command -v fvm >/dev/null 2>&1; then
    echo "[R008-BF016] fvm 不可用（Flutter 宿主经 ci/r008-local-flutter-test.sh 需要）" >&2
    exit 1
fi
if [[ ! -x "$ROOT/gradlew" ]]; then
    echo "[R008-BF016] gradlew 缺失: $ROOT/gradlew" >&2
    exit 1
fi

# ---- 有设备：记录实际 serial 与环境，注入开门变量后显式跑 pytest --------------
echo "[R008-BF016] device serial: $SERIAL"
echo "[R008-BF016] python: $VENV_PYTHON"
echo "[R008-BF016] adb: $ADB"
echo "[R008-BF016] fvm: $(command -v fvm)"
echo "[R008-BF016] ANDROID_HOME: $ANDROID_HOME"

export DCP_HUB_E2E=1
export DCP_TEST_DEVICE="$SERIAL"

cd "$ROOT/python"
exec "$VENV_PYTHON" -m pytest tests/test_r008_hub_e2e.py -q --no-header
