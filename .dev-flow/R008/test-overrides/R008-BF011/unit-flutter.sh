#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
root=$(pwd -P)
scratch=$(mktemp -d "${TMPDIR:-/tmp}/bf011-flutter.XXXXXXXX")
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
echo "ci/r008-local-flutter-test.sh plugin: isolated channel alignment and legacy auth tests"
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

targets = ["test/channel_protocol_alignment_test.dart", "test/channel_protocol_hub_test.dart"]
command = ["fvm", "flutter", "test", "--no-pub", "--machine", *targets]
print(" ".join(command), flush=True)
events = subprocess.run(command, stdout=subprocess.PIPE, text=True)
if events.returncode:
    print(events.stdout[-6000:], file=sys.stderr)
    sys.exit(events.returncode)
suites, tests, counts = {}, {}, Counter()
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
        print(f"PASS {suite}: {test['name']}")
    elif kind == "done":
        completed = event["success"]
if not completed or any(not counts[Path(target).name] for target in targets):
    sys.exit(f"Missing successful suite: {counts}")
print(f"{sum(counts.values())} passed, 0 failed (Flutter test events)")
PY
test ! -e "$(cat "$scratch/workspace")"
source_files > "$scratch/after"
cmp "$scratch/before" "$scratch/after"
cat "$scratch/after"
echo "PASS temporary workspace removed; source locks and overrides verified against pre-run snapshot"
