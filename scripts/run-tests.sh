#!/bin/bash
# run-tests.sh — 读 config.json project_capabilities 按 layer.domain 执行测试
# 用法（v2 推荐）: run-tests.sh <task_id> <layer> <domain>
# 用法（v1 兼容）: run-tests.sh <task_id> <domain>   # 默认 layer=unit
# layer: unit | integration | e2e
# domain: backend | frontend | flutter | android | ios | cross_stack | full
# 输出: .dev-flow/R{active_rc}/evidence/{task_id}-{layer}-{domain}-test.log
set -uo pipefail

# ============================================================
# 1. 参数解析（v2 三参数 + v1 两参数兼容）
# ============================================================
TASK_ID="${1:-}"
LAYER="${2:-}"
DOMAIN="${3:-}"

# v1 兼容：旧调用 run-tests.sh <task_id> <domain> 默认 layer=unit
if [ -z "$DOMAIN" ] && [ -n "$LAYER" ]; then
    DOMAIN="$LAYER"
    LAYER="unit"
fi

if [ -z "$TASK_ID" ] || [ -z "$LAYER" ] || [ -z "$DOMAIN" ]; then
    echo "用法: run-tests.sh <task_id> <layer> <domain>"
    echo "  task_id  任务 ID，如 R085-PATCH01-BF006"
    echo "  layer    unit | integration | e2e"
    echo "  domain   backend | frontend | flutter | android | ios | cross_stack | full"
    echo "（v1 兼容：run-tests.sh <task_id> <domain> 等价于 layer=unit）"
    exit 1
fi

if [[ ! "$TASK_ID" =~ ^[A-Za-z0-9][A-Za-z0-9_-]*-[A-Za-z][A-Za-z0-9]*$ ]]; then
    echo "[run-tests] ERROR: task_id 非法: $TASK_ID" >&2
    exit 1
fi

# 校验 layer 枚举
case "$LAYER" in
    unit|integration|e2e) ;;
    *)
        echo "[run-tests] ERROR: layer 须为 unit|integration|e2e，收到: $LAYER" >&2
        exit 1
        ;;
esac

# 校验 domain 枚举
case "$DOMAIN" in
    backend|frontend|flutter|android|ios|cross_stack|full) ;;
    *)
        echo "[run-tests] ERROR: domain 非法: $DOMAIN" >&2
        echo "  合法值: backend | frontend | flutter | android | ios | cross_stack | full" >&2
        exit 1
        ;;
esac

# ============================================================
# 2. 定位项目根 + 读 config
# ============================================================
if [ -n "${CLAUDE_PROJECT_DIR:-}" ]; then
    PROJECT_ROOT="$CLAUDE_PROJECT_DIR"
elif [ -n "${GEMINI_PROJECT_DIR:-}" ]; then
    PROJECT_ROOT="$GEMINI_PROJECT_DIR"
else
    PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fi

CONFIG_FILE="${PROJECT_ROOT}/.dev-flow/config.json"

if [ ! -f "$CONFIG_FILE" ]; then
    echo "[run-tests] ERROR: config.json 不存在: $CONFIG_FILE" >&2
    exit 1
fi

# ============================================================
# 3. 从 config.json 读 active_rc + project_capabilities（按 schema_version 分流）
# ============================================================
export CONFIG_FILE
export LAYER
export DOMAIN
export TASK_ID
export PROJECT_ROOT

READ_CONFIG_SCRIPT='
import json, os, sys

config_file = os.environ["CONFIG_FILE"]
layer = os.environ["LAYER"]
domain = os.environ["DOMAIN"]

try:
    d = json.load(open(config_file))
except Exception as e:
    print(f"ERROR|config.json 解析失败: {e}", file=sys.stderr)
    sys.exit(1)

rc_id = d.get("active_rc", "")
if not rc_id:
    print("ERROR|active_rc 为空", file=sys.stderr)
    sys.exit(1)

caps = d.get("project_capabilities")
if not caps:
    print("ERROR|config.json 缺 project_capabilities 段", file=sys.stderr)
    sys.exit(1)

schema_version = caps.get("schema_version", 1)
tests = caps.get("tests")
if tests is None:
    # tests 整段为 null（项目声明"无任何测试"）→ 放行（design-review 会质疑）
    print(f"SKIP_EXPLICIT_NULL|{rc_id}")
    sys.exit(0)
if not isinstance(tests, dict):
    print(f"ERROR|tests 段类型异常: {type(tests).__name__}（期望 object 或 null）", file=sys.stderr)
    sys.exit(1)

