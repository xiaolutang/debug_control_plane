#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."

# R009-BF011 integration.cross_stack 正式 override（任务专属）。
#
# 三场景验收编排（合同 Implementation Scope 2；tasks.md test_tasks 三场景）：
#   场景 1「全量 CI 包含 R009 集成入口」：完整真实运行 bash ci/ci-check-all.sh
#     ——断言退出 0、12 个步骤标记/完成行（[1..9] + 4a + [10][11][12]）、终局
#     PASS 行含 12 步与两 e2e 形态独立报告、coverage 四端判定行。判定形态断言
#     而非整数逐字（BF014 Findings#1 ±1 抖动教训）：PASS 端只锚
#     covered/executable 数字形态 + ratio=0.9x（比率下界 >=0.90 远离 0.80 门槛），
#     空端锚 EMPTY declaration。完整输出直连重定向落
#     evidence/R009-BF011-override-full-ci.log（run-tests 日志只留尾段）。
#   场景 2「设备不可用为 device_required deferred」：受控包装器协议验证——
#     从 ci/ci-check-all.sh 原文按函数名锚定提取 e2e_stdout_is_deferred 与
#     run_e2e_step（非行号锚——函数体演化时锚点随函数名走，评估方风险点
#     R-B），对三个受控替身命令验证：exit 0 → 放行 / exit 77 + stdout 精确
#     XLF_DEFERRED:device_required → 留痕行在场 + 放行 / exit 77 + stdout
#     不精确 → FAIL 且退出码 77 原样透传。输出带 XLF_PROTOCOL_DEMO 标记；
#     替身与提取产物自清理。e2e 本体的真实性由 BF010 evidence 与场景 1 的
#     真实执行承载（本场景只测 CI 包装层判定路径，注入对象恰是被改层）。
#   场景 3「保持原本地配置与 lock 字节」：由场景 1 承载——快照守卫终局段
#     （12 步后分级比对）零 FAIL = 三包 pubspec.lock 字节不变 +
#     pubspec_overrides.yaml 三态不变的运行时实证；不重复跑第二次全量。
# 纪律：不改 ci/r009-dynamic-e2e.sh、ci/r009-coverage.sh（BF010/BF014 交付物，
# 写集外）；deferred 容忍/退出码透传全部复用 ci-check-all.sh 既有机制。
# 形态：exec 前零 stdout——场景 1 CI 本体输出落 FULL_LOG 文件，stdout 只流
# 终局锚点 grep（attempt9 教训：`| tee` 管道会被 run_bounded 的孤儿 watchdog
# sleep 持有的 stderr 写端挂住至 PYTEST_TIMEOUT；文件重定向无 EOF 语义依赖）。

EVID=".dev-flow/R009/evidence"
FULL_LOG="$EVID/R009-BF011-override-full-ci.log"
CI="ci/ci-check-all.sh"

note() { printf '[R009-BF011] %s\n' "$*"; }
fail() { printf '[R009-BF011] FAIL: %s\n' "$*" >&2; exit 1; }

assert_in_log() { # <ERE> <描述>
  grep -qE "$1" "$FULL_LOG" || fail "场景 1 断言未满足: $2 (pattern: $1)"
}

# ---- 场景 1：完整真实运行（12 步全量；断言次序=标记先行，红态下最先暴露缺步）----
mkdir -p "$EVID"
set +e
bash "$CI" >"$FULL_LOG" 2>&1
CI_RC=$?
set -e

for s in 1-kotlin-build-test 2-dart-test 3-plugin-test 4a-fetch-flutter-artifacts \
         4-plugin-android-jvm-test 5-python-pytest 6-zero-business-dep \
         7-protocol-version 8-gradle-publish-check 9-r003-scope-cross-stack; do
  assert_in_log "^>>> \[$s\] " "步骤标记行 [$s] 在场"
  assert_in_log "^>>> \[$s\] OK\$" "步骤完成行 [$s] OK"
done
for s in 10-r008-hub-e2e 11-r009-dynamic-e2e; do
  assert_in_log "^>>> \[$s\] " "e2e 步骤标记行 [$s] 在场"
  assert_in_log "^>>> \[$s\] (真机实测通过|device_required deferred)\$" "e2e 步骤 [$s] 形态行（通过或 deferred）"
done
assert_in_log "^>>> \[12-r009-coverage\] " "步骤标记行 [12-r009-coverage] 在场"
assert_in_log "^>>> \[12-r009-coverage\] OK\$" "步骤完成行 [12-r009-coverage] OK"

