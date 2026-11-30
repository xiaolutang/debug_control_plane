#!/usr/bin/env bash
set -euo pipefail
cd dart
echo "Running fvm flutter test in $PWD"
pub_arg=""
if [[ -f .dart_tool/package_config.json ]]; then
  pub_arg=--no-pub
fi
fvm flutter test --machine ${pub_arg:+"$pub_arg"} | python3 -c '
from collections import Counter
import json
from pathlib import Path
import sys

tests = {}
suites = {}
suite_passes = Counter()
passed = failed = skipped = 0
completed = False
for line in sys.stdin:
    try:
        event = json.loads(line)
    except ValueError:
        print(line, end="")
        continue
    if not isinstance(event, dict):
        continue
    kind = event.get("type")
    if kind == "suite":
        suite = event["suite"]
        suites[suite["id"]] = Path(suite["path"]).name
    elif kind == "testStart":
        test = event["test"]
        tests[test["id"]] = test
    elif kind == "testDone" and not event["hidden"]:
        test = tests[event["testID"]]
        result = event["result"]
        if event["skipped"]:
            skipped += 1
            result = "skipped"
        elif result == "success":
            passed += 1
            suite_passes[suites[test["suiteID"]]] += 1
        else:
            failed += 1
        print(result, test["name"])
    elif kind == "error":
        print(event["error"], event.get("stackTrace", ""))
    elif kind == "done":
        completed = event["success"]

for suite, count in sorted(suite_passes.items()):
    print(f"{suite}: {count} successes")
print(f"{passed} passed, {failed} failed, {skipped} skipped")
sys.exit(0 if completed and passed > 0 and failed == 0 else 1)
'