if schema_version == 2:
    # v2_layered 分层路径
    layer_tests = tests.get(layer)
    if layer_tests is None and layer not in tests:
        # 整个 layer 键不存在 → 隐式缺失
        print(f"ERROR|tests.{layer} 整层不存在（隐式缺失，须在 config.json 显式声明 null 或补命令）", file=sys.stderr)
        sys.exit(1)
    if layer_tests is None:
        # 显式 null → 跳过
        print(f"SKIP_EXPLICIT_NULL|{rc_id}")
        sys.exit(0)
    domain_tests = layer_tests.get(domain, "NOT_FOUND")
    if domain_tests == "NOT_FOUND":
        # domain 键不存在 → 隐式缺失
        print(f"ERROR|tests.{layer}.{domain} 键不存在（隐式缺失）", file=sys.stderr)
        sys.exit(1)
    if domain_tests is None:
        # 没有默认命令，交给 shell 选择该任务的 override 或写跳过日志。
        print(rc_id)
        sys.exit(0)
    # object → 执行
    command = domain_tests.get("command", "")
    setup = domain_tests.get("setup", "")
    teardown = domain_tests.get("teardown", "")
    requires = domain_tests.get("requires", [])
    if not command:
        print(f"ERROR|tests.{layer}.{domain}.command 为空", file=sys.stderr)
        sys.exit(1)
    # 输出（换行分隔）
    print(rc_id)
    print(command)
    print(setup)
    print(teardown)
    print("|".join(requires))
else:
    # v1_flat 兼容路径（兜底，理论上 implementer BF002 先升级了）
    domain_tests = tests.get(domain)
    if domain_tests is None and domain not in tests:
        print(f"ERROR|tests.{domain} 不存在（v1 schema）", file=sys.stderr)
        sys.exit(1)
    if domain_tests is None:
        print(f"SKIP_EXPLICIT_NULL|{rc_id}")
        sys.exit(0)
    command = domain_tests.get("command", "")
    setup = domain_tests.get("setup", "")
    teardown = domain_tests.get("teardown", "")
    if not command:
        print(f"ERROR|tests.{domain}.command 为空（v1 schema）", file=sys.stderr)
        sys.exit(1)
    print(rc_id)
    print(command)
    print(setup)
    print(teardown)
    print("")
'

CONFIG_OUTPUT=$(python3 -c "$READ_CONFIG_SCRIPT" 2>&1)
PY_EXIT=$?

# Python 退出码非 0 → 错误
if [ "$PY_EXIT" -ne 0 ]; then
    echo "[run-tests] $CONFIG_OUTPUT" >&2
    exit 1
fi

# 整个 tests/layer 为 null、v1 flat null 继续按原规则跳过。
ALLOW_OVERRIDE=true
case "$CONFIG_OUTPUT" in
    SKIP_EXPLICIT_NULL\|*)
        ALLOW_OVERRIDE=false
        CONFIG_OUTPUT="${CONFIG_OUTPUT#SKIP_EXPLICIT_NULL|}"
        ;;
esac

# 解析配置输出（换行分隔，第 5 行是 requires 数组 join |）
RC_ID=$(echo "$CONFIG_OUTPUT" | sed -n '1p')
TEST_CMD=$(echo "$CONFIG_OUTPUT" | sed -n '2p')
SETUP_CMD=$(echo "$CONFIG_OUTPUT" | sed -n '3p')
TEARDOWN_CMD=$(echo "$CONFIG_OUTPUT" | sed -n '4p')
REQUIRES=$(echo "$CONFIG_OUTPUT" | sed -n '5p')

EVIDENCE_DIR="${PROJECT_ROOT}/.dev-flow/${RC_ID}/evidence"
LOG_FILE="${EVIDENCE_DIR}/${TASK_ID}-${LAYER}-${DOMAIN}-test.log"
OVERRIDE_TEST_SCRIPT="${PROJECT_ROOT}/.dev-flow/${RC_ID}/test-overrides/${TASK_ID}/${LAYER}-${DOMAIN}.sh"
TEST_COMMAND_SOURCE="project_capabilities.tests.${LAYER}.${DOMAIN}"
USE_OVERRIDE_TEST=false

mkdir -p "$EVIDENCE_DIR" || exit 2

if [ "$ALLOW_OVERRIDE" = true ] && [ -f "$OVERRIDE_TEST_SCRIPT" ]; then
    USE_OVERRIDE_TEST=true
    TEST_CMD="bash ${OVERRIDE_TEST_SCRIPT#$PROJECT_ROOT/}"
    TEST_COMMAND_SOURCE=".dev-flow/${RC_ID}/test-overrides/${TASK_ID}/${LAYER}-${DOMAIN}.sh"
