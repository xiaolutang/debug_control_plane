#!/usr/bin/env bash
# =============================================================================
# CI 全量守卫编排(kotlin build+test / dart test / python pytest /
# 零业务依赖 / fixture 契约 + 发布前置;初版出自 R025,后续 RC 逐步扩步)
# =============================================================================
#
# 用途
#   R025-BF004-3 的 CI 主入口:把跨语言三端测试 + 静态守卫串成一条命令,
#   .github/workflows/ci.yml 与本地共用同一入口(本地跑过 = CI 会过,
#   除 GitHub-hosted runner 的 fvm/python 路径差异 — workflow 注入
#   fvm shim + PYTHON_BIN=python3.13,见 ci/README.md「CI 接入」)。
#
# 套件(按依赖顺序)
#   [1] kotlin build + test        — ./gradlew build(root aggregator,76+ 测试)
#   [2] dart test                  — dart/ 黄金 fixture 两端断言(72+ 测试)
#   [3] flutter plugin test        — 经 ci/r008-local-flutter-test.sh plugin
#                                    在 mktemp 副本隔离执行(26+ Dart 测试;
#                                    副本内 override→../dart,真实工作区
#                                    pubspec_overrides.yaml/lock 零触碰,
#                                    R008-BF027 helper/R008-BF017 接入)
#   [4] flutter android JVM test   — flutter_debug_control_plane/android
#                                    standalone Gradle testDebugUnitTest
#   [5] python pytest              — python/tests/(317+ 测试,含 BF003-2
#                                    cross-lang 真实起 JVM 交叉验证)
#   [6] zero-business-dep-check.sh — dart analyze + python AST 白名单 + ruff
#                                    + [4/5]kotlin gradle 白名单(R025 扩展)
#   [7] protocol-version-guard.sh  — protocolVersion 四点同值守卫
#   [8] gradle-publish-check.sh    — JitPack 发版前置条件静态守卫
#   [9] r003-scope-cross-stack     — R003 scope 跨语言定向回归守卫(test
#                                    override:存在性断言 + dart/python 定向;
#                                    page/capability scope 全量由 [1][2][3][5]
#                                    步承担,见 R003-BF008 契约 KD-1)
#   [10] r008-hub-e2e              — ci/r008-hub-e2e.sh 真实跨栈 hub 验收
#                                    (Kotlin/JVM + Flutter Android 双栈 MCP
#                                    互通,真机执行;无在线设备时按精确协议
#                                    device_required deferred 留痕放行;
#                                    stdout 捕获判定后按字节回放,R008-BF016
#                                    单一来源/R008-BF017 纳入)
#
# 快照守卫(R008-BF017)
#   三包(dart、flutter_debug_control_plane、…/example)各 pubspec.lock 与
#   pubspec_overrides.yaml:步骤 [1] 前 before 快照(存在记 sha256/缺失记
#   absent),步骤 [10] 后成功路径终局分级比对——override 三态最严(变/
#   消失/出现均 FAIL);lock before 存在者严格字节不变、消失即 FAIL,
#   before absent 而出现记观察行不 FAIL([2] 隐式 pub 解析合法副产物)。
#   失败路径不做终局比对(不变性由结构性零写保证)。
#
# 环境要求
#   - JDK 17(kotlin jvmToolchain)
#   - fvm stable(系统 Flutter 是 OHOS 分支不可用;CI runner 由 workflow 注入 shim)
#   - python3.13(默认 /usr/local/bin/python3.13,可 PYTHON_BIN=... 覆盖 —
#     与 zero-business-dep-check.sh 同一覆盖约定,runner 注入 PYTHON_BIN=python3.13)
#     + pip install -e python/[test]
#
# 退出码
#   0 = 全过(10 步;步骤 [10] 可为 device_required deferred 形态);
#   非 0 = 第一个失败套件的退出码(快照守卫 FAIL 恒退出 1)
#
# R003 scope 标注(R003-BF008):page/capability scope 回归覆盖 —
#   dart capability_scope_test.dart → [2];kotlin CapabilityScopeTest → [1];
#   flutter plugin/example page_capability_scope_test → [3];
#   python test_capability_mirror/selector/stale → [5];定向守卫 → [9]。
#
# 本地跑
#   bash ci/ci-check-all.sh
# =============================================================================
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_ROOT"

# python 解释器:沿用 zero-business-dep-check.sh 的 PYTHON_BIN 覆盖约定
# (本地默认 /usr/local/bin/python3.13;GitHub runner 无该路径,workflow 注入
#  PYTHON_BIN=python3.13 — 否则步骤 4 在线上必挂,「本地跑过 = CI 会过」失效)
export PYTHON_BIN="${PYTHON_BIN:-/usr/local/bin/python3.13}"

