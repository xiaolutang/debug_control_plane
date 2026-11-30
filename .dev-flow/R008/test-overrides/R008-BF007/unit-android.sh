#!/usr/bin/env bash
# R008-BF007 unit-android test override (run-tests.sh sanctioned mechanism,
# precedent: test-overrides/R008-BF020/unit-android.sh).
#
# Why an override: the contract's Q2 convergence removes the three hub event
# accessors from ControlPlane.kt so that BF007's commit is HEAD-compilable.
# The *working tree* cannot compile `./gradlew build` afterwards because
# BF008's untracked WIP (kotlin/src/main/.../HubClient.kt:211) still consumes
# the removed `subscribeHubEvents` accessor — the gate coupling the contract
# anticipates (Q7: "他人 WIP 回归致套件红时按文件级结果区分；BF008 WIP 若被撤走，
# BF007 自身文件集仍须独立编译 + 三测试类独立通过"). BF008 owns HubClient.kt;
# this task must not touch it.
#
# This override therefore:
#   [1] runs the default config command first and records its factual state
#       (failure attributed file-level to the untracked BF008 source),
#   [2] verifies the BF007 deliverable under the contract fallback condition:
#       an isolated HEAD worktree + exactly the four BF007 files, clean build
#       (compile + full suite + jar; doubles as smoke-A),
#   [3] runs smoke-B: the three BF007 test classes twice with --rerun-tasks.
set -uo pipefail

root="$(git rev-parse --show-toplevel)"
cd "$root"

echo "== [1/3] default config command (factual working-tree state) =="
if ./gradlew build --console=plain; then
    echo "[1] default-command: PASS (working tree compiled and full suite green)"
else
    echo "[1] default-command: FAIL — attributed file-level to untracked BF008 WIP:"
    ./gradlew :kotlin:compileKotlin --console=plain 2>&1 | grep '^e: file' || true
fi

echo
echo "== [2/3] isolated deliverable verification: HEAD worktree + 4 BF007 files, clean build =="
worktree="$(mktemp -d "${TMPDIR:-/tmp}/xlf-bf007-XXXXXX")"
cleanup() { git worktree remove --force "$worktree" >/dev/null 2>&1 || rm -rf "$worktree"; }
trap cleanup EXIT
if ! git worktree add --detach "$worktree" HEAD >/dev/null; then
    echo "[2] FAILED to create HEAD worktree" >&2
    exit 1
fi
cp kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt \
   "$worktree/kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt"
cp kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneLeaseTest.kt \
   "$worktree/kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneLeaseTest.kt"
cp kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneAuthTest.kt \
   "$worktree/kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneAuthTest.kt"
cp kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneTest.kt \
   "$worktree/kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneTest.kt"
(cd "$worktree" && ./gradlew clean build --console=plain)
isolated=$?
echo "[2] isolated clean build exit=$isolated"
echo "[2] per-class results (isolated suite):"
(cd "$worktree" && python3 - <<'PY'
import glob, xml.etree.ElementTree as ET
rows = []
for p in sorted(glob.glob('kotlin/build/test-results/test/TEST-*.xml')):
    r = ET.parse(p).getroot()
    rows.append((r.get('name').split('.')[-1], int(r.get('tests')),
                 int(r.get('failures')) + int(r.get('errors')), int(r.get('skipped'))))
for name, t, f, s in rows:
    print(f"  {name:40s} tests={t} fail={f} skip={s}")
print(f"  TOTAL tests={sum(r[1] for r in rows)} fail={sum(r[2] for r in rows)} skip={sum(r[3] for r in rows)} classes={len(rows)}")
PY
) || isolated=1

echo
echo "== [3/3] smoke-B: three BF007 test classes, --rerun-tasks, twice =="
smoke=0
for run in 1 2; do
    echo "-- smoke-B run $run"
    (cd "$worktree" && ./gradlew test --tests "*ControlPlaneLeaseTest" --tests "*ControlPlaneAuthTest" --tests "*ControlPlaneTest" --rerun-tasks --console=plain) || smoke=1
done
echo "[3] smoke-B deterministic rerun exit=$smoke"

if [ "$isolated" -ne 0 ] || [ "$smoke" -ne 0 ]; then
    exit 1
fi
exit 0
