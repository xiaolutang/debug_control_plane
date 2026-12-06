#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
python3 -u tools/r010/apple_host_run.py --platform ios --scenario all 2>&1 |
  tee .dev-flow/R010/evidence/R010-BF040-ios-raw.log
