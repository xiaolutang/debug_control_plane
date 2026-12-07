#!/usr/bin/env bash
set -euo pipefail
# Build the complete host and plugin, then exercise the original lifecycle through its existing entrance.
bash .dev-flow/R011/test-overrides/R011-BF001/integration-backend.sh
tmp="$(mktemp -d "${TMPDIR:-/tmp}/r011-registry.XXXXXXXX")"
export R011_CORE="$tmp"
src=flutter_debug_control_plane/ohos/src/main/ets/components/plugin
for core in HubOwner HubRegistry HubDispatcher; do
  # Node's type stripper requires explicit type imports and file extensions.
  sed -e "s/import { Wire } from '.\/HubOwner'/import type { Wire } from '.\/HubOwner.mts'/" \
      -e "s/import { HubFrames, Wire } from '.\/HubOwner'/import type { HubFrames, Wire } from '.\/HubOwner.mts'/" \
      -e "s/from '.\/HubRegistry'/from '.\/HubRegistry.mts'/" "$src/$core.ets" > "$tmp/$core.mts"
done
evidence=.dev-flow/R011/evidence/R011-BF002-coverage.lcov
node --test --experimental-test-coverage --test-coverage-include='**/Hub[RD]*.mts' --test-coverage-lines=80 \
  --test-reporter=spec --test-reporter-destination=stdout --test-reporter=lcov --test-reporter-destination="$tmp/core.lcov" \
  tools/r011/test_registry.mjs | tee "$tmp/result"
sed -E "s|^SF:.*/(Hub(Registry\|Dispatcher)).mts$|SF:$src/\\1.ets|" "$tmp/core.lcov" > "$evidence"
awk '/^SF:|^LH:|^LF:/{print}' "$evidence"
awk '/^LF:/{if (!($2+0) || hits/($2+0)<0.8) exit 1; files++} /^LH:/{hits=$2} END{if(files!=2) exit 1}' FS=: "$evidence"
count="$(awk '/^ℹ pass [0-9]+$/ {print $3}' "$tmp/result")"
test "${count:-0}" -gt 0
echo "$count passed, 0 failed (production registry and dispatcher)"
