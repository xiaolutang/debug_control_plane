#!/usr/bin/env bash
# R008-BF021 unit.flutter override: one log, ordered —
#   1. dart full suite (isolated workspace, machine events)
#   2. plugin full suite + local-Dart-core rootUri verification
#   3. example full suite + rootUri verification
#   4. Kotlin compensation (contract C3): ChannelProtocolAlignmentTest single
#      class via gradle in the same isolated workspace (embedding-jar
#      discovery per BF012/BF015), BUILD SUCCESSFUL + 0 failed asserted
#   5. three-package lock/override sha256 snapshot before/after + workspace
#      removal verification
#   6. machine event inventory with required-case name checks
set -euo pipefail
cd "$(dirname "$0")/../../../.."
root=$(pwd -P)
scratch=$(mktemp -d "${TMPDIR:-/tmp}/bf021-flutter.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT

source_files() {
    for pkg in dart flutter_debug_control_plane flutter_debug_control_plane/example; do
        for name in pubspec.lock pubspec_overrides.yaml; do
            if [[ -e $pkg/$name ]]; then
                shasum -a 256 "$pkg/$name"
            else
                echo "absent  $pkg/$name"
            fi
        done
    done
}
source_files > "$scratch/before"

# --- Flutter SDK discovery for the embedding jar (FLUTTER_ROOT or fvm) ----
sdk=$(python3 - <<'PY'
import json, os, subprocess, sys
root = os.getenv("FLUTTER_ROOT")
if not root:
    try:
        info = json.loads(subprocess.run(
            ["fvm", "flutter", "--version", "--machine"],
            capture_output=True, text=True, timeout=120).stdout)
        root = info.get("flutterRoot")
    except Exception:
        root = None
if not root or not os.path.isfile(os.path.join(root, "bin", "cache", "engine.stamp")):
    sys.exit("FLUTTER_ROOT not set and fvm flutter discovery failed")
print(root)
PY
)
embedding=$(FLUTTER_ROOT="$sdk" python3 - <<'PY'
import hashlib, os, re, shutil, sys, zipfile
from pathlib import Path
root = os.getenv("FLUTTER_ROOT")
if not root:
    flutter = shutil.which("flutter")
    root = Path(flutter).resolve().parents[1]
sdk = Path(root).resolve()
revision = (sdk / "bin/cache/engine.stamp").read_text().strip()
if not re.fullmatch(r"[0-9a-f]{40}", revision):
    sys.exit("Invalid Flutter SDK engine.stamp")
version = "1.0.0-" + revision
gradle = Path(os.getenv("GRADLE_USER_HOME", Path.home() / ".gradle"))
module = gradle / "caches/modules-2/files-2.1/io.flutter/flutter_embedding_debug" / version
candidates = [sdk / "bin/cache/artifacts/engine/android-arm/flutter.jar"]
for jar in sorted(module.glob("*/flutter_embedding_debug-" + version + ".jar")):
    if hashlib.sha1(jar.read_bytes()).hexdigest() == jar.parent.name:
        candidates.append(jar)
required = {"io/flutter/embedding/engine/plugins/FlutterPlugin.class",
            "io/flutter/plugin/common/MethodChannel.class"}
override = os.getenv("FLUTTER_DEBUG_JAR")
for jar in candidates:
    if not jar.is_file():
        continue
    with zipfile.ZipFile(jar) as archive:
        if not required.issubset(archive.namelist()):
            continue
    selected = Path(override).resolve() if override else jar
    if selected != jar and selected.read_bytes() != jar.read_bytes():
        continue
    print(f"Flutter SDK {sdk}, engine {revision}, debug source {jar}", file=sys.stderr)
    print(selected)
    break
else:
    sys.exit(f"No verified Flutter debug embedding for SDK {sdk}, engine {revision}")
PY
)

# Shared machine-event runner: verifies package_config resolves the local
# Dart core (and for the example, the local plugin), runs the full suite via
# `fvm flutter test --machine`, fails on any non-success and checks required
# case names; records the workspace root for the removal check.
cat > "$scratch/run_suite.py" <<'PY'
import json
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse
from collections import Counter
import subprocess
import sys

source, scratch = map(Path, sys.argv[1:3])
required = set()
for pair in sys.argv[3:]:
    suite, fragment = pair.split("::", 1)
    required.add((suite, fragment))
project = Path.cwd()
if source in project.parents:
    sys.exit(f"Unexpected in-source workspace {project}")
# Workspace layout: <ws>/dart, <ws>/flutter_debug_control_plane[.../example].
# From dart or the plugin package the sibling core is project.parent/dart;
# from the example it is project.parents[1]/dart.
workspace_core = (project.parents[1] if project.name == "example"
                  else project.parent) / "dart"
config = project / ".dart_tool/package_config.json"
packages = {p["name"]: p["rootUri"] for p in json.loads(config.read_text())["packages"]}
core = packages.get("debug_control_plane")
if not core:
    sys.exit("debug_control_plane missing from package_config")
uri = urlparse(urljoin(config.as_uri(), core))
resolved = Path(unquote(uri.path)).resolve(strict=True)
if uri.scheme != "file" or resolved != workspace_core.resolve(strict=True):
    sys.exit(f"Unexpected core rootUri {uri} for workspace {project}")
print(f"{config}: debug_control_plane rootUri={core} -> {resolved}", flush=True)
if "flutter_debug_control_plane" in packages:
    plugin_uri = urlparse(urljoin(config.as_uri(), packages["flutter_debug_control_plane"]))
    plugin_resolved = Path(unquote(plugin_uri.path)).resolve(strict=True)
    # Inside the plugin package itself the entry is a self-reference; from
    # the example it must resolve to the sibling plugin directory.
    expected = (project if project.name == "flutter_debug_control_plane"
                else project.parent).resolve(strict=True)
    if plugin_uri.scheme != "file" or plugin_resolved != expected:
        sys.exit(f"Unexpected plugin rootUri {plugin_uri} for workspace {project}")
    print(f"{config}: flutter_debug_control_plane -> {plugin_resolved}", flush=True)
(scratch / "workspace").write_text(
    str(project.parents[1] if project.name == "example" else project.parent))

targets = sorted(Path("test").glob("*_test.dart"))
command = ["fvm", "flutter", "test", "--no-pub", "--machine"]
print(" ".join(command), flush=True)
events = subprocess.run(command, stdout=subprocess.PIPE, text=True)
if events.returncode:
    print(events.stdout, file=sys.stderr)
    sys.exit(events.returncode)
suites, tests, counts, names = {}, {}, Counter(), set()
completed = False
for line in events.stdout.splitlines():
    if not line.startswith("{"):
        continue
    event = json.loads(line)
    kind = event["type"]
    if kind == "suite":
        suites[event["suite"]["id"]] = Path(event["suite"]["path"]).name
    elif kind == "testStart":
        tests[event["test"]["id"]] = event["test"]
    elif kind == "testDone" and not event["hidden"] and not event["skipped"]:
        if event["result"] != "success":
            sys.exit(f"Failed test: {event}")
        test = tests[event["testID"]]
        suite = suites[test["suiteID"]]
        counts[suite] += 1
        names.add((suite, test["name"]))
        print(f"PASS {suite}: {test['name']}")
    elif kind == "done":
        completed = event["success"]
if not completed or any(not counts[t.name] for t in targets):
    sys.exit(f"Missing successful suite: {counts}")
missing = {
    (suite, fragment)
    for suite, fragment in required
    if not any(s == suite and fragment in n for s, n in names)
}
if missing:
    sys.exit(f"Missing passing BF021 cases: {sorted(missing)}")
print(f"{sum(counts.values())} passed, 0 failed (Flutter test events)")
PY

echo "== [1/4] ci/r008-local-flutter-test.sh dart: isolated full Dart suite =="
ci/r008-local-flutter-test.sh dart --exec python3 "$scratch/run_suite.py" "$root" "$scratch" \
    'control_plane_test.dart::auth endpoints are 404 not_found without an auth manager' \
    'control_plane_test.dart::hello never carries authorization fields' \
    'control_plane_test.dart::bare plane keeps hello state and capability behavior' \
    'http_sse_transport_test.dart::connects without a token and keeps the first frame' \
    'golden_fixture_test.dart::single-capability projection matches golden' \
    2>&1 | tee "$scratch/step-dart.log"

echo "== [2/4] ci/r008-local-flutter-test.sh plugin: isolated full plugin suite =="
ci/r008-local-flutter-test.sh plugin --exec python3 "$scratch/run_suite.py" "$root" "$scratch" \
    'native_control_plane_bridge_test.dart::default start() channel args are the closed no-authorization set' \
    'channel_protocol_alignment_test.dart::forward methods (Dart -> native) aligned' \
    'channel_protocol_alignment_test.dart::reverse invokes (native -> Dart) aligned' \
    'channel_protocol_hub_test.dart::hub method and field literals match the wire contract' \
    2>&1 | tee "$scratch/step-plugin.log"

echo "== [3/4+4/4] example suite + Kotlin ChannelProtocolAlignmentTest compensation =="
cat > "$scratch/example_and_gradle.py" <<'PY'
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

run_suite = Path(sys.argv[1])
root, scratch, embedding = map(Path, sys.argv[2:5])
required = [
    "acceptance_plane_test.dart::legacy HTTP serves no auth surface without a token",
    "acceptance_plane_test.dart::starts Dart ControlPlane and registers fixed capabilities",
    "acceptance_app_test.dart::no authorization controls or dialog anchors exist",
    "android_native_plane_test.dart::starts plane and registers 4 capabilities",
]
proc = subprocess.run(
    [sys.executable, str(run_suite), str(root), str(scratch), *required]
)
if proc.returncode:
    sys.exit(proc.returncode)

# Kotlin compensation (contract C3): run the standalone Android plugin JVM
# suite's ChannelProtocolAlignmentTest single class inside THIS isolated
# workspace. The test reads ../lib/src/channel_protocol.dart relatively, so
# it exercises the migrated Dart source, not the checkout.
plugin_android = (Path.cwd().parent / "android").resolve()
# workspace layout: <ws>/flutter_debug_control_plane/example is the CWD, so
# the rsynced kotlin wrapper lives at <ws>/kotlin/gradlew.
gradlew = (Path.cwd().parents[1] / "kotlin" / "gradlew").resolve()
env = {**os.environ, "ANDROID_HOME": os.environ.get(
    "ANDROID_HOME", str(Path.home() / "Library/Android/sdk"))}
command = [
    str(gradlew), "--console=plain", "testDebugUnitTest",
    "--tests", "com.pantas.debug.controlplane.flutter.ChannelProtocolAlignmentTest",
    f"-PflutterDebugJar={embedding}",
]
print(f"(cd {plugin_android} && {' '.join(command)})", flush=True)
gradle = subprocess.run(command, cwd=plugin_android, env=env,
                        stdout=subprocess.PIPE, text=True)
print(gradle.stdout)
if gradle.returncode:
    print(gradle.stdout, file=sys.stderr)
    sys.exit(gradle.returncode)
for marker in ("BUILD SUCCESSFUL", "> Task :testDebugUnitTest"):
    if marker not in gradle.stdout:
        sys.exit(f"Missing gradle marker: {marker}")

reports = sorted((plugin_android / "build/test-results/testDebugUnitTest").glob(
    "TEST-com.pantas.debug.controlplane.flutter.ChannelProtocolAlignmentTest.xml"))
if len(reports) != 1:
    sys.exit(f"Expected exactly one alignment report, got {reports}")
suite = ET.parse(reports[0]).getroot()
tests = int(suite.attrib["tests"])
failures = int(suite.attrib["failures"]) + int(suite.attrib["errors"])
if tests < 7 or failures:
    sys.exit(f"ChannelProtocolAlignmentTest tests={tests} failures={failures}")
cases = [c.attrib["name"] for c in suite.findall("testcase")]
if "legacy auth policy aligned" not in cases:
    sys.exit(f"Missing migrated case: {cases}")
print(f"PASS Kotlin ChannelProtocolAlignmentTest: {tests} tests, "
      f"{failures} failed (isolated workspace, embedding jar)")
PY
ci/r008-local-flutter-test.sh example --exec python3 "$scratch/example_and_gradle.py" \
    "$scratch/run_suite.py" "$root" "$scratch" "$embedding" \
    2>&1 | tee "$scratch/step-example.log"

test ! -e "$(cat "$scratch/workspace")"
source_files > "$scratch/after"
cmp "$scratch/before" "$scratch/after"
cat "$scratch/after"
echo "PASS temporary workspace removed; source locks and overrides verified against pre-run snapshot"

echo "== R008-BF021 unit.flutter summary (same single log) =="
echo "SUMMARY dart:    $(grep -oE '[0-9]+ passed, 0 failed \(Flutter test events\)' "$scratch/step-dart.log")"
echo "SUMMARY plugin:  $(grep -oE '[0-9]+ passed, 0 failed \(Flutter test events\)' "$scratch/step-plugin.log")"
echo "SUMMARY example: $(grep -oE '[0-9]+ passed, 0 failed \(Flutter test events\)' "$scratch/step-example.log")"
echo "SUMMARY kotlin ChannelProtocolAlignmentTest (gradle compensation, C3): $(grep -oE '7 tests, 0 failed \(isolated workspace, embedding jar\)' "$scratch/step-example.log")"
