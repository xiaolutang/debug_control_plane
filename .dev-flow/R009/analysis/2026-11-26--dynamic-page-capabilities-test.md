---
module: dynamic-page-capabilities-test
version: 1.0
date: 2026-11-26
tags: [testing, notification, race]
type: design_test
status: designed
requirement_cycle: R009
source_analysis: .dev-flow/R009/analysis/manifest.json
architecture_md_updates: false
---

# 动态能力测试设计

## 1. 测试策略

先验证 R008 基础可运行与已验收；Python 测同步器和多 MCP 会话，Kotlin 原生 registry 测 revision 与队列，Dart 测页面桥，Flutter Android 在真实 MethodChannel 及可运行 example 宿主覆盖注册提交竞态；跨语言共用协议 fixtures。新增单元覆盖目标 ≥80%，关键联调链路及端到端主场景全覆盖。

## 2. 测试场景矩阵

| 类别 | 场景与可观察结果 |
|---|---|
| 正常更新 | 进入、退出与 schema 改变，支持通知的目标会话在有界时间收到 list_changed，重列为最新；两会话同实例都收到 |
| 会话隔离 | 不同实例不收该通知；先排队后切换 epoch 的旧通知丢弃，旧视图调用拒绝 |
| 注册提交 | Flutter PREPARED/ABORTED 不发信号，native commit 后 revision 与 snapshot 一致；丢响应或迟到提交不虚构变化 |
| 顺序与恢复 | 重复、乱序、版本缺口；snapshot 在飞时页面再次变化；旧结果不覆盖新 revision，最终收敛 |
| 断线 | App 同实例重连保留会话绑定并全量同步；中心重启关闭 MCP 会话，重连后需重新选择；App 进程重启不自动切换 |
| 通知缺失 | MCP 客户端忽略变化通知时，下一次 tools/list 实时查询；客户端不请求时不虚称自动更新 |
| 调用竞态 | 页面关闭与调用 lease barrier：获准的操作可完成，关闭后新旧调用明确过期，不自动重复执行 |
| 性能边界 | 在正常链路假设下、可控时钟验证 200ms 合并和 3 秒上限；snapshot 失败明确不可验证 |
| 连续变化 | 变化不断到达不推迟首窗口；A→B→A、同 schema 页面重建、绑定切换和重连均有正确通知 |
| 有界队列 | 队列满、socket 写失败、会话关闭及 stop；不静默丢失，释放队列且不跨代写入 |
| 水位边界 | 观察者安装、快照复制、发送和清理四处插入并发提交；后续 revision 保留；主动查询与后台刷新乱序不得覆盖新状态 |
| 协议边界 | 安全整数最大值和溢出、负数、小数、类型错误、缺字段、错误 generation、未知帧及版本不兼容 |
| 多会话快照抢先 | 一会话主动快照先于变化信号，另一绑定同实例会话仍收到通知，快照不得清待发信号 |
| 刷新持续落后 | 每次 snapshot 返回前产生更新且事件到达，受控时钟证明通知不等待稳定快照、仍在界内发送 |
| revision 耗尽 | 以最大安全整数注入注册表；新增被拒、连接关闭、本地页面可销毁、旧调用不获准，重启新实例后恢复 |
| 协议混版 | v2 App/v2 Hub 正常；v2 App/v1 Hub 及 v1 App/v2 Hub 在握手明确拒绝，v2 App 对已知不兼容不无限重连；v1 App 记录实际行为，v2 Hub 稳定拒绝并限流 |

## 3. 验收标准

每个 BF205–207 映射单元、跨语言协议和端到端断言；运行 Python pytest、`./gradlew build`、Dart 和 Flutter 测试以及 `bash ci/ci-check-all.sh`。同时以真实 MCP 客户端验证通知而非仅 mock 信号。

## 4. 集成测试方案

复用 R008 真实中心、两 MCP 入口及 Kotlin/JVM 与 Flutter Android 原生宿主 driver 的可达地址与就绪控制；使用 barrier 精确控制 registry commit、snapshot 返回、会话切换和发送成功确认前后的并发提交；Flutter 使用 example Android 宿主的真实 MethodChannel 验收。同实例多会话各获通知，不同实例会话不受影响；切换绑定时旧结果和旧通知不得覆盖新绑定。真实双 engine 验证 A stop 后 B 仍能提交页面变化并通知绑定会话，最后引用 stop 后才停止共享 outbox。测试自动启动/关闭自己创建的进程、避免固定端口；设备缺席或被其他终端使用时等待或记录真实 deferred 及重跑命令，不中断其他任务。

## 5. 数据和 Mock 策略

新增 `capabilitiesChanged` 正反例 fixtures；伪时间用于准确测试合并窗口和超时，但网络互通另用真实实现。分别注入失效事件乱序、重复、遗漏、snapshot 延迟及 generation 切换，记录通知会话和 epoch。Mock 不能取代真实两会话链路。

有后续事件的 revision 缺口与最后一条静默丢失分开验证：前者触发全量重取，后者只能由主动查询恢复。会话发送失败关闭会话，App 事件发送失败关闭连接并通过重连恢复；观察实际 socket 生命周期而非只断言 mock 调用。

## 6. 暂不测试

不测试不支持通知的客户端自动 UI 刷新，也不承诺离线必达。实现及设备测试尚未执行，具体设备覆盖和驱动命令须在 R008 完成后核对。
