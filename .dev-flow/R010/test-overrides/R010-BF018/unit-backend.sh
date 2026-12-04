#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
exec bash tools/r010/setup-darwin-tests.sh --smoke
