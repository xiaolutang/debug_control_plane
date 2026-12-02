#!/usr/bin/env bash
# R009-BF014 — cross-language new-code line-coverage collection (host-side gauge).
#
# Contract: .dev-flow/R009/contracts/R009-BF014.md (Implementation Scope a-f).
# Baseline ruling inherited from R009-BF013 (single source): a55d907 = the R008
# final-acceptance commit. Diff target = the WORKING TREE (the same tree the
# isolated workspace copies), rename-aware, untracked production files merged
# in whole.
#
# Ends and production scopes (ruling 2):
#   python  = python/debug_control_plane/**/*.py            (coverage.py statements)
#   kotlin  = kotlin/src/main/**/*.kt                       (JaCoCo <line> mi+ci>0)
#   dart    = dart/lib/**/*.dart                            (LCOV DA present)
#   flutter = flutter_debug_control_plane/lib/**/*.dart     (LCOV DA present)
# plugin android Kotlin (flutter_debug_control_plane/android/src/main) is a
# declared carve-out (ruling 4): no tool inside this task's write set can
# collect it; BF006's JVM suite carries its behavioral coverage. Line-by-line
# detail lands in the summary.
#
# Verdict: covered_changed/executable_changed >= 0.80 per non-empty end (hard
# constant — no override surface). A zero-added-lines end gets an explicit
# EMPTY declaration (not 0%, not 100%, not counted into any ratio). Exit 0 iff
# every non-empty end PASSes and every empty end is declared. A threshold FAIL
# also exits non-zero — AC adjudication reads the summary verdict lines, not
# this exit code (smoke semantics: a working gauge that reports FAIL is still
# a working gauge).
#
# Usage:
#   bash ci/r009-coverage.sh              # full collection + verdicts
#   bash ci/r009-coverage.sh --diff-only  # denominator dry-run (added-line sets
#                                         # only; no workspace, no collection)
#   bash ci/r009-coverage.sh --help
#
# Mechanism copy notice: the isolated-workspace construction (rsync exclusion
# list + pubspec_overrides rewrite) is copied from ci/r008-local-flutter-test.sh
# :66-78 — that helper stays read-only because its EXIT trap deletes its
# workspace before reports could be harvested, so this script builds the same
# shape itself and harvestes before cleanup.
set -euo pipefail
source_root=$(cd "$(dirname "$0")/.." && pwd -P)
cd "$source_root"

R008_BASELINE="a55d907ffc33f812e7015e49323468f398a4d0e8"
BASELINE_SUBJECT_MARKER="R008 central-hub-basic 归档"
THRESHOLD="0.80"
EVIDENCE_DIR="$source_root/.dev-flow/R009/evidence/R009-BF014-coverage"
RAW_DIR="$EVIDENCE_DIR/raw"
VENV_PYTHON="$source_root/python/.venv/bin/python"
export R008_PUB_OFFLINE="${R008_PUB_OFFLINE:-1}"

log() { printf '[coverage] %s\n' "$*"; }
die() { printf '[coverage] ERROR: %s\n' "$*" >&2; exit 1; }

if [[ "${1:-}" == "--help" || "${1:-}" == "-h" ]]; then
    sed -n '2,38p' "$0" | sed 's/^# \{0,1\}//'
    exit 0
fi
DIFF_ONLY=0
if [[ "${1:-}" == "--diff-only" ]]; then
    DIFF_ONLY=1