elif [ -z "$TEST_CMD" ]; then
    {
        echo "---"
        echo "type: test-log"
        echo "task_id: ${TASK_ID}"
        echo "layer: ${LAYER}"
        echo "domain: ${DOMAIN}"
        echo "run_at: $(date -u +"%Y-%m-%dT%H:%M:%SZ")"
        echo "status: skipped_explicit_null"
        echo "exit_code: 0"
        echo "deferred_reason: "
        echo "---"
        echo ""
        echo "# Test Log: ${TASK_ID} (${LAYER}.${DOMAIN})"
        echo ""
        echo "本项目 config.json 显式声明 \`tests.${LAYER}.${DOMAIN} = null\`（无此层测试），按规则跳过。"
    } > "$LOG_FILE" || exit 2
    echo "[run-tests] task=${TASK_ID} ${LAYER}.${DOMAIN} status=skipped_explicit_null（显式 null，放行）" >&2
    echo "[run-tests] 日志已写入: ${LOG_FILE}" >&2
    exit 0
fi

# ============================================================
# 3.5 cross_stack requires 预检查（BF006.3）
#     仅 cross_stack domain 触发；依赖未就绪 → status=setup_failed
# ============================================================
check_requires() {
    if [ "$DOMAIN" != "cross_stack" ]; then
        return 0
    fi
    if [ -z "$REQUIRES" ]; then
        return 0
    fi
    # 按 | 分隔的 requires 数组
    OLD_IFS="$IFS"
    IFS='|'
    for req in $REQUIRES; do
        [ -z "$req" ] && continue
        case "$req" in
            backend_up)
                # 健康端点检查（默认 localhost:8080/health）
                if ! curl -sf http://localhost:8080/health >/dev/null 2>&1; then
                    IFS="$OLD_IFS"
                    return 1
                fi
                ;;
            frontend_built)
                if [ ! -f "${PROJECT_ROOT}/dist/index.html" ]; then
                    IFS="$OLD_IFS"
                    return 1
                fi
                ;;
        esac
    done
    IFS="$OLD_IFS"
    return 0
}

# ============================================================
# 4. 执行 setup → test → teardown
# ============================================================
TIMESTAMP=$(date -u +"%Y-%m-%dT%H:%M:%SZ")

DEFERRED_REASON=""

# 先做 requires 预检查（仅 cross_stack）
if ! check_requires; then
    STATUS="setup_failed"
    TEST_EXIT=1
    PASSED="0"
    FAILED="0"
    SETUP_EXIT="N/A"
    SETUP_RAW=""
    TEST_RAW="cross_stack requires 依赖未就绪（backend_up / frontend_built 检查失败）"
    TEARDOWN_EXIT="N/A"
    TEARDOWN_RAW=""
    RAW_TAIL="$TEST_RAW"
else
    SETUP_EXIT="N/A"
    SETUP_RAW=""
    if [ -n "$SETUP_CMD" ]; then
        SETUP_RAW=$(cd "$PROJECT_ROOT" && eval "$SETUP_CMD" 2>&1) || SETUP_EXIT=$?
        [ "$SETUP_EXIT" = "N/A" ] && SETUP_EXIT=0
    fi

    # 执行 test 命令，捕获输出
    if [ "$USE_OVERRIDE_TEST" = "true" ]; then
        # 保留原始字节，避免 shell 命令替换吞掉额外换行、NUL 后误认延期标记。
        OVERRIDE_OUTPUT=$(mktemp "${TMPDIR:-/tmp}/xlf-run-tests.XXXXXXXX") || exit 2
        trap 'rm -f "$OVERRIDE_OUTPUT"' EXIT
        (cd "$PROJECT_ROOT" && bash "$OVERRIDE_TEST_SCRIPT") > "$OVERRIDE_OUTPUT" 2>&1 && TEST_EXIT=0 || TEST_EXIT=$?
        TEST_RAW=$(cat "$OVERRIDE_OUTPUT")
    else
        TEST_RAW=$(cd "$PROJECT_ROOT" && eval "$TEST_CMD" 2>&1) && TEST_EXIT=0 || TEST_EXIT=$?
    fi

    TEARDOWN_EXIT="N/A"
    TEARDOWN_RAW=""
    if [ -n "$TEARDOWN_CMD" ]; then
        TEARDOWN_RAW=$(cd "$PROJECT_ROOT" && eval "$TEARDOWN_CMD" 2>&1) || TEARDOWN_EXIT=$?
        [ "$TEARDOWN_EXIT" = "N/A" ] && TEARDOWN_EXIT=0
    fi

    # 解析 passed/failed（通用正则）
    PASSED="unknown"
    FAILED="unknown"
    if [ -n "$TEST_RAW" ]; then
        PASSED=$(echo "$TEST_RAW" | grep -oiE '[0-9]+ passed' | tail -1 | grep -oE '[0-9]+' || echo "unknown")
        FAILED=$(echo "$TEST_RAW" | grep -oiE '[0-9]+ failed' | tail -1 | grep -oE '[0-9]+' || echo "0")
        # flutter test 特殊处理: "All tests passed!" 无数字
        if [ "$PASSED" = "unknown" ] && echo "$TEST_RAW" | grep -qi "all tests passed"; then
            PASSED="all"
            FAILED="0"
        fi
    fi

    # 确定 status
    if [ "$TEST_EXIT" -eq 0 ]; then
        STATUS="pass"
    elif [[ "$USE_OVERRIDE_TEST" == true && "$TEST_EXIT" == 77 &&
            ( "$SETUP_EXIT" == 0 || "$SETUP_EXIT" == N/A ) &&
            ( "$TEARDOWN_EXIT" == 0 || "$TEARDOWN_EXIT" == N/A ) ]] &&
         { cmp -s "$OVERRIDE_OUTPUT" <(printf '%s\n' 'XLF_DEFERRED:device_required') ||
           cmp -s "$OVERRIDE_OUTPUT" <(printf '%s' 'XLF_DEFERRED:device_required'); }; then
        STATUS="deferred"
        DEFERRED_REASON="device_required"
    else
        STATUS="fail"
    fi

    # Raw output 尾部（最多 50 行）
    RAW_TAIL=$(echo "$TEST_RAW" | tail -50)
