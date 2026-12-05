#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."
run_dir=$(mktemp -d "${TMPDIR:-/tmp}/r010-shared-engine.XXXXXXXX")
fixture=flutter_debug_control_plane/integration_test/support/shared_engine_fixture.dart
dart_bin=${DART_BIN:-dart}
commands=$("$dart_bin" "$fixture" commands)
# BF005 runs the complete suite and validates every source-declared test in
# this run's bundle, including failure and skip counts.
TMPDIR="$run_dir" TEST_RUNNER_SHARED_ENGINE_COMMANDS="$commands" \
  bash .dev-flow/R010/test-overrides/R010-BF005/unit-backend.sh
bundles=("$run_dir"/r010-macos-plugin.*/HubPluginTests.xcresult)
bundle=${bundles[0]}
[[ ${#bundles[@]} == 1 && -d "$bundle" ]]
python3 - "$(dirname "$bundle")/tests.json" <<'PY'
import json
import sys
nodes = json.load(open(sys.argv[1]))['testNodes']
passed = set()
while nodes:
    node = nodes.pop()
    if node.get('nodeType') == 'Test Case' and node.get('result') == 'Passed':
        passed.add(node['nodeIdentifier'])
    nodes.extend(node.get('children', []))
required = {'SharedEngineHostTests/testAttachmentOwnershipAndIndependentOperations()',
            'SharedEngineHostTests/testCommandReplyWireExchange()'}
if required - passed:
    sys.exit(f'Missing required tests: {required - passed}')
PY
xcrun xcresulttool export attachments --path "$bundle" \
  --test-id 'SharedEngineHostTests/testCommandReplyWireExchange()' --output-path "$run_dir/replies"
reply=$(python3 - "$run_dir/replies" <<'PY'
import json
import sys
from pathlib import Path
d = Path(sys.argv[1])
files = [a['exportedFileName'] for test in json.loads((d / 'manifest.json').read_text())
         for a in test['attachments'] if a['suggestedHumanReadableName'].startswith('shared-engine-replies')]
if len(files) != 1:
    sys.exit(f'Expected one Swift reply attachment: {files}')
print(d / files[0])
PY
)
"$dart_bin" "$fixture" verify "$reply"
echo "Verified xcresult: $bundle"
