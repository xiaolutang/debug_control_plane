#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/../../../.."
run_dir="$(mktemp -d "${TMPDIR:-/tmp}/bf008.XXXXXXXX")"
trap 'rm -rf "$run_dir"' EXIT
export BF008_RESULTS="$run_dir"

# A fresh destination and Gradle's independent end-of-suite count tie the XML to this build.
cat > "$run_dir/results.gradle" <<'GRADLE'
gradle.taskGraph.whenReady { graph ->
    def tests = graph.allTasks.findAll { it instanceof Test }
    assert tests*.path.contains(':kotlin:test')
    tests.each { task ->
        def destination = new File(System.getenv('BF008_RESULTS'), task.path.replace(':', '_'))
        task.reports.junitXml.required.set(true)
        task.reports.junitXml.outputLocation.set(destination)
        task.afterSuite { suite, result ->
            if (!suite.parent) {
                new File(destination.parentFile, destination.name + '.count').text = result.testCount.toString()
            }
        }
    }
}
GRADLE

if ! ./gradlew build --rerun-tasks --no-build-cache --console=plain -I "$run_dir/results.gradle" > "$run_dir/gradle.log" 2>&1; then
    grep -E ' > .* FAILED$' "$run_dir/gradle.log" || true
    tail -50 "$run_dir/gradle.log"
    exit 1
fi
grep -E '^> Task :kotlin:(build|test)$|^BUILD SUCCESSFUL' "$run_dir/gradle.log"

python3 - "$run_dir" <<'PY'
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

root = Path(sys.argv[1])
expected_scenarios = {
    "nonLoopbackOrChangedPathIsRejectedBeforeDial",
    "redirectDoesNotOpenAnotherLocalEndpoint",
    "hostStartsDirectLocalSessionAndOwnsQueriesEventsAndReconnect",
    "thirtySecondSilenceReconnectsAndStopCancelsBackoff",
    "cancelBeforeCollectionUnregistersOnStopDisconnectAndUnsubscribe",
    "identityUsesSixteenBytesAndPropagatesRandomSourceFailure",
    "reconnectsWhileOldHandlerHoldsLeaseAndStopWaitsForCleanup",
    "inFlightLimitIncludesHandlersFromPreviousConnections",
}

passed_scenarios = set()
passed_total = 0
for directory in sorted(path for path in root.iterdir() if path.is_dir()):
    reports = sorted(directory.glob("TEST-*.xml"))
    if not reports:
        sys.exit(f"{directory.name}: missing JUnit XML")
    tests = failures = errors = skipped = 0
    for report in reports:
        suite = ET.parse(report).getroot()
        cases = suite.findall("testcase")
        if len(cases) != int(suite.attrib["tests"]):
            sys.exit(f"{report.name}: JUnit testcase count mismatch")
        tests += len(cases)
        failures += int(suite.attrib["failures"])
        errors += int(suite.attrib["errors"])
        skipped += int(suite.attrib["skipped"])
        if suite.attrib["name"] == "com.pantas.debug.controlplane.HubClientTest":
            for case in cases:
                if all(case.find(tag) is None for tag in ("failure", "error", "skipped")):
                    passed_scenarios.add(case.attrib["name"])
    if tests != int((root / f"{directory.name}.count").read_text()):
        sys.exit(f"{directory.name}: XML count differs from this Gradle run")
    print(f"{directory.name}: {len(reports)} JUnit XML reports, tests={tests}, "
          f"failures={failures}, errors={errors}, skipped={skipped}")
    if not tests or failures or errors:
        sys.exit("root build must execute passing tests")
    passed_total += tests - failures - errors - skipped
missing = expected_scenarios - passed_scenarios
if missing:
    sys.exit(f"Missing passing HubClientTest cases: {sorted(missing)}")
for name in sorted(passed_scenarios):
    print(f"HubClientTest.{name} PASS")
print(f"{passed_total} passed, 0 failed")
PY
