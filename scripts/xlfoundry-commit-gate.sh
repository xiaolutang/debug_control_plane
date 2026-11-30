#!/usr/bin/env bash
# xlfoundry-commit-gate.sh — machine gate before execute commit
# Usage: xlfoundry-commit-gate.sh <task_id> [--message <planned_commit_message> | --last-commit]
set -euo pipefail

TASK_ID="${1:-}"
PROJECT_ROOT="${XLF_PROJECT_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
PLANNED_MESSAGE=""
MESSAGE_PROVIDED=0
USE_LAST_COMMIT=0

block() {
    echo "[xlfoundry-commit-gate] BLOCKED: $1" >&2
    exit 1
}

frontmatter_value() {
    local file="$1"
    local key="$2"
    awk -F': ' -v k="$key" '
        /^---[[:space:]]*$/ { fm++; next }
        fm == 1 && $1 == k { print $2; exit }
        fm >= 2 { exit }
    ' "$file" 2>/dev/null
}

body_quality_value() {
    local file="$1"
    local key="$2"
    awk -v k="$key" '
        $0 ~ "- \\*\\*" k "\\*\\*:" {
            sub("^.*: ", "", $0); print $0; exit
        }
        $0 ~ "- " k ":" {
            sub("^.*: ", "", $0); print $0; exit
        }
    ' "$file" 2>/dev/null
}

read_visual_report_field() {
    local report="$1"
    local key="$2"
    local value
    value=$(frontmatter_value "$report" "$key")
    if [ -n "$value" ]; then
        echo "$value"
        return 0
    fi
    awk -F': *' -v k="$key" '
        $1 == k { print $2; exit }
        $1 ~ "^[[:space:]]*" k "$" {
            getline
            sub("^[[:space:]]*[-]?[[:space:]]*", "", $0)
            print $0
            exit
        }
    ' "$report" 2>/dev/null
}

confidence_ok() {
    local confidence="$1"
    python3 - "$confidence" <<'PY' 2>/dev/null
import sys
try:
    value = float(sys.argv[1])
except Exception:
    sys.exit(1)
sys.exit(0 if value >= 0.85 else 1)
PY
}

all_thresholds_pass() {
    local report="$1"
    local key value
    for key in layout_tolerance_px spacing_tolerance_px font_size_tolerance_px color_delta_e screenshot_match_threshold; do
        value=$(read_visual_report_field "$report" "$key")
        [ "$value" = "pass" ] || return 1
    done
    return 0
}

if [ -z "$TASK_ID" ]; then
    echo "Usage: xlfoundry-commit-gate.sh <task_id> [--message <planned_commit_message> | --last-commit]" >&2
    exit 2
fi

shift || true
while [ "$#" -gt 0 ]; do
    case "$1" in
        --message)
            if [ "$#" -lt 2 ]; then
                block "--message requires a planned commit message"
            fi
            shift
            PLANNED_MESSAGE="${1:-}"
            MESSAGE_PROVIDED=1
            ;;
        --last-commit)
            USE_LAST_COMMIT=1
            ;;
        *)
            block "unknown argument: $1"
            ;;
    esac
    shift || true
done

if [ "$USE_LAST_COMMIT" -eq 1 ] && [ "$MESSAGE_PROVIDED" -eq 1 ]; then
    block "--message and --last-commit are mutually exclusive"
fi

