#!/usr/bin/env bash
set -euo pipefail

# R009-BF001 unit.backend 正式 override（R008 惯例形态）。
# 执行协议静态检查并透传退出码；脚本自身失败输出保留（stderr 直通）。

cd "$(dirname "$0")/../../../.."
exec "${PYTHON_BIN:-python3}" ci/r009-protocol-static-check.py
