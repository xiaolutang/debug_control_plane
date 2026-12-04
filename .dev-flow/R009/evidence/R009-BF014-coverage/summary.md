# R009-BF014 Coverage Summary

- generated_at: 2026-12-04T02:40:01+00:00
- baseline (R008 final acceptance, BF013 ruling): `a55d907ffc33f812e7015e49323468f398a4d0e8`
- HEAD at run: `23d2f1ec6d6b862308c3883d9ae52533ce54cd2f` — diff target: working tree
- threshold: 0.80 (hard constant, no override surface)
- R008_PUB_OFFLINE: 1

## Tool versions

```
flutter: Flutter 3.44.4 • channel stable • https://github.com/flutter/flutter.git
gradle wrapper: 8.14
pytest=9.2.0
pytest-cov=7.1.0
coverage=7.18.0
```

## Verdicts

```
[coverage] python: covered_changed=347 executable_changed=365 ratio=0.9507 -> PASS (threshold 0.80)
[coverage] kotlin: covered_changed=165 executable_changed=169 ratio=0.9763 -> PASS (threshold 0.80)
[coverage] dart: EMPTY (declaration)
[coverage] flutter: EMPTY (declaration)
```

### python

- diff proof: `git diff a55d907ffc33f812e7015e49323468f398a4d0e8 -M --unified=0 -- python/debug_control_plane` -> 4 changed file(s), 697 added line(s), untracked: none
- verdict: **PASS** — covered_changed=347 / executable_changed=365 (ratio 0.9507)

| file | added_raw | executable_changed | covered_changed | ratio |
|------|-----------|--------------------|-----------------|-------|
| `python/debug_control_plane/hub/mcp_session.py` | 245 | 126 | 117 | 0.9286 |
| `python/debug_control_plane/hub/protocol.py` | 67 | 39 | 39 | 1.0000 |
| `python/debug_control_plane/hub/registry.py` | 173 | 103 | 103 | 1.0000 |
| `python/debug_control_plane/hub/server.py` | 212 | 97 | 88 | 0.9072 |

### kotlin

- diff proof: `git diff a55d907ffc33f812e7015e49323468f398a4d0e8 -M --unified=0 -- kotlin/src/main` -> 2 changed file(s), 397 added line(s), untracked: none
- verdict: **PASS** — covered_changed=165 / executable_changed=169 (ratio 0.9763)

| file | added_raw | executable_changed | covered_changed | ratio |
|------|-----------|--------------------|-----------------|-------|
| `kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt` | 184 | 51 | 51 | 1.0000 |
| `kotlin/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt` | 213 | 118 | 114 | 0.9661 |

### dart

- diff proof: `git diff a55d907ffc33f812e7015e49323468f398a4d0e8 -M --unified=0 -- dart/lib` -> 0 changed file(s), 0 added line(s), untracked: none
- verdict: **EMPTY** (declaration)
- declaration: git diff a55d907ffc33f812e7015e49323468f398a4d0e8 -M --unified=0 -- dart/lib produced zero added lines and git ls-files --others --exclude-standard over the scope found no untracked production files — the dart production scope carries no R009 delta at collection time. EMPTY is declared, not scored: this end is neither 0% nor 100% and does not enter any ratio. The end's suite still ran green as part of the collection chain (its raw report is retained). Adjudicator confirmation required (tasks.md scenario 4).

### flutter

- diff proof: `git diff a55d907ffc33f812e7015e49323468f398a4d0e8 -M --unified=0 -- flutter_debug_control_plane/lib` -> 0 changed file(s), 0 added line(s), untracked: none
- verdict: **EMPTY** (declaration)
- declaration: git diff a55d907ffc33f812e7015e49323468f398a4d0e8 -M --unified=0 -- flutter_debug_control_plane/lib produced zero added lines and git ls-files --others --exclude-standard over the scope found no untracked production files — the flutter production scope carries no R009 delta at collection time. EMPTY is declared, not scored: this end is neither 0% nor 100% and does not enter any ratio. The end's suite still ran green as part of the collection chain (its raw report is retained). Adjudicator confirmation required (tasks.md scenario 4).

## Carve-out: plugin android Kotlin (ruling 4)

