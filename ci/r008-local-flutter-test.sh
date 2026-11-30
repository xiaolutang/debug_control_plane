#!/usr/bin/env bash
# Local Flutter tests use sibling sources from the current working tree.
#   r008-local-flutter-test.sh {dart|plugin|example} [flutter test arguments...]
#   r008-local-flutter-test.sh integration SERIAL integration_test/FILE.dart [arguments...]
#   r008-local-flutter-test.sh example --exec COMMAND [arguments...]   # e.g. Gradle
# Set R008_PUB_OFFLINE=1 to resolve from an already populated pub cache.
set -euo pipefail
source_root=$(cd "$(dirname "$0")/.." && pwd -P)
case ${1:-} in
    dart) package=dart ;;
    plugin) package=flutter_debug_control_plane ;;
    example) package=flutter_debug_control_plane/example ;;
    integration)
        [[ -n ${2:-} && ${3:-} == integration_test/*.dart ]] || {
            echo "usage: $0 integration SERIAL integration_test/FILE.dart [arguments...]" >&2
            exit 2
        }
        package=flutter_debug_control_plane/example
        serial=$2
        target=$3
        shift 3
        set -- integration "$target" -d "$serial" "$@"
        ;;
    *) echo "usage: $0 {dart|plugin|example|integration} [arguments...]" >&2; exit 2 ;;
esac
shift
workspace=$(mktemp -d "${TMPDIR:-/tmp}/r008-flutter.XXXXXXXX")
child=
cleanup() {
    trap '' HUP INT TERM
    if [[ -n $child ]]; then
        local group=-$child attempt
        if kill -TERM -- "$group" 2>/dev/null; then
            for ((attempt=0; attempt<20; attempt++)); do
                kill -0 -- "$group" 2>/dev/null || break
                sleep 0.05
            done
            kill -KILL -- "$group" 2>/dev/null || true
        fi
        wait "$child" 2>/dev/null || true
        # The group leader can exit before its descendants. Zombies cannot
        # access the workspace and only their new parent can reap them.
        while kill -0 -- "$group" 2>/dev/null &&
            ps -A -o pgid= -o stat= | awk -v group="$child" \
                '$1 == group && $2 !~ /^Z/ { live=1 } END { exit !live }'; do
            sleep 0.05
        done
    fi
    rm -rf -- "$workspace"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
# Give each long-running command its own process group. A signal sent to this
# helper while it waits also stops Flutter/Gradle children before cleanup.
set -m
run() {
    "$@" <&0 &
    child=$!
    wait "$child"
    child=
}

cd "$source_root"
run rsync -a --safe-links \
    --exclude=.venv --exclude=build --exclude=.dart_tool --exclude=.gradle \
    --exclude=.kotlin --exclude=Pods --exclude=.symlinks --exclude=ephemeral \
    --exclude=.flutter-plugins-dependencies --exclude=__pycache__ --exclude=.pytest_cache \
    --exclude=.ruff_cache --exclude='*.egg-info' --exclude=dist \
    --exclude=pubspec_overrides.yaml \
    dart flutter_debug_control_plane kotlin fixtures python "$workspace/"
[[ ! -f .fvmrc ]] || cp .fvmrc "$workspace/"
cat > "$workspace/flutter_debug_control_plane/pubspec_overrides.yaml" <<'YAML'
dependency_overrides:
  debug_control_plane:
    path: ../dart
YAML

cd "$workspace/$package"
if [[ $package == flutter_debug_control_plane/example ]]; then
    # A clean checkout has the example's wrapper properties but lacks its
    # ignored launcher/JAR. Reuse the tracked launcher with that distribution.
    for file in gradlew gradle/wrapper/gradle-wrapper.jar; do
        if [[ ! -f android/$file && -f ../../kotlin/$file ]]; then
            cp "../../kotlin/$file" "android/$file"
        fi
    done
fi
if [[ ${R008_PUB_OFFLINE:-0} == 1 ]]; then
    run fvm flutter pub get --no-example --offline
else
    run fvm flutter pub get --no-example
fi
if [[ ${1:-} == --exec ]]; then
    shift
    [[ $# -gt 0 ]] || { echo "--exec requires a command" >&2; exit 2; }
    run "$@"
else
    run fvm flutter test --no-pub "$@"
fi
