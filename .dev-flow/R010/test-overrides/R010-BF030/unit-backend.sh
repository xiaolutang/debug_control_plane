#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
run_dir=$(mktemp -d "${TMPDIR:-/tmp}/r010-codec.XXXXXXXX")
trap 'rm -rf "$run_dir/DerivedData"' EXIT
bundle="$run_dir/HubProtocolTests.xcresult"
destination="platform=macOS,arch=$(uname -m)"
project=flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj
echo "xcodebuild test -project $project -scheme HubProtocolTests -destination $destination -resultBundlePath $bundle"
xcodebuild -quiet test -project "$project" -scheme HubProtocolTests -destination "$destination" \
  -parallel-testing-enabled NO -derivedDataPath "$run_dir/DerivedData" -resultBundlePath "$bundle"
xcrun xcresulttool get test-results summary --path "$bundle" > "$run_dir/summary.json"
xcrun xcresulttool get test-results tests --path "$bundle" > "$run_dir/tests.json"
python3 - "$run_dir" <<'PY'
import json
import sys
from pathlib import Path

directory = Path(sys.argv[1])
summary = json.loads((directory / "summary.json").read_text())
print(f"{directory}/HubProtocolTests.xcresult: {summary['result']}, total={summary['totalTestCount']}, "
      f"passed={summary['passedTests']}, failed={summary['failedTests']}, skipped={summary['skippedTests']}")
if (summary["result"] != "Passed" or summary["passedTests"] != summary["totalTestCount"]
        or summary["failedTests"] or summary["skippedTests"]):
    sys.exit("Incomplete or failing codec suite")
required = {"testSharedFixtures", "testHandshake", "testStrictFieldsAndNestedValues",
            "testStrictWireSyntaxAndVersionPriority", "testRevisionAndGenerationLimits", "testUTF8ByteLimit",
            "testUnicodeKeysAndScalarTypes", "testWireNumberGrammarAndPrecision"}
nodes = json.loads((directory / "tests.json").read_text())["testNodes"]
while nodes:
    node = nodes.pop()
    if node.get("result") == "Passed":
        for case in tuple(required):
            if node.get("nodeIdentifier") == f"HubProtocolTests/{case}()":
                required.remove(case)
    nodes.extend(node.get("children", []))
if required:
    sys.exit(f"Missing passing codec cases: {sorted(required)}")
print(f"{summary['passedTests']} passed")
PY