# 终局 PASS 行：12 步 + 两 e2e 形态独立报告（合同 1d 改造形态）。
# 分隔符逐字节对齐 ci-check-all.sh 终局 e2e_forms 拼接（PASS 行前的内联
# 注释处）：IFS='; ' 在 ${E2E_OUTCOMES[*]} 连接时只取首个字符 ';'，
# 三处分隔均无空格
# （attempt10 教训：正则里 '); r009' 多写一个空格，CI 全绿仍被误判）。
assert_in_log \
  '^PASS: CI 全量守卫\(12 步全过;e2e 形态: r008-hub-e2e: (真机实测通过|device_required deferred);r009-dynamic-e2e: (真机实测通过|device_required deferred)\)$' \
  "终局 PASS 行含 12 步与两 e2e 形态独立报告"

# coverage 四端判定行（判定形态断言：PASS 端 ratio=0.9x 下界 + EMPTY 声明；
# [12] 失败语义=脚本退出码，包装层不复判数字）
assert_in_log '^\[coverage\] python: covered_changed=[0-9]+ executable_changed=[0-9]+ ratio=0\.9[0-9]+ -> PASS \(threshold 0\.80\)$' "python 端判定行（PASS + ratio>=0.9）"
assert_in_log '^\[coverage\] kotlin: covered_changed=[0-9]+ executable_changed=[0-9]+ ratio=0\.9[0-9]+ -> PASS \(threshold 0\.80\)$' "kotlin 端判定行（PASS + ratio>=0.9）"
assert_in_log '^\[coverage\] dart: EMPTY \(declaration\)$' "dart 端 EMPTY 声明行"
assert_in_log '^\[coverage\] flutter: EMPTY \(declaration\)$' "flutter 端 EMPTY 声明行"
assert_in_log '^\[coverage\] OVERALL: PASS ' "coverage OVERALL PASS 行"

[[ "$CI_RC" -eq 0 ]] || fail "场景 1: bash $CI 退出码 $CI_RC（预期 0）"
note "场景 1: PASS —— 12 步标记/完成行、终局 PASS 行（12 步 + 两 e2e 形态独立）、四端判定行、退出码 0 全部满足"

# ---- 场景 3（由场景 1 承载）：快照守卫终局段零 FAIL --------------------------
if grep -qE '^FAIL: \[snapshot-guard\]|^FAIL: 快照守卫检出差异' "$FULL_LOG"; then
  fail "场景 3: 快照守卫终局段检出 FAIL（三包 lock/override 不变量被破坏）"
fi
note "场景 3: PASS（由场景 1 承载）——快照守卫终局分级比对（已扩至 12 步后）零 FAIL = 三包 pubspec.lock 字节不变 + pubspec_overrides.yaml 三态不变的运行时实证；不重复跑第二次全量"

# ---- 场景 2：受控包装器协议验证（函数名锚定提取 + 三替身用例）----------------
WORK="$(mktemp -d "${TMPDIR:-/tmp}/bf011-proto.XXXXXXXX")"
trap 'rm -rf "$WORK"' EXIT

cat > "$WORK/stub-ok.sh" <<'EOF'
#!/usr/bin/env bash
echo "stub-ok: normal completion stdout"
exit 0
EOF
cat > "$WORK/stub-deferred.sh" <<'EOF'
#!/usr/bin/env bash
printf 'XLF_DEFERRED:device_required\n'
exit 77
EOF
cat > "$WORK/stub-impostor.sh" <<'EOF'
#!/usr/bin/env bash
printf 'XLF_DEFERRED:device_required EXTRA_BYTES_NOT_EXACT\n'
exit 77
EOF

# 函数名锚定提取（评估方风险点 R-B：锚 /^fn()/..，不依赖行号）
extract_fn() {
  awk -v fn="$1" '
    !p && index($0, fn "()") == 1 { p = 1 }
    p {
      print
      if ($0 == "}") exit
    }
  ' "$2"
}
extract_fn e2e_stdout_is_deferred "$CI" > "$WORK/wrapped.sh"
extract_fn run_e2e_step "$CI" >> "$WORK/wrapped.sh"
grep -q '^e2e_stdout_is_deferred()' "$WORK/wrapped.sh" || fail "场景 2: 函数名锚定提取失败（e2e_stdout_is_deferred 不在提取产物中）"
grep -q '^run_e2e_step()' "$WORK/wrapped.sh" || fail "场景 2: 函数名锚定提取失败（run_e2e_step 不在提取产物中）"
note "场景 2: 已从 $CI 原文按函数名锚定提取 e2e_stdout_is_deferred + run_e2e_step（$(grep -c . "$WORK/wrapped.sh") 行）"

cat >> "$WORK/wrapped.sh" <<'EOF'

