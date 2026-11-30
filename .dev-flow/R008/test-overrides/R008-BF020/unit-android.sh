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

./gradlew :kotlin:test
insight="$(./gradlew -p flutter_debug_control_plane/android dependencyInsight \
  --configuration debugCompileClasspath \
  --dependency com.github.xiaolutang:debug_control_plane \
  "-PflutterDebugJar=$flutter_jar")"
printf '%s\n' "$insight"
if ! printf '%s\n' "$insight" | grep -E '^com\.github\.xiaolutang:debug_control_plane:[^ ]+ -> project :kotlin' >/dev/null; then
  echo 'Standalone Android did not resolve the local Kotlin project.' >&2
  exit 1
fi
./gradlew -p flutter_debug_control_plane/android assembleDebug testDebugUnitTest \
  "-PflutterDebugJar=$flutter_jar"
