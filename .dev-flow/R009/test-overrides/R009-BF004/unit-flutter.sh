#!/usr/bin/env bash
set -euo pipefail

# R009-BF004 unit.flutter 正式 override（R008 惯例形态）。
# 经 R008 隔离 helper ci/r008-local-flutter-test.sh 以 plugin 模式运行
# test/native_hub_bridge_test.dart：rsync 隔离 workspace +
# pubspec_overrides.yaml 指向 sibling dart/ + fvm flutter test --no-pub，
# 进程组清理由 helper 自带，本 override 不复制其逻辑。
# 验证对象是 Flutter 页面桥（mock channel 单测形态，R008 已验收惯例），
# 而非 Dart socket；真实 MethodChannel 原生提交边界与真机验收归
# R009-BF009，本 override 输出不冒充该层验收。

cd "$(dirname "$0")/../../../.."
exec ci/r008-local-flutter-test.sh plugin test/native_hub_bridge_test.dart
