#!/usr/bin/env bash
set -euo pipefail

# R008-BF016 integration.cross_stack 任务专属 override（存在即由
# scripts/run-tests.sh 机制替代 config.json 的 tests.integration.cross_stack，
# 不依赖 BF017 对主 CI 的纳入）。极薄转发：设备选择 / deferred / pytest 编排
# 单一来源在 ci/r008-hub-e2e.sh，override 与手工复跑行为一致。

cd "$(dirname "$0")/../../../.."
exec bash ci/r008-hub-e2e.sh
