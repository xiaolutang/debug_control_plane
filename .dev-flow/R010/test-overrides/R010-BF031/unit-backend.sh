#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
if [[ ${1:-} == --peer ]]; then
  exec "${R010_PYTHON:?}" -u - "$2" <<'PY'
import asyncio
import json
import sys
from pathlib import Path

from debug_control_plane.hub.registry import InstanceRegistry, RegistryError
from debug_control_plane.hub.server import HubServer

directory = Path(sys.argv[1])

def record(name, **values):
    print(name, json.dumps(values), flush=True)
    temporary = directory / (name + ".tmp")
    temporary.write_text(json.dumps(values))
    temporary.replace(directory / name)

async def until(predicate):
    async with asyncio.timeout(10):
        while not predicate():
            await asyncio.sleep(.01)

class RecordingRegistry(InstanceRegistry):
    def sync_event(self, instance_id, generation, connection, revision):
        result = super().sync_event(instance_id, generation, connection, revision)
        record("change", instance=instance_id, generation=generation, revision=revision, result=result)
        return result

async def main():
    registry = RecordingRegistry(timeout=2)
    hub = HubServer(registry=registry, protocol_versions=(2,))
    async with await hub.start("127.0.0.1", 0) as server:
        record("ready", port=server.sockets[0].getsockname()[1])
        await until(lambda: any(e.ready for e in registry.entries.values()))
        instance, = registry.entries
        entry = registry.live(instance)
        generation = entry.generation
        async def request(**fields):
            return await hub.request_fixed(instance, generation, fields)

        snap = await request(type="snapshot")
        record("initial", **snap)
        app, page = snap["capabilities"]
        assert (app["scope"], page["scope"], snap["registryRevision"]) == ("app", "page", 2)
        async def call(method, segments, headers, body):
            return await request(type="request", method=method, segments=segments, headers=headers, body=body)
        response = await call("GET", ["info"], {}, None)
        record("app", **response)
        assert response["status"] == 200 and response["body"] == {"origin": "app"}
        selector = {"X-DCP-Capability-Id": page["id"], "X-DCP-Capability-Scope": "page",
                    "X-DCP-Page-Id": page["pageId"], "X-DCP-Scope-Revision": str(page["scopeRevision"])}
        response = await call("POST", ["edit"], selector, {"value": 17})
        record("page", **response)
        assert response["status"] == 200 and response["body"] == {"value": 17}
        events = await hub.subscribe_fixed(instance, generation, ["change"], session=object(), window=5, max_events=1)
        assert events == [{"type": "change", "value": 23}], events
        record("subscribed-events", events=events)
        await until(lambda: (directory / "change").exists())
        final = await request(type="snapshot")
        assert [c["id"] for c in final["capabilities"]] == ["editor", "editor", "added"]
        assert final["registryRevision"] == 3
        record("updated", **final)

        async def unknown(expected):
            try:
                await call("POST", ["hold"], {}, {"case": expected})
            except RegistryError as error:
                assert error.code == expected and error.outcome_unknown
                record(expected, code=error.code, generation=generation, instance=instance)
            else:
                raise AssertionError("held request unexpectedly succeeded")
        await unknown("request_timeout")
        pending = asyncio.create_task(unknown("connection_lost"))
        await until(lambda: (directory / "holding-lost").exists())
        await entry.connection.close(code=1001, reason="test disconnect")
        await pending
        await until(lambda: registry.entries[instance].ready and registry.entries[instance].generation > generation)
        generation = registry.live(instance).generation
        recovered = await request(type="snapshot")
        assert recovered["capabilities"] == final["capabilities"] and recovered["registryRevision"] == 3
        record("recovered", **recovered)
        await until(lambda: (directory / "finish").exists())
        result = await request(type="snapshot")
        assert result["registryRevision"] == 3
        record("done", **result)

asyncio.run(main())
PY
fi

run_dir=$(mktemp -d "${TMPDIR:-/tmp}/r010-dispatch.XXXXXXXX")
trap 'rm -rf "$run_dir/DerivedData"' EXIT
export TEST_RUNNER_R010_RUN_DIR="$run_dir"
export TEST_RUNNER_R010_PYTHON="$(command -v python3)"
"$TEST_RUNNER_R010_PYTHON" -c 'from debug_control_plane.hub.server import HubServer'
project=flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj
bundle="$run_dir/HubDispatcherTests.xcresult"
echo "resultBundle=$bundle smoke=$run_dir/peer.log"
xcodebuild test -project "$project" -scheme HubDispatcherTests -destination "platform=macOS,arch=$(uname -m)" \
  -parallel-testing-enabled NO -derivedDataPath "$run_dir/DerivedData" -resultBundlePath "$bundle"
cat "$run_dir/peer.log"
xcrun xcresulttool get test-results summary --path "$bundle" > "$run_dir/summary.json"
xcrun xcresulttool get test-results tests --path "$bundle" > "$run_dir/tests.json"
python3 - "$run_dir" <<'PY'
import json
import re
import sys
from pathlib import Path

directory = Path(sys.argv[1])
summary = json.loads((directory / "summary.json").read_text())
tests = (directory / "tests.json").read_text()
source = Path("flutter_debug_control_plane/darwin/Tests/HubDispatcherTests.swift").read_text()
required = re.findall(r"func (test\w+)\(\)", source)
assert required and all(name + "()" in tests for name in required)
assert summary["result"] == "Passed" and summary["passedTests"] == len(required) == summary["totalTestCount"]
assert not summary["skippedTests"] and not summary["failedTests"]
print("XCTest:", ", ".join(required))
print(f"{len(required)} passed, 0 failed, 0 skipped")
PY
