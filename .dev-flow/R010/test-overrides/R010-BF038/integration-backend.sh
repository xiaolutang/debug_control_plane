#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
python3 -u tools/r010/apple_host_run.py --platform macos --scenario page 2>&1 |
  tee .dev-flow/R010/evidence/R010-BF038-page-raw.log
