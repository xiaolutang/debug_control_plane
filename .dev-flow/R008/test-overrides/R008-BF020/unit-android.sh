#!/usr/bin/env bash
set -euo pipefail

root="$(git rev-parse --show-toplevel)"
cd "$root"

# The standalone plugin build needs a Flutter embedding jar. Prefer an explicit
# path; otherwise use the installed Flutter SDK cache, without downloading.
flutter_jar="${FLUTTER_DEBUG_JAR:-}"
if [[ -z "$flutter_jar" ]]; then
  flutter_bin="$(command -v flutter || true)"
  if [[ -n "$flutter_bin" ]]; then
    flutter_root="$(python3 -c 'import os,sys; print(os.path.dirname(os.path.dirname(os.path.realpath(sys.argv[1]))))' "$flutter_bin")"
    flutter_jar="$flutter_root/bin/cache/artifacts/engine/android-arm/flutter.jar"
  fi
fi
if [[ -z "$flutter_jar" || ! -f "$flutter_jar" ]]; then
  echo 'Flutter Android embedding jar missing; set FLUTTER_DEBUG_JAR.' >&2
  exit 1
fi

plugin=flutter_debug_control_plane/android
run_dir="$(mktemp -d "${TMPDIR:-/tmp}/bf020.XXXXXXXX")"
trap 'rm -rf "$run_dir"' EXIT
export BF020_RESULTS="$run_dir"

# Inspect the resolved builds and direct each test task's JUnit XML to a fresh
# directory. Only this verification invocation loads these checks.
cat > "$run_dir/verify.gradle" <<'GRADLE'
import org.gradle.api.artifacts.component.ProjectComponentIdentifier

// Set the report destination after AGP has configured its variant tasks.
gradle.taskGraph.whenReady { graph ->
    graph.allTasks.findAll { it instanceof Test }.each { test ->
        if (!(test.path in [':kotlin:test', ':testDebugUnitTest'])) return
        test.reports.junitXml.outputLocation.set(new File(System.getenv('BF020_RESULTS'), test.name))
        test.doFirst {
            def project = test.project
            def jdk = test.javaLauncher.get().metadata.languageVersion.asInt()
            assert jdk == 17
            println "JDK ${jdk} for ${test.path}"
            if (test.path == ':kotlin:test') {
                [runtimeClasspath: 'okhttp', testRuntimeClasspath: 'mockwebserver'].each { name, module ->
                    def selected = project.configurations[name].resolvedConfiguration.resolvedArtifacts*.moduleVersion*.id
                        .findAll { it.group == 'com.squareup.okhttp3' && it.name == module }
                    assert selected*.version == ['4.12.0']
                    println "${name} selected ${selected.first()}"
                }
            } else {
                def android = project.android
                assert android.defaultConfig.minSdk == 21 && android.compileSdk == 35
                println "Android minSdk=${android.defaultConfig.minSdk} compileSdk=${android.compileSdk}"
                def edges = project.configurations.debugCompileClasspath.incoming.resolutionResult.root.dependencies
                def core = edges.find { it.requested.displayName == 'com.github.xiaolutang:debug_control_plane:0.5.3' }
                def id = core.selected.id
                assert id instanceof ProjectComponentIdentifier && id.projectPath == ':'
                def directory = gradle.includedBuild(id.build.name).projectDir.canonicalFile
                assert directory == project.file('../../kotlin').canonicalFile
                println "${core.requested} -> ${id} in ${directory}"
            }
        }
    }
}
GRADLE

run_build() {
  local log="$run_dir/gradle.log"
  if ! ./gradlew --console=plain --rerun-tasks -I "$run_dir/verify.gradle" "$@" >"$log" 2>&1; then
    grep -E " > .* FAILED$" "$log" >&2 || true
    tail -40 "$log" >&2
    return 1
  fi
  grep -E '^((JDK |Android minSdk=|runtimeClasspath selected |testRuntimeClasspath selected |com\.github\.xiaolutang:debug_control_plane:|BUILD SUCCESSFUL)|> Task :(kotlin:(test|build)|assembleDebug|compileDebugKotlin|testDebugUnitTest)$)' "$log"
}

run_build build
run_build -p "$plugin" "-PflutterDebugJar=$flutter_jar" dependencyInsight \
  --configuration debugCompileClasspath --dependency com.github.xiaolutang:debug_control_plane \
  assembleDebug testDebugUnitTest

# Emit current source locations alongside the compile task as evidence. Local
# variable names and implementation details are free to change.
core_src=kotlin/src/main/kotlin/com/pantas/debug/controlplane
plugin_src="$plugin/src/main/kotlin/com/pantas/debug/controlplane/flutter"
api_witness() {
  grep -nHE "$1" "$core_src"/*.kt && grep -nHE "$2" "$plugin_src"/*.kt
}
if ! api_witness 'fun[[:space:]]+closeBegin[[:space:]]*\(' '\.closeBegin[[:space:]]*\(' &&
   ! api_witness 'class[[:space:]]+HubClient([[:space:](]|$)' 'HubClient[[:space:]]*\('; then
  echo 'No matching local core API declaration and plugin call found.' >&2
  exit 1
fi

python3 - "$run_dir" <<'PY'
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

total = 0
for task in ("test", "testDebugUnitTest"):
    files = sorted((Path(sys.argv[1]) / task).glob("TEST-*.xml"))
    suites = [ET.parse(path).getroot() for path in files]
    tests, failures, errors, skipped = (
        sum(int(suite.attrib[key]) for suite in suites)
        for key in ("tests", "failures", "errors", "skipped")
    )
    passed = tests - failures - errors - skipped
    print(f"{task}: {len(files)} JUnit XML reports, {passed} passed, "
          f"{failures} failed, {errors} errors, {skipped} skipped")
    if passed <= 0 or failures or errors:
        sys.exit(f"{task}: expected current passing test results")
    total += passed
print(f"{total} passed, 0 failed")
PY