fi

# ============================================================
# 5. 写日志（v2 frontmatter 6 字段 + deferred_reason）
# ============================================================
{
echo "---"
echo "type: test-log"
echo "task_id: ${TASK_ID}"
echo "layer: ${LAYER}"
echo "domain: ${DOMAIN}"
echo "run_at: ${TIMESTAMP}"
echo "status: ${STATUS}"
echo "exit_code: ${TEST_EXIT}"
echo "deferred_reason: ${DEFERRED_REASON}"
echo "---"
echo ""
echo "# Test Log: ${TASK_ID} (${LAYER}.${DOMAIN})"
echo ""
echo "## Config Source"
echo "- file: .dev-flow/config.json"
if [ "$STATUS" != "setup_failed" ]; then
    echo "- path: project_capabilities.tests.${LAYER}.${DOMAIN}"
else
    echo "- path: project_capabilities.tests.${LAYER}.${DOMAIN}（requires 预检查失败）"
fi
echo ""
echo "## Test Command Source"
echo "- path: ${TEST_COMMAND_SOURCE}"
echo "- command: ${TEST_CMD}"
echo ""
echo "## Setup"
if [ "$STATUS" != "setup_failed" ]; then
    if [ -n "$SETUP_CMD" ]; then
        echo "- command: ${SETUP_CMD}"
        echo "- exit: ${SETUP_EXIT}"
    else
        echo "- command: （跳过）"
        echo "- exit: N/A"
    fi
else
    echo "- command: （requires 预检查失败，setup 未执行）"
    echo "- exit: N/A"
fi
echo ""
echo "## Test"
if [ "$STATUS" != "setup_failed" ]; then
    echo "- command: ${TEST_CMD}"
    echo "- exit: ${TEST_EXIT}"
    echo "- passed: ${PASSED}"
    echo "- failed: ${FAILED}"
else
    echo "- command: （requires 预检查失败，test 未执行）"
    echo "- exit: ${TEST_EXIT}"
    echo "- passed: 0"
    echo "- failed: 0"
fi
echo ""
echo "## Teardown"
if [ "$STATUS" != "setup_failed" ]; then
    if [ -n "$TEARDOWN_CMD" ]; then
        echo "- command: ${TEARDOWN_CMD}"
        echo "- exit: ${TEARDOWN_EXIT}"
    else
        echo "- command: （跳过）"
        echo "- exit: N/A"
    fi
else
    echo "- command: （requires 预检查失败，teardown 未执行）"
    echo "- exit: N/A"
fi
echo ""
echo "## Raw Output (tail)"
echo '```'
echo "$RAW_TAIL"
echo '```'
} > "$LOG_FILE"

echo "[run-tests] task=${TASK_ID} ${LAYER}.${DOMAIN} status=${STATUS} exit=${TEST_EXIT}" >&2
echo "[run-tests] 日志已写入: ${LOG_FILE}" >&2

# ============================================================
# 6. BF008 产物自检 — 确保日志已产出且 frontmatter 6 必检字段完整
# ============================================================
if [ ! -f "$LOG_FILE" ]; then
    echo "ERROR: 测试已执行但日志未产出: $LOG_FILE" >&2
    exit 2
fi

# 提取 frontmatter 段（--- 之间）检查字段
FRONTMATTER=$(sed -n '/^---$/,/^---$/p' "$LOG_FILE" | head -20)

for field in type task_id layer domain status exit_code; do
    if ! echo "$FRONTMATTER" | grep -q "^${field}:"; then
        echo "ERROR: $LOG_FILE frontmatter 缺字段 ${field}" >&2
        exit 2
    fi
done

# 自检通过，exit code 由 test 命令决定
exit "$TEST_EXIT"
