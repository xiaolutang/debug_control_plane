#!/usr/bin/env bash
set -euo pipefail

# R008-BF025 integration.flutter 正式 override。
#
# 设备选择协议（R008-BF026，与 BF024 逐条一致）：`adb devices` 在线
# （state 恰为 device）唯一则用之；设 DCP_TEST_DEVICE 则用指定 serial
# （不在线显式失败）；无在线设备时输出精确 XLF_DEFERRED:device_required
# （可带一个 LF）并退出 77，由正式 runner 记录 deferred；多台在线且未指定
# 则显式失败并列出 serial。
#
# 有设备时双路执行（均经 BF027 隔离 helper，各自临时工作区）：
#   路径 A：ci/r008-local-flutter-test.sh integration SERIAL \
#            integration_test/hub_channel_test.dart
#           （真实 MethodChannel 注册/注销竞态 Dart 用例）
#   路径 B：先在 helper 工作区内做本地解析取证（gradle dependencyInsight
#           确认 composite 替换到本地 kotlin project + package_config 指向
#           本地 dart）与 connected 任务名核验（--dry-run，flavor 首字母
#           大写：connectedHubalphaDebugAndroidTest / connectedHubbeta…），
#           再对 hubalpha、hubbeta 两个 flavor 变体分别经
#           `helper example --exec`（ANDROID_SERIAL 环境变量注入）执行
#           connected<Flavor>DebugAndroidTest（双 engine 生命周期
#           instrumentation）。任一变体核验缺失显式失败。
#
# 超时：冷构建 + 双变体串行 connectedAndroidTest 时长显著，默认宽松有界，
# 可环境变量覆盖：
#   DCP_BF025_PATH_A_TIMEOUT_SECONDS   （默认 3600，路径 A）
#   DCP_BF025_EVIDENCE_TIMEOUT_SECONDS （默认 1800，取证 + 任务名核验）
#   DCP_BF025_VARIANT_TIMEOUT_SECONDS  （默认 3600，单个 flavor 变体）
# 超时显式失败（非 deferred —— deferred 仅设备缺席一种形态）。
#
# Gradle 镜像：本网络对 repo.maven.apache.org 的 TLS 握手被打断且 Gradle
# 对传输错误 fail-fast（不跨仓库 fallback）；UTP classpath 又是 detached
# configuration 走 project 级仓库，connected 任务解析必须前置镜像到
# project 级（PREFER_PROJECT）。默认生成临时 init script 经 -I 注入所有
# gradlew 调用（取证段 + 路径 B 两变体）；直连可达环境可设
# DCP_BF025_GRADLE_MIRROR=0 关闭。
#
# 进程组隔离不变量（BF024 血泪）：每条长命令在自己的进程组运行
# （set -m），watchdog 超时杀整组（kill -TERM -- -PGID），不波及外层调用链；
# 临时工作区由 helper 的 trap 清理。

cd "$(dirname "$0")/../../../.."

export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
ADB="${DCP_TEST_ADB:-$ANDROID_HOME/platform-tools/adb}"
if [[ ! -x "$ADB" ]]; then
    echo "[R008-BF025] adb not found: $ADB（设置 ANDROID_HOME 或 DCP_TEST_ADB）" >&2
    exit 1
fi

HELPER="ci/r008-local-flutter-test.sh"
if [[ ! -f "$HELPER" ]]; then
    echo "[R008-BF025] BF027 helper missing: $HELPER" >&2
    exit 1
fi

PATH_A_TIMEOUT="${DCP_BF025_PATH_A_TIMEOUT_SECONDS:-3600}"
EVIDENCE_TIMEOUT="${DCP_BF025_EVIDENCE_TIMEOUT_SECONDS:-1800}"
VARIANT_TIMEOUT="${DCP_BF025_VARIANT_TIMEOUT_SECONDS:-3600}"

# ---- 设备选择（deferred 路径之前不得产生任何其他输出） ----------------------

ONLINE="$("$ADB" devices | awk 'NR > 1 && $2 == "device" { print $1 }')"
COUNT="$(printf '%s\n' "$ONLINE" | grep -c . || true)"
SERIAL=""

if [[ -n "${DCP_TEST_DEVICE:-}" ]]; then
    if printf '%s\n' "$ONLINE" | grep -qx "$DCP_TEST_DEVICE"; then
        SERIAL="$DCP_TEST_DEVICE"
    else
        echo "[R008-BF025] DCP_TEST_DEVICE=$DCP_TEST_DEVICE 不在线（online: [$ONLINE]）" >&2
        exit 1
    fi
elif [[ "$COUNT" -eq 0 ]]; then
    printf 'XLF_DEFERRED:device_required\n'
    exit 77
elif [[ "$COUNT" -gt 1 ]]; then
    echo "[R008-BF025] 多台在线设备且未指定 DCP_TEST_DEVICE，请显式选择：" >&2
    printf '%s\n' "$ONLINE" | sed 's/^/  - /' >&2
    exit 1
else
    SERIAL="$(printf '%s\n' "$ONLINE" | head -1)"
fi

# ---- 有设备 -----------------------------------------------------------------

echo "[R008-BF025] device serial: $SERIAL"
export ANDROID_SERIAL="$SERIAL"

# ---- Gradle 镜像 init script（见文件头说明；DCP_BF025_GRADLE_MIRROR=0 关闭） --