resolve_rc_id() {
    local task_id="$1"
    local best=""
    local dir candidate

    for dir in "$PROJECT_ROOT"/.dev-flow/*; do
        [ -d "$dir" ] || continue
        candidate="$(basename "$dir")"
        case "$task_id" in
            "$candidate"-*)
                if [ "${#candidate}" -gt "${#best}" ]; then
                    best="$candidate"
                fi
                ;;
        esac
    done

    if [ -n "$best" ]; then
        echo "$best"
    else
        echo "${task_id%%-*}"
    fi
}

RC_ID="$(resolve_rc_id "$TASK_ID")"
RC_DIR="${PROJECT_ROOT}/.dev-flow/${RC_ID}"
EVIDENCE_DIR="${RC_DIR}/evidence"
EVIDENCE_FILE="${EVIDENCE_DIR}/${TASK_ID}.md"
CHECKPOINT_FILE="${EVIDENCE_DIR}/execute-checkpoint.md"
TASKS_FILE=$(find "$RC_DIR" -maxdepth 1 -name '*-tasks.md' | head -1 || true)
SYSTEM_FILE="${PROJECT_ROOT}/rules/xlfoundry-system.json"

read_system_version() {
    [ -f "$SYSTEM_FILE" ] || block "missing xlfoundry system file: $SYSTEM_FILE"
    SYSTEM_FILE="$SYSTEM_FILE" python3 - <<'PY'
import json, os, sys
try:
    version = json.load(open(os.environ["SYSTEM_FILE"])).get("system_version", "")
except Exception:
    version = ""
if not version:
    sys.exit(1)
print(version)
PY
}

validate_commit_message() {
    local message="$1"
    [ -n "$message" ] || block "commit message is empty"

    echo "$message" | grep -Eq "(^|[[:space:]])${TASK_ID}([[:space:]]|$)" || \
        block "commit message missing task_id: expected=$TASK_ID"

    echo "$message" | grep -Eq '\[impl:[^] ]+ eval:[^] ]+\]' || \
        block "commit message missing provider marker: [impl:<provider> eval:<provider>]"

    expected_version=$(read_system_version 2>/dev/null) || \
        block "cannot read xlfoundry system_version from $SYSTEM_FILE"
    expected_token="xlfoundry:v${expected_version}"

    version_tokens=$(echo "$message" | grep -oE 'xlfoundry:v[0-9]+(\.[0-9]+){1,2}([.-][A-Za-z0-9]+)*' || true)
    [ -n "$version_tokens" ] || block "commit message missing xlfoundry version token: expected=$expected_token"

    token_count=$(echo "$version_tokens" | wc -l | tr -d ' ')
    [ "$token_count" = "1" ] || block "commit message must contain exactly one xlfoundry version token"

    actual_token="$version_tokens"
    [ "$actual_token" = "$expected_token" ] || \
        block "xlfoundry version mismatch: expected=$expected_token got=$actual_token"
}

[ -d "$RC_DIR" ] || block "missing RC directory: $RC_DIR"
[ -n "$TASKS_FILE" ] || block "missing tasks.md in $RC_DIR"
[ -f "$EVIDENCE_FILE" ] || block "missing evidence: $EVIDENCE_FILE"

if [ "$USE_LAST_COMMIT" -eq 1 ]; then
    PLANNED_MESSAGE=$(cd "$PROJECT_ROOT" && git log -1 --pretty=%s 2>/dev/null || true)
    MESSAGE_PROVIDED=1
fi

if [ "$MESSAGE_PROVIDED" -eq 1 ]; then
    validate_commit_message "$PLANNED_MESSAGE"
fi

domain=$(frontmatter_value "$EVIDENCE_FILE" "domain")
evidence_task_id=$(frontmatter_value "$EVIDENCE_FILE" "task_id")
evidence_rc_id=$(frontmatter_value "$EVIDENCE_FILE" "requirement_cycle")
implementer_status=$(frontmatter_value "$EVIDENCE_FILE" "implementer_status")
simplify_status=$(frontmatter_value "$EVIDENCE_FILE" "simplify_status")
evaluate_status=$(frontmatter_value "$EVIDENCE_FILE" "evaluate_status")
visual_status=$(frontmatter_value "$EVIDENCE_FILE" "visual_verify_status")
test_log_status=$(frontmatter_value "$EVIDENCE_FILE" "test_log_status")
subagent_required=$(frontmatter_value "$EVIDENCE_FILE" "subagent_required")
subagent_isolation=$(frontmatter_value "$EVIDENCE_FILE" "isolation")
subagent_provider=$(frontmatter_value "$EVIDENCE_FILE" "provider")
subagent_role=$(frontmatter_value "$EVIDENCE_FILE" "subagent_role")
execution_id=$(frontmatter_value "$EVIDENCE_FILE" "execution_id")
degraded_review=$(frontmatter_value "$EVIDENCE_FILE" "degraded_review")
degraded_reason=$(frontmatter_value "$EVIDENCE_FILE" "degraded_reason")

[ "$evidence_task_id" = "$TASK_ID" ] || block "evidence task_id mismatch: expected=$TASK_ID got=${evidence_task_id:-missing}"
[ "$evidence_rc_id" = "$RC_ID" ] || block "evidence requirement_cycle mismatch: expected=$RC_ID got=${evidence_rc_id:-missing}"
[ "$implementer_status" = "completed" ] || block "implementer_status must be completed, got ${implementer_status:-missing}"
case "$simplify_status" in
    completed|skipped) ;;
    *) block "simplify_status must be completed/skipped, got ${simplify_status:-missing}" ;;
esac
[ "$evaluate_status" = "pass" ] || block "evaluate_status must be pass, got ${evaluate_status:-missing}"

for key in implementer_status simplify_status evaluate_status visual_verify_status test_log_status; do
    fm=$(frontmatter_value "$EVIDENCE_FILE" "$key")
    body=$(body_quality_value "$EVIDENCE_FILE" "$key")
    if [ -n "$body" ] && [ -n "$fm" ] && [ "$body" != "$fm" ]; then
        block "frontmatter/body mismatch for $key: frontmatter=$fm body=$body"
    fi
done

TASK_BLOCK=$(awk -v tid="$TASK_ID" '
    $0 ~ "^## " tid "[：:]" { found=1; next }
    found && /^## / { exit }
    found { print }
' "$TASKS_FILE" 2>/dev/null || echo "")

if [ "$subagent_required" != "true" ] && echo "$TASK_BLOCK" | grep -q "subagent_required:[[:space:]]*true"; then
    subagent_required=true
fi

if [ "$subagent_required" != "true" ]; then
    for field_value in "$subagent_isolation" "$subagent_provider" "$subagent_role" "$execution_id"; do
        if [ -n "$field_value" ]; then
            subagent_required=true
            break
        fi
    done
fi

if [ "$subagent_required" = "true" ]; then
    if grep -qi "Skill[[:space:]]*(.*)[[:space:]]*loaded\\|Skill[[:space:]]*loaded" "$EVIDENCE_FILE" &&
        { [ -z "$subagent_isolation" ] || [ -z "$subagent_provider" ] || [ -z "$subagent_role" ] || [ -z "$execution_id" ]; }; then
        block "Skill loaded text is not SubagentExecutionEvidence"
    fi

    [ -n "$subagent_isolation" ] || block "missing subagent evidence field: isolation"
    [ -n "$subagent_provider" ] || block "missing subagent evidence field: provider"
    [ -n "$subagent_role" ] || block "missing subagent evidence field: subagent_role"
    [ -n "$execution_id" ] || block "missing subagent evidence field: execution_id"

    case "$subagent_isolation" in
        direct_subagent|wrapper_adapter|degraded_main_session) ;;
        *) block "invalid subagent isolation: $subagent_isolation" ;;
    esac

    case "$subagent_provider" in
        direct_subagent|claude_agent_wrapper|unavailable) ;;
        *) block "invalid subagent provider: $subagent_provider" ;;
    esac

    case "$subagent_isolation:$subagent_provider" in
        direct_subagent:direct_subagent|wrapper_adapter:claude_agent_wrapper|degraded_main_session:unavailable) ;;
        *) block "subagent isolation/provider mismatch: isolation=$subagent_isolation provider=$subagent_provider" ;;
    esac

    if [ "$subagent_isolation" = "degraded_main_session" ]; then
        [ -n "$degraded_reason" ] || block "degraded_main_session requires degraded_reason"
        case "$subagent_role" in
            *-review)
                [ "$degraded_review" = "true" ] || block "degraded review evidence requires degraded_review: true"
                ;;
        esac
    fi
fi

if echo "$TASK_BLOCK" | grep -q "test_tasks:"; then
    test_layers_domains=$(echo "$TASK_BLOCK" | awk '
        BEGIN { in_tt=0; layer=""; domain="" }
        /^[[:space:]]*- type:[[:space:]]*(unit|integration|e2e)/ {
            if (in_tt && layer != "" && domain != "") print layer ":" domain
            in_tt=1; layer="unit"; domain="backend"; next
        }
        in_tt && /^[[:space:]]*layer:/ {
            layer=$2; gsub(/["[:space:]]/, "", layer); next
        }
        in_tt && /^[[:space:]]*domain:/ {
            domain=$2; gsub(/["[:space:]]/, "", domain); next
        }
        in_tt && /^[[:space:]]*description:/ {
            if (layer != "" && domain != "") print layer ":" domain
            in_tt=0; layer=""; domain=""; next
        }
        END {
            if (in_tt && layer != "" && domain != "") print layer ":" domain
        }
    ' 2>/dev/null | sort -u || echo "")
    [ -n "$test_layers_domains" ] || test_layers_domains="unit:backend"

    for layer_domain in $test_layers_domains; do
        layer="${layer_domain%%:*}"
        test_domain="${layer_domain##*:}"
        [ -n "$layer" ] || layer="unit"
        [ -n "$test_domain" ] || test_domain="backend"

        log_file="${EVIDENCE_DIR}/${TASK_ID}-${layer}-${test_domain}-test.log"
        [ -f "$log_file" ] || block "missing test log: $log_file"
        log_status=$(frontmatter_value "$log_file" "status")
        case "$log_status" in
            pass|skipped_explicit_null) ;;
            deferred)
                reason=$(frontmatter_value "$log_file" "deferred_reason")
                case "$reason" in
                    needs_real_db|needs_real_redis|device_required|needs_secrets|ci_only|needs_external_api) ;;
                    *) block "invalid deferred_reason: ${reason:-missing}" ;;
                esac
                ;;
            *) block "test log status must be pass/skipped_explicit_null/deferred, got ${log_status:-missing}" ;;
        esac
    done
fi

case "$domain" in
    ui)
        report="${PROJECT_ROOT}/reports/visual_inspection_report.md"
        [ -f "$report" ] || report="${PROJECT_ROOT}/ai_artifacts/reports/visual_inspection_report.md"
        [ -f "$report" ] || block "missing visual report for ui task"
        report_status=$(read_visual_report_field "$report" "status")
        if [ -z "$report_status" ]; then
            report_status=$(awk '/^## Conclusion:/ {print $3; exit}' "$report" 2>/dev/null || true)
        fi
        [ "$report_status" = "PASS" ] || block "visual provider report must PASS, got ${report_status:-missing}"

        capability=$(read_visual_report_field "$report" "capability")
        [ "$capability" = "vision" ] || block "visual provider capability must be vision, got ${capability:-missing}"

        provider_self_test=$(read_visual_report_field "$report" "provider_self_test")
        [ "$provider_self_test" = "pass" ] || block "visual provider self-test must pass, got ${provider_self_test:-missing}"

        confidence=$(read_visual_report_field "$report" "confidence")
        confidence_ok "$confidence" || block "visual confidence below 0.85, got ${confidence:-missing}"

        judge_mode=$(read_visual_report_field "$report" "judge_mode")
        [ "$judge_mode" != "structure_inferred" ] || block "structure_inferred cannot be used as UI visual PASS"

        all_thresholds_pass "$report" || block "visual thresholds failed or missing"
        ;;
    *)
        case "$visual_status" in
            not_applicable|PASS|"") ;;
            *) block "non-ui visual_verify_status must be not_applicable/PASS/empty, got $visual_status" ;;
        esac
        ;;
esac

if [ -f "$CHECKPOINT_FILE" ]; then
    if grep -q "^next_pending: " "$CHECKPOINT_FILE" || grep -q "next_pending:" "$CHECKPOINT_FILE"; then
        :
    fi
else
    block "missing checkpoint: $CHECKPOINT_FILE"
fi

echo "[xlfoundry-commit-gate] ALLOWED: $TASK_ID"
