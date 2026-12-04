#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
checker="$PWD/tools/r010/check-prerequisites.py"
passed=0

python3 tools/r010/check-prerequisites.py --require-archived R008 R009 && python3 tools/r010/test_scaffolds.py --shared || exit 1
((passed += 1))

fixture=$(mktemp -d)
trap 'rm -rf "$fixture"' EXIT
git clone --quiet --shared --no-checkout . "$fixture/repo"
cd "$fixture/repo"
git checkout -q HEAD -- .dev-flow/config.json \
  '.dev-flow/R008/*-tasks.md' '.dev-flow/R008/evidence/R008-*.md' \
  '.dev-flow/R009/*-tasks.md' '.dev-flow/R009/evidence/R009-*.md'
python3 "$checker" --require-archived R008 R009 > "$fixture/baseline"
tail -1 "$fixture/baseline"
((passed += 1))

reject() {
  local rc=$1 diagnostic=$2
  if python3 "$checker" --require-archived "$rc" > "$fixture/stdout" 2> "$fixture/stderr"; then
    echo "Unexpected success for $rc ($diagnostic)" >&2
    exit 1
  fi
  grep -F -- "$diagnostic" "$fixture/stderr"
  ((passed += 1))
  echo "[负测] $rc: expected rejection confirmed"
}

report=.dev-flow/R009/evidence/R009-BF001.md
mv "$report" "$fixture/original"
reject R009 "R009: missing report $report"
sed 's/^evaluate_status: pass$/evaluate_status: fail/' "$fixture/original" > "$report"
reject R009 "$report: evaluate_status: expected 'pass', got 'fail'"
reject R999 "R999: expected one archive registration in .dev-flow/config.json, got 0"

printf "%d passed\n" "$passed"
