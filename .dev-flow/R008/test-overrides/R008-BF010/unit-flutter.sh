#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/../../../.." && pwd -P)
cd "$root"

for file in dart/lib/src/hub_client.dart dart/test/{hub_client_smoke,hub_real_peer}.dart; do
    if [[ -e $file || -L $file ]]; then
        echo "Unexpected Dart Hub file: $file" >&2
        exit 1
    fi
done
assert_absent() {
    if git grep --untracked -nE "$@"; then
        echo "Found a Dart Hub implementation or caller above" >&2
        exit 1
    else
        [[ $? == 1 ]] # Git reports search errors separately from no matches.
    fi
}
assert_absent 'hub_(client(_smoke)?|real_peer)\.dart' -- ':!.dev-flow/**' ':!rules/**' ':!*.md'
assert_absent '(^|[^[:alnum:]_])Hub(Client|Socket|Connector)([^[:alnum:]_]|$)' -- 'dart/*.dart' 'flutter_debug_control_plane/*.dart'
assert_absent '(IO)?WebSocket(Channel)?[[:space:]]*\.[[:space:]]*connect' -- 'dart/lib/*.dart'
[[ -f python/tests/hub_dart_peer.py ]]
grep -Fq 'tests/hub_dart_peer.py' kotlin/build.gradle.kts
grep -Fq 'python/tests/hub_dart_peer.py' kotlin/src/test/kotlin/com/pantas/debug/controlplane/HubPythonInteropTest.kt
echo 'PASS Dart Hub source, drivers, exports and callers removed; Kotlin interop peer retained'

report=$(mktemp "${TMPDIR:-/tmp}/bf010-flutter.XXXXXXXX")
trap 'rm -f -- "$report"' EXIT
# BF009 runs the full machine-reported Dart suite from a repository root.
# Give it the temporary root populated by BF027, including resolved packages.
runner=$root/.dev-flow/R008/test-overrides/R008-BF009/unit-flutter.sh
"$root/ci/r008-local-flutter-test.sh" dart --exec bash -c 'cd .. && exec bash "$1"' _ "$runner" \
    > "$report" 2>&1 || { status=$?; tail -80 "$report"; exit "$status"; }
grep -F 'Running fvm flutter test in ' "$report"
while IFS= read -r name; do
    grep -Fx "success $name" "$report" || { echo "Missing passing test: $name" >&2; exit 1; }
done <<'TESTS'
ControlPlane register/unregister snapshots contain a single committed revision and isolated declarations
ControlPlane capability dispatch selector headers dispatch to the requested page capability
close hides the page and drains only the old registration after caller timeout
HttpSseTransport bind/listen/close GET routes flow through handler and produce JSON body
HttpSseTransport /events hijack null preflight preserves connected first frame
TESTS
grep -E '^[1-9][0-9]* passed, 0 failed, [0-9]+ skipped$' "$report"
