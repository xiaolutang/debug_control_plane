#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
project=flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj
run_dir=$(mktemp -d "${TMPDIR:-/tmp}/r010-macos-plugin.XXXXXXXX")
trap 'rm -rf "$run_dir/DerivedData"' EXIT
bundle="$run_dir/HubPluginTests.xcresult"
xcrun --sdk macosx --show-sdk-version
destination="platform=macOS,arch=$(uname -m)"
echo "xcodebuild test -project $project -scheme HubPluginTests -destination $destination -resultBundlePath $bundle"
xcodebuild test -quiet -project "$project" -scheme HubPluginTests -destination "$destination" \
  -parallel-testing-enabled NO -derivedDataPath "$run_dir/DerivedData" -resultBundlePath "$bundle"
# Compile as an external Swift module, without @testable privileges.
products="$run_dir/DerivedData/Build/Products/Debug"
cat > "$run_dir/Host.swift" <<'SWIFT'
import FlutterMacOS
import HubPluginTests
func beginEngineShutdown(registry: FlutterPluginRegistry) -> DebugControlPlaneFlutterPlugin? {
    let handle = registry.valuePublished(byPlugin: "DebugControlPlaneFlutterPlugin") as? DebugControlPlaneFlutterPlugin
    handle?.beginDetach()
    return handle
}
func didConfirmTermination(handle: DebugControlPlaneFlutterPlugin) {
    handle.confirmExecutionEnvironmentTerminated(engineEpoch: handle.epoch)
}
SWIFT
xcrun --sdk macosx swiftc -typecheck -target "$(uname -m)-apple-macos11" \
  -sdk "$(xcrun --sdk macosx --show-sdk-path)" -F "$products" -I "$products" "$run_dir/Host.swift"
echo "External host typecheck passed"
xcrun xcresulttool get test-results summary --path "$bundle" > "$run_dir/summary.json"
xcrun xcresulttool get test-results tests --path "$bundle" > "$run_dir/tests.json"
python3 - "$run_dir" <<'PY'
import json
import re
import sys
from pathlib import Path
d = Path(sys.argv[1])
summary = json.loads((d / 'summary.json').read_text())
device = summary['devicesAndConfigurations'][0]['device']
print(f"{device['deviceName']} · {device['platform']} {device['osVersion']} · {device['architecture']}")
required = {f"{file.stem}/{name}()" for file in Path('flutter_debug_control_plane/macos/Tests').glob('*.swift')
            for name in re.findall(r'^    func (test\w+)\(', file.read_text(), re.M)}
nodes = json.loads((d / 'tests.json').read_text())['testNodes']
found = set()
while nodes:
    node = nodes.pop()
    if node.get('nodeType') == 'Test Case' and node.get('result') == 'Passed':
        found.add(node['nodeIdentifier'])
    nodes.extend(node.get('children', []))
if ('HubPluginTests/testPublishedHandleKeepsDetachedLeaseUntilConfirmedTermination()' not in required or found != required or summary['passedTests'] != len(required)
        or summary['totalTestCount'] != len(required) or summary['result'] != 'Passed'
        or summary['failedTests'] or summary['skippedTests']):
    sys.exit(f"Incomplete or failing suite: required={sorted(required)} passed={sorted(found)} summary={summary}")
print('\n'.join(sorted(found)))
print(f"{len(found)} passed, 0 failed, 0 skipped")
PY
