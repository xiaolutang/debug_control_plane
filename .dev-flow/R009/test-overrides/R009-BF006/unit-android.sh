#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."

# R009-BF006 unit.android 正式 override（tasks.md 执行与测试入口原文：「override
# 使用 R008 隔离 helper 和对应实际测试套件 … unit-android.sh 运行 ./gradlew -p
# flutter_debug_control_plane/android testDebugUnitTest -PflutterDebugJar=<实际
# Flutter SDK android-arm/flutter.jar>，缺 jar 明确失败」）。
# 形态 = R008-BF028 的 embedding jar 发现/校验 + reports.gradle JUnit 重定向后验，
# 执行路径按任务原文经 R008 隔离 helper（ci/r008-local-flutter-test.sh plugin --exec，
# workspace rsync 隔离 + pub get + 进程组清理由 helper 承担，本脚本不复制其逻辑）。
# workspace 内无根 gradlew（helper rsync 清单仅五目录），故 gradle 取同一 standalone
# 工程（settings）、同一 task（testDebugUnitTest）、同一属性消费点
# （android/build.gradle.kts -PflutterDebugJar）的等价形态 —— ci/ci-check-all.sh
# step4 同款先例。注意 cwd 层级：helper cd 到 workspace/flutter_debug_control_plane
# （包根，非 android 子目录），故 wrapper 取 ../kotlin/gradlew（ci-check-all 的
# ../../kotlin/gradlew 是从 flutter_debug_control_plane/android 起算的同一路径）。
# R008_PUB_OFFLINE 由环境透传给 helper。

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
stamp = sdk / "bin/cache/engine.stamp"
if not stamp.is_file():
    sys.exit(f"No engine.stamp under probed SDK {sdk} (resolved from FLUTTER_ROOT or `command -v flutter`)")
revision = stamp.read_text().strip()
if not re.fullmatch(r"[0-9a-f]{40}", revision):
    sys.exit(f"Invalid Flutter SDK engine.stamp at {stamp}: {revision!r}")
version = "1.0.0-" + revision
gradle = Path(os.getenv("GRADLE_USER_HOME", Path.home() / ".gradle"))
module = gradle / "caches/modules-2/files-2.1/io.flutter/flutter_embedding_debug" / version
candidates = [sdk / "bin/cache/artifacts/engine/android-arm/flutter.jar"]
for jar in sorted(module.glob("*/flutter_embedding_debug-" + version + ".jar")):
    if hashlib.sha1(jar.read_bytes()).hexdigest() == jar.parent.name:
        candidates.append(jar)
required = {"io/flutter/embedding/engine/plugins/FlutterPlugin.class", "io/flutter/plugin/common/MethodChannel.class"}
override = os.getenv("FLUTTER_DEBUG_JAR")
probed = []
for jar in candidates:
    if not jar.is_file():
        probed.append(f"missing: {jar}")
        continue
    with zipfile.ZipFile(jar) as archive:
        if not required.issubset(archive.namelist()):
            probed.append(f"required embedding classes absent in: {jar}")
            continue
    selected = Path(override).resolve() if override else jar
    if selected != jar and selected.read_bytes() != jar.read_bytes():
        probed.append(f"FLUTTER_DEBUG_JAR override not byte-identical to verified source {jar}: {selected}")
        continue
    print(f"Flutter SDK {sdk}, engine {revision}, debug source {jar}", file=sys.stderr)
    print(selected)
    break
else:
    detail = "; ".join(probed) or f"no candidates found under {sdk}"
    sys.exit(f"No verified Flutter debug embedding for SDK {sdk}, engine {revision}: {detail}")
PY
)
echo "BF006 embedding jar: $embedding"

scratch=$(mktemp -d "${TMPDIR:-/tmp}/bf006.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
export BF006_JUNIT="$scratch/junit"
cat > "$scratch/reports.gradle" <<'GRADLE'
gradle.taskGraph.whenReady { graph ->
    if (gradle.parent != null) return
    def test = graph.allTasks.find { it.path == ':testDebugUnitTest' && it instanceof Test }
    assert test != null
    def destination = new File(System.getenv('BF006_JUNIT'), 'plugin')
    test.reports.junitXml.outputLocation.set(destination)
    test.afterSuite { suite, result ->
        if (!suite.parent) new File(destination.parentFile, destination.name + '.count').text = result.testCount.toString()
    }
    assert gradle.includedBuilds.any { it.projectDir.canonicalFile == new File(rootProject.projectDir, '../../kotlin').canonicalFile }
    test.doFirst {
        def components = rootProject.configurations.debugUnitTestRuntimeClasspath.incoming.resolutionResult.allComponents
        assert components.any { it.id instanceof ProjectComponentIdentifier && it.id.build.buildPath == ':kotlin' }
        println 'Resolved Kotlin core from the local :kotlin composite'
    }
}
GRADLE

echo "ci/r008-local-flutter-test.sh plugin --exec ../kotlin/gradlew --console=plain --rerun-tasks --no-build-cache -p android testDebugUnitTest -PflutterDebugJar=<SDK jar> -I <reports.gradle>"
if ! ci/r008-local-flutter-test.sh plugin --exec \
    ../kotlin/gradlew --console=plain --rerun-tasks --no-build-cache \
    -p android testDebugUnitTest "-PflutterDebugJar=$embedding" -I "$scratch/reports.gradle" \
    > "$scratch/run.log" 2>&1; then
    tail -80 "$scratch/run.log"
    exit 1
fi
grep -E '^(Resolved Kotlin|BUILD SUCCESSFUL|> Task :testDebugUnitTest$)' "$scratch/run.log"

python3 - "$BF006_JUNIT" <<'PYREPORT'
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

required = {
    "one engine stop keeps the shared connection alive for the peer engine",
    "last engine reference stops the shared client and a fresh start builds a new session",
    "concurrent stops and commits race to a single shared client stop",
    "stale tokens operations and epochs are rejected across an engine restart",
    "late confirmations from a destroyed engine stay out of the replacement",
    "a dropped handshake retries onto a later generation",
}
root = Path(sys.argv[1])
passed = skipped = 0
seen = set()
for report in sorted((root / "plugin").glob("TEST-*.xml")):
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
            if case.attrib["classname"] == "com.pantas.debug.controlplane.flutter.DebugControlPlaneFlutterPluginTest":
                seen.add(case.attrib["name"])
count = root / "plugin.count"
if not passed or passed + skipped != int(count.read_text()):
    sys.exit(f"Missing or inconsistent plugin test reports (count={count.read_text().strip()})")
missing = required - seen
if missing:
    sys.exit(f"Missing passing BF006 tests: {sorted(missing)}")
for name in sorted(required):
    print("PASS DebugControlPlaneFlutterPluginTest." + name)
print(f"plugin: {passed} passed, 0 failed, 0 errors, {skipped} skipped")
PYREPORT