BF025_GRADLE_INIT=""
BF025_GRADLE_INIT_ARGS=""
if [[ "${DCP_BF025_GRADLE_MIRROR:-1}" != "0" ]]; then
    BF025_GRADLE_INIT="$(mktemp -t bf025-mirror).init.gradle.kts"
    trap 'rm -f "$BF025_GRADLE_INIT"' EXIT
    cat > "$BF025_GRADLE_INIT" <<'MIRROR_EOF'
// R008-BF025 mirror bootstrap: repo.maven.apache.org TLS resets in this
// network and Gradle fails fast on transport errors (no fallback across
// repositories). The UTP classpath (android-test-plugin-*) is a DETACHED
// configuration resolved against PROJECT-level repositories, so the mirror
// must be prepended at the project level; that requires switching the
// example's PREFER_SETTINGS mode to PREFER_PROJECT (settings repositories
// remain as fallback). Init-script actions run before each project's own
// configuration, so the mirrors end up FIRST in every repository list.
settingsEvaluated {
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
MIRROR_EOF
    BF025_GRADLE_INIT_ARGS="-I $BF025_GRADLE_INIT"
    echo "[R008-BF025] gradle mirror init: $BF025_GRADLE_INIT"
else
    echo "[R008-BF025] gradle mirror 关闭（DCP_BF025_GRADLE_MIRROR=0）"
fi
export BF025_GRADLE_INIT BF025_GRADLE_INIT_ARGS

# 进程组隔离的有界运行：set -m 让后台 job 自成进程组，watchdog 到点整组
# TERM，正常结束则取消 watchdog。killpg 语义只作用于该组。
set -m
run_bounded() {
    local seconds="$1"
    shift
    "$@" &
    local job_pid=$!
    local watchdog_pid=
    (
        sleep "$seconds"
        echo "[R008-BF025] 超时（${seconds}s），整组终止: $*" >&2
        kill -TERM -- "-$job_pid" 2>/dev/null || true
        kill -TERM "$job_pid" 2>/dev/null || true
    ) &
    watchdog_pid=$!
    local rc=0
    wait "$job_pid" || rc=$?
    kill "$watchdog_pid" 2>/dev/null || true
    wait "$watchdog_pid" 2>/dev/null || true
    if [[ "$rc" -ne 0 ]]; then
        echo "[R008-BF025] 失败（exit=$rc）: $*" >&2
        return "$rc"
    fi
}

# ---- 路径 A：Flutter integration 用例（真实 MethodChannel 竞态） --------------

echo "[R008-BF025] 路径 A：helper integration hub_channel_test.dart"
run_bounded "$PATH_A_TIMEOUT" bash "$HELPER" integration "$SERIAL" \
    integration_test/hub_channel_test.dart

# ---- 本地解析取证（scenario 2）+ connected 任务名核验 -----------------------

# helper --exec 的 cwd 是临时工作区的 example 根；gradle root 在 android/
# （wrapper 由 helper 物化）。dependencyInsight 经 composite 替换应命中本地
# kotlin project；package_config 中 debug_control_plane 的 rootUri 指向本地
# dart；--dry-run 核验两个 flavor 变体的 connected 任务名真实可解析
# （taskNames 携带 flavor 名 → BF024 条件 flavor 声明被激活）。
echo "[R008-BF025] 取证 + connected 任务名核验（helper example --exec）"
run_bounded "$EVIDENCE_TIMEOUT" bash "$HELPER" example --exec bash -c "
    set -e
    echo '[BF025-evidence] package_config (local dart core):'
    grep -B1 -A4 '\"name\": \"debug_control_plane\"' .dart_tool/package_config.json | head -12
    cd android
    echo '[BF025-evidence] dependencyInsight (composite substitution):'
    ./gradlew \$BF025_GRADLE_INIT_ARGS :app:dependencyInsight --dependency debug_control_plane \
        --configuration hubalphaDebugCompileClasspath -q || \
    ./gradlew \$BF025_GRADLE_INIT_ARGS :app:dependencyInsight --dependency debug_control_plane \
        --configuration debugCompileClasspath -q
    echo '[BF025-evidence] connected androidTest task-name verification:'
    ./gradlew \$BF025_GRADLE_INIT_ARGS connectedHubalphaDebugAndroidTest connectedHubbetaDebugAndroidTest --dry-run
"

# ---- 路径 B：双 flavor 变体 connected<Flavor>DebugAndroidTest ----------------

for FLAVOR in hubalpha hubbeta; do
    CAPITAL="$(printf '%s' "${FLAVOR:0:1}" | tr '[:lower:]' '[:upper:]')${FLAVOR:1}"
    TASK="connected${CAPITAL}DebugAndroidTest"
    echo "[R008-BF025] 路径 B：helper example --exec ./gradlew $TASK"
    # helper --exec 的 cwd 是临时 example 根；gradle root 与 wrapper 在 android/。
    # BF025_GRADLE_INIT_ARGS 为空时展开为零参数（镜像关闭）。
    run_bounded "$VARIANT_TIMEOUT" bash "$HELPER" example --exec \
        bash -c "cd android && env ANDROID_SERIAL='$SERIAL' ./gradlew \$BF025_GRADLE_INIT_ARGS '$TASK'"
done

echo "[R008-BF025] 路径 A + 路径 B（hubalpha/hubbeta）全部通过"