# ---- BF011 协议三用例受控驱动（追加于提取产物之后；无 set -e——用例 3 须存活于退出码捕获）----
STUB_OK="$1"; STUB_DEF="$2"; STUB_IMP="$3"
E2E_OUTCOMES=()
SNAPSHOT_BEFORE="$(mktemp "${TMPDIR:-/tmp}/bf011-harness.XXXXXXXX")"
trap 'rm -f "$SNAPSHOT_BEFORE"' EXIT

say() { printf '[XLF_PROTOCOL_DEMO] %s\n' "$*"; }

# 用例 1：替身 exit 0 → 放行，outcome=真机实测通过，stdout 按字节回放
rc=0; out="$(run_e2e_step "t1-exit0" bash "$STUB_OK" 2>&1)" || rc=$?
printf '%s\n' "$out"
if [[ $rc -eq 0 && "$out" == *'>>> [t1-exit0] 真机实测通过'* && "$out" == *'stub-ok: normal completion stdout'* ]]; then
  say "case 1 (exit 0 -> 放行, outcome=真机实测通过, stdout 按字节回放): PASS"
else
  say "case 1: FAIL (rc=$rc)"; exit 1
fi

# 用例 2：替身 exit 77 + stdout 精确 XLF_DEFERRED:device_required → 留痕行在场 + 放行
rc=0; out="$(run_e2e_step "t2-deferred" bash "$STUB_DEF" 2>&1)" || rc=$?
printf '%s\n' "$out"
if [[ $rc -eq 0 && "$out" == *'>>> [t2-deferred] device_required deferred'* \
      && "$out" == *'[R009-BF011] e2e 步骤 device_required deferred(无在线设备):显式留痕放行,本次非真机通过'* \
      && "$out" == *'XLF_DEFERRED:device_required'* ]]; then
  say "case 2 (exit 77 + stdout 精确 deferred -> 留痕行在场 + 放行): PASS"
else
  say "case 2: FAIL (rc=$rc)"; exit 1
fi

# 用例 3：替身 exit 77 + stdout 不精确 → FAIL 且退出码 77 原样透传，冒充字节已回放
rc=0; out="$(run_e2e_step "t3-impostor" bash "$STUB_IMP" 2>&1)" || rc=$?
printf '%s\n' "$out"
if [[ $rc -eq 77 && "$out" == *'FAIL: [t3-impostor] 退出码 77'* && "$out" == *'EXTRA_BYTES_NOT_EXACT'* ]]; then
  say "case 3 (exit 77 + stdout 不精确 -> FAIL, 退出码 77 原样透传, 冒充字节已回放): PASS"
else
  say "case 3: FAIL (rc=$rc)"; exit 1
fi

say "protocol demo: 3/3 cases PASS"
EOF

bash "$WORK/wrapped.sh" "$WORK/stub-ok.sh" "$WORK/stub-deferred.sh" "$WORK/stub-impostor.sh"
note "场景 2: PASS —— 受控替身三用例（0 → 放行 / 77+精确 → 留痕放行 / 77+不精确 → FAIL 77 透传）全部按预期形态判定"

# ---- 环境形态记录 + 快照终局段引用 + 汇总 ------------------------------------
ADB_BIN="${DCP_TEST_ADB:-${ANDROID_HOME:-$HOME/Library/Android/sdk}/platform-tools/adb}"
if [[ -x "$ADB_BIN" ]]; then
  note "env: 在线设备清单 → $($ADB_BIN devices 2>/dev/null | awk 'NR > 1 && $2 == "device" { print $1 }' | paste -sd, - )"
else
  note "env: adb 不可用（$ADB_BIN）——设备形态以各 e2e 步骤实际输出为准"
fi
note "env: DCP_TEST_DEVICE=${DCP_TEST_DEVICE:-unset}（未指定=自动选用唯一在线设备）"
note "env: PYTHON_BIN=${PYTHON_BIN:-/usr/local/bin/python3.13(默认)}"
note "env: 两 e2e 步骤实际形态结论（终局 PASS 行）："
grep -E '^PASS: CI 全量守卫' "$FULL_LOG" | sed 's/^/    /'
note "env: 各 e2e 步骤实际选用的设备 serial："
grep -E 'device serial' "$FULL_LOG" | sed 's/^/    /'
note "快照守卫终局段引用（场景 1 输出尾部，无 FAIL 行即场景 3 实证）："
tail -n 6 "$FULL_LOG" | sed 's/^/    /'

note "OVERRIDE PASS: 场景 1（12 步全量真实运行 + 形态断言）+ 场景 2（包装器协议三用例）+ 场景 3（快照守卫承载）"
