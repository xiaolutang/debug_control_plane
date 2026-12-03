#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../../.."

# R009-BF010 integration.cross_stack 正式 override（thin 形态）。
#
# 留裁（合同风险 6，evidence 记录）：deferred 判定（无设备 → exit 77 +
# 字节精确 XLF_DEFERRED:device_required）在 ci/r009-dynamic-e2e.sh 的设备
# 选择分支内完成；本 override 选择「exec 前零 stdout」形态——本注释外不
# 产生任何输出（无占用纪律 echo、无环境回显），占用纪律记录与设备状态行
# 均在 ci 脚本判定分支之后输出，字节精度经 override→ci 链保持。
#
# 编排与环境注入（设备协议四分支 + AVD 自举 + 环境预检 + 占用纪律 +
# ABI 收窄 + JVM 腿 + 导出链 + 协调器三组 + finally）全部内聚在
# ci/r009-dynamic-e2e.sh——BF011 未来直调该入口即自包含消费；退出码透传。

exec bash ci/r009-dynamic-e2e.sh
