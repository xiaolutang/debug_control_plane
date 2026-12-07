#!/usr/bin/env bash
set -euo pipefail
repo="$(pwd)"
sdk="${OHOS_FLUTTER_SDK:-$HOME/fvm/versions/ohos/3.41.10-ohos-1.0.1}"
flutter="$sdk/bin/flutter"
tmp="$(mktemp -d "${TMPDIR:-/tmp}/r011-bf001.XXXXXXXX")"
tmp="$(cd "$tmp" && pwd -P)"
plugin="$tmp/flutter_debug_control_plane"
host="$tmp/r011_connection"
mkdir -p "$plugin/ohos"
cp -R flutter_debug_control_plane/{pubspec.yaml,lib} "$plugin"
cp -R flutter_debug_control_plane/ohos/{build-profile.json5,hvigorfile.ts,index.ets,oh-package.json5,src} "$plugin/ohos"
"$flutter" --version
"$flutter" create --no-pub --platforms=ohos "$host"
cd "$host"
cat > pubspec.yaml <<YAML
name: r011_connection
environment:
  sdk: '>=3.11.0 <4.0.0'
dependencies:
  flutter:
    sdk: flutter
  flutter_debug_control_plane:
    path: $plugin
dependency_overrides:
  debug_control_plane:
    path: $repo/dart
flutter:
  uses-material-design: true
YAML
"$flutter" pub get --offline
echo 'Building host with flutter build hap --debug --no-pub --no-codesign'
"$flutter" build hap --debug --no-pub --no-codesign
hap="$host/build/ohos/hap/entry-default-unsigned.hap"
test -s "$hap"
registrant="$(find ohos/entry -name GeneratedPluginRegistrant.ets | head -1)"
grep -n 'DebugControlPlaneFlutterPlugin' "$registrant"
cd "$host/ohos"
echo 'Building plugin with hvigorw --mode module -p module=flutter_debug_control_plane@default assembleHar'
hvigorw --mode module -p module=flutter_debug_control_plane@default assembleHar --no-daemon
har="$(find "$plugin/ohos/build" -name '*.har' -type f | head -1)"
test -s "$har"
entry="src/main/ets/components/plugin/DebugControlPlaneFlutterPlugin.ets"
tar -xOf "$har" "package/$entry" | cmp - "$plugin/ohos/$entry"
unzip -p "$hap" ets/modules.abc | strings > "$tmp/host-symbols.txt"
grep -F 'entry@flutter_debug_control_plane/ets/components/plugin/DebugControlPlaneFlutterPlugin;' "$tmp/host-symbols.txt"
grep -F 'entry@flutter_debug_control_plane/ets/components/plugin/HubOwner;' "$tmp/host-symbols.txt"
echo "host=$hap registrant=$host/$registrant plugin=$har"
shasum -a 256 "$hap" "$har"
cd "$repo"
cp "$plugin/ohos/src/main/ets/components/plugin/HubOwner.ets" "$tmp/HubOwner.mts"
export R011_OWNER="$tmp/HubOwner.mts"
node --test --experimental-test-coverage --test-coverage-include='**/HubOwner.mts' --test-coverage-lines=80 --test-reporter=spec --test-reporter-destination=stdout --test-reporter=lcov --test-reporter-destination="$tmp/core.lcov" tools/r011/test_connection.mjs | tee "$tmp/test.log"
awk '/^SF:|^LF:|^LH:/{print}' "$tmp/core.lcov"
count="$(awk '/^ℹ pass [0-9]+$/ {print $3}' "$tmp/test.log")"
test "${count:-0}" -gt 0
echo "SDK=$sdk; host=flutter build hap --debug --no-pub --no-codesign (exit 0); plugin=hvigorw assembleHar (exit 0)"
grep 'new DebugControlPlaneFlutterPlugin()' "$host/$registrant"
echo "HubOwner.ets verified against $R011_OWNER"
cmp "$repo/flutter_debug_control_plane/ohos/src/main/ets/components/plugin/HubOwner.ets" "$R011_OWNER"
echo "$((count + 1)) passed, 0 failed (1 SDK host/HAR assembly + $count production lifecycle tests)"
