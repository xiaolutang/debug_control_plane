#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
root=$(pwd -P)
scratch=$(mktemp -d "${TMPDIR:-/tmp}/bf015-flutter.XXXXXXXX")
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
echo "ci/r008-local-flutter-test.sh plugin: isolated full Flutter plugin suite"
ci/r008-local-flutter-test.sh plugin --exec python3 - "$root" "$scratch" <<'PY'
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse
from collections import Counter
import json
import subprocess
import sys

source, scratch = map(Path, sys.argv[1:])
plugin = Path.cwd()
config = plugin / ".dart_tool/package_config.json"
packages = json.loads(config.read_text())["packages"]
core = next(pkg for pkg in packages if pkg["name"] == "debug_control_plane")
uri = urlparse(urljoin(config.as_uri(), core["rootUri"]))
resolved = Path(unquote(uri.path)).resolve(strict=True)
if uri.scheme != "file" or source in plugin.parents or resolved != (plugin.parent / "dart").resolve(strict=True):
    sys.exit(f"Unexpected plugin workspace {plugin} or core {uri}")
print(f"{config}: debug_control_plane rootUri={core['rootUri']} -> {resolved}", flush=True)
(scratch / "workspace").write_text(str(plugin.parent))

targets = list(Path("test").glob("*_test.dart"))
command = ["fvm", "flutter", "test", "--no-pub", "--machine"]
print(" ".join(command), flush=True)
events = subprocess.run(command, stdout=subprocess.PIPE, text=True)
if events.returncode:
    print(events.stdout, file=sys.stderr)
    sys.exit(events.returncode)
suites, tests, counts, names = {}, {}, Counter(), set()
required = {
    ("auth_policy_test.dart", "three values map to lowercase wire literals"),
    ("auth_policy_test.dart", "channel args contain NO authPolicy key when omitted"),
    ("auth_policy_test.dart", "every policy value rethrows unsupported_auth_policy verbatim"),
    ("auth_policy_test.dart", "null -> defaultPolicy (0.5.1 absent-param semantics)"),
}
completed = False
for line in events.stdout.splitlines():
    if not line.startswith("{"):
        continue
    event = json.loads(line)
    kind = event["type"]
    if kind == "suite":
        suite = event["suite"]
        suites[suite["id"]] = Path(suite["path"]).name
    elif kind == "testStart":
        test = event["test"]
        tests[test["id"]] = test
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
if not completed or any(not counts[Path(target).name] for target in targets):
    sys.exit(f"Missing successful suite: {counts}")
missing = {
    (suite, fragment)
    for suite, fragment in required
    if not any(s == suite and fragment in n for s, n in names)
}
if missing:
    sys.exit(f"Missing passing BF015 flutter cases: {sorted(missing)}")
print(f"{sum(counts.values())} passed, 0 failed (Flutter test events)")
PY
test ! -e "$(cat "$scratch/workspace")"
source_files > "$scratch/after"
cmp "$scratch/before" "$scratch/after"
cat "$scratch/after"
echo "PASS temporary workspace removed; source locks and overrides verified against pre-run snapshot"