# --- R008-BF017:plugin 隔离接入 + e2e 包装 + 三包快照守卫 --------------------
# 步骤 [3] 改经 ci/r008-local-flutter-test.sh plugin(BF027)在 mktemp 副本隔离
# 执行:副本内写 override→../dart + pub get --no-example + test --no-pub +
# trap 进程组回收与清理,真实工作区零触碰;旧 PLUGIN_OVERRIDE/
# cleanup_plugin_override/write_plugin_local_override/trap 整套机制随之移除,
# 本脚本对三包的 pubspec_overrides.yaml 与 pubspec.lock 结构性零写入。
# 步骤 [10] 的设备选择/环境预检/精确 deferred 协议/pytest 编排单一来源在
# ci/r008-hub-e2e.sh(BF016),下方包装只消费其退出码与 stdout,不重建判定。

hash_file() {
  if command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{print $1}'
  else
    sha256sum "$1" | awk '{print $1}'
  fi
}

# 快照守卫覆盖的三包(R008-BF017);清单生成与终局比对共用同一份,
# 增删守卫包只改这一处(两处清单分叉会导致守卫静默漏覆盖)。
SNAPSHOT_PKGS=(dart flutter_debug_control_plane flutter_debug_control_plane/example)

# 快照清单:三包 × (pubspec.lock + pubspec_overrides.yaml),存在记 sha256、
# 缺失记 absent;key 形如 dart/pubspec.lock。
snapshot_manifest() {
  local pkg f
  for pkg in "${SNAPSHOT_PKGS[@]}"; do
    for f in pubspec.lock pubspec_overrides.yaml; do
      if [[ -f "$pkg/$f" ]]; then
        printf '%s/%s %s\n' "$pkg" "$f" "$(hash_file "$pkg/$f")"
      else
        printf '%s/%s absent\n' "$pkg" "$f"
      fi
    done
  done
}

snapshot_get() { # <manifest> <key> → 打印 sha 或 absent
  awk -v key="$2" '$1 == key { print $2; found = 1 } END { exit !found }' "$1"
}

# 步骤 [10] deferred 字节精确判定:捕获 stdout 逐字节为
# XLF_DEFERRED:device_required(可带一个 LF),不精确输出不得冒充 deferred。
e2e_stdout_is_deferred() {
  printf 'XLF_DEFERRED:device_required' | cmp -s - "$1" && return 0
  printf 'XLF_DEFERRED:device_required\n' | cmp -s - "$1" && return 0
  return 1
}

# 步骤 [10] 包装执行器:stdout 捕获到临时文件保字节、stderr 透传;判定后将
# 捕获 stdout 按字节原样回放 CI 日志(成功/失败/deferred 三形态同构):
#   退出 0 → 真机实测通过;退出 77 且 stdout 精确 deferred → 输出显式留痕行
#   后放行(CI 绿);其他非零(含 77 但 stdout 不精确)→ FAIL,退出码原样
#   透传(不劫持 run_step「非 0 = 第一个失败套件的退出码」契约)。
run_e2e_step() {
  local name="$1"; shift
  local capture rc
  capture="$(mktemp "${TMPDIR:-/tmp}/r008-e2e-stdout.XXXXXXXX")"
  echo ""
  echo "================================================================"
  echo ">>> [$name] $*"
  echo "================================================================"
  "$@" >"$capture"
  rc=$?
  cat "$capture"
  if (( rc == 0 )); then
    E2E_OUTCOME="真机实测通过"
  elif (( rc == 77 )) && e2e_stdout_is_deferred "$capture"; then
    E2E_OUTCOME="device_required deferred"
    echo "[R008-BF017] e2e 步骤 device_required deferred(无在线设备):显式留痕放行,本次非真机通过"
  else
    echo "FAIL: [$name] 退出码 $rc(捕获 stdout 已按字节回放,见上)" >&2
    rm -f "$capture" "$SNAPSHOT_BEFORE"
    exit "$rc"
  fi
  echo ">>> [$name] $E2E_OUTCOME"
  rm -f "$capture"
}

run_step() {
  local name="$1"; shift
  echo ""
  echo "================================================================"
  echo ">>> [$name] $*"
  echo "================================================================"
  "$@"
  local rc=$?
  if (( rc != 0 )); then
    echo "FAIL: [$name] 退出码 $rc" >&2
    exit $rc
  fi
  echo ">>> [$name] OK"
}

# --- 快照守卫 before(R008-BF017):步骤 [1] 前,三包 lock/override 记档 -------
SNAPSHOT_BEFORE="$(mktemp "${TMPDIR:-/tmp}/r008-snapshot-before.XXXXXXXX")"
snapshot_manifest >"$SNAPSHOT_BEFORE"

# --- [1] kotlin build + test(root aggregator)--------------------------------
run_step "1-kotlin-build-test" ./gradlew build

