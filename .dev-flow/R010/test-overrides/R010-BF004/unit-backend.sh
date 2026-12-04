#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
project=flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj
run_dir=$(mktemp -d "${TMPDIR:-/tmp}/r010-ios-plugin.XXXXXXXX")
trap 'rm -rf "$run_dir/DerivedData"' EXIT
bundle="$run_dir/HubPluginTests.xcresult"
xcrun --sdk iphonesimulator --show-sdk-version
xcrun simctl list devices available -j > "$run_dir/devices.json"
device=$(python3 - "$run_dir/devices.json" <<'PY'
import json
import sys
devices = [d for runtime, group in json.load(open(sys.argv[1]))["devices"].items()
           if ".iOS-" in runtime for d in group if d["isAvailable"] and "iPhone" in d["name"]]
if not devices:
    sys.exit("Missing available iPhone Simulator")
print(sorted(devices, key=lambda d: d["state"] != "Booted")[0]["udid"])
PY
)
destination="platform=iOS Simulator,id=$device"
echo "xcodebuild test -project $project -scheme HubPluginTests -destination $destination -resultBundlePath $bundle"
xcodebuild test -quiet -project "$project" -scheme HubPluginTests -destination "$destination" \
  -parallel-testing-enabled NO -derivedDataPath "$run_dir/DerivedData" -resultBundlePath "$bundle"
# Compile as an external Swift module, without @testable privileges.
products="$run_dir/DerivedData/Build/Products/Debug-iphonesimulator"
cat > "$run_dir/Host.swift" <<'SWIFT'
import HubPluginTests
func confirmAfterIsolateTermination(_ plugin: DebugControlPlaneFlutterPlugin) {
    plugin.confirmExecutionEnvironmentTerminated(engineEpoch: plugin.epoch)
}
SWIFT
xcrun --sdk iphonesimulator swiftc -typecheck -target "$(uname -m)-apple-ios13.0-simulator" \
  -sdk "$(xcrun --sdk iphonesimulator --show-sdk-path)" -F "$products" -I "$products" "$run_dir/Host.swift"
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
required = {f"{file.stem}/{name}()" for file in Path('flutter_debug_control_plane/ios/Tests').glob('*.swift')
            for name in re.findall(r'^    func (test\w+)\(', file.read_text(), re.M)}
nodes = json.loads((d / 'tests.json').read_text())['testNodes']
found = set()
while nodes:
    node = nodes.pop()
    if node.get('nodeType') == 'Test Case' and node.get('result') == 'Passed':
        found.add(node['nodeIdentifier'])
    nodes.extend(node.get('children', []))
if (not required or found != required or summary['passedTests'] != len(required)
        or summary['totalTestCount'] != len(required) or summary['result'] != 'Passed'
        or summary['failedTests'] or summary['skippedTests']):
    sys.exit(f"Incomplete or failing suite: required={sorted(required)} passed={sorted(found)} summary={summary}")
print('\n'.join(sorted(found)))
print(f"{len(found)} passed, 0 failed, 0 skipped")
PY
