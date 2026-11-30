#!/bin/bash
set -u

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="${XLF_PROJECT_ROOT:-$(pwd)}"
SYSTEM_VERSION_FILE="${SCRIPT_DIR}/../rules/xlfoundry-system.json"

exec python3 "${SCRIPT_DIR}/xlfoundry-timing.py" mutate \
    "$@" \
    --root "$ROOT" \
    --system-version-file "$SYSTEM_VERSION_FILE"