# --- [2] dart 核心 package test ---------------------------------------------
run_step "2-dart-test" bash -c 'cd dart && fvm flutter test'

# --- [3] flutter 插件 Dart 桥接 test(BF027 隔离 helper,真实工作区零触碰)---
run_step "3-plugin-test" bash ci/r008-local-flutter-test.sh plugin

# --- [4] flutter 插件 Android JVM test --------------------------------------
run_step "4a-fetch-flutter-artifacts" bash flutter_debug_control_plane/tool/fetch_flutter_artifacts.sh
run_step "4-plugin-android-jvm-test" bash -c 'cd flutter_debug_control_plane/android && ../../kotlin/gradlew -p . testDebugUnitTest'

# --- [5] python pytest -------------------------------------------------------
run_step "5-python-pytest" bash -c 'cd python && "$PYTHON_BIN" -m pytest tests -q --no-header'

# --- [6] 零业务依赖门(五件套)------------------------------------------------
run_step "6-zero-business-dep" bash ci/zero-business-dep-check.sh

# --- [7] protocolVersion 跨语言一致性 ---------------------------------------
run_step "7-protocol-version" bash ci/protocol-version-guard.sh

# --- [8] JitPack 发布前置条件 ------------------------------------------------
run_step "8-gradle-publish-check" bash ci/gradle-publish-check.sh

# --- [9] R003 scope 跨语言定向回归守卫(R003-BF008)---------------------------
run_step "9-r003-scope-cross-stack" \
  bash .dev-flow/R003/test-overrides/R003-BF008/integration-cross-stack.sh

# --- [10] R008 跨栈真实 hub e2e(R008-BF016 交付,R008-BF017 纳入)------------
# ci/r008-hub-e2e.sh:唯一在线设备自动选用/DCP_TEST_DEVICE 指定/无在线设备
# 精确 deferred 77/多台显式失败;有设备时注入 DCP_HUB_E2E=1 真机跑 pytest。
run_e2e_step "10-r008-hub-e2e" bash ci/r008-hub-e2e.sh

# --- 快照守卫 after(R008-BF017):成功路径终局分级比对 ------------------------
# 失败路径(run_step 已 exit)不做终局比对,不劫持「非 0 = 第一个失败套件的
# 退出码」契约;其不变性由结构性零写保证。
SNAPSHOT_AFTER="$(mktemp "${TMPDIR:-/tmp}/r008-snapshot-after.XXXXXXXX")"
snapshot_manifest >"$SNAPSHOT_AFTER"
snapshot_guard_fail=0
for f in pubspec_overrides.yaml pubspec.lock; do
  for pkg in "${SNAPSHOT_PKGS[@]}"; do
    key="$pkg/$f"
    before_val="$(snapshot_get "$SNAPSHOT_BEFORE" "$key")"
    after_val="$(snapshot_get "$SNAPSHOT_AFTER" "$key")"
    if [[ "$f" == pubspec_overrides.yaml ]]; then
      # override(三包)最严:变/消失/before absent 而出现,均 FAIL(pub get
      # 不写 override 文件,改造后结构性零写,任何出现都是回归)
      if [[ "$before_val" != "$after_val" ]]; then
        echo "FAIL: [snapshot-guard] $key 违反不变量: before=$before_val after=$after_val" >&2
        snapshot_guard_fail=1
      fi
    elif [[ "$before_val" == "absent" ]]; then
      # lock before absent 者出现:观察行不 FAIL([2] 隐式 pub 解析在 lock
      # 缺失时必创建;plugin/example 的 lock 无合法产生通道,出现须归因记录)
      if [[ "$after_val" != "absent" ]]; then
        echo "[R008-BF017] 快照观察: $key 运行前缺失、运行后出现(after=$after_val)——不判 FAIL,归因记入 evidence"
      fi
    elif [[ "$before_val" != "$after_val" ]]; then
      # lock before 存在者:严格字节不变,变/消失均 FAIL(dart lock 唯一候选
      # 来源是步骤 [2] 既有 pub 解析刷新,按合同归因回流 plan,不吞差异)
      echo "FAIL: [snapshot-guard] $key 字节变化或消失: before=$before_val after=$after_val" >&2
      snapshot_guard_fail=1
    fi
  done
done
rm -f "$SNAPSHOT_BEFORE" "$SNAPSHOT_AFTER"
if (( snapshot_guard_fail != 0 )); then
  echo "FAIL: 快照守卫检出差异(差异文件清单见上)——CI 前后用户已有 pubspec_overrides.yaml 与 lock 字节不变被破坏" >&2
  exit 1
fi

echo ""
echo "================================================================"
echo "PASS: CI 全量守卫(10 步全过;e2e 形态: $E2E_OUTCOME)"
echo "================================================================"