- scope: `flutter_debug_control_plane/android/src/main` — 20 added raw line(s), untracked: none
- R009-BF014 contract ruling 4: not collected and not counted — no tool inside the 5-file write set can instrument it (the plugin android dir is a standalone gradle module outside kotlin/build.gradle.kts's report face; flutter test --coverage runs on the Dart VM host and never loads android Kotlin). Behavioral coverage of this face is carried by BF006's plugin JVM suite (a non-coverage guarantee). Line-by-line detail below.
- added-line detail (file:line text):
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:105` onEngineStop(oldEpoch)
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:315` synchronized(PlaneCarrier) { validateOperation(call); onEngineStop(engineEpoch) }
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:329` synchronized(PlaneCarrier) { onEngineStop(engineEpoch) }
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:568` /**
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:569` * R009-BF006 anchor — `onEngineStop(epoch); owner.release(engine);`.
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:570` *
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:571` * Invalidates THIS engine's channel face (publish gate, state observer,
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:572` * registration ledger admissions, per-key hub registrations) and releases
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:573` * the shared owner's engine reference ([SharedHubLease.release]) as one
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:574` * composite inside the caller's `synchronized(PlaneCarrier)` scope (the
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:575` * R008 statement order is kept — the per-key hiding follows the release):
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:576` * no old token, registrationId or operationId is admitted between the steps.
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:577` * Both stop paths (explicit `plane.stopHub` and engine destruction in
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:578` * [detachChannel]) run this composite, so a single engine's stop only
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:579` * drops its own usage right — the shared connection, outbox and reconnect
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:580` * stay with the remaining holders (client design §4/§5); the shared
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:581` * session stops the client only when the LAST engine reference releases.
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:582` */
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:583` private fun onEngineStop(epoch: Long): SharedHubClose? {
  - `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt:584` require(epoch == engineEpoch) { "invalid_request" }

## Denominator exclusions (ruling 3)

- `python/tests/**`
- `kotlin/src/test/**`
- `flutter_debug_control_plane/android/src/test/**`
- `flutter_debug_control_plane/example/**`
- `dart/test/**`
- `ci/**`
- `kotlin/build.gradle.kts`
- `**/pubspec.yaml`
- `.dev-flow/**`
- `PROTOCOL.md`
- `fixtures/**`

## Boundary notes

- LCOV report face = the test import closure: a lib file imported by no test would not appear in lcov.info and its added lines would silently leave the denominator (ratio inflation direction). Unreachable in this task (both LCOV ends are EMPTY); hardened anyway: an added file missing from a non-empty end's report fails loudly. Any later RC reusing this script shape for non-empty Dart/Flutter ends inherits that file-level presence check.
- JaCoCo note: applying the jacoco plugin makes the test task emit observational agent data (build/jacoco/test.exec) on every run; this alters no test outcome and never enters published artifacts. XML+HTML reports generate only on explicit jacocoTestReport invocation (not attached to build/check).

## Raw reports

- `raw/python-coverage.json` (coverage.py statements: executable = executed ∪ missing)
- `raw/kotlin-jacocoTestReport.xml` (JaCoCo line: executable mi+ci>0, covered ci>0)
- `raw/dart-lcov.info` / `raw/flutter-lcov.info` (LCOV DA: record = executable, count>0 = covered)

## Working-tree status at run time (porcelain)

```
 M .dev-flow/R009/evidence/R009-BF014-coverage/raw/dart-lcov.info
 M .dev-flow/R009/evidence/R009-BF014-coverage/raw/kotlin-jacocoTestReport.xml
 M .dev-flow/R009/evidence/R009-BF014-coverage/raw/python-coverage.json
 M .dev-flow/R009/evidence/R009-BF014-coverage/summary.json
 M .dev-flow/R009/evidence/R009-BF014-coverage/summary.md
 M .dev-flow/R009/evidence/stage-timing-ledger.json
 M .dev-flow/config.json
 M ci/ci-check-all.sh
?? .dev-flow/R008/claude-handoff-bf024-recovery.md
?? .dev-flow/R008/claude-handoff-bf025-prep.md
?? .dev-flow/R008/claude-handoff.md
?? .dev-flow/R009/contracts/R009-BF011.md
?? .dev-flow/R009/evidence/R008-BF024-integration-flutter-test.log
?? .dev-flow/R009/evidence/R009-BF010-integration-cross_stack-test.attempt1-revision-anchor.log
?? .dev-flow/R009/evidence/R009-BF010-integration-cross_stack-test.attempt2-jsondecode.log
?? .dev-flow/R009/evidence/R009-BF010-integration-cross_stack-test.attempt3-sdk-const-shadow.log
?? .dev-flow/R009/evidence/R009-BF010-smoke.attempt1-red.log
?? .dev-flow/R009/evidence/R009-BF010-smoke.attempt2-green.log
?? .dev-flow/R009/evidence/R009-BF011-attempts-disposition.txt
?? .dev-flow/R009/evidence/R009-BF011-integration-cross_stack-test.attempt1-env-console-scripts.log
?? .dev-flow/R009/evidence/R009-BF011-integration-cross_stack-test.attempt10-assert-space.log
?? .dev-flow/R009/evidence/R009-BF011-integration-cross_stack-test.attempt3-red.log
?? .dev-flow/R009/evidence/R009-BF011-integration-cross_stack-test.log
?? .dev-flow/R009/evidence/R009-BF011-override-full-ci.attempt10-assert-space.log
?? .dev-flow/R009/evidence/R009-BF011-override-full-ci.attempt3-red.log
?? .dev-flow/R009/evidence/R009-BF011-override-full-ci.attempt4-load-flaky.log
?? .dev-flow/R009/evidence/R009-BF011-override-full-ci.attempt5-thermal.log
?? .dev-flow/R009/evidence/R009-BF011-override-full-ci.attempt6-coldmachine.log
?? .dev-flow/R009/evidence/R009-BF011-override-full-ci.attempt8-sse404.log
?? .dev-flow/R009/evidence/R009-BF011-override-full-ci.attempt9-avdstorage.log
?? .dev-flow/R009/evidence/R009-BF011-override-full-ci.log
?? .dev-flow/R009/evidence/R009-BF011-smoke.log
?? .dev-flow/R009/evidence/R009-BF013-integration-cross_stack-test.attempt1-race-exposure.log
?? .dev-flow/R009/evidence/R009-BF013-integration-cross_stack-test.attempt2-metaspace.log
?? .dev-flow/R009/evidence/R009-BF013-override-full.log
?? .dev-flow/R009/evidence/R009-BF014-integration-cross_stack-test.attempt1-flaky-uriprobe.log
?? .dev-flow/R009/evidence/R009-BF014-smoke-attempts.txt
?? .dev-flow/R009/evidence/R009-BF014-smoke.attempt1-wiring-gap.log
?? .dev-flow/R009/evidence/R009-BF014-smoke.attempt2-wip-collection.log
?? .dev-flow/R009/test-overrides/R009-BF011/
```
