#!/usr/bin/env bash
# debug_control_plane 标准发版流程（R026 后固化）
#
# 用法: bash tool/release.sh <stage>
#   preflight        发版前置自检（权限/干净树/版本一致性/本地全量门）
#   push             push 当前分支 + 等线上 CI 绿
#   merge            fast-forward 合入 main + push + 等绿
#   tag              RC 完整性检查 + config 状态推进 + 按插件版本打 vX.Y.Z
#                    + push tag/main + 等 tag CI 绿
#   pubdev-publish   flutter pub publish（dry-run 先行，最终发布交互确认）
#
# 设计约束：
# - 每阶段幂等可重跑；失败停在原地，修完重跑该阶段即可
# - 不可逆动作（pub publish）前置 --dry-run + 人工确认
# - 版本 SSOT = flutter_debug_control_plane/pubspec.yaml
# - tag stage 同步推进 .dev-flow/config.json 的 release_management
#   （releases[v]=released + project_version bump + 新 in-progress 占位），
#   config commit 与 tag 分离：tag 指向纯版本号 commit

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REMOTE="${REMOTE:-origin}"
GITHUB_REPO="xiaolutang/debug_control_plane"
PLUGIN_VERSION="$(awk '/^version:/ {print $2; exit}' "$REPO_ROOT/flutter_debug_control_plane/pubspec.yaml")"
TAG="v$PLUGIN_VERSION"
BRANCH="$(git -C "$REPO_ROOT" branch --show-current)"

wait_ci_green() {  # wait_ci_green <ref>
  local ref="$1" run_id
  sleep 5
  run_id="$(gh run list -R "$GITHUB_REPO" --branch "$ref" --limit 1 --json databaseId,status,conclusion --jq '.[0].databaseId')" || true
  if [[ -z "${run_id:-}" ]]; then echo "  ✗ 找不到 $ref 的 CI run"; return 1; fi
  echo "  … watching run $run_id"
  gh run watch "$run_id" -R "$GITHUB_REPO" --exit-status >/dev/null
  echo "  ✓ CI 绿 ($ref)"
}

