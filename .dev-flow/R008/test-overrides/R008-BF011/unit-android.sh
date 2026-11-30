#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
plugin=flutter_debug_control_plane/android
scratch=$(mktemp -d "${TMPDIR:-/tmp}/bf011-jvm.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
export BF011_JUNIT="$scratch/junit"
cat > "$scratch/reports.gradle" <<'GRADLE'
gradle.taskGraph.whenReady { graph ->
    graph.allTasks.findAll { it instanceof Test && it.path == ':testDebugUnitTest' }.each { task ->
        task.reports.junitXml.outputLocation.set(new File(System.getenv('BF011_JUNIT')))
        task.doFirst {
            def version = task.javaLauncher.get().metadata.languageVersion.asInt()
            assert version == 17
            println "JDK $version for ${task.path}"
        }
    }
}
GRADLE
embedding=${FLUTTER_DEBUG_JAR:-"$PWD/$plugin/libs/flutter-debug.jar"}
[[ -f $embedding ]] || { echo "Set FLUTTER_DEBUG_JAR to a local embedding jar" >&2; exit 1; }
echo "./gradlew -p $plugin testDebugUnitTest (standalone Android plugin with local Kotlin composite)"
./gradlew --console=plain --rerun-tasks -p "$plugin" -I "$scratch/reports.gradle" \
    "-PflutterDebugJar=$embedding" testDebugUnitTest > "$scratch/gradle.log" 2>&1 || {
    tail -50 "$scratch/gradle.log" >&2
    exit 1
}
grep -E '^((JDK |BUILD SUCCESSFUL)|> Task :(kotlin:compileKotlin|compileDebugKotlin|testDebugUnitTest)$)' "$scratch/gradle.log"

python3 - "$BF011_JUNIT" <<'PY'
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

reports = sorted(Path(sys.argv[1]).glob("TEST-*.xml"))
passed = set()
skipped = 0
for report in reports:
    suite = ET.parse(report).getroot()
    for case in suite.findall("testcase"):
        if case.find("failure") is not None or case.find("error") is not None:
            sys.exit(f"Failed test: {case.attrib}")
        if case.find("skipped") is not None:
            skipped += 1
        else:
            passed.add((case.attrib["classname"], case.attrib["name"]))

for suite, test in [
    ("ChannelProtocolAlignmentTest", "hub lifecycle constants aligned"),
    ("ChannelProtocolAlignmentTest", "legacy auth policy aligned"),
    ("NativeControlPlaneBridgeTest", "hub state rejects missing and wrong identity without consuming request"),
]:
    if (f"com.pantas.debug.controlplane.flutter.{suite}", test) not in passed:
        sys.exit(f"Missing passing test: {suite}.{test}")
    print(f"PASS {suite}.{test}")
print(f"{len(reports)} current JUnit reports: {len(passed)} passed, 0 failed, 0 errors, {skipped} skipped")
PY
