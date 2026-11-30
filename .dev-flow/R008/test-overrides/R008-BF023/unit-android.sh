#!/usr/bin/env bash
set -euo pipefail

# The formal runner reads this invocation's suite counts. Force only the test task.
cd "$(dirname "$0")/../../../.."
exec ./gradlew build :kotlin:test --rerun
