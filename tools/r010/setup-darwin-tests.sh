#!/usr/bin/env bash
set -euo pipefail

[[ $# == 1 && $1 == --smoke ]] || { echo "Usage: $0 --smoke" >&2; exit 2; }
root=$(cd "$(dirname "$0")/../.." && pwd)
plugin=$root/flutter_debug_control_plane
flutter=${FLUTTER_ROOT:-$(bash "$plugin/tool/fvm_root.sh")}
engine=$flutter/bin/cache/artifacts/engine
for framework in ios/Flutter.xcframework darwin-x64/FlutterMacOS.xcframework; do
  [[ -f "$engine/$framework/Info.plist" ]] || { echo "Missing Flutter framework: $engine/$framework" >&2; exit 1; }
done

run_dir=$(mktemp -d "${TMPDIR:-/tmp}/r010-darwin-tests.XXXXXXXX")
# Keep the four result bundles and logs, and release this run's build products.
trap 'rm -rf -- "$run_dir/DerivedData"' EXIT
echo "Results: $run_dir"
xcodebuild -version
for sdk in iphoneos iphonesimulator macosx; do
  echo "$sdk SDK: $(xcrun --sdk "$sdk" --show-sdk-version)"
  xcrun --sdk "$sdk" --show-sdk-path
done
python3 -c 'import json, sys; print("Flutter", json.load(open(sys.argv[1]))["frameworkVersion"], sys.argv[2])' \
  "$flutter/bin/cache/flutter.version.json" "$engine"

# Select from available iOS runtimes, preferring an already booted device.
simulator=$(xcrun simctl list devices available --json | python3 -c '
import json, sys
devices = [d for runtime, group in json.load(sys.stdin)["devices"].items()
           if runtime.startswith("com.apple.CoreSimulator.SimRuntime.iOS-")
           for d in group if d["isAvailable"]]
if not devices:
    sys.exit("No available iOS simulator")
print(min(devices, key=lambda d: d["state"] != "Booted")["udid"])
')
total=0
run_suite() {
  local platform=$1 project=$2 scheme=$3 destination=$4 smoke=$5
  local bundle="$run_dir/$platform-$scheme.xcresult" count
  echo "xcodebuild test -project $plugin/$platform/Tests/$project.xcodeproj -scheme $scheme -destination $destination -resultBundlePath $bundle"
  local build_log="$run_dir/$platform-$scheme.log"
  xcodebuild -quiet test -project "$plugin/$platform/Tests/$project.xcodeproj" -scheme "$scheme" \
    -destination "$destination" -parallel-testing-enabled NO -derivedDataPath "$run_dir/DerivedData" \
    -resultBundlePath "$bundle" "FLUTTER_ENGINE_DIR=$engine" > "$build_log" 2>&1 || {
      cat "$build_log" >&2
      return 1
    }
  xcrun xcresulttool get test-results summary --path "$bundle" > "$run_dir/summary.json"
  xcrun xcresulttool get test-results tests --path "$bundle" > "$run_dir/tests.json"
  count=$(python3 - "$run_dir" "$bundle" "$smoke" <<'PY'
import json
import sys
from pathlib import Path

directory, bundle, smoke = sys.argv[1:]
summary = json.loads((Path(directory) / "summary.json").read_text())
tests = json.loads((Path(directory) / "tests.json").read_text())
passed, skipped, failed = (summary[key] for key in ("passedTests", "skippedTests", "failedTests"))
print(f"{bundle}: {summary['result']}, passed={passed} skipped={skipped} failed={failed}", file=sys.stderr)
if summary["result"] != "Passed" or not passed or passed != summary["totalTestCount"] or skipped or failed:
    sys.exit("Incomplete or failing XCTest suite")
nodes = list(tests["testNodes"])
while nodes:
    node = nodes.pop()
    if node.get("nodeIdentifier") == f"SmokeTests/{smoke}()" and node.get("result") == "Passed":
        break
    nodes.extend(node.get("children", []))
else:
    sys.exit(f"Expected smoke did not pass: {smoke}")
print(passed)
PY
)
  total=$((total + count))
}

mac="platform=macOS,arch=$(uname -m)"
run_suite darwin HubTests HubTransportTests "$mac" testTransportConstruction
run_suite darwin HubTests HubRegistryTests "$mac" testRegistryConstruction
run_suite ios HubPluginTests HubPluginTests "platform=iOS Simulator,id=$simulator" testPluginRegistrationEntryPoint
run_suite macos HubPluginTests HubPluginTests "$mac" testPluginRegistrationEntryPoint
echo "$total passed"
