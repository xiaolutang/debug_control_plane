#!/usr/bin/env bash
set -euo pipefail

# R008-BF024 integration.flutter 正式 override。
#
# 设备选择协议（R008-BF026）：`adb devices` 在线（state 恰为 device）唯一则
# 用之；设 DCP_TEST_DEVICE 则用指定 serial（不在线显式失败）；无在线设备时
# 输出精确 XLF_DEFERRED:device_required（可带一个 LF）并退出 77，由正式
# runner 记录 deferred；多台在线且未指定则显式失败并列出 serial。
# 有设备时以仓库 python 环境（python/.venv）运行 BF024 协调器执行自包含
# smoke（BF027 helper integration 分支 + 双 flavor + adb reverse/forward），
# 协调器输出即本 override 的正式日志内容；进程退出码原样透传。

cd "$(dirname "$0")/../../../.."

export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
ADB="${DCP_TEST_ADB:-$ANDROID_HOME/platform-tools/adb}"
if [[ ! -x "$ADB" ]]; then
    echo "[R008-BF024] adb not found: $ADB（设置 ANDROID_HOME 或 DCP_TEST_ADB）" >&2
    exit 1
fi

# ---- 设备选择（deferred 路径之前不得产生任何其他输出） ----------------------

ONLINE="$("$ADB" devices | awk 'NR > 1 && $2 == "device" { print $1 }')"
COUNT="$(printf '%s\n' "$ONLINE" | grep -c . || true)"
SERIAL=""

if [[ -n "${DCP_TEST_DEVICE:-}" ]]; then
    if printf '%s\n' "$ONLINE" | grep -qx "$DCP_TEST_DEVICE"; then
        SERIAL="$DCP_TEST_DEVICE"
    else
        echo "[R008-BF024] DCP_TEST_DEVICE=$DCP_TEST_DEVICE 不在线（online: [$ONLINE]）" >&2
        exit 1
    fi
elif [[ "$COUNT" -eq 0 ]]; then
    printf 'XLF_DEFERRED:device_required\n'
    exit 77
elif [[ "$COUNT" -gt 1 ]]; then
    echo "[R008-BF024] 多台在线设备且未指定 DCP_TEST_DEVICE，请显式选择：" >&2
    printf '%s\n' "$ONLINE" | sed 's/^/  - /' >&2
    exit 1
else
    SERIAL="$(printf '%s\n' "$ONLINE" | head -1)"
fi

# ---- 有设备：自包含 smoke ---------------------------------------------------

echo "[R008-BF024] device serial: $SERIAL"

VENV_PYTHON="python/.venv/bin/python"
if [[ ! -x "$VENV_PYTHON" ]]; then
    echo "[R008-BF024] 仓库 python 环境缺失: $VENV_PYTHON" >&2
    exit 1
fi

exec "$VENV_PYTHON" python/tests/r008_flutter_driver_smoke.py --serial "$SERIAL"
