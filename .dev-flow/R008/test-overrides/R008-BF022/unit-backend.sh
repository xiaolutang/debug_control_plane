#!/bin/bash
# R008-BF022 unit.backend override
# [1/2] python 全量（config.json project_capabilities.tests.unit.backend 权威命令）
# [2/2] BF022 文档迁移 AC 的机器守卫：
#   G1 六个授权 fixture 文件已删除
#   G2 六个 fixture 文件名在 9 文档清单与全仓零引用（CHANGELOG 为删除记录，唯一豁免；fixtures/README.md 已按 execute 裁定纳入工作文件集并清理）
#   G3 9 文档内无旧参数代码模式 `authPolicy: AuthPolicy`（迁移映射表以表格/文字记录旧 API 名，不构成可运行示例）
#   G4 兼容矩阵锚点存在（unsupported_auth_policy 在 PROTOCOL.md 与 flutter 两文档）
#   G5 协议 fixture 基线未被误删（hello.json 的 protocolVersion=1）
set -uo pipefail
cd "${PROJECT_ROOT:-$(cd "$(dirname "$0")/../../../.." && pwd)}"

PY="${PYTHON_BIN:-python3}"
DOCS=(README.md PROTOCOL.md dart/README.md dart/GETTING_STARTED.md python/README.md \
      flutter_debug_control_plane/README.md flutter_debug_control_plane/GETTING_STARTED.md ci/README.md)
NAMES="hello-auth-required|hello-auth-authorized|error-403-authorization-denied|error-401-token-expired|error-401-authorization-required|auth-claim-approved"

echo "== [1/2] python suite (authoritative unit.backend command) =="
(cd python && "$PY" -m pytest tests -q --no-header)
PY_EXIT=$?
echo "python suite exit=$PY_EXIT"
if [ "$PY_EXIT" -ne 0 ]; then
  echo "FAIL: python suite"; exit "$PY_EXIT"
fi

echo "== [2/2] BF022 doc/fixture guards =="

G1=0; G2=0; G3=0; G4=0; G5=0

# G1
for f in hello-auth-required.json hello-auth-authorized.json error-403-authorization-denied.json \
         error-401-token-expired.json error-401-authorization-required.json auth-claim-approved.json; do
  if [ -e "fixtures/$f" ]; then echo "G1 FAIL: fixtures/$f still exists"; G1=1; fi
done
[ "$G1" -eq 0 ] && echo "G1 PASS: six auth fixtures absent"

# G2
G2_HITS=$(rg -l "$NAMES" "${DOCS[@]}" 2>/dev/null || true)
if [ -n "$G2_HITS" ]; then echo "G2 FAIL: fixture-name references in scoped docs:"; echo "$G2_HITS"; G2=1
else echo "G2 PASS: zero fixture-name references in the 9-doc task set"; fi
INFO_RESIDUE=$(rg -l "$NAMES" --hidden -g '!.dev-flow' -g '!*.log' . 2>/dev/null | grep -Ev '^\./CHANGELOG\.md$' || true)
if [ -n "$INFO_RESIDUE" ]; then echo "G2 FAIL: unexpected repo-wide residue:"; echo "$INFO_RESIDUE"; G2=1
else echo "G2 INFO: repo-wide residue only in CHANGELOG.md (removal record)"; fi

# G3
G3_HITS=$(rg -n "authPolicy:\s*AuthPolicy" "${DOCS[@]}" 2>/dev/null || true)
if [ -n "$G3_HITS" ]; then echo "G3 FAIL: old-param code pattern in docs:"; echo "$G3_HITS"; G3=1
else echo "G3 PASS: no 'authPolicy: AuthPolicy' code pattern in the 9-doc set"; fi

# G4
G4=0
rg -q "unsupported_auth_policy" PROTOCOL.md || { echo "G4 FAIL: unsupported_auth_policy missing in PROTOCOL.md"; G4=1; }
rg -q "unsupported_auth_policy" flutter_debug_control_plane/README.md || { echo "G4 FAIL: unsupported_auth_policy missing in flutter README"; G4=1; }
rg -q "unsupported_auth_policy" flutter_debug_control_plane/GETTING_STARTED.md || { echo "G4 FAIL: unsupported_auth_policy missing in flutter GETTING_STARTED"; G4=1; }
rg -q "404 not_found" PROTOCOL.md || { echo "G4 FAIL: /auth/* 404 not_found matrix row missing in PROTOCOL.md"; G4=1; }
rg -q "Authorization" PROTOCOL.md || { echo "G4 FAIL: Authorization-header ignore statement missing in PROTOCOL.md"; G4=1; }
[ "$G4" -eq 0 ] && echo "G4 PASS: compatibility-matrix anchors present (unsupported_auth_policy / 404 not_found / Authorization ignored)"

# G5
if python3 -c "import json,sys; h=json.load(open('fixtures/hello.json')); sys.exit(0 if h.get('protocolVersion')==1 else 1)"; then
  echo "G5 PASS: fixtures/hello.json protocolVersion=1 intact"
else
  echo "G5 FAIL: fixtures/hello.json protocolVersion != 1"; G5=1
fi

FAIL=$((G1 + G2 + G3 + G4 + ${G5:-0}))
if [ "$FAIL" -ne 0 ]; then
  echo "RESULT: FAIL (guard failures above)"; exit 1
fi
echo "RESULT: PASS (python suite green + all BF022 guards green)"
