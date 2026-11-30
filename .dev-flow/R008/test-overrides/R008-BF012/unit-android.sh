#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
plugin=flutter_debug_control_plane/android
scratch=$(mktemp -d "${TMPDIR:-/tmp}/bf012.XXXXXXXX")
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
export BF012_JUNIT="$scratch/junit"
cat > "$scratch/reports.gradle" <<'GRADLE'
gradle.taskGraph.whenReady { graph ->
    if (gradle.parent != null) return
    def test = graph.allTasks.find { it.path == ':testDebugUnitTest' && it instanceof Test }
    assert test != null
    def destination = new File(System.getenv('BF012_JUNIT'))
    test.reports.junitXml.outputLocation.set(destination)
    test.afterSuite { suite, result ->
        if (!suite.parent) new File(destination, 'count').text = result.testCount.toString()
    }
    assert gradle.includedBuilds.any { it.projectDir.canonicalFile == new File(rootProject.projectDir, '../../kotlin').canonicalFile }
    test.doFirst {
        def components = rootProject.configurations.debugUnitTestRuntimeClasspath.incoming.resolutionResult.allComponents
        assert components.any { it.id instanceof ProjectComponentIdentifier && it.id.build.buildPath == ':kotlin' }
        println 'Resolved Kotlin core from the local :kotlin composite'
    }
}
GRADLE
echo "./gradlew -p $plugin testDebugUnitTest -PflutterDebugJar=$embedding"
if ! ./gradlew --console=plain --rerun-tasks --no-build-cache -I "$scratch/reports.gradle" -p "$plugin" testDebugUnitTest "-PflutterDebugJar=$embedding" > "$scratch/gradle.log" 2>&1; then
    tail -65 "$scratch/gradle.log"
    exit 1
fi
grep -E '^(Resolved Kotlin|BUILD SUCCESSFUL|> Task :testDebugUnitTest$)' "$scratch/gradle.log"
python3 - "$BF012_JUNIT" <<'PYREPORT'
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

required = {"describeBeforeNetwork", "commitVisibleBeforeReply", "abortBeforeCommitAndCapacity", "restartRejectsQueuedStates", "oldEventAfterReplacement", "independentEngineChannels", "closeWaitsForOriginalHandler", "serviceOwnsConnection", "cancelledHandlerClosesAfterOriginalReplyOnly", "committedEventWaitsForNativeCollector",
            "messengerDeliversDetachedReplyAcrossReplacementAndReclaimsRoute",
            "repeatedStopReportsPendingUntilTheLastHandlerIsConfirmed"}
root = Path(sys.argv[1])
passed = skipped = 0
seen = set()
for report in sorted(root.glob("TEST-*.xml")):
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
            if case.attrib["classname"] == "com.pantas.debug.controlplane.flutter.HubRegistrationTest":
                seen.add(case.attrib["name"])
if not passed or passed + skipped != int((root / "count").read_text()):
    sys.exit("Missing or inconsistent plugin test reports")
if required - seen:
    sys.exit(f"Missing passing channel tests: {sorted(required - seen)}")
for case in sorted(seen):
    print("PASS HubRegistrationTest." + case)
print(f"plugin: {passed} passed, 0 failed, 0 errors, {skipped} skipped")
PYREPORT
