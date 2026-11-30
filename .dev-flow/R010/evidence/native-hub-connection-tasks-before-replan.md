---
version: "1.0"
type: tasks
topic: native-hub-connection
requirement_cycle: R010
taskPackageVersion: "1.8"
workflow:
  evaluate_provider: direct_subagent
  mode: user-invoked
status: planned
analysisManifestPath: ".dev-flow/R010/analysis/manifest.json"
analysisManifestRevision: 9
analysisManifestDigest: "f58bdc24f61910e2d12a1ee9eaf44c9fce51325a56e664aab7dd81f817cf63e4"
analysisIntegrationPath: ".dev-flow/R010/analysis/integration.md"
bootstrapLegacy: false
analysisSourceMdPaths: [".dev-flow/R010/analysis/manifest.json", ".dev-flow/R010/analysis/S01-native.md", ".dev-flow/R010/analysis/S02-bridge.md", ".dev-flow/R010/analysis/integration.md"]
designMdPaths: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
testMdPaths: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
contextMdPaths: [".dev-flow/architecture.md", ".dev-flow/R010/analysis/manifest.json", ".dev-flow/R010/analysis/S01-native.md", ".dev-flow/R010/analysis/S02-bridge.md", ".dev-flow/R010/analysis/integration.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
---

# R010 原生中心连接任务清单

本计划必须先完成 R008/R009 受影响产物的正式重审及重规划；当前 active_rc 仍为 R008，不得把本文件视作开始执行或旧任务已通过。所有中心连接由原生端发起；无鉴权、多实例、会话隔离、动态能力变化均保留，Web 不纳入。未声明已完成的平台须实际实现与验收，环境缺失保持未完成；不以 mock 代替真实宿主。每项可附紧密相关测试及必要的协议 fixture，具体兼容 API 以审查通过的方案为准。旧工作区修改必须逐项识别，不做全局清理。

## journey_acceptance

电脑启动中心和两个真实 MCP 会话，Android 真机、多个模拟器及电脑原生项目同时连接，分别选择实例、调用真实页面 handler 并观察回调。页面进入、退出与声明变化后仅绑定该实例的会话收到提示并重查；断网、重启和旧 selector 给出明确结果，不重放可能产生副作用的请求。分别验证各交付原生平台实际构建运行、双 engine detach、安全关闭以及 v1/v2 混版；无设备或平台环境时该路径仍未完成。

## R010-BF001：.dev-flow/R008/analysis/manifest.json — 重审并重规划 R008 原生连接迁移 `⬜ 待处理`

- 文件: `.dev-flow/R008/analysis/manifest.json`
- 改动类型: 修改
- domain: docs
- task_layer: foundation
- depends_on: []
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["R008 受影响分析、设计和任务完成独立审查，旧 Dart 直连不再进入执行，未受影响能力及证据保留"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "重审并重规划 R008 原生连接迁移的行为和失败边界验证"
    scenarios: ["更新受影响分析与摘要", "独立 analysis/design/plan review", "保留旧审查历史与在途 checkpoint"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF001.1 重审并重规划 R008 原生连接迁移；R010-BF001.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  R008: analysis -> analysis-review -> design -> design-review -> plan -> plan-review
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF002：.dev-flow/R009/analysis/manifest.json — 重审并重规划 R009 原生页面变化链路 `⬜ 待处理`

- 文件: `.dev-flow/R009/analysis/manifest.json`
- 改动类型: 修改
- domain: docs
- task_layer: foundation
- depends_on: ["R010-BF001"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF407", "BF408", "BF409"]
- sourceSlices: ["S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["R009 原生 registry、中心与会话链保留并完成独立重审，旧 Dart 发信号任务退出交付目标"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "重审并重规划 R009 原生页面变化链路的行为和失败边界验证"
    scenarios: ["映射 R010 能力与 R009 任务", "独立三阶段审查", "不得沿用旧摘要 PASS"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF002.1 重审并重规划 R009 原生页面变化链路；R010-BF002.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  R009: map native outbox -> hub synchronizer -> MCP sessions
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF003：.dev-flow/architecture.md — 登记原生连接与共享 owner 架构决策 `⬜ 待处理`

- 文件: `.dev-flow/architecture.md`
- 改动类型: 修改
- domain: docs
- task_layer: foundation
- depends_on: ["R010-BF001", "R010-BF002"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF405", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["架构声明 Flutter 中心连接归属原生及 engine 独立 owner，保留显式启停与零业务依赖"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "登记原生连接与共享 owner 架构决策的行为和失败边界验证"
    scenarios: ["DEC-R010-01/02 均有文本", "无鉴权迁移期和终态不矛盾"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF003.1 登记原生连接与共享 owner 架构决策；R010-BF003.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  Flutter hub socket owner = native host; plane owner != engine
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF004：PROTOCOL.md — 升级 v2 变化通知及混版契约 `⬜ 待处理`

- 文件: `PROTOCOL.md`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF001", "R010-BF002"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["v2 信号、revision、错误及混版拒绝契约与正反例 fixtures 一致，旧版本迁移边界明确"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "升级 v2 变化通知及混版契约的行为和失败边界验证"
    scenarios: ["v1/v2 双向拒绝", "安全整数溢出", "非法帧与变化发送失败"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF004.1 升级 v2 变化通知及混版契约；R010-BF004.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  capabilitiesChanged(instanceId, generation, registryRevision); hubProtocol=2
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF005：python/debug_control_plane/hub/protocol.py — 严格验证 v2 信号与消息边界 `⬜ 待处理`

- 文件: `python/debug_control_plane/hub/protocol.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF004"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF403", "BF407", "BF408"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["合法 v2 帧可解析，非法字段、超限和错误版本拒绝且不注册实例"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "严格验证 v2 信号与消息边界的行为和失败边界验证"
    scenarios: ["fixture 正反例", "布尔值与整数类型", "v1/v2 混版"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF005.1 严格验证 v2 信号与消息边界；R010-BF005.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  def parse_frame(raw: str) -> Frame: ...
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF006：kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt — 原生 registry 同锁快照、修订水位及租约 `⬜ 待处理`

- 文件: `kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF004"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF403", "BF406", "FF402", "FF403", "BF407"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["注册与注销同锁递增 revision 并记录待发水位；关闭拒绝新租约，耗尽关闭连接并拒绝旧调用"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "原生 registry 同锁快照、修订水位及租约的行为和失败边界验证"
    scenarios: ["snapshot 与 commit 竞态", "上界不回绕", "关闭及 handler 在途"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF006.1 原生 registry 同锁快照、修订水位及租约；R010-BF006.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  fun capabilitySnapshot(): Snapshot; fun observeChanges(): RegistryObserver
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF007：kotlin/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt — 实现原生连接、可靠变化信号及代次隔离 `⬜ 待处理`

- 文件: `kotlin/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF004", "R010-BF006"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "BF407"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["原生主动连接且信号仅当前 socket 写成功才确认水位，重连与 stop 不丢新变化或复活旧代次"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "实现原生连接、可靠变化信号及代次隔离的行为和失败边界验证"
    scenarios: ["四个发送 barrier", "不兼容停重连", "结果未知不重放"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF007.1 实现原生连接、可靠变化信号及代次隔离；R010-BF007.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  class HubClient { fun start(); suspend fun stop(); suspend fun sendChanged(revision: Long) }
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF008：python/debug_control_plane/hub/registry.py — 实例代次与存活状态隔离 `⬜ 待处理`

- 文件: `python/debug_control_plane/hub/registry.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF005"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF402", "BF403", "BF404"]
- sourceSlices: ["S01-native"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["多设备应用与进程独立登记，旧连接不能覆盖新代次，静默失活不超过 30 秒"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "实例代次与存活状态隔离的行为和失败边界验证"
    scenarios: ["最后 pong 至超时", "旧 close 不移除新实例", "并发多实例"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF008.1 实例代次与存活状态隔离；R010-BF008.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  class Registry: async def register(instance, generation): ...
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF009：python/debug_control_plane/hub/server.py — 连接心跳和变化事件分发 `⬜ 待处理`

- 文件: `python/debug_control_plane/hub/server.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF005", "R010-BF008"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF403", "BF404", "BF407", "BF408"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["关闭或传输错误立即撤销路由，变化信号隔离实例与代次并触发刷新"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "连接心跳和变化事件分发的行为和失败边界验证"
    scenarios: ["可控时钟 30 秒", "非法帧关闭", "信号重复乱序"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF009.1 连接心跳和变化事件分发；R010-BF009.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  async def handle_app(socket): ...
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF010：python/debug_control_plane/hub/synchronizer.py — 实例快照观察水位与单飞刷新 `⬜ 待处理`

- 文件: `python/debug_control_plane/hub/synchronizer.py`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF008", "R010-BF009"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF407", "BF408"]
- sourceSlices: ["S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["快照在同实例锁内满足 observed 与 committed 水位才提交，刷新期间变化不会丢失"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "实例快照观察水位与单飞刷新的行为和失败边界验证"
    scenarios: ["5 已提交、7 已观察、6 被丢弃", "dirty 与单飞", "重连及 snapshot 失败"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF010.1 实例快照观察水位与单飞刷新；R010-BF010.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  async def refresh(instance, generation): ...
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF011：python/debug_control_plane/hub/mcp_session.py — 会话绑定、通知与主动实时查询 `⬜ 待处理`

- 文件: `python/debug_control_plane/hub/mcp_session.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF010"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF408", "BF409", "BF406"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["会话切换与发送串行，固定 200ms 窗口和正常条件 3 秒上限；主动查询不返回旧快照"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "会话绑定、通知与主动实时查询的行为和失败边界验证"
    scenarios: ["同实例多会话", "队列满关闭", "绑定切换发送竞态"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF011.1 会话绑定、通知与主动实时查询；R010-BF011.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  async def bind(instance): ...; async def list_tools(): ...
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF012：python/debug_control_plane/hub/mcp_transport.py — MCP 列表变化通知接入 `⬜ 待处理`

- 文件: `python/debug_control_plane/hub/mcp_transport.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF011"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF409"]
- sourceSlices: ["S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["受影响会话收到标准 tools/list_changed，发送失败关闭会话且不影响其他实例"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "MCP 列表变化通知接入的行为和失败边界验证"
    scenarios: ["真实 MCP 客户端", "不同实例隔离", "异常发送与关闭"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF012.1 MCP 列表变化通知接入；R010-BF012.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  await session.send_tool_list_changed()
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF013：flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/NativeControlPlaneBridge.kt — 实现与 engine 解耦的共享 plane owner `⬜ 待处理`

- 文件: `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/NativeControlPlaneBridge.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF006", "R010-BF007"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF405", "FF401", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["同 plane 单连接、配置一致可加入；最后引用释放前不得关闭，service-owned 资源由 service 控制"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "实现与 engine 解耦的共享 plane owner的行为和失败边界验证"
    scenarios: ["双 engine 并发 acquire/release", "配置冲突", "创建失败回滚"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF013.1 实现与 engine 解耦的共享 plane owner；R010-BF013.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  class PlaneOwner { suspend fun acquire(engine): Lease; suspend fun release(lease): Result }
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF014：flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt — 原生通道身份、启停和 detach 屏障 `⬜ 待处理`

- 文件: `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF013"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF405", "BF406", "FF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["原生 attach 分配 epoch，操作 ID 过滤旧状态；detach 隔离未确认调用并返回结果未知"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "原生通道身份、启停和 detach 屏障的行为和失败边界验证"
    scenarios: ["先注册后启动", "同 engine 重复 start", "detach 在途及重建"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF014.1 原生通道身份、启停和 detach 屏障；R010-BF014.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  engine.describe; plane.startHub; plane.hubState; plane.hubStateChanged
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF015：flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DartCapabilityRegistry.kt — 注册代次和旧事件隔离 `⬜ 待处理`

- 文件: `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DartCapabilityRegistry.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF014"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["FF402", "FF403", "BF407"]
- sourceSlices: ["S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["同 key 重注册后旧 token 与旧 invocation 被拒，未确认 handler 不提前释放"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "注册代次和旧事件隔离的行为和失败边界验证"
    scenarios: ["token 原子匹配", "resolveOrAbort tombstone", "旧 SDK 无 token 限制"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF015.1 注册代次和旧事件隔离；R010-BF015.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  register(epoch, registrationId, declaration); resolveOrAbort(id)
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF016：flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart — Dart 页面桥接与原生状态 API `⬜ 待处理`

- 文件: `flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF014", "R010-BF015"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["FF401", "FF402", "FF403"]
- sourceSlices: ["S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Dart 只经 channel 启停和提供 handler，未支持原生平台返回明确错误且不创建中心 socket"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "Dart 页面桥接与原生状态 API的行为和失败边界验证"
    scenarios: ["operationId 旧状态拒绝", "回复丢失保留 handler", "关闭重入"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF016.1 Dart 页面桥接与原生状态 API；R010-BF016.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  Future<int> startHub(...); Stream<HubState> get hubStateChanges;
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF017：dart/lib/src/hub_client.dart — 移除不再使用的 Dart 中心直连 `⬜ 待处理`

- 文件: `dart/lib/src/hub_client.dart`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF001", "R010-BF016"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["FF401"]
- sourceSlices: ["S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["纯 Dart 中心 WebSocket 和公开入口被移除，页面能力及未迁移调用方不丢失"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "移除不再使用的 Dart 中心直连的行为和失败边界验证"
    scenarios: ["搜索旧导出和调用", "Flutter 原生路径联通", "保留页面声明"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF017.1 移除不再使用的 Dart 中心直连；R010-BF017.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  remove HubClient; retain ControlPlane capability API
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF018：flutter_debug_control_plane/ios/Classes/DebugControlPlaneFlutterPlugin.swift — 实现 iOS 原生中心接入和页面桥 `⬜ 待处理`

- 文件: `flutter_debug_control_plane/ios/Classes/DebugControlPlaneFlutterPlugin.swift`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF004", "R010-BF016"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["iOS 原生 plugin 实现同协议、注册生命周期与动态变化，不使用 Dart socket"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "实现 iOS 原生中心接入和页面桥的行为和失败边界验证"
    scenarios: ["真实 iOS 构建与运行", "注册/关闭和重连", "无鉴权协议 fixture"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF018.1 实现 iOS 原生中心接入和页面桥；R010-BF018.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  final class DebugControlPlaneFlutterPlugin: NSObject, FlutterPlugin { ... }
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF019：flutter_debug_control_plane/macos/Classes/DebugControlPlaneFlutterPlugin.swift — 实现 macOS 原生中心接入和页面桥 `⬜ 待处理`

- 文件: `flutter_debug_control_plane/macos/Classes/DebugControlPlaneFlutterPlugin.swift`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF004", "R010-BF016"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["macOS 原生 plugin 可与模拟器并存并实现相同连接和页面桥契约"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "实现 macOS 原生中心接入和页面桥的行为和失败边界验证"
    scenarios: ["macOS 构建与运行", "同机模拟器互不串线", "重连与关闭"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF019.1 实现 macOS 原生中心接入和页面桥；R010-BF019.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  final class DebugControlPlaneFlutterPlugin: NSObject, FlutterPlugin { ... }
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF020：flutter_debug_control_plane/windows/debug_control_plane_plugin.cpp — 实现 Windows 原生中心接入和页面桥 `⬜ 待处理`

- 文件: `flutter_debug_control_plane/windows/debug_control_plane_plugin.cpp`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF004", "R010-BF016"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Windows 原生 plugin 实现 v2 连接、身份和页面桥并通过平台实际运行验收"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "实现 Windows 原生中心接入和页面桥的行为和失败边界验证"
    scenarios: ["Windows 原生构建", "状态与通道", "重连及租约"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF020.1 实现 Windows 原生中心接入和页面桥；R010-BF020.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  class DebugControlPlanePlugin : public flutter::Plugin { ... };
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF021：flutter_debug_control_plane/linux/debug_control_plane_plugin.cc — 实现 Linux 原生中心接入和页面桥 `⬜ 待处理`

- 文件: `flutter_debug_control_plane/linux/debug_control_plane_plugin.cc`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF004", "R010-BF016"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Linux 原生 plugin 实现 v2 连接、身份和页面桥并通过平台实际运行验收"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "实现 Linux 原生中心接入和页面桥的行为和失败边界验证"
    scenarios: ["Linux 原生构建", "状态与通道", "重连及租约"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF021.1 实现 Linux 原生中心接入和页面桥；R010-BF021.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  G_DEFINE_TYPE(DebugControlPlanePlugin, ...)
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF022：flutter_debug_control_plane/pubspec.yaml — 声明已实现的原生平台注册 `⬜ 待处理`

- 文件: `flutter_debug_control_plane/pubspec.yaml`
- 改动类型: 修改
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF018", "R010-BF019", "R010-BF020", "R010-BF021"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["FF401"]
- sourceSlices: ["S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["各原生平台插件注册与实际实现匹配，缺失实现不得伪装可用"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "声明已实现的原生平台注册的行为和失败边界验证"
    scenarios: ["各平台 flutter 构建", "缺失插件明确报错", "不声明 Web"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF022.1 声明已实现的原生平台注册；R010-BF022.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  flutter: plugin: platforms: android/ios/macos/windows/linux
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF023：python/debug_control_plane/hub/stdio_bridge.py — 中心 MCP 入口与失败退出 `⬜ 待处理`

- 文件: `python/debug_control_plane/hub/stdio_bridge.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF011", "R010-BF012"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF403", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["stdio 薄入口保持会话隔离，中心断开及输出背压时清楚失败而不挂死"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "中心 MCP 入口与失败退出的行为和失败边界验证"
    scenarios: ["两真实 MCP 客户端", "stdout 背压", "断线与未完成请求"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF023.1 中心 MCP 入口与失败退出；R010-BF023.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  async def run_stdio_bridge(uri): ...
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF024：dart/lib/src/control_plane.dart — 移除旧 Dart 鉴权并保留页面能力 `⬜ 待处理`

- 文件: `dart/lib/src/control_plane.dart`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF001", "R010-BF016", "R010-BF017"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["legacy HTTP 无鉴权且旧鉴权 API 与调用方同步迁移，页面注册及租约仍可使用"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "移除旧 Dart 鉴权并保留页面能力的行为和失败边界验证"
    scenarios: ["无 bearer 和授权路由", "页面 selector 和关闭", "旧调用方更新"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF024.1 移除旧 Dart 鉴权并保留页面能力；R010-BF024.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  class ControlPlane: remove auth policy; preserve capabilities
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF025：kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt — 移除旧 Kotlin 鉴权逻辑 `⬜ 待处理`

- 文件: `kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF006", "R010-BF014", "R010-BF024"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["新路径和保留 HTTP 模式均无鉴权，所有 auth 路由、公开 API 和调用方按迁移计划移除"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "移除旧 Kotlin 鉴权逻辑的行为和失败边界验证"
    scenarios: ["全代码鉴权引用审计", "无凭证调用", "既有 capability 回归"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF025.1 移除旧 Kotlin 鉴权逻辑；R010-BF025.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  ControlPlane: remove auth hooks; retain selector/lease
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF026：ci/ci-check-all.sh — 跨语言协议与无鉴权回归守卫 `⬜ 待处理`

- 文件: `ci/ci-check-all.sh`
- 改动类型: 修改
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF005", "R010-BF007", "R010-BF012", "R010-BF016", "R010-BF017", "R010-BF022", "R010-BF023", "R010-BF024", "R010-BF025"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF403", "BF407", "BF408", "BF409", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["CI 覆盖 v2 fixture、多平台构建和鉴权残留，不以 mock 通过替代跨栈验收"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "跨语言协议与无鉴权回归守卫的行为和失败边界验证"
    scenarios: ["正反协议 fixtures", "公开 auth API 扫描", "平台构建与测试"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF026.1 跨语言协议与无鉴权回归守卫；R010-BF026.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  run protocol fixtures; run platform builds; fail on legacy auth
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF027：flutter_debug_control_plane/example/integration_test/native_hub_acceptance_test.dart — 真实 Android 通道与多实例验收 `⬜ 待处理`

- 文件: `flutter_debug_control_plane/example/integration_test/native_hub_acceptance_test.dart`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF007", "R010-BF012", "R010-BF014", "R010-BF015", "R010-BF016", "R010-BF023", "R010-BF025"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "BF407", "BF408", "BF409", "FF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["真设备及模拟器接同一中心，两个会话选择各自实例，页面变化、旧 selector 与断线恢复可验证"]
- test_tasks:
  - type: integration
    layer: integration
    domain: cross_stack
    description: "真实 Android 通道与多实例验收的行为和失败边界验证"
    scenarios: ["双 engine detach 屏障", "同设备多项目与模拟器", "真实 MCP list_changed"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF027.1 真实 Android 通道与多实例验收；R010-BF027.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  integrationTestWidgets: startHub -> register -> invoke -> close -> rediscover
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF028：README.md — 更新跨平台接入与迁移文档 `⬜ 待处理`

- 文件: `README.md`
- 改动类型: 修改
- domain: docs
- task_layer: foundation
- depends_on: ["R010-BF017", "R010-BF022", "R010-BF025", "R010-BF027"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["文档说明各已验收原生平台、同机多实例、无鉴权及页面发现，未完成平台不得标为可用"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "更新跨平台接入与迁移文档的行为和失败边界验证"
    scenarios: ["新接入示例", "迁移和破坏性变更", "端口与地址配置"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF028.1 更新跨平台接入与迁移文档；R010-BF028.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  native host -> hub -> MCP; Flutter bridge -> native registry
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。

## R010-BF029：ci/native-hub-release-check.sh — 全平台真实链路及发布前验证 `⬜ 待处理`

- 文件: `ci/native-hub-release-check.sh`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF018", "R010-BF019", "R010-BF020", "R010-BF021", "R010-BF026", "R010-BF027", "R010-BF028"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["所有声明平台完成对应真实原生构建与运行验收，双会话隔离、动态更新和故障恢复均可复现"]
- test_tasks:
  - type: integration
    layer: integration
    domain: cross_stack
    description: "全平台真实链路及发布前验证的行为和失败边界验证"
    scenarios: ["Android 真机及模拟器", "桌面与模拟器并存", "iOS/macOS/Windows/Linux 实际环境", "无鉴权及混版"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03"]
- blocked_files: []
- 具体改动点: R010-BF029.1 全平台真实链路及发布前验证；R010-BF029.2 添加对应行为、边界及失败测试并记录实际验证证据。
- 关键代码片段：
  ```text
  run unit + integration + native platform acceptance; capture artifacts
  ```
- 改动理由/上下文：依据对应设计和测试矩阵完成此边界，相关平台不可用时保持任务未完成。