elif [[ $# -gt 0 ]]; then
    die "unknown argument: $1 (see --help)"
fi

# ---------------------------------------------------------------------------
# (f) tool preflight — a missing tool fails NAMING the tool
# ---------------------------------------------------------------------------
command -v git >/dev/null 2>&1 || die "required tool missing: git"
command -v fvm >/dev/null 2>&1 || die "required tool missing: fvm (ci/README: the system flutter is the OHOS branch and unusable)"
[[ -x "$VENV_PYTHON" ]] || die "required tool missing: repo venv interpreter ($VENV_PYTHON)"
"$VENV_PYTHON" -c "import pytest_cov" >/dev/null 2>&1 || die "required tool missing: pytest-cov (not importable in the repo venv)"

# ---------------------------------------------------------------------------
# (a) baseline four-element verification chain (BF013 ruling — single source)
# ---------------------------------------------------------------------------
git cat-file -e "${R008_BASELINE}^{commit}" 2>/dev/null || die "baseline commit missing: $R008_BASELINE (git cat-file -e)"
[[ "$(git rev-parse --is-shallow-repository)" == "false" ]] || die "shallow repository — the baseline history is not verifiable"
BASELINE_SUBJECT="$(git log --format=%s -1 "$R008_BASELINE")"
[[ "$BASELINE_SUBJECT" == *"$BASELINE_SUBJECT_MARKER"* ]] || die "baseline subject mismatch: $BASELINE_SUBJECT"
git merge-base --is-ancestor "$R008_BASELINE" HEAD || die "baseline $R008_BASELINE is not an ancestor of HEAD"

HEAD_SHA="$(git rev-parse HEAD)"
log "baseline=$R008_BASELINE (subject: $BASELINE_SUBJECT)"
log "head=$HEAD_SHA; diff target=working tree"

mkdir -p "$RAW_DIR"

# ---------------------------------------------------------------------------
# Environment record + tool version manifest (goes into the summary)
# ---------------------------------------------------------------------------
VERSION_BLOCK="$("$VENV_PYTHON" - <<'PYV'
from importlib.metadata import version
print("pytest=" + version("pytest"))
print("pytest-cov=" + version("pytest-cov"))
print("coverage=" + version("coverage"))
PYV
)"
FLUTTER_VERSION="$(fvm flutter --version 2>/dev/null | head -1)"
GRADLE_VERSION="$(sed -n 's/.*gradle-\([0-9][0-9.]*\)-.*/\1/p' kotlin/gradle/wrapper/gradle-wrapper.properties | head -1)"
VERSION_MANIFEST="flutter: ${FLUTTER_VERSION:-unknown}
gradle wrapper: ${GRADLE_VERSION:-unknown}
${VERSION_BLOCK}"

# ---------------------------------------------------------------------------
# (b) isolated workspace (mechanism copied from ci/r008-local-flutter-test.sh;
#     that helper stays read-only — its EXIT trap would delete the reports)
# ---------------------------------------------------------------------------
WORKSPACE=""
cleanup() {
    trap '' HUP INT TERM
    if [[ -n "$WORKSPACE" && -d "$WORKSPACE" ]]; then
        rm -rf -- "$WORKSPACE"
        log "workspace cleaned: $WORKSPACE"
    fi
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM

if [[ $DIFF_ONLY -eq 0 ]]; then
    WORKSPACE="$(mktemp -d "${TMPDIR:-/tmp}/r009-cov.XXXXXXXX")"
    log "(b) isolated workspace: $WORKSPACE (five dirs; exclusion list from ci/r008-local-flutter-test.sh:66-72)"
    rsync -a --safe-links \
        --exclude=.venv --exclude=build --exclude=.dart_tool --exclude=.gradle \
        --exclude=.kotlin --exclude=Pods --exclude=.symlinks --exclude=ephemeral \
        --exclude=.flutter-plugins-dependencies --exclude=__pycache__ --exclude=.pytest_cache \
        --exclude=.ruff_cache --exclude='*.egg-info' --exclude=dist \
        --exclude=pubspec_overrides.yaml --exclude=coverage \
        dart flutter_debug_control_plane kotlin fixtures python "$WORKSPACE/"
    # Wiring completion (attempt-1 finding): python/tests/test_hub_protocol_
    # fixtures.py:16-18 resolves REPO_ROOT as Path(__file__).parents[2] and
    # reads <root>/PROTOCOL.md for its document-vs-fixtures consistency
    # assertions. fixtures/ is already in the five-dir set above; PROTOCOL.md
    # is a repo-root single file and must ride along or the suite goes red on
    # a missing document (repo-tree rerun of the same file was 12/12 green —
    # attribution: environment wiring, not a WIP regression). Read-only copy;
    # the repo file itself is never touched.
    rsync -a --safe-links PROTOCOL.md "$WORKSPACE/"
    [[ ! -f .fvmrc ]] || cp .fvmrc "$WORKSPACE/"
    cat > "$WORKSPACE/flutter_debug_control_plane/pubspec_overrides.yaml" <<'YAML'
dependency_overrides:
  debug_control_plane:
    path: ../dart
YAML

    pub_get() {
        local dir="$1"
        if [[ "$R008_PUB_OFFLINE" == "1" ]]; then
            ( cd "$dir" && fvm flutter pub get --no-example --offline ) \
                || die "pub get failed in offline mode ($dir; set R008_PUB_OFFLINE=0 to allow network)"
        else
            ( cd "$dir" && fvm flutter pub get --no-example ) \
                || die "pub get failed ($dir)"
        fi
    }

    # -----------------------------------------------------------------------
    # (c) four real collections — collection IS test execution: a red suite
    #     fails the collection. No deferred legs: all four are host-side.
    # -----------------------------------------------------------------------
    log "(c1) python: pytest-cov in the isolated tree (PYTHONPATH pre-pends the workspace copy to shadow the venv editable finder)"
    ( cd "$WORKSPACE/python" && PYTHONPATH="$WORKSPACE/python" "$VENV_PYTHON" -m pytest tests \
        --cov=debug_control_plane \
        --cov-report="json:$RAW_DIR/python-coverage.json" \
        --cov-report=term-missing:skip-covered -q --no-header ) \
        || die "python collection failed (pytest suite red — collection is test execution)"
    [[ -s "$RAW_DIR/python-coverage.json" ]] || die "python end is non-empty but coverage.json is missing/empty (not executed != 100%)"
    log "(c1) python suite green; raw report harvested"

    log "(c2) kotlin: gradle jacocoTestReport (HUB_TEST_PYTHON resolves the repo venv via build.gradle.kts :85-86 — the workspace has no .venv)"
    ( cd "$WORKSPACE/kotlin" && HUB_TEST_PYTHON="$VENV_PYTHON" ./gradlew jacocoTestReport --console=plain ) \
        || die "kotlin collection failed (gradle jacocoTestReport: task missing or suite red)"
    JACOCO_XML="$(find "$WORKSPACE/kotlin/build/reports/jacoco" -name 'jacocoTestReport.xml' 2>/dev/null | head -1 || true)"
    [[ -n "$JACOCO_XML" ]] || die "kotlin end is non-empty but jacocoTestReport.xml is missing (not executed != 100%)"
    cp "$JACOCO_XML" "$RAW_DIR/kotlin-jacocoTestReport.xml"
    log "(c2) kotlin suite green; raw report harvested"

    log "(c3) dart: fvm flutter test --coverage (R008_PUB_OFFLINE=$R008_PUB_OFFLINE)"
    pub_get "$WORKSPACE/dart"
    ( cd "$WORKSPACE/dart" && fvm flutter test --no-pub --coverage ) \
        || die "dart collection failed (flutter test suite red — collection is test execution)"
    [[ -s "$WORKSPACE/dart/coverage/lcov.info" ]] || die "dart report missing: coverage/lcov.info"
    cp "$WORKSPACE/dart/coverage/lcov.info" "$RAW_DIR/dart-lcov.info"
    log "(c3) dart suite green; raw report harvested"

    log "(c4) flutter plugin package: fvm flutter test --coverage"
    pub_get "$WORKSPACE/flutter_debug_control_plane"
    ( cd "$WORKSPACE/flutter_debug_control_plane" && fvm flutter test --no-pub --coverage ) \
        || die "flutter collection failed (flutter test suite red — collection is test execution)"
    [[ -s "$WORKSPACE/flutter_debug_control_plane/coverage/lcov.info" ]] || die "flutter report missing: coverage/lcov.info"
    cp "$WORKSPACE/flutter_debug_control_plane/coverage/lcov.info" "$RAW_DIR/flutter-lcov.info"
    log "(c4) flutter suite green; raw report harvested"
fi

# ---------------------------------------------------------------------------
# (d)+(e) diff -> added-line sets -> intersect with tool-native executable
# lines -> per-end verdicts -> summary. Runs in the repo venv (stdlib only).
# ---------------------------------------------------------------------------
COV_REPO="$source_root" COV_BASELINE="$R008_BASELINE" COV_WS="$WORKSPACE" \
COV_RAW="$RAW_DIR" COV_OUT="$EVIDENCE_DIR" COV_THRESHOLD="$THRESHOLD" \
COV_HEAD="$HEAD_SHA" COV_DIFF_ONLY="$DIFF_ONLY" \
COV_VERSIONS="$VERSION_MANIFEST" \
COV_PUB_OFFLINE="$R008_PUB_OFFLINE" \
"$VENV_PYTHON" <<'PYCOMPUTE'
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

repo = Path(os.environ["COV_REPO"])
baseline = os.environ["COV_BASELINE"]
ws = os.environ["COV_WS"]
raw = Path(os.environ["COV_RAW"])
out = Path(os.environ["COV_OUT"])
threshold = os.environ["COV_THRESHOLD"]
head = os.environ["COV_HEAD"]
diff_only = os.environ["COV_DIFF_ONLY"] == "1"
versions = os.environ["COV_VERSIONS"]
pub_offline = os.environ["COV_PUB_OFFLINE"]

# threshold 0.80 compared exactly via integers: c/d >= 4/5  <=>  5c >= 4d
NUM, DEN = 4, 5


def git(*args):
    r = subprocess.run(["git", "-c", "core.quotepath=false", *args],
                       cwd=repo, check=True, capture_output=True, text=True)
    return r.stdout


def parse_diff(text):
    """{new_path: [(lineno, text)]} from `git diff -M --unified=0` output.

    Pure renames carry no hunks and produce no added lines (rename-aware);
    removed lines never advance the new-side counter; unified=0 emits no
    context lines.
    """
    files = {}
    current = None
    new_line = 0
    for line in text.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
            files.setdefault(current, [])
        elif line.startswith("+++ "):  # "+++ /dev/null" (deleted file)
            current = None
        elif line.startswith("@@"):
            m = re.search(r"\+(\d+)(?:,(\d+))?", line)
            new_line = int(m.group(1))
        elif current is not None and line.startswith("+"):
            files[current].append((new_line, line[1:]))
            new_line += 1
    return files


ENDS = {
    "python":  {"pathspec": "python/debug_control_plane", "ext": ".py"},
    "kotlin":  {"pathspec": "kotlin/src/main", "ext": ".kt"},
    "dart":    {"pathspec": "dart/lib", "ext": ".dart"},
    "flutter": {"pathspec": "flutter_debug_control_plane/lib", "ext": ".dart"},
}
CARVEOUT = "flutter_debug_control_plane/android/src/main"

added = {}
diff_proof = {}
for end, cfg in ENDS.items():
    d = parse_diff(git("diff", baseline, "-M", "--unified=0", "--", cfg["pathspec"]))
    untracked = [l for l in git("ls-files", "--others", "--exclude-standard",
                                "--", cfg["pathspec"]).splitlines() if l.strip()]
    for f in untracked:  # untracked production files merge in whole
        p = repo / f
        d.setdefault(f, [(i, t) for i, t in enumerate(p.read_text().splitlines(), start=1)])
    d = {f: v for f, v in d.items() if f.endswith(cfg["ext"])}
    added[end] = d
    diff_proof[end] = {
        "diff_command": f"git diff {baseline} -M --unified=0 -- {cfg['pathspec']}",
        "changed_files": len(d),
        "added_lines_total": sum(len(v) for v in d.values()),
        "untracked_files": untracked,
    }

carve = parse_diff(git("diff", baseline, "-M", "--unified=0", "--", CARVEOUT))
carve_untracked = [l for l in git("ls-files", "--others", "--exclude-standard",
                                  "--", CARVEOUT).splitlines() if l.strip()]
carve_detail = []
for f, lns in sorted(carve.items()):
    if f.endswith(".kt"):
        carve_detail.extend({"file": f, "line": ln, "text": tx} for ln, tx in lns)

if diff_only:
    print("[coverage] --diff-only denominator dry-run (no reports consulted)")
    for end in ENDS:
        p = diff_proof[end]
        print(f"[coverage] {end}: changed_files={p['changed_files']} "
              f"added_lines_total={p['added_lines_total']} untracked={p['untracked_files']}")
        for f, v in sorted(added[end].items()):
            print(f"[coverage]   {f}: +{len(v)}")
    print(f"[coverage] carve-out ({CARVEOUT}): {len(carve_detail)} added line(s), untracked={carve_untracked}")
    print("[coverage] OVERALL: DRY-RUN-ONLY (no verdicts)")
    sys.exit(0)

# ---- report loaders (tool-native executable-line semantics) ----------------

def load_coverage_json(path):
    """coverage.py statements: executable = executed ∪ missing; covered = executed.
    Keys normalize to repo-relative (python/...). Measured-tree self-check runs on
    the RAW keys first: absolute keys must sit under the workspace prefix; cwd-
    relative keys (pytest-cov json form) must not escape the workspace cwd via
    '../' — that is the signature of the venv editable finder hijacking the
    import back to the repo tree (contract known-constraint 3)."""
    data = json.loads(path.read_text())
    ws_python = f"{ws}/python/"
    for f in data["files"]:
        if f.startswith("/") and not f.startswith(ws_python):
            print(f"[coverage] ERROR: measured-tree self-check failed: raw key {f} is an "
                  f"absolute path outside the workspace prefix {ws_python}", file=sys.stderr)
            sys.exit(1)
        if f.startswith("../"):
            print(f"[coverage] ERROR: measured-tree self-check failed: raw key {f} escapes "
                  f"the workspace cwd — the editable finder hijacked the import", file=sys.stderr)
            sys.exit(1)
    files = {}
    for f, info in data["files"].items():
        exe = set(info["executed_lines"]) | set(info["missing_lines"])
        cov = set(info["executed_lines"])
        if f.startswith(ws_python):
            key = "python/" + f[len(ws_python):]
        elif f.startswith("/"):
            continue  # absolute outside the workspace — already failed the self-check above
        else:
            key = "python/" + f  # cwd-relative key (pytest-cov json form, cwd=<ws>/python)
        files[key] = (exe, cov)
    return files


def load_jacoco(path):
    """JaCoCo XML: <line> present means executable (mi+ci>0); ci>0 means covered.
    Path rebuild: kotlin/src/main/kotlin/<package>/<sourcefile>."""
    files = {}
    for pkg in ET.parse(path).getroot().iter("package"):
        for sf in pkg.iter("sourcefile"):
            exe, cov = set(), set()
            for ln in sf.iter("line"):
                nr, mi, ci = int(ln.get("nr")), int(ln.get("mi")), int(ln.get("ci"))
                if mi + ci > 0:
                    exe.add(nr)
                    if ci > 0:
                        cov.add(nr)
            rel = "/".join(x for x in ("kotlin/src/main/kotlin", pkg.get("name") or "", sf.get("name")) if x)
            files[rel] = (exe, cov)
    return files


def load_lcov(path, pkgdir):
    """LCOV: a DA record means the line is instrumented=executable; count>0 means covered.
    SF keys normalized to repo-relative (<pkgdir>/lib/...)."""
    files = {}
    cur = None
    for line in path.read_text().splitlines():
        if line.startswith("SF:"):
            sf = line[3:].strip()
            if sf.startswith("file://"):
                sf = unquote(urlparse(sf).path)
            cur = sf
            files.setdefault(cur, (set(), set()))
        elif line.startswith("DA:") and cur is not None:
            nr, cnt = line[3:].split(",")[:2]
            exe, cov = files[cur]
            exe.add(int(nr))
            if int(cnt) > 0:
                cov.add(int(nr))
    ws_prefix = f"{ws}/{pkgdir}/"
    norm = {}
    for sf, (exe, cov) in files.items():
        if sf.startswith(ws_prefix):
            key = f"{pkgdir}/{sf[len(ws_prefix):]}"
        elif sf.startswith("lib/"):
            key = f"{pkgdir}/{sf}"
        elif sf.startswith("/"):
            continue  # absolute but not our workspace — not our measured tree
        else:
            key = f"{pkgdir}/{sf}"
        norm[key] = (exe, cov)
    return norm


reports = {
    "python": load_coverage_json(raw / "python-coverage.json"),
    "kotlin": load_jacoco(raw / "kotlin-jacocoTestReport.xml"),
    "dart": load_lcov(raw / "dart-lcov.info", "dart"),
    "flutter": load_lcov(raw / "flutter-lcov.info", "flutter_debug_control_plane"),
}
# (The python measured-tree self-check lives inside load_coverage_json, where it
# runs on the RAW report keys — absolute keys must carry the workspace prefix,
# cwd-relative keys must not escape via '../'. Normalized keys are not usable
# for that check.)

results = {}
overall_pass = True
empty_declarations = []
for end in ENDS:
    a = added[end]
    added_total = sum(len(v) for v in a.values())
    entry = {
        "added_files": {f: len(v) for f, v in sorted(a.items())},
        "added_lines_total": added_total,
        "diff_proof": diff_proof[end],
    }
    if added_total == 0:
        entry["verdict"] = "EMPTY"
        entry["declaration"] = (
            f"{diff_proof[end]['diff_command']} produced zero added lines and "
            f"git ls-files --others --exclude-standard over the scope found no untracked "
            f"production files — the {end} production scope carries no R009 delta at "
            f"collection time. EMPTY is declared, not scored: this end is neither 0% nor "
            f"100% and does not enter any ratio. The end's suite still ran green as part "
            f"of the collection chain (its raw report is retained). Adjudicator "
            f"confirmation required (tasks.md scenario 4)."
        )
        empty_declarations.append(end)
        print(f"[coverage] {end}: EMPTY (declaration)")
        results[end] = entry
        continue

    rep = reports[end]
    exe_changed = 0
    cov_changed = 0
    per_file = {}
    missing = []
    for f, lns in sorted(a.items()):
        if f not in rep:
            # File-level presence check (contract Q9 boundary hardening): an
            # added file absent from the tool report must FAIL loudly — the
            # LCOV import closure can otherwise silently shrink the denominator.
            missing.append(f)
            continue
        exe_set, cov_set = rep[f]
        line_nos = {ln for ln, _ in lns}
        e = len(line_nos & exe_set)
        c = len(line_nos & cov_set)
        exe_changed += e
        cov_changed += c
        per_file[f] = {"added_raw": len(line_nos), "executable_changed": e, "covered_changed": c}
    if missing:
        print(f"[coverage] ERROR: {end} end: added file(s) missing from the tool report — "
              f"NOT silently dropped from the denominator: {missing}", file=sys.stderr)
        sys.exit(1)

    if exe_changed == 0:
        entry["verdict"] = "NO_EXECUTABLE"
        entry["executable_changed"] = 0
        entry["covered_changed"] = 0
        entry["declaration"] = (
            f"{end}: {added_total} added line(s) intersect zero tool-executable lines "
            f"(non-executable-only delta, e.g. comments/docstrings). Declared, not "
            f"scored: neither 0% nor 100%, does not enter any ratio."
        )
        empty_declarations.append(end)
        print(f"[coverage] {end}: covered_changed=0 executable_changed=0 ratio=n/a -> NO_EXECUTABLE (declaration)")
        results[end] = entry
        continue

    ok = cov_changed * DEN >= exe_changed * NUM
    ratio = cov_changed / exe_changed
    entry["verdict"] = "PASS" if ok else "FAIL"
    entry["executable_changed"] = exe_changed
    entry["covered_changed"] = cov_changed
    entry["ratio"] = round(ratio, 6)
    entry["per_file"] = per_file
    if not ok:
        overall_pass = False
    print(f"[coverage] {end}: covered_changed={cov_changed} executable_changed={exe_changed} "
          f"ratio={ratio:.4f} -> {'PASS' if ok else 'FAIL'} (threshold {threshold})")
    results[end] = entry

status_lines = git("status", "--porcelain").splitlines()

summary = {
    "task_id": "R009-BF014",
    "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "baseline": baseline,
    "baseline_subject_confirmed": True,
    "head": head,
    "diff_target": "working tree",
    "working_tree_status_porcelain": status_lines,
    "threshold": float(threshold),
    "threshold_note": "hard constant in ci/r009-coverage.sh; no override surface",
    "tool_versions": dict(
        line.split(": ", 1) for line in versions.splitlines() if ": " in line
    ),
    "pub_offline": pub_offline,
    "ends": results,
    "empty_declarations": empty_declarations,
    "carve_out": {
        "scope": CARVEOUT,
        "ruling": "R009-BF014 contract ruling 4: not collected and not counted — no tool "
                  "inside the 5-file write set can instrument it (the plugin android dir is "
                  "a standalone gradle module outside kotlin/build.gradle.kts's report face; "
                  "flutter test --coverage runs on the Dart VM host and never loads android "
                  "Kotlin). Behavioral coverage of this face is carried by BF006's plugin JVM "
                  "suite (a non-coverage guarantee). Line-by-line detail below.",
        "added_lines_raw": len(carve_detail),
        "added_untracked_files": carve_untracked,
        "added_lines_detail": carve_detail,
    },
    "exclusion_list": {
        "ruling": "R009-BF014 contract ruling 3: tests/gauges/build scripts never enter the denominator",
        "excluded": [
            "python/tests/**", "kotlin/src/test/**",
            "flutter_debug_control_plane/android/src/test/**",
            "flutter_debug_control_plane/example/**", "dart/test/**",
            "ci/**", "kotlin/build.gradle.kts", "**/pubspec.yaml",
            ".dev-flow/**", "PROTOCOL.md", "fixtures/**",
        ],
    },
    "boundary_notes": [
        "LCOV report face = the test import closure: a lib file imported by no test would "
        "not appear in lcov.info and its added lines would silently leave the denominator "
        "(ratio inflation direction). Unreachable in this task (both LCOV ends are EMPTY); "
        "hardened anyway: an added file missing from a non-empty end's report fails loudly. "
        "Any later RC reusing this script shape for non-empty Dart/Flutter ends inherits that "
        "file-level presence check.",
        "JaCoCo note: applying the jacoco plugin makes the test task emit observational agent "
        "data (build/jacoco/test.exec) on every run; this alters no test outcome and never "
        "enters published artifacts. XML+HTML reports generate only on explicit "
        "jacocoTestReport invocation (not attached to build/check).",
    ],
}
out.mkdir(parents=True, exist_ok=True)
(out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")

md = []
md.append("# R009-BF014 Coverage Summary")
md.append("")
md.append(f"- generated_at: {summary['generated_at']}")
md.append(f"- baseline (R008 final acceptance, BF013 ruling): `{baseline}`")
md.append(f"- HEAD at run: `{head}` — diff target: working tree")
md.append(f"- threshold: {threshold} (hard constant, no override surface)")
md.append(f"- R008_PUB_OFFLINE: {pub_offline}")
md.append("")
md.append("## Tool versions")
md.append("")
md.append("```")
md.append(versions.rstrip())
md.append("```")
md.append("")
md.append("## Verdicts")
md.append("")
md.append("```")
for end in ENDS:
    r = results[end]
    if r["verdict"] == "EMPTY":
        md.append(f"[coverage] {end}: EMPTY (declaration)")
    elif r["verdict"] == "NO_EXECUTABLE":
        md.append(f"[coverage] {end}: covered_changed=0 executable_changed=0 ratio=n/a -> NO_EXECUTABLE (declaration)")
    else:
        md.append(f"[coverage] {end}: covered_changed={r['covered_changed']} "
                  f"executable_changed={r['executable_changed']} ratio={r['ratio']:.4f} "
                  f"-> {r['verdict']} (threshold {threshold})")
md.append("```")
md.append("")
for end in ENDS:
    r = results[end]
    md.append(f"### {end}")
    md.append("")
    md.append(f"- diff proof: `{r['diff_proof']['diff_command']}` -> "
              f"{r['diff_proof']['changed_files']} changed file(s), "
              f"{r['diff_proof']['added_lines_total']} added line(s), "
              f"untracked: {r['diff_proof']['untracked_files'] or 'none'}")
    if r["verdict"] in ("EMPTY", "NO_EXECUTABLE"):
        md.append(f"- verdict: **{r['verdict']}** (declaration)")
        md.append(f"- declaration: {r['declaration']}")
    else:
        md.append(f"- verdict: **{r['verdict']}** — covered_changed={r['covered_changed']} / "
                  f"executable_changed={r['executable_changed']} (ratio {r['ratio']:.4f})")
        md.append("")
        md.append("| file | added_raw | executable_changed | covered_changed | ratio |")
        md.append("|------|-----------|--------------------|-----------------|-------|")
        for f, p in r["per_file"].items():
            fr = (f"{p['covered_changed'] / p['executable_changed']:.4f}" if p["executable_changed"] else "n/a")
            md.append(f"| `{f}` | {p['added_raw']} | {p['executable_changed']} | {p['covered_changed']} | {fr} |")
    md.append("")
md.append("## Carve-out: plugin android Kotlin (ruling 4)")
md.append("")
md.append(f"- scope: `{CARVEOUT}` — {len(carve_detail)} added raw line(s), "
          f"untracked: {carve_untracked or 'none'}")
md.append(f"- {summary['carve_out']['ruling']}")
md.append("- added-line detail (file:line text):")
for d in carve_detail:
    md.append(f"  - `{d['file']}:{d['line']}` {d['text'].strip()[:100]}")
md.append("")
md.append("## Denominator exclusions (ruling 3)")
md.append("")
for x in summary["exclusion_list"]["excluded"]:
    md.append(f"- `{x}`")
md.append("")
md.append("## Boundary notes")
md.append("")
for n in summary["boundary_notes"]:
    md.append(f"- {n}")
md.append("")
md.append("## Raw reports")
md.append("")
md.append("- `raw/python-coverage.json` (coverage.py statements: executable = executed ∪ missing)")
md.append("- `raw/kotlin-jacocoTestReport.xml` (JaCoCo line: executable mi+ci>0, covered ci>0)")
md.append("- `raw/dart-lcov.info` / `raw/flutter-lcov.info` (LCOV DA: record = executable, count>0 = covered)")
md.append("")
md.append("## Working-tree status at run time (porcelain)")
md.append("")
md.append("```")
md.extend(status_lines if status_lines else ["(clean)"])
md.append("```")
(out / "summary.md").write_text("\n".join(md) + "\n")

print(f"[coverage] summary written: {out}/summary.json + {out}/summary.md")
if empty_declarations:
    print(f"[coverage] empty-denominator declarations present for: {', '.join(empty_declarations)} "
          f"(adjudicator confirmation required — tasks.md scenario 4)")
if overall_pass:
    print("[coverage] OVERALL: PASS (all non-empty ends >= threshold, all empty ends declared)")
    sys.exit(0)
print("[coverage] OVERALL: FAIL (at least one non-empty end below threshold — see verdict lines above)")
sys.exit(1)
PYCOMPUTE
