#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
# The common test report retains only the last 50 lines.
report=.dev-flow/R011/evidence/R011-BF003-device-and-faults.log
python3 tools/r011/test_host.py 2>&1 | tee "$report"
python3 -u tools/r011/run_ohos.py --scenario all 2>&1 | tee -a "$report"
