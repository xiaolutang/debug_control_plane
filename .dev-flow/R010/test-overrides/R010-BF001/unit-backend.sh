#!/usr/bin/env bash
set -euo pipefail
command -v fvm >/dev/null || { echo "Flutter Version Management (fvm) is required" >&2; exit 1; }
target=test/native_hub_bridge_test.dart
output=$(mktemp)
trap 'rm -f "$output"' EXIT
echo "cd flutter_debug_control_plane && fvm flutter test --no-pub $target --reporter expanded (isolated sibling Dart dependency)"
bash ci/r008-local-flutter-test.sh plugin "$target" --reporter expanded | tee "$output"
count=$(sed -nE 's/^.* \+([0-9]+): All tests passed!$/\1/p' "$output" | tail -1)
[[ ${count:-0} -gt 0 ]] || { echo "Missing positive Flutter test count" >&2; exit 1; }
echo "$target: $count passed, 0 failed, 0 errors"
