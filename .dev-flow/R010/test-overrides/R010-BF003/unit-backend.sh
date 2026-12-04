#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
[[ $(uname -s) == Darwin ]]
command -v xcodebuild >/dev/null
command -v xcrun >/dev/null
project=flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj
[[ -f "$project/project.pbxproj" ]]
run_dir=$(mktemp -d "${TMPDIR:-/tmp}/r010-registry.XXXXXXXX")
bundle="$run_dir/HubRegistryTests.xcresult"
trap 'rm -rf "$run_dir/DerivedData"' EXIT
echo "platform=$(uname -sm) resultBundle=$bundle"
xcodebuild test -project "$project" -scheme HubRegistryTests -destination "platform=macOS,arch=$(uname -m)" \
  -parallel-testing-enabled NO -derivedDataPath "$run_dir/DerivedData" -resultBundlePath "$bundle"
xcrun xcresulttool get test-results summary --path "$bundle" > "$run_dir/summary.json"
python3 - "$run_dir/summary.json" <<'PY'
import json
import sys
with open(sys.argv[1]) as source:
    summary = json.load(source)
total = summary["totalTestCount"]
print(f"{summary['passedTests']} passed, {summary['failedTests']} failed, {summary['skippedTests']} skipped")
if total < 2 or summary["passedTests"] != total or summary["result"] != "Passed" or summary["skippedTests"] or summary["failedTests"]:
    sys.exit("Incomplete HubRegistryTests run")
PY
