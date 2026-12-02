#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."

# R009-BF014 integration.cross_stack 正式 override（任务专属）。
#
# 编排（合同 Implementation Scope 第 4/5 条）：
#   1) 正式检具 ci/r009-coverage.sh 全量真实运行（退出码透传）——这是第二次
#      完整运行，与 smoke（R009-BF014-smoke.log）共同构成「可复现」实证。
#   2) 负例演示（AC 场景 5 实证）：受限 PATH（/usr/bin:/bin——git 在场、fvm
#      缺席）下运行检具，断言其以指名缺失工具（fvm）的错误明确退出——
#      XLF_NEGATIVE_DEMO 标记。
#   3) 门槛低于 0.80 分支：按合同以 summary 判定行格式核验承载（不强制
#      构造真红例）——四端判定行必须在约定格式内（数字明示 + threshold 0.80
#      + PASS/FAIL；空端 EMPTY 声明行）。
#   4) 报告保留后验：summary.json + 四份原始报告（coverage.json /
#      jacocoTestReport.xml / lcov.info ×2）在场且非空。
# 纪律：不修改 ci/ci-check-all.sh（BF011 写集）；阈值 0.80 无下调面。

GAUGE="ci/r009-coverage.sh"
EVID=".dev-flow/R009/evidence/R009-BF014-coverage"

note() { printf '[R009-BF014] %s\n' "$*"; }

note "step 1: formal gauge run (bash $GAUGE — exit code transparent; second full run after the smoke)"
bash "$GAUGE"
note "step 1: gauge exit 0 — all non-empty ends >= 0.80, all empty ends declared"

note "step 2: negative demo — restricted PATH=/usr/bin:/bin (git present, fvm absent), named-tool failure expected"
NEG_TMP="$(mktemp)"
NEG_CODE=0
env PATH=/usr/bin:/bin bash "$GAUGE" >"$NEG_TMP" 2>&1 || NEG_CODE=$?
NEG_BODY="$(cat "$NEG_TMP")"
rm -f "$NEG_TMP"
printf '%s\n' "$NEG_BODY"
if [[ $NEG_CODE -ne 0 && "$NEG_BODY" == *"required tool missing: fvm"* ]]; then
    note "XLF_NEGATIVE_DEMO: PASS — gauge refused to run naming the missing tool (fvm), exit $NEG_CODE (not executed != 100%)"
else
    note "XLF_NEGATIVE_DEMO: FAIL — expected a named fvm failure under the restricted PATH, got exit $NEG_CODE"
    exit 1
fi

note "step 3: sub-threshold branch carried by verdict-line format (contract: code review + summary format check, no forced red case)"
for end in python kotlin dart flutter; do
    if ! grep -qE "^\[coverage\] ${end}: (EMPTY \(declaration\)|covered_changed=[0-9]+ executable_changed=[0-9]+ ratio=[0-9.]+ -> (PASS|FAIL) \(threshold 0\.80\)|covered_changed=0 executable_changed=0 ratio=n/a -> NO_EXECUTABLE \(declaration\))" "$EVID/summary.md"; then
        note "step 3: FAIL — no verdict line in the agreed format for end '$end'"
        exit 1
    fi
done
note "step 3: all four verdict lines present in the agreed format (numbers explicit, threshold 0.80 named)"

note "step 4: report retention postcheck (summary + four raw reports)"
for f in summary.json summary.md \
         raw/python-coverage.json raw/kotlin-jacocoTestReport.xml \
         raw/dart-lcov.info raw/flutter-lcov.info; do
    [[ -s "$EVID/$f" ]] || { note "step 4: FAIL — missing or empty $EVID/$f"; exit 1; }
done
note "step 4: summary.json + summary.md + four raw reports retained (non-empty)"

note "OVERRIDE PASS: gauge rerun (reproducibility) + negative demo + verdict-line format + report retention"
