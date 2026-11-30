#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/../../../.." && pwd -P)
helper=$root/ci/r008-local-flutter-test.sh
scratch=$(mktemp -d "${TMPDIR:-/tmp}/bf027-check.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
fixture=$scratch/source
plugin=flutter_debug_control_plane
mkdir -p "$fixture"/{ci,dart,kotlin,fixtures,python} "$fixture/$plugin/example" "$scratch/bin" "$scratch/runs"
cp "$helper" "$fixture/ci/"
fixture_helper=$fixture/ci/r008-local-flutter-test.sh
for package in dart "$plugin" "$plugin/example"; do
    echo "custom lock $package" > "$fixture/$package/pubspec.lock"
    echo "custom override $package" > "$fixture/$package/pubspec_overrides.yaml"
done
mkdir -p "$fixture"/{dart/.dart_tool,kotlin/.gradle,python/.venv} "$fixture/$plugin/build"
echo 'untracked source edit' > "$fixture/dart/edited"
cat > "$scratch/bin/fvm" <<'STUB'
#!/usr/bin/env bash
set -eu
[[ $1 == flutter ]]
if [[ $2 == pub ]]; then
    echo "new lock" > pubspec.lock
    exit 0
fi
[[ "$*" == "flutter test --no-pub integration_test/probe.dart -d test-serial" ]]
[[ $PWD == */flutter_debug_control_plane/example ]]
[[ $(cat ../../dart/edited) == 'untracked source edit' ]]
for cache in ../../dart/.dart_tool ../../kotlin/.gradle ../../python/.venv ../build; do
    [[ ! -e $cache ]]
done
[[ $(cat ../pubspec_overrides.yaml) == *'path: ../dart'* ]]
echo "$PWD" > "$PROBE_PATH"
if [[ -n ${INTERRUPT_PROBE:-} ]]; then
    trap '' TERM
    sleep 90 &
    descendant=$!
    [[ $INTERRUPT_PROBE != leader-exits ]] || trap - TERM
    echo "$$ $descendant" > "$PROBE_PATH.pids"
    wait "$descendant"
fi
exit "${PROBE_EXIT:-0}"
STUB
chmod +x "$scratch/bin/fvm"
run_fixture() {
    PATH="$scratch/bin:$PATH" TMPDIR="$scratch/runs" PROBE_PATH="$scratch/cwd" \
        "$fixture_helper" integration test-serial integration_test/probe.dart
}

run_fixture
test ! -e "$(cat "$scratch/cwd")"
for package in dart "$plugin" "$plugin/example"; do
    printf 'custom lock %s\n' "$package" | cmp - "$fixture/$package/pubspec.lock"
    printf 'custom override %s\n' "$package" | cmp - "$fixture/$package/pubspec_overrides.yaml"
    rm -- "$fixture/$package/pubspec_overrides.yaml" "$fixture/$package/pubspec.lock"
done
echo "PASS existing overrides and locks byte-identical in all three source packages"
echo "PASS integration_test target and serial dispatched from temporary example; live edit copied, caches absent"

status=0
PROBE_EXIT=37 run_fixture || status=$?
[[ $status == 37 && ! -e $(cat "$scratch/cwd") ]]
for package in dart "$plugin" "$plugin/example"; do
    [[ ! -e "$fixture/$package/pubspec_overrides.yaml" && ! -e "$fixture/$package/pubspec.lock" ]]
done
echo "PASS absent source overrides and locks remain absent after child failure"
# Observe both the command and its descendant. Bound the fixture itself so a
# regression cannot leave probes running or block the rest of the harness.
PATH="$scratch/bin:$PATH" TMPDIR="$scratch/runs" PROBE_PATH="$scratch/cwd" \
python3 - "$fixture_helper" <<'PYSIGNAL'
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

cwd = Path(os.environ["PROBE_PATH"])
ready = cwd.with_suffix(".pids")
for mode in ("leader-exits", "leader-ignores"):
    ready.unlink(missing_ok=True)
    helper = subprocess.Popen(
        [sys.argv[1], "integration", "test-serial", "integration_test/probe.dart"],
        env={**os.environ, "INTERRUPT_PROBE": mode},
    )
    pids = []
    try:
        deadline = time.monotonic() + 8
        while not ready.exists() or not ready.stat().st_size:
            if helper.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError(f"{mode}: probe did not start")
            time.sleep(0.05)
        pids = [int(pid) for pid in ready.read_text().split()]
        assert len(pids) == 2 and all(os.getpgid(pid) == pids[0] for pid in pids)
        helper.terminate()
        assert helper.wait(timeout=8) == 143
        for pid in pids:
            status = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)],
                                    capture_output=True, text=True).stdout.strip()
            assert not status or status.startswith("Z"), (mode, pid, status)
        assert not Path(cwd.read_text().strip()).exists()
        print(f"PASS {mode}: TERM exit 143, leader {pids[0]} and descendant {pids[1]} stopped; workspace removed")
    finally:
        for pid in pids:
            try:
                if os.getpgid(pid) == pids[0]:
                    os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if helper.poll() is None:
            helper.kill()
            helper.wait()