stage_preflight() {
  echo "== preflight =="
  # 1. gh 登录 + workflow scope（push workflow 文件的硬前置）
  local scopes
  scopes="$(gh auth status 2>&1 | grep -o "Token scopes:.*" || true)"
  echo "  $scopes"
  [[ "$scopes" == *workflow* ]] || { cat <<'EOF'
  ✗ token 缺 workflow scope —— push .github/workflows/ 会被 GitHub 拒绝
    修复: gh auth refresh -s workflow （浏览器输 8 位码授权）
EOF
    return 1; }
  # 2. 工作树干净（未跟踪构建产物豁免）
  local dirty
  dirty="$(git -C "$REPO_ROOT" status --short | grep -v '^??' || true)"
  [[ -z "$dirty" ]] || { echo "  ✗ 工作树有未提交改动:"; echo "$dirty"; return 1; }
  # 3. 版本一致性
  echo "  plugin version = $PLUGIN_VERSION → tag = $TAG"
  [[ "$PLUGIN_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "  ✗ 版本号格式不对: $PLUGIN_VERSION"; return 1; }
  # 4. 本地全量门
  (cd "$REPO_ROOT" && bash ci/ci-check-all.sh) || return 1
  (cd "$REPO_ROOT/flutter_debug_control_plane/android" \
    && "$REPO_ROOT/gradlew" -p . testDebugUnitTest >/dev/null 2>&1) \
    || return 1
  echo "  preflight PASS — 可执行: bash tool/release.sh push"
}

stage_push() {
  echo "== push $BRANCH =="
  git -C "$REPO_ROOT" push -u "$REMOTE" "$BRANCH"
  wait_ci_green "$BRANCH"
  echo "  push PASS — 可执行: bash tool/release.sh merge"
}

stage_merge() {
  echo "== merge → main =="
  git -C "$REPO_ROOT" fetch "$REMOTE" main
  git -C "$REPO_ROOT" merge-base --is-ancestor "$REMOTE/main" "$BRANCH" \
    || { echo "  ✗ 不能 fast-forward（main 有分叉），先人工处理"; return 1; }
  git -C "$REPO_ROOT" checkout main
  git -C "$REPO_ROOT" merge --ff-only "$BRANCH"
  git -C "$REPO_ROOT" push "$REMOTE" main
  wait_ci_green main
  git -C "$REPO_ROOT" checkout "$BRANCH"
  echo "  merge PASS — 可执行: bash tool/release.sh tag"
}

stage_tag() {
  echo "== tag $TAG =="
  [[ "$PLUGIN_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "tag requires a stable plugin version"; return 1; }
  if git -C "$REPO_ROOT" rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
    echo "  tag $TAG 已存在（本机）—— 若是重打请先 git tag -d $TAG"
    return 1
  fi
  # 本阶段在 main 上执行（config commit 直接推 main；merge stage 已回 $BRANCH，这里切回）
  if [[ "$BRANCH" != "main" ]]; then
    git -C "$REPO_ROOT" checkout main
  fi
  # ── 1. RC 完整性 + config 状态检查（xlfoundry release_management）──
  local rel_status rc_ids completed
  read -r rel_status rc_ids completed <<<"$(python3 - "$PLUGIN_VERSION" <<'PYEOF'
import json, sys
v = sys.argv[1]
rel = json.load(open(".dev-flow/config.json"))["release_management"]["releases"].get(v)
if not rel:
    print("MISSING", "", ""); raise SystemExit
print(rel.get("status"), ",".join(rel.get("rc_ids", [])), ",".join(rel.get("completed_rcs", [])))
PYEOF
)"
  if [[ "$rel_status" == "MISSING" ]]; then
    echo "  ✗ releases[$PLUGIN_VERSION] 不存在于 .dev-flow/config.json（先走 xlfoundry 归档/发布准备）"
    return 1
  fi
  if [[ "$rel_status" != "in-progress" ]]; then
    echo "  ✗ releases[$PLUGIN_VERSION].status=${rel_status} (只有 in-progress 可发布)"
    return 1
  fi
  if [[ "$rc_ids" != "$completed" ]] && [[ "${FORCE_RC:-0}" != "1" ]]; then
    echo "  ✗ 未完成 RC：rc_ids=[${rc_ids}] completed=[${completed}]（FORCE_RC=1 可覆盖）"
    return 1
  fi
  echo "  ✓ releases[$PLUGIN_VERSION] in-progress，RC 完整"
  # ── 2. 打 tag（指向当前 HEAD=版本号 commit）+ push + 等 CI ──
  git -C "$REPO_ROOT" tag -a "$TAG" -m "Release $TAG (Flutter plugin $PLUGIN_VERSION)"
  git -C "$REPO_ROOT" push "$REMOTE" "$TAG"
  # ── 3. config 状态推进（releases[v]=released + project_version bump + 新占位）──
  python3 - "$PLUGIN_VERSION" <<'PYEOF'
import json, sys, datetime
v = sys.argv[1]
p = ".dev-flow/config.json"
c = json.load(open(p))
rm = c["release_management"]
a, b, d = (int(x) for x in v.split("."))
bump = rm.get("version_bump", "minor")
new_v = {"major": f"{a+1}.0.0", "minor": f"{a}.{b+1}.0", "patch": f"{a}.{b}.{d+1}"}[bump]
rm["releases"][v]["status"] = "released"
rm["releases"][v]["released_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
rm["project_version"] = new_v
rm["releases"][new_v] = {"status": "in-progress", "rc_ids": [], "completed_rcs": [], "released_at": None}
json.dump(c, open(p, "w"), ensure_ascii=False, indent=2)
open(p, "a").write("\n")
print(f"  ✓ config: {v}=released, project_version→{new_v}")
PYEOF
  git -C "$REPO_ROOT" add .dev-flow/config.json
  git -C "$REPO_ROOT" commit -m "chore(release): v${PLUGIN_VERSION} released (project_version 推进)" >/dev/null
  git -C "$REPO_ROOT" push "$REMOTE" main
  wait_ci_green "$TAG"   # H1: tag push 过同一套 CI 门
  echo "  tag PASS — 可执行: bash tool/release.sh pubdev-publish"
}

stage_pubdev_publish() {
  echo "== pubdev-publish =="
  command -v fvm >/dev/null && FLUTTER="fvm flutter" || FLUTTER="flutter"
  (cd "$REPO_ROOT/flutter_debug_control_plane" \
    && $FLUTTER pub publish --dry-run) || { echo "  ✗ dry-run 失败"; return 1; }
  read -r -p "  dry-run OK。发布到 pub.dev 不可撤，输入 yes 发布: " ans
  [[ "$ans" == "yes" ]] || { echo "  已取消"; return 1; }
  (cd "$REPO_ROOT/flutter_debug_control_plane" && $FLUTTER pub publish)
}

stage_status() {
  echo "== status =="
  echo "  本地分支: ${BRANCH} | plugin ${PLUGIN_VERSION} | tag ${TAG}"
  local ahead=0
  git -C "$REPO_ROOT" rev-parse -q --verify "refs/remotes/$REMOTE/$BRANCH" >/dev/null \
    && ahead=$(git -C "$REPO_ROOT" rev-list --count "$REMOTE/$BRANCH..HEAD")
  echo "  待 push: ${ahead} commit(s)"
  gh run list -R "$GITHUB_REPO" --limit 3 2>/dev/null | sed 's/^/  /' || echo "  (gh 不可用)"
  echo
}

case "${1:-}" in
  preflight|push|merge|tag) "stage_$1" ;;
  pubdev-publish) stage_pubdev_publish ;;
  status) stage_status ;;
  *) grep '^#' "$0" | head -14; exit 1 ;;
esac
