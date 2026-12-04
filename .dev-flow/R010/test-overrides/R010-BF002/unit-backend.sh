#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
if [[ ${1:-} == --peer ]]; then
  exec "${R010_PYTHON:-python/.venv/bin/python}" -u - "$2" "$3" <<'PY'
import asyncio
import json
import sys
from pathlib import Path

from debug_control_plane.hub.registry import InstanceRegistry
from debug_control_plane.hub.server import HubServer

directory = Path(sys.argv[1])
version = int(sys.argv[2])

def record(name, **values):
    print(name, json.dumps(values), flush=True)
    path = directory / name
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(values))
    temporary.replace(path)

class RecordingRegistry(InstanceRegistry):
    def attach(self, instance_id, identity, connection, **kwargs):
        generation = super().attach(instance_id, identity, connection, **kwargs)
        record(f"hello-{generation}", instanceId=instance_id, generation=generation,
               deviceId=identity[0], appId=identity[1])
        return generation

    def resolve(self, instance_id, generation, connection, request_id, value):
        accepted = super().resolve(instance_id, generation, connection, request_id, value)
        if accepted:
            record(f"result-{generation}", **value)
        return accepted

    def detach(self, instance_id, generation, connection):
        detached = super().detach(instance_id, generation, connection)
        if detached:
            record(f"closed-{generation}", instanceId=instance_id, generation=generation)
        return detached

async def main():
    registry = RecordingRegistry()
    hub = HubServer(registry=registry, protocol_versions=(version,))
    async with await hub.start("127.0.0.1", 0) as server:
        record("ready", port=server.sockets[0].getsockname()[1])
        while not (directory / "done").exists():
            if (directory / "drop").exists():
                (directory / "drop").unlink()
                entry, = registry.entries.values()
                await entry.connection.close(code=1001, reason="test disconnect")
            if version == 1 and hub._rejections and not (directory / "rejected").exists():
                record("rejected", count=hub._rejections[2][0])
            await asyncio.sleep(0.02)

asyncio.run(main())
PY
fi

run_dir=$(mktemp -d "${TMPDIR:-/tmp}/r010-transport.XXXXXXXX")
trap 'rm -rf "$run_dir/DerivedData" "$run_dir/ModuleCache"' EXIT
bundle="$run_dir/HubTransportTests.xcresult"
destination="platform=macOS,arch=$(uname -m)"
project=flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj
classes=flutter_debug_control_plane/darwin/Classes
export TEST_RUNNER_R010_PYTHON="$(command -v python3)"
"$TEST_RUNNER_R010_PYTHON" -c 'from debug_control_plane.hub.server import HubServer'
for deployment in iphoneos:arm64-apple-ios13.0 macosx:x86_64-apple-macosx10.15; do
  sdk=${deployment%:*}
  target=${deployment#*:}
  sdk_path=$(xcrun --sdk "$sdk" --show-sdk-path)
  echo "swiftc -emit-object sdk=$sdk_path target=$target"
  xcrun --sdk "$sdk" swiftc -emit-object -whole-module-optimization -sdk "$sdk_path" -target "$target" \
    -module-cache-path "$run_dir/ModuleCache" "$classes/HubProtocol.swift" "$classes/HubTransport.swift" \
    -o "$run_dir/$sdk.o"
  echo "sdk=$sdk_path target=$target exit=0" >> "$run_dir/deployments"
done
echo "xcodebuild test -project $project -scheme HubTransportTests -destination $destination -resultBundlePath $bundle"
xcodebuild test -project "$project" -scheme HubTransportTests -destination "$destination" \
  -parallel-testing-enabled NO -derivedDataPath "$run_dir/DerivedData" -resultBundlePath "$bundle"
cat "$run_dir/deployments"
echo "xcodebuild exit=0 scheme=HubTransportTests destination=$destination resultBundle=$bundle"
xcrun xcresulttool get test-results summary --path "$bundle" > "$run_dir/summary.json"
python3 - "$run_dir/summary.json" <<'PY'
import json
import sys

summary = json.load(open(sys.argv[1]))
print(f"total={summary['totalTestCount']} passed={summary['passedTests']} failed={summary['failedTests']} skipped={summary['skippedTests']}")
if (summary["result"] != "Passed" or summary["totalTestCount"] <= 0
        or summary["passedTests"] != summary["totalTestCount"] or summary["skippedTests"] or summary["failedTests"]):
    sys.exit("Incomplete transport test run")
print(f"{summary['passedTests']} passed, {summary['failedTests']} failed")
PY