PYSIGNAL
[[ -z $(ls -A "$scratch/runs") ]]
echo "PASS child exit 37; no temporary workspaces remain"

cat > "$scratch/check-packages.py" <<'PY'
import json
from pathlib import Path
import sys
from urllib.parse import urljoin, urlparse, unquote

project = Path.cwd()
root = Path(sys.argv[1]).resolve()
assert root not in project.parents
config = project / ".dart_tool/package_config.json"
packages = {p["name"]: p["rootUri"] for p in json.loads(config.read_text())["packages"]}
for name, relative in zip(("debug_control_plane", "flutter_debug_control_plane"), sys.argv[2:]):
    resolved = urlparse(urljoin(config.as_uri(), packages[name]))
    assert resolved.scheme == "file"
    path = Path(unquote(resolved.path)).resolve(strict=True)
    assert path == (project / relative).resolve(strict=True), (path, relative)
    print(f"PASS {project.name} package_config {name} -> {path}")
PY
check_resolution() {
    if "$helper" "$@" > "$scratch/resolution.log" 2>&1; then
        grep -E '^(PASS |com.github.xiaolutang:debug_control_plane:)' "$scratch/resolution.log"
    else
        cat "$scratch/resolution.log" >&2
        return 1
    fi
}
check_resolution plugin --exec python3 "$scratch/check-packages.py" "$root" ../dart .
check_resolution example --exec bash -eu -o pipefail -c '
    python3 "$1" "$2" ../../dart ..
    cd android
    test "$(cd ../../../kotlin && pwd -P)" = "$(cd ../../.. && pwd -P)/kotlin"
    ./gradlew --console=plain :flutter_debug_control_plane:dependencyInsight \
        --configuration debugRuntimeClasspath --dependency com.github.xiaolutang:debug_control_plane > "$3"
    grep -E "com.github.xiaolutang:debug_control_plane:[^ ]+ -> project :[^ ]*kotlin" "$3"
' _ "$scratch/check-packages.py" "$root" "$scratch/insight"
echo "PASS Android example dependencyInsight selected included local Kotlin project"

if ! "$helper" dart --machine > "$scratch/dart.log" 2>&1; then
    tail -80 "$scratch/dart.log"
    exit 1
fi
python3 - "$scratch/dart.log" <<'PYTEST'
import json
import sys

tests = {}
suites = {}
passed = 0
golden = 0
python_drift = completed = False
with open(sys.argv[1]) as stream:
    for line in stream:
        if not line.startswith("{"):
            continue
        event = json.loads(line)
        kind = event.get("type")
        if kind == "suite":
            suite = event["suite"]
            suites[suite["id"]] = suite["path"]
        elif kind == "testStart":
            test = event["test"]
            tests[test["id"]] = test
        elif kind == "testDone" and not event["hidden"] and not event["skipped"]:
            assert event["result"] == "success", event
            passed += 1
            test = tests[event["testID"]]
            if suites[test["suiteID"]].endswith("/golden_fixture_test.dart"):
                golden += 1
                if "constants match the python source text" in test["name"]:
                    python_drift = True
        elif kind == "done":
            completed = event["success"]
assert completed and golden > 0 and python_drift, (completed, golden, python_drift)
print(f"PASS isolated full Dart suite; {golden} golden fixture tests include Python source drift check")
print(f"{passed} passed, 0 failed (Flutter test events)")
PYTEST
