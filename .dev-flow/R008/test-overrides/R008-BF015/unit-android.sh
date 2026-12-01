#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
plugin=flutter_debug_control_plane/android
scratch=$(mktemp -d "${TMPDIR:-/tmp}/bf015.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT

embedding=$(python3 - <<'PY'
import hashlib, os, re, shutil, sys, zipfile
from pathlib import Path

root = os.getenv("FLUTTER_ROOT")
if not root:
    flutter = shutil.which("flutter")
    if not flutter:
        sys.exit("FLUTTER_ROOT or a Flutter SDK executable is required")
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
required = {"io/flutter/embedding/engine/plugins/FlutterPlugin.class", "io/flutter/plugin/common/MethodChannel.class"}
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
export BF015_JUNIT="$scratch/junit"
cat > "$scratch/reports.gradle" <<'GRADLE'
gradle.taskGraph.whenReady { graph ->
    if (gradle.parent != null) return
    def standalone = System.getenv('BF015_SUITE') == 'plugin'
    def path = standalone ? ':testDebugUnitTest' : ':kotlin:test'
    def test = graph.allTasks.find { it.path == path && it instanceof Test }
    assert test != null
    def destination = new File(System.getenv('BF015_JUNIT'), System.getenv('BF015_SUITE'))
    test.reports.junitXml.outputLocation.set(destination)
    test.afterSuite { suite, result ->
        if (!suite.parent) new File(destination.parentFile, destination.name + '.count').text = result.testCount.toString()
    }
    if (standalone) {
        assert gradle.includedBuilds.any { it.projectDir.canonicalFile == new File(rootProject.projectDir, '../../kotlin').canonicalFile }
        test.doFirst {
            def components = rootProject.configurations.debugUnitTestRuntimeClasspath.incoming.resolutionResult.allComponents
            assert components.any { it.id instanceof ProjectComponentIdentifier && it.id.build.buildPath == ':kotlin' }
            println 'Resolved Kotlin core from the local :kotlin composite'
        }
    }
}
GRADLE
run_suite() {
    export BF015_SUITE=$1
    shift
    echo "./gradlew $*"
    if ! ./gradlew --console=plain --rerun-tasks --no-build-cache -I "$scratch/reports.gradle" "$@" > "$scratch/gradle.log" 2>&1; then
        tail -65 "$scratch/gradle.log"
        exit 1
    fi
    grep -E '^(Resolved Kotlin|BUILD SUCCESSFUL|> Task :(kotlin:test|testDebugUnitTest)$)' "$scratch/gradle.log"
}
run_suite core :kotlin:test
run_suite plugin -p "$plugin" testDebugUnitTest "-PflutterDebugJar=$embedding"
python3 - "$BF015_JUNIT" <<'PYREPORT'
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

# R008-BF015 migrated/kept cases that must pass by name.
core_required = {
    ("com.pantas.debug.controlplane.ControlPlaneTest", "dispatch_authEndpointsAre404NotFound"),
    ("com.pantas.debug.controlplane.SseAndRoutingIntegrationTest", "authEndpoints_overHttpAre404NotFound"),
    ("com.pantas.debug.controlplane.SseAndRoutingIntegrationTest", "sse_bareEventsConnectWithoutAuthorization"),
}
plugin_required = {
    ("com.pantas.debug.controlplane.flutter.PluginAuthPolicyTest", "T1 absent authPolicy starts unguarded plane over real http"),
    ("com.pantas.debug.controlplane.flutter.PluginAuthPolicyTest", "T2 default authPolicy is rejected as unsupported"),
    ("com.pantas.debug.controlplane.flutter.PluginAuthPolicyTest", "T2 auto authPolicy is rejected as unsupported"),
    ("com.pantas.debug.controlplane.flutter.PluginAuthPolicyTest", "T2 none authPolicy is rejected as unsupported not silently honored"),
    ("com.pantas.debug.controlplane.flutter.PluginAuthPolicyTest", "T2 unknown authPolicy string is rejected as unsupported"),
    ("com.pantas.debug.controlplane.flutter.PluginAuthPolicyTest", "T2 null authPolicy value behaves like absent and starts the plane"),
    ("com.pantas.debug.controlplane.flutter.DebugControlPlanePluginOwnershipTest", "carrier plane mounts without an auth gate"),
    ("com.pantas.debug.controlplane.flutter.DebugControlPlaneFlutterPluginTest", "auth methods reply notImplemented after the authorization removal"),
}
# Deleted suites must leave no JUnit report behind.
removed = (
    "TEST-com.pantas.debug.controlplane.DebugAuthTest.xml",
    "TEST-com.pantas.debug.controlplane.ControlPlaneAuthTest.xml",
    "TEST-com.pantas.debug.controlplane.flutter.PluginDebugAuthManagerTest.xml",
    "TEST-com.pantas.debug.controlplane.flutter.PluginDebugAuthStorePersistenceTest.xml",
)
root = Path(sys.argv[1])
total = 0
for name, required in (("core", core_required), ("plugin", plugin_required)):
    passed = skipped = 0
    seen = set()
    for report in sorted((root / name).glob("TEST-*.xml")):
        if report.name in removed:
            sys.exit(f"Deleted auth suite still ran: {report}")
        suite = ET.parse(report).getroot()
        if int(suite.attrib["errors"]) or int(suite.attrib["failures"]):
            sys.exit(f"JUnit failure in {report}")
        for case in suite.findall("testcase"):
            if case.find("skipped") is not None:
                skipped += 1
            elif case.find("failure") is not None or case.find("error") is not None:
                sys.exit(f"Failed case in {report}")
            else:
                passed += 1
                seen.add((case.attrib["classname"], case.attrib["name"]))
    if not passed or passed + skipped != int((root / (name + ".count")).read_text()):
        sys.exit(f"Missing or inconsistent {name} test reports")
    missing = required - seen
    if missing:
        sys.exit(f"Missing passing BF015 cases: {sorted(missing)}")
    for classname, case in sorted(required):
        print(f"PASS {classname.split('.')[-1]}.{case}")
    print(f"{name}: {passed} passed, 0 failed, 0 errors, {skipped} skipped")
    total += passed
print(f"{total} passed, 0 failed")
PYREPORT
