---
version: "1.0"
type: tasks
topic: central-hub-basic
requirement_cycle: R008
taskPackageVersion: "1.8"
workflow:
  evaluate_provider: direct_subagent
  mode: user-invoked
status: archived
analysisManifestPath: ".dev-flow/R008/analysis/manifest.json"
analysisManifestRevision: 17
analysisManifestDigest: "e2da154ffee435bf59461825371c11dced9606cdd1fa05ddfe858aed41ef8f97"
analysisIntegrationPath: ".dev-flow/R008/analysis/integration.md"
bootstrapLegacy: false
analysisSourceMdPaths: [".dev-flow/R008/analysis/manifest.json", ".dev-flow/R008/analysis/S01-connection.md", ".dev-flow/R008/analysis/S02-mcp.md", ".dev-flow/R008/analysis/S03-migration.md", ".dev-flow/R008/analysis/integration.md"]
designMdPaths: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
testMdPaths: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
contextMdPaths: [".dev-flow/architecture.md", ".dev-flow/R008/analysis/manifest.json", ".dev-flow/R008/analysis/S01-connection.md", ".dev-flow/R008/analysis/S02-mcp.md", ".dev-flow/R008/analysis/S03-migration.md", ".dev-flow/R008/analysis/integration.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
---

# R008 中心接入与基本调用任务清单

全局约束：无鉴权；宿主显式启用；目标由会话绑定的实例与 epoch 决定；不向其他实例静默切换；不得重放可能产生副作用的请求。页面变化主动通知属于第二阶段，不在本包实现。Flutter 中心连接由原生发起，Dart 仅保留页面能力桥；协议、原生客户端、Flutter 通道、Python 和 fixtures 一致。严格遵守已审查设计。

执行顺序由 depends_on 决定；基础契约和核心先行，跨端验收最后执行。任务涉及一项主文件与其紧密关联测试、配置或接口调用方；不能把跨任务未完成的中间状态作为 release。

## journey_acceptance

开发者启动 hub 后，原生 Kotlin/JVM 和 Flutter Android 宿主显式接入；两个 AI 会话经真实 stdio 入口分别选择不同实例。通过真实 SemanticProvider 和自定义 handler 读取状态、执行命令并验证回调结果属于各自实例；切换目标期间旧能力和旧工具调用返回明确错误；断线后用户可见失败并在同实例重连后恢复。事件订阅确认、空流超时、队列溢出和有副作用超时均可见且不重放。此链使用真实跨端 transport 和真实 MethodChannel，mock 仅作故障注入，不以 demo 或 mock 替代。

BF018 当前仍为 in_progress，旧 attempt 的计时与独立评估证据只作历史，不自动继承到本次 revision；需按现行质量门重新核验并保留 checkpoint，不能直接标记完成。新规划审查 PASS 后由调度器按正式恢复规则重建并核对 28 项 checkpoint，保留 BF018 in_progress、未完成事实和既有 attempt 历史；旧 checkpoint 在此之前不得用于新任务图。

## R008-BF018：.dev-flow/architecture.md — 依据 DEC-R008-01/02 提前修订架构，明确过渡期旧授权代码暂存但新目标要求最终移除且新 hub 无鉴权 `✅ 已完成`

- 文件: `.dev-flow/architecture.md`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: []
- priority: 3
- risk_tags: []
- smoke_required: true
- mode: direct
- status: completed
- sourceCapabilities: ["BF302", "BF305", "BF101", "BF105"]
- sourceSlices: ["S03-migration", "S01-connection"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["新宪法授权中心设计并明确过渡期，不改变业务依赖、生命周期及跨语言契约约束", "宪法明确 Flutter 中心 socket 由平台原生端持有，同进程共享 owner 与单个 engine 生命周期解耦，宿主仍显式启停"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "新宪法授权中心设计并明确过渡期，不改变业务依赖、生命周期及跨语言契约约束"
    scenarios: ["审计历史授权不变量替换", "过渡和终态无矛盾", "原项目依赖与生命周期约束保留", "原生连接归属与共享 owner 文本逐项核对", "旧 attempt 不作为新版正式通过证据"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF018.1 依据 DEC-R008-01/02 提前修订架构，明确过渡期旧授权代码暂存但新目标要求最终移除且新 hub 无鉴权；R008-BF018.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。；明确原生连接与共享 owner，保留宿主显式启停；旧 attempt 的不完整计时链不作为本版本质量门；架构文件变更后暂停后续任务：按新 architecture 原始 SHA 核对 R008 analysis-review 的冻结 context_refs，重新独立审查受影响 analysis，再针对新 analysis 身份重新独立审查 design 和 plan、重绑 tasks manifest identity 与审查证据；R009/R010 已撤销旧放行，待各自按新上下文重审。上述门禁完成前不得推进 BF019 或使用旧 PASS；保留旧 reports、BF018 attempt 与 checkpoint 历史
- 关键代码片段：
  ```text
  ## 迁移期架构
  新 hub 无鉴权；历史 API 仅过渡，最终任务删除
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF019：python/pyproject.toml — 声明 websockets>=14,<17 并验证 Python 3.10 支持及打包依赖 `✅ 已完成`

- 文件: `python/pyproject.toml`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF018"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF305"]
- sourceSlices: ["S01-connection", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["安装依赖后 Python 3.10 和当前项目版本可导入服务器 API，打包元数据包含版本范围"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "安装依赖后 Python 3.10 和当前项目版本可导入服务器 API，打包元数据包含版本范围"
    scenarios: ["Python 3.10 可解析依赖", "当前版本 clean env 可安装", "依赖包元数据包含 websockets 版本"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF019.1 声明 websockets>=14,<17 并验证 Python 3.10 支持及打包依赖；R008-BF019.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  dependencies = ["websockets>=14,<17", "mcp>=1.28,<2"]
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF001：PROTOCOL.md — 定义 v1 中心通道、帧 schema、错误、订阅与安全注销生命周期；同步 fixtures/hub-v1/ 全部跨语言例子 `✅ 已完成`

- 文件: `PROTOCOL.md` + `fixtures/hub-v1/hello.json` + `fixtures/hub-v1/welcome.json` + `fixtures/hub-v1/request.json` + `fixtures/hub-v1/response.json` + `fixtures/hub-v1/snapshot.json` + `fixtures/hub-v1/event.json` + `fixtures/hub-v1/invalid.json`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF018"]
- priority: 3
- risk_tags: []
- smoke_required: true
- mode: direct
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF103", "BF104", "BF106", "BF203", "BF204", "BF305"]
- sourceSlices: ["S01-connection", "S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["协议 schema 与全部 v1 fixtures 自洽并用 Python JSON 解析验证；中心和原生客户端实际消费一致性由 BF016 在 BF002、BF008 完成后验证，Flutter Dart 只验证 MethodChannel 契约"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "协议 schema 与全部 v1 fixtures 自洽并用 Python JSON 解析验证；中心和原生客户端实际消费一致性由 BF016 在 BF002、BF008 完成后验证，Flutter Dart 只验证 MethodChannel 契约"
    scenarios: ["协议 schema 和合法/非法 fixture JSON 自洽", "版本及错误码字段一致", "中心和原生客户端消费由后续 BF016 验收"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF001.1 定义 v1 中心通道、帧 schema、错误、订阅与安全注销生命周期；同步 fixtures/hub-v1/ 全部跨语言例子；R008-BF001.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  type: hello | welcome | request | response | snapshot | snapshotResult | subscribe | subscribed | event | unsubscribe | subscriptionEnd
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF002：python/debug_control_plane/hub/protocol.py — 实现所有帧的严格编解码、版本和字段校验及大小限制，消费 fixtures/hub-v1/ `✅ 已完成`

- 文件: `python/debug_control_plane/hub/__init__.py` + `python/debug_control_plane/hub/protocol.py` + `python/tests/test_hub_protocol.py`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF001", "R008-BF019"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF203", "BF204", "BF305"]
- sourceSlices: ["S01-connection", "S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["合法帧逐字段往返，非法版本、字段、类型和超限返回确定错误且不崩溃"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "合法帧逐字段往返，非法版本、字段、类型和超限返回确定错误且不崩溃"
    scenarios: ["逐种帧 roundtrip", "版本不支持与字段缺失", "非法类型与消息过大"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF002.1 实现所有帧的严格编解码、版本和字段校验及大小限制，消费 fixtures/hub-v1/；R008-BF002.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  def decode_frame(raw: str) -> HubFrame: ...
  def encode_frame(frame: HubFrame) -> str: ...
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF003：python/debug_control_plane/hub/registry.py — 实现实例目录、连接代次、30 秒存活状态、在途请求及旧代次隔离 `✅ 已完成`

- 文件: `python/debug_control_plane/hub/registry.py` + `python/tests/test_hub_registry.py`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF002"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF102", "BF103", "BF104", "BF106"]
- sourceSlices: ["S01-connection"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["同设备多实例互不覆盖，旧连接关闭不影响新代次，在途断线明确失败且不重放"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "同设备多实例互不覆盖，旧连接关闭不影响新代次，在途断线明确失败且不重放"
    scenarios: ["同设备多实例隔离", "旧代次关闭不清除新连接", "30 秒断线并发与未决请求失败"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF003.1 实现实例目录、连接代次、30 秒存活状态、在途请求及旧代次隔离；R008-BF003.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  class InstanceRegistry:
      def attach(self, identity, connection): ...
      def detach(self, instance_id, generation, connection): ...
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF004：python/debug_control_plane/hub/server.py — 实现中心 WebSocket /app 与 /mcp、握手、请求分发、订阅/确认超时、心跳及 CLI 启停 `✅ 已完成`

- 文件: `python/debug_control_plane/hub/server.py` + `python/tests/test_hub_server.py`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF002", "R008-BF003"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF103", "BF104", "BF105", "BF106", "BF203", "BF204"]
- sourceSlices: ["S01-connection", "S02-mcp"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["应用主动连接及监听失败可观察，30 秒离线，订阅确认超时和会话关闭均释放资源"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "应用主动连接及监听失败可观察，30 秒离线，订阅确认超时和会话关闭均释放资源"
    scenarios: ["真实 WebSocket 握手及重连", "端口冲突和版本错误", "事件 ack 3 秒超时、队列满及清理"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF004.1 实现中心 WebSocket /app 与 /mcp、握手、请求分发、订阅/确认超时、心跳及 CLI 启停；R008-BF004.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  async def serve_hub(host: str, port: int) -> None: ...
  async def handle_app(socket, registry) -> None: ...
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF005：python/debug_control_plane/hub/mcp_session.py — 实现每入口独立 MCP Server 和 binding_epoch，实时 snapshot、工具集、旧视图拒绝、事件批处理 `✅ 已完成`

- 文件: `python/debug_control_plane/hub/mcp_session.py` + `python/tests/test_hub_mcp_session.py`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF003", "R008-BF004"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF201", "BF202", "BF203", "BF204"]
- sourceSlices: ["S02-mcp"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["两个会话目标隔离，切换绑定后旧 epoch 拒绝，迟到旧快照不覆盖新视图"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "两个会话目标隔离，切换绑定后旧 epoch 拒绝，迟到旧快照不覆盖新视图"
    scenarios: ["tools/list 每次实时快照且错误非空列表", "A 快照中途切 B 后迟到丢弃", "旧工具 epoch 拒绝及已发请求固定 A"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF005.1 实现每入口独立 MCP Server 和 binding_epoch，实时 snapshot、工具集、旧视图拒绝、事件批处理；R008-BF005.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  class HubMcpSession:
      async def select_instance(self, instance_id: str) -> int: ...
      async def list_tools(self): ...
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF006：python/debug_control_plane/hub/stdio_bridge.py — 实现只转发 MCP JSON-RPC 消息的 stdio 到本机 WebSocket 薄入口和关闭传播 `✅ 已完成`

- 文件: `python/debug_control_plane/hub/stdio_bridge.py` + `python/tests/test_hub_stdio_bridge.py` + `python/pyproject.toml`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF004", "R008-BF005"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF201", "BF202"]
- sourceSlices: ["S02-mcp"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["并发入口往返请求和通知不串扰，中心不可用时非零退出且 stdout 无诊断"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "并发入口往返请求和通知不串扰，中心不可用时非零退出且 stdout 无诊断"
    scenarios: ["两会话独立 JSON-RPC 和通知", "无中心时非零退出", "客户端 EOF 清理 session"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF006.1 实现只转发 MCP JSON-RPC 消息的 stdio 到本机 WebSocket 薄入口和关闭传播；R008-BF006.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  async def run_stdio_bridge(hub_uri: str) -> None: ...
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF007：kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt — 实现同锁声明快照和页面执行租约及异步关闭屏障；保留既有授权 API 和调用方直到 BF015 原子迁移 `✅ 已完成`

- 文件: `kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneTest.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneLeaseTest.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF001"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF203", "BF204", "BF302", "BF305"]
- sourceSlices: ["S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["并发快照一致，页面关闭与执行租约线性化、自注销不死锁，旧授权 API 及现有测试保持通过"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "并发快照一致，页面关闭与执行租约线性化、自注销不死锁，旧授权 API 及现有测试保持通过"
    scenarios: ["selector 租约取得后并发 close 等待", "close 后旧调用拒绝", "异常取消与重入无泄漏", "快照与 registry 更新 barrier"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF007.1 实现同锁声明快照和页面执行租约及异步关闭屏障；保留既有授权 API 和调用方直到 BF015 原子迁移；R008-BF007.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  suspend fun capabilitySnapshot(): CapabilitySnapshot
  suspend fun closeBegin(key: ScopedCapabilityKey, invocationId: String?): CloseId
  suspend fun closeAwait(id: CloseId, invocationId: String?)
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF014：python/debug_control_plane/mcp_plane/server.py — Python 原子迁移 mcp_plane/server.py、bridge_client.py、authorization.py、token_provider.py 及其测试：中心 semantic provider 装配并删除授权与 token `✅ 已完成`

- 文件: `python/debug_control_plane/mcp_plane/server.py` + `python/debug_control_plane/mcp_plane/bridge_client.py` + `python/debug_control_plane/mcp_plane/capability_mirror.py` + `python/debug_control_plane/mcp_plane/__init__.py` + `python/debug_control_plane/mcp_plane/authorization.py` + `python/debug_control_plane/mcp_plane/token_provider.py` + `python/tests/test_server.py` + `python/tests/test_bridge_client.py` + `python/tests/test_authorization.py` + `python/tests/test_token_provider.py` + `python/tests/test_mcp_authorization_integration.py` + `python/tests/test_capability_mirror.py` + `python/tests/test_acceptance_flutter_app_auth.py` + `python/tests/test_dart_plane_persistence.py` + `kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt` + `python/pyproject.toml` + `python/debug_control_plane/hub/mcp_session.py` + `python/debug_control_plane/hub/mcp_transport.py` + `python/debug_control_plane/hub/server.py` + `python/debug_control_plane/hub/stdio_bridge.py` + `python/tests/_smoke_server_entry.py` + `python/tests/test_e2e_mock.py` + `python/tests/test_hub_integration.py` + `python/tests/test_hub_server.py` + `python/tests/test_hub_stdio_bridge.py` + `.dev-flow/R008/evidence/R008-BF014-unit-backend-test.log`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF004", "R008-BF005", "R008-BF006"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF201", "BF202", "BF203", "BF204", "BF302", "BF303"]
- sourceSlices: ["S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["不再读取旧 token 或调用授权；真实 provider 与自定义 handler 经中心绑定实例返回独立结果；Python 全套测试通过"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "不再读取旧 token 或调用授权；真实 provider 与自定义 handler 经中心绑定实例返回独立结果；Python 全套测试通过"
    scenarios: ["真实 semantic provider 和 handler 两 session 绑定隔离", "无 token 文件及授权交互", "旧 adapter 报明确兼容错误"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF014.1 Python 原子迁移 mcp_plane/server.py、bridge_client.py、authorization.py、token_provider.py 及其测试：中心 semantic provider 装配并删除授权与 token；R008-BF014.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  def create_hub_session(registry, providers, tool_handlers) -> HubMcpSession: ...
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF026：scripts/run-tests.sh — 先将项目内 scripts/run-tests.sh 从只读外部 symlink 物化为仓库内普通文件而不改外部来源，再原子更新 runner：在 tests.layer.domain 为 null 的 skip 分支前检测该 task 专属 override，存在则运行；仅 exit 77 且输出精确 XLF_DEFERRED:device_required 时写正式 status=deferred/deferred_reason=device_required，其他失败保持 fail；无 override 时 null 仍 skipped_explicit_null；补隔离夹具测试，禁止配置全局绑定 R008 专用脚本 `✅ 已完成`

- 文件: `scripts/run-tests.sh` + `ci/test-run-tests-override.sh` + `.dev-flow/R008/test-overrides/R008-BF026/unit-backend.sh` + `.dev-flow/R008/evidence/R008-BF026-unit-backend-test.log`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF018"]
- priority: 3
- risk_tags: []
- smoke_required: true
- mode: direct
- status: completed
- sourceCapabilities: ["BF304", "BF305"]
- sourceSlices: ["S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["runner 自测覆盖 null+override 实际执行、无 override 维持跳过、白名单 deferred 与非白名单失败，其他 RC 默认命令不变"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "runner 自测覆盖 null+override 实际执行、无 override 维持跳过、白名单 deferred 与非白名单失败，其他 RC 默认命令不变"
    scenarios: ["null 配置但有任务 override 时确实运行并保留输出", "无 override 的 null 配置保持 skipped_explicit_null", "exit 77 加精确白名单标记写 deferred/device_required", "任意其他 exit 或伪造 reason 写 fail，其他 RC 命令不变"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF026.1 先将项目内 scripts/run-tests.sh 从只读外部 symlink 物化为仓库内普通文件而不改外部来源，再原子更新 runner：在 tests.layer.domain 为 null 的 skip 分支前检测该 task 专属 override，存在则运行；仅 exit 77 且输出精确 XLF_DEFERRED:device_required 时写正式 status=deferred/deferred_reason=device_required，其他失败保持 fail；无 override 时 null 仍 skipped_explicit_null；补隔离夹具测试，禁止配置全局绑定 R008 专用脚本；R008-BF026.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  if task_override_exists: run_override_even_if_config_null()
  if exit_code == 77 and exact_marker == "XLF_DEFERRED:device_required": write_deferred_log()
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF020：kotlin/build.gradle.kts — 声明 OkHttp 4.12.0 和 MockWebServer；在 flutter_debug_control_plane/android/settings.gradle.kts 实际添加 includeBuild("../../kotlin") 和 dependencySubstitution，将 com.github.xiaolutang:debug_control_plane 替换为 composite 根 project(":")；验证 root JDK17 与 plugin API21 编译及依赖指向工作区 Kotlin `✅ 已完成`

- 文件: `kotlin/build.gradle.kts` + `flutter_debug_control_plane/android/build.gradle.kts` + `.dev-flow/R008/test-overrides/R008-BF020/unit-android.sh` + `flutter_debug_control_plane/android/settings.gradle.kts` + `.dev-flow/R008/evidence/R008-BF020-unit-android-test.log`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF018", "R008-BF026"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF304"]
- sourceSlices: ["S01-connection", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["根 JVM 与独立 plugin 工程均通过构建，dependencyInsight 显示目标坐标替换为 ../../kotlin 本地 project 而非 0.5.3 JitPack；发布宿主不受 standalone settings 影响"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "根 JVM 与独立 plugin 工程均通过构建，dependencyInsight 显示目标坐标替换为 ../../kotlin 本地 project 而非 0.5.3 JitPack；发布宿主不受 standalone settings 影响"
    scenarios: ["JVM 17 Gradle 构建", "Android API 21 编译", "MockWebServer 测试依赖可解析", "unit.android override 覆盖根 Kotlin 和独立 Android plugin 构建", "独立 plugin dependencyInsight 验证 com.github.xiaolutang:debug_control_plane 指向 includeBuild ../../kotlin", "添加本地 core 新 API 的 plugin 构建不解析旧 JitPack 0.5.3"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF020.1 声明 OkHttp 4.12.0 和 MockWebServer；在 flutter_debug_control_plane/android/settings.gradle.kts 实际添加 includeBuild("../../kotlin") 和 dependencySubstitution，将 com.github.xiaolutang:debug_control_plane 替换为 composite 根 project(":")；验证 root JDK17 与 plugin API21 编译及依赖指向工作区 Kotlin；R008-BF020.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  implementation("com.squareup.okhttp3:okhttp:4.12.0")
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF008：kotlin/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt — 新增 Kotlin HubClient、安全实例 ID、请求和事件通道、重连与宿主停止 `✅ 已完成`

- 文件: `kotlin/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/HubClientTest.kt` + `.dev-flow/R008/evidence/R008-BF008-unit-android-test.log` + `.dev-flow/R008/test-overrides/R008-BF008/unit-android.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF001", "R008-BF007", "R008-BF020"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF103", "BF104", "BF105", "BF106", "BF203", "BF204"]
- sourceSlices: ["S01-connection", "S02-mcp"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["无监听端口主动连中心，重连复用实例 ID，stop 取消重连并释放订阅"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "无监听端口主动连中心，重连复用实例 ID，stop 取消重连并释放订阅"
    scenarios: ["初次连接与三十秒断线", "stop 取消重连", "16 字节安全随机 ID 与重连复用", "请求响应及事件"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF008.1 新增 Kotlin HubClient、安全实例 ID、请求和事件通道、重连与宿主停止；R008-BF008.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  class HubClient(private val plane: ControlPlane, private val config: HubConfig) {
      fun start()
      suspend fun stop()
  }
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF009：dart/lib/src/control_plane.dart — 实现 Dart 同锁/串行一致能力快照、页面执行租约及异步关闭；保留授权 API 至 BF021 `✅ 已完成`

- 文件: `dart/lib/src/control_plane.dart` + `dart/test/control_plane_test.dart` + `dart/test/control_plane_lease_test.dart` + `.dev-flow/R008/test-overrides/R008-BF009/unit-flutter.sh` + `.dev-flow/R008/evidence/R008-BF009-unit-flutter-test.log`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF001", "R008-BF026"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF203", "BF204", "BF302", "BF305"]
- sourceSlices: ["S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["快照不混合 registry 版本，租约与注销并发不误操作，既有授权调用方和测试保持通过"]
- test_tasks:
  - type: unit
    layer: unit
    domain: flutter
    description: "快照不混合 registry 版本，租约与注销并发不误操作，既有授权调用方和测试保持通过"
    scenarios: ["注册表快照复制与并发变更", "租约与 close 的 barrier", "异常取消和自注销无死锁", "unit.flutter 的任务专属 override 在 dart/ 执行 fvm flutter test，而非插件默认套件"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF009.1 实现 Dart 同锁/串行一致能力快照、页面执行租约及异步关闭；保留授权 API 至 BF021；R008-BF009.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  Future<CapabilitySnapshot> capabilitySnapshot();
  Future<CloseId> closeBegin(ScopedCapabilityKey key, {String? invocationId});
  Future<void> closeAwait(CloseId id, {String? invocationId});
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF010：dart/lib/src/hub_client.dart — 移除 Dart 中心直连 WIP 并保留页面能力 `✅ 已完成`

- 文件: `dart/lib/src/hub_client.dart` + `.dev-flow/R008/test-overrides/R008-BF010/unit-flutter.sh` + `.dev-flow/R008/evidence/R008-BF010-unit-flutter-test.log` + `dart/test/hub_client_smoke.dart` + `dart/test/hub_real_peer.dart`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF001", "R008-BF009", "R008-BF026", "R008-BF027"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF203", "BF204"]
- sourceSlices: ["S01-connection", "S02-mcp"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["Dart 中心 WebSocket 实现和公开导出被移除，页面声明、selector 与关闭租约仍通过现有 Dart 测试"]
- test_tasks:
  - type: unit
    layer: unit
    domain: flutter
    description: "Dart 中心 WebSocket 实现和公开导出被移除，页面声明、selector 与关闭租约仍通过现有 Dart 测试"
    scenarios: ["不再包含 hub socket 或公开导出", "保留页面注册与旧 selector 测试", "任务 override 在隔离 Dart 包运行 fvm flutter test"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF010.1 核查 WIP 及其专属测试、导出和调用方，移除纯 Dart 网络 driver；保留页面能力和其他真实原生测试使用的共享 fixture；R008-BF010.2 添加针对性测试和可复跑证据。；创建 unit-flutter.sh override 调用 BF027 隔离 helper，在临时 dart 包运行 fvm flutter test 并检查导出；不改工作区 pubspec override 或锁文件
- 关键代码片段：
  ```text
  remove HubClient; retain page capability APIs
  ```
- 改动理由/上下文：确保原生连接方向及跨进程身份、页面安全和资源生命周期可验证。

## R008-BF023：kotlin/src/test/kotlin/com/pantas/debug/controlplane/HubIntegrationTest.kt — 新增 Kotlin 可执行常驻 driver 和 Gradle runHubTestDriver 任务；接收 HUB_URL 与 HUB_INSTANCE_LABEL，连接成功时 stdout 输出一行 JSON {type:ready,instanceId}；逐行读取 stdin JSON {id,op,args}，支持 snapshot、setPage、emit、pause、resume、disconnect、exit 并以同 id 返回 JSON，诊断只写 stderr；进程退出 finally 释放连接。独立 HubIntegrationTest 自启动 --port 0 中心并用同一 driver、读取 HUB_READY，独立命令 ./gradlew :kotlin:test --tests com.pantas.debug.controlplane.HubIntegrationTest `✅ 已完成`

- 文件: `kotlin/src/test/kotlin/com/pantas/debug/controlplane/HubIntegrationTest.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/HubTestDriver.kt` + `kotlin/build.gradle.kts` + `.dev-flow/R008/evidence/R008-BF023-unit-android-test.log` + `.dev-flow/R008/test-overrides/R008-BF023/unit-android.sh` + `kotlin/src/main/kotlin/com/pantas/debug/controlplane/EventBus.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/HubClientTest.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF004", "R008-BF008"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF103", "BF104", "BF105", "BF106", "BF203", "BF204"]
- sourceSlices: ["S01-connection", "S02-mcp"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["driver 命令 ./gradlew -q :kotlin:runHubTestDriver 可由外部传 HUB_URL 启动并常驻、ready、执行控制、退出；独立测试自启中心和清理成功"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "driver 命令 ./gradlew -q :kotlin:runHubTestDriver 可由外部传 HUB_URL 启动并常驻、ready、执行控制、退出；独立测试自启中心和清理成功"
    scenarios: ["外部 HUB_URL 实际连接同一可用 hub 并返回 instanceId ready", "stdin JSON id/op/args 控制并按 id 返回；stdout 仅 JSON、stderr 诊断", "pause/resume/disconnect/exit 故障注入与清理", "独立 Gradle test 自启 port 0 中心并复用同一 driver"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF023.1 新增 Kotlin 可执行常驻 driver 和 Gradle runHubTestDriver 任务；接收 HUB_URL 与 HUB_INSTANCE_LABEL，连接成功时 stdout 输出一行 JSON {type:ready,instanceId}；逐行读取 stdin JSON {id,op,args}，支持 snapshot、setPage、emit、pause、resume、disconnect、exit 并以同 id 返回 JSON，诊断只写 stderr；进程退出 finally 释放连接。独立 HubIntegrationTest 自启动 --port 0 中心并用同一 driver、读取 HUB_READY，独立命令 ./gradlew :kotlin:test --tests com.pantas.debug.controlplane.HubIntegrationTest；R008-BF023.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  class HubIntegrationTest { fun connectsAndHandlesSnapshot() }
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF024：flutter_debug_control_plane/example/integration_test/hub_native_driver_test.dart — 构建真实 Flutter Android 测试宿主及原生连接 driver `✅ 已完成`

- 文件: `flutter_debug_control_plane/example/integration_test/hub_native_driver_test.dart` + `.dev-flow/R008/test-overrides/R008-BF024/integration-flutter.sh` + `flutter_debug_control_plane/example/android/app/build.gradle.kts` + `python/tests/r008_flutter_driver_smoke.py`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF004", "R008-BF011", "R008-BF012", "R008-BF013", "R008-BF026", "R008-BF027", "R008-BF028"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF103", "BF104", "BF105", "BF106", "BF203", "BF204"]
- sourceSlices: ["S01-connection", "S02-mcp"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["真实 Flutter engine 通过原生 MethodChannel 连接中心并报告 ready 和 instanceId，可受控执行页面与故障操作且退出清理", "两个不同 applicationId 的真实宿主可通过测试协调器独立控制、报告 ready 和 instanceId，并使用测试自有 adb 映射清理"]
- test_tasks:
  - type: integration
    layer: integration
    domain: flutter
    description: "真实 Flutter engine 通过原生 MethodChannel 连接中心并报告 ready 和 instanceId，可受控执行页面与故障操作且退出清理"
    scenarios: ["宿主传入经 adb reverse 映射的地址", "ready 后记录 instanceId 与 appId", "控制页面注册、关闭、暂停与断开", "不创建 Dart 中心 socket", "integration-flutter.sh 调用 BF027 helper 执行 fvm flutter test integration_test/hub_native_driver_test.dart -d serial", "无设备仅允许精确 XLF_DEFERRED:device_required 并记录正式 deferred", "两 flavor 构建安装独立 applicationId 并等待原生 ready", "adb forward 的双向控制请求带 id、超时和结果，退出后仅移除自有映射"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF024.1 使用 integration_test 宿主和原生 channel 建立可控 driver，命令及 ready 信号明确；测试通过任务专属 override 在真实 serial 上执行；R008-BF024.2 添加针对性测试和可复跑证据。；建立 test-only 双向控制：设备端仅绑定 loopback 的临时 HTTP server，ready 经 instrumentation 输出单行 JSON {type,appId,instanceId,controlPort}；协调器读取端口后 adb forward tcp:0 tcp:controlPort，POST JSON {id,op,args} 并等待 {id,result,error}，支持 setPage/snapshot/emit/pause/resume/disconnect/exit，snapshot 返回当前 capability 声明与 revision，超时显式失败；测试控制通道不连接中心。配置两个 app flavor 分别有独立 applicationId；使用 adb reverse 把中心端口映射到设备，finally 停止测试自有进程与应用、移除本次 forward/reverse；在 integration-flutter.sh 中记录 serial 与 deferred；BF024 专属 integration-flutter.sh 必须自包含 smoke：启动 python -m debug_control_plane.hub.server --host 127.0.0.1 --port 0，解析 stderr 的 HUB_READY 获取端口，读取指定 serial，建立专属 adb reverse；分别构建并安装两个 flavor 的不同 applicationId，启动两个真实 Flutter integration_test 并各自等待 instrumentation JSON ready，读取 controlPort 并 adb forward tcp:0，向该端口发送 setPage、snapshot、exit 并校验同 id 回复；有界等待 flutter test 退出并在 finally 仅停止本任务进程及移除自有映射。BF016 后续复用该 driver 协议但不提供 BF024 的前置协调器
- 关键代码片段：
  ```text
  startHub(config); reportReady(instanceId); control(setPage, pause, disconnect, exit)
  ```
- 改动理由/上下文：确保原生连接方向及跨进程身份、页面安全和资源生命周期可验证。

## R008-BF027：ci/r008-local-flutter-test.sh — 创建可复用隔离测试助手：在 mktemp 工作区按原相对路径复制当前 dart、flutter_debug_control_plane、kotlin、fixtures 和 python 源码（排除 .venv、build、.dart_tool、.gradle 缓存）；临时 plugin 写 pubspec_overrides.yaml 指向 ../dart，example 使用既有本地路径和 ../../../kotlin composite；支持分别在临时 dart、plugin、example 执行测试，Android integration 从临时 example 启动；trap 清理，原工作区 override 和 lock 不变 `✅ 已完成`

- 文件: `ci/r008-local-flutter-test.sh` + `.dev-flow/R008/test-overrides/R008-BF027/unit-flutter.sh` + `.dev-flow/R008/evidence/R008-BF027-unit-flutter-test.log`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF020", "R008-BF026"]
- priority: 3
- risk_tags: []
- smoke_required: true
- mode: direct
- status: completed
- sourceCapabilities: ["BF304", "BF305"]
- sourceSlices: ["S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["隔离副本包含兄弟 fixtures 和 python 源码使现有 dart 黄金 fixture 全量测试通过；plugin 与 example 解析临时本地 Dart 和 Kotlin；原工作区用户 override/lock 不变"]
- test_tasks:
  - type: unit
    layer: unit
    domain: flutter
    description: "隔离副本包含兄弟 fixtures 和 python 源码使现有 dart 黄金 fixture 全量测试通过；plugin 与 example 解析临时本地 Dart 和 Kotlin；原工作区用户 override/lock 不变"
    scenarios: ["通过 package_config.json 验证临时 plugin 指向临时 dart 工作副本而非 hosted", "已存在用户 override 和 lock 时原工作区文件逐字节不变", "无原有 override 时执行完仍不存在", "异常退出 trap 清理临时工作区", "example 的本地依赖链同样指向临时源码", "实际运行临时 dart/ 的 fvm flutter test 全量，golden_fixture_test 能读取兄弟 fixtures 与 python 源码", "临时 example 的 Android composite 从 ../../../kotlin 解析本地 core", "example 宿主而非 plugin library 执行 integration_test"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF027.1 创建可复用隔离测试助手：在 mktemp 工作区按原相对路径复制当前 dart、flutter_debug_control_plane、kotlin、fixtures 和 python 源码（排除 .venv、build、.dart_tool、.gradle 缓存）；临时 plugin 写 pubspec_overrides.yaml 指向 ../dart，example 使用既有本地路径和 ../../../kotlin composite；支持分别在临时 dart、plugin、example 执行测试，Android integration 从临时 example 启动；trap 清理，原工作区 override 和 lock 不变；R008-BF027.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  run_local_flutter_test mode device_serial
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF011：flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/ChannelProtocol.kt — 追加 hub、registrationId、resolveOrAbort、epoch、closeBegin/closeAwait、invocationId 通道字段并同步 Dart 常量；过渡期保留 authPolicy 常量 `✅ 已完成`

- 文件: `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/ChannelProtocol.kt` + `flutter_debug_control_plane/lib/src/channel_protocol.dart` + `flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/ChannelProtocolAlignmentTest.kt` + `.dev-flow/R008/test-overrides/R008-BF011/unit-android.sh` + `.dev-flow/R008/test-overrides/R008-BF011/unit-flutter.sh` + `.dev-flow/R008/evidence/R008-BF011-unit-android-test.log` + `.dev-flow/R008/evidence/R008-BF011-unit-flutter-test.log` + `flutter_debug_control_plane/test/channel_protocol_alignment_test.dart` + `flutter_debug_control_plane/test/channel_protocol_hub_test.dart`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF001", "R008-BF007", "R008-BF026", "R008-BF027"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF203", "BF204", "BF304"]
- sourceSlices: ["S01-connection", "S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["Android 与 Dart 新字段常量逐项对齐，旧授权通道常量与现有调用保持可编译"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "Android 与 Dart 新字段常量逐项对齐，旧授权通道常量与现有调用保持可编译"
    scenarios: ["Kotlin/Dart 常量逐项对齐", "保留旧常量至迁移完成", "新 id/epoch 负例", "unit.android override 运行独立 Android plugin JVM 测试", "unit.flutter 运行 Dart channel 常量对齐测试", "Flutter 专用 override 调用隔离工作区 helper，验证 plugin 实际依赖本地 Dart core，不改真实工作区 override 或锁文件"]
  - type: unit
    layer: unit
    domain: flutter
    description: "Android 与 Dart 新字段常量逐项对齐，旧授权通道常量与现有调用保持可编译"
    scenarios: ["Kotlin/Dart 常量逐项对齐", "保留旧常量至迁移完成", "新 id/epoch 负例", "unit.android override 运行独立 Android plugin JVM 测试", "unit.flutter 运行 Dart channel 常量对齐测试", "Flutter 专用 override 调用隔离工作区 helper，验证 plugin 实际依赖本地 Dart core，不改真实工作区 override 或锁文件"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF011.1 追加 hub、registrationId、resolveOrAbort、epoch、closeBegin/closeAwait、invocationId 通道字段并同步 Dart 常量；过渡期保留 authPolicy 常量；R008-BF011.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。；同步 engine.describe、hubState/operationId、事件 eventToken 的双端常量与契约测试
- 关键代码片段：
  ```text
  object ChannelProtocol {
   const val PLANE_START_HUB = "plane.startHub"
   const val REGISTRATION_ID = "registrationId"
  }
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF028：flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/NativeControlPlaneBridge.kt — 实现独立于 engine 的共享 plane 和连接 owner `✅ 已完成`

- 文件: `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/NativeControlPlaneBridge.kt` + `kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt` + `flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/SharedHubOwnerTest.kt` + `.dev-flow/R008/test-overrides/R008-BF028/unit-android.sh` + `.dev-flow/R008/evidence/R008-BF028-unit-android-test.log`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF007", "R008-BF008", "R008-BF011", "R008-BF026", "R008-BF027"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF103", "BF105", "BF106", "BF203", "BF204"]
- sourceSlices: ["S01-connection", "S02-mcp"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["同进程共享 plane 同配置只有一条中心连接，单 engine 退出不影响其他使用者，最后引用和未确认 handler 遵循关闭屏障"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "同进程共享 plane 同配置只有一条中心连接，单 engine 退出不影响其他使用者，最后引用和未确认 handler 遵循关闭屏障"
    scenarios: ["并发 acquire/release 与失败回滚", "不同配置返回 hub_config_conflict", "service-owned plane 不被 plugin 停止", "最后引用退出时未确认 handler 保持 closing 并隔离资源", "unit-android.sh 运行独立 plugin testDebugUnitTest 及必要 Kotlin core 测试"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF028.1 以独立 owner scope、锁内引用登记和配置校验管理单连接，detach 先隐藏注册并隔离未确认调用，最后释放以可确认的 handler 终态为屏障；R008-BF028.2 添加针对性测试和可复跑证据。；创建 unit-android.sh，使用 ./gradlew -p flutter_debug_control_plane/android testDebugUnitTest 和必要的 ./gradlew :kotlin:test，确保本地 Kotlin composite 及 Flutter jar 可解析；unit-android.sh 从实际 Flutter SDK 根定位 bin/cache/artifacts/engine/android-arm/flutter.jar（可由 FLUTTER_ROOT 显式提供并验证文件存在），运行 ./gradlew -p flutter_debug_control_plane/android testDebugUnitTest -PflutterDebugJar=<实际jar>；缺 jar 明确失败，不回退根工程
- 关键代码片段：
  ```text
  suspend fun acquire(engine, config): Lease; suspend fun release(lease): CloseResult
  ```
- 改动理由/上下文：确保原生连接方向及跨进程身份、页面安全和资源生命周期可验证。

## R008-BF012：flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt — 接入 HubClient 及 native registry 幂等提交与 tombstone、engine epoch、租约 close 两阶段；过渡期保留授权装配至 BF015 `✅ 已完成`

- 文件: `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt` + `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DartCapabilityRegistry.kt` + `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/NativeControlPlaneBridge.kt` + `flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPluginTest.kt` + `flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/HubRegistrationTest.kt` + `.dev-flow/R008/test-overrides/R008-BF012/unit-android.sh` + `.dev-flow/R008/evidence/R008-BF012-unit-android-test.log`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF007", "R008-BF008", "R008-BF011", "R008-BF026", "R008-BF028"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF104", "BF105", "BF203", "BF204", "BF302", "BF304"]
- sourceSlices: ["S01-connection", "S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["native 提交与幂等解析同锁，迟到 register 被 tombstone 阻止，detach 清理，既有授权装配仍可构建", "原生注册代次 token、engine epoch 和 operationId 原子校验，旧事件不能投向同 key 的新注册"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "native 提交与幂等解析同锁，迟到 register 被 tombstone 阻止，detach 清理，既有授权装配仍可构建"
    scenarios: ["prepare 后 commit 前并发 snapshot", "resolveOrAbort 先于迟到 commit 封禁", "满容量返回 indeterminate", "旧 engine epoch 拒绝", "unit.android override 运行独立 Android plugin JVM 测试", "旧 token 延迟后同 key 重注册被拒", "A detach 后 B 保持连接并能调用", "最后引用未确认 handler 保持 closing"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF012.1 接入 HubClient 及 native registry 幂等提交与 tombstone、engine epoch、租约 close 两阶段；过渡期保留授权装配至 BF015；R008-BF012.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。；接入共享 owner；同 engine 重复启动与配置冲突明确失败，旧 operation/epoch 及旧 eventToken 被拒；detach 未确认租约保持隔离
- 关键代码片段：
  ```text
  suspend fun resolveOrAbort(engineEpoch: String, registrationId: String): RegistrationResult
  suspend fun closeBegin(scope: ScopeKey, invocationId: String?): CloseId
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF013：flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart — Dart handler 先 prepare、幂等解析、跨 channel invocationId Zone、两阶段关闭及 startHub；保留 AuthPolicy 至 BF021 `✅ 已完成`

- 文件: `flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart` + `flutter_debug_control_plane/test/native_control_plane_bridge_test.dart` + `flutter_debug_control_plane/test/hub_registration_test.dart` + `.dev-flow/R008/test-overrides/R008-BF013/unit-flutter.sh` + `.dev-flow/R008/evidence/R008-BF013-unit-flutter-test.log` + `flutter_debug_control_plane/test/native_hub_bridge_test.dart`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF009", "R008-BF011", "R008-BF012", "R008-BF027"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF203", "BF204", "BF301", "BF304"]
- sourceSlices: ["S01-connection", "S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["可独立运行的 Flutter 组件替身测试覆盖 prepare、幂等恢复及 Zone 重入，真实双向 MethodChannel 由 BF025 实机或设备缺席 deferred 验收"]
- test_tasks:
  - type: unit
    layer: unit
    domain: flutter
    description: "可独立运行的 Flutter 组件替身测试覆盖 prepare、幂等恢复及 Zone 重入，真实双向 MethodChannel 由 BF025 实机或设备缺席 deferred 验收"
    scenarios: ["组件替身：Dart handler 在 native commit 前就绪", "组件替身：丢响应后保留 handler 幂等恢复", "组件替身：Zone 中传递 invocationId 重入 close", "真实双向通道由 BF025 承接，不声称本任务已实测", "Flutter 专用 override 调用隔离工作区 helper，验证 plugin 实际依赖本地 Dart core，不改真实工作区 override 或锁文件"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF013.1 Dart handler 先 prepare、幂等解析、跨 channel invocationId Zone、两阶段关闭及 startHub；保留 AuthPolicy 至 BF021；R008-BF013.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。；通过 engine.describe 支持先注册后启动；状态事件按 epoch/operationId 过滤，新版 events.emit 携注册专属 token，未确认调用不提前释放 handler
- 关键代码片段：
  ```text
  Future<void> startHub(HubConfig config);
  Future<CloseId> closeBegin(ScopeKey scope);
  Future<void> closeAwait(CloseId id);
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF015：kotlin/src/main/kotlin/com/pantas/debug/controlplane/DebugAuth.kt — 原子删除 Kotlin core 与 Android plugin 授权实现及 JVM 测试；过渡期保留通道常量并显式拒绝非空 authPolicy 为 unsupported_auth_policy，同步迁移受影响的 Flutter/Android 测试，BF021 再删 Dart API `✅ 已完成`

- 文件: `kotlin/src/main/kotlin/com/pantas/debug/controlplane/DebugAuth.kt` + `kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt` + `kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlaneServer.kt` + `kotlin/src/main/kotlin/com/pantas/debug/controlplane/HttpSseTransport.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/DebugAuthTest.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneAuthTest.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneTest.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/SseAndRoutingIntegrationTest.kt` + `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/PluginDebugAuth.kt` + `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt` + `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/NativeControlPlaneBridge.kt` + `flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/PluginAuthPolicyTest.kt` + `flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/PluginDebugAuthManagerTest.kt` + `flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/PluginDebugAuthStorePersistenceTest.kt` + `flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPluginTest.kt` + `flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlanePluginOwnershipTest.kt` + `flutter_debug_control_plane/test/auth_policy_test.dart` + `.dev-flow/R008/test-overrides/R008-BF015/unit-android.sh` + `.dev-flow/R008/test-overrides/R008-BF015/unit-flutter.sh`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF006", "R008-BF007", "R008-BF008", "R008-BF011", "R008-BF012", "R008-BF013", "R008-BF014", "R008-BF026", "R008-BF027"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF302", "BF303", "BF304", "BF305"]
- sourceSlices: ["S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["Kotlin、Android 和受影响 Flutter 测试同轮通过；旧 Dart 显式 authPolicy 在过渡期得到 unsupported_auth_policy、缺省启动无授权，BF021 移除 Dart API 后清理常量"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "Kotlin、Android 和受影响 Flutter 测试同轮通过；旧 Dart 显式 authPolicy 在过渡期得到 unsupported_auth_policy、缺省启动无授权，BF021 移除 Dart API 后清理常量"
    scenarios: ["Kotlin core 和 Android plugin 构建及测试", "Flutter Dart 旧非空 authPolicy 调用返回 unsupported_auth_policy", "缺省 HTTP 启动不授权且可用", "迁移旧 auth 测试断言并保持全量测试通过", "unit.android override 运行根 Kotlin 与独立 Android plugin JVM 测试", "unit.flutter 单独生成日志并运行受影响插件测试", "Flutter 专用 override 调用隔离工作区 helper，验证 plugin 实际依赖本地 Dart core，不改真实工作区 override 或锁文件"]
  - type: unit
    layer: unit
    domain: flutter
    description: "Kotlin、Android 和受影响 Flutter 测试同轮通过；旧 Dart 显式 authPolicy 在过渡期得到 unsupported_auth_policy、缺省启动无授权，BF021 移除 Dart API 后清理常量"
    scenarios: ["Kotlin core 和 Android plugin 构建及测试", "Flutter Dart 旧非空 authPolicy 调用返回 unsupported_auth_policy", "缺省 HTTP 启动不授权且可用", "迁移旧 auth 测试断言并保持全量测试通过", "unit.android override 运行根 Kotlin 与独立 Android plugin JVM 测试", "unit.flutter 单独生成日志并运行受影响插件测试", "Flutter 专用 override 调用隔离工作区 helper，验证 plugin 实际依赖本地 Dart core，不改真实工作区 override 或锁文件"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF015.1 原子删除 Kotlin core 与 Android plugin 授权实现及 JVM 测试；过渡期保留通道常量并显式拒绝非空 authPolicy 为 unsupported_auth_policy，同步迁移受影响的 Flutter/Android 测试，BF021 再删 Dart API；R008-BF015.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  // 参照 DEC-R008-01/05 更新文档、协议及测试引用
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF021：dart/lib/src/debug_auth.dart — 原子删除 Dart core 和 Flutter Dart 的授权公开 API、store、导出、example 授权 UI 与受影响测试，保留显式 legacy HTTP 无授权 `✅ 已完成`

- 文件: `dart/lib/src/debug_auth.dart` + `dart/lib/src/debug_auth_store.dart` + `dart/lib/src/control_plane.dart` + `dart/lib/debug_control_plane.dart` + `dart/test/control_plane_auth_test.dart` + `dart/test/debug_auth_test.dart` + `dart/test/debug_auth_store_test.dart` + `flutter_debug_control_plane/lib/src/auth_policy.dart` + `flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart` + `flutter_debug_control_plane/lib/src/channel_protocol.dart` + `flutter_debug_control_plane/lib/flutter_debug_control_plane.dart` + `flutter_debug_control_plane/test/auth_policy_test.dart` + `flutter_debug_control_plane/example/lib/src/auth_dialog.dart` + `flutter_debug_control_plane/example/integration_test/auth_acceptance_test.dart` + `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/ChannelProtocol.kt` + `dart/lib/src/http_sse_transport.dart` + `dart/test/control_plane_test.dart` + `dart/test/http_sse_transport_test.dart` + `dart/test/golden_fixture_test.dart` + `flutter_debug_control_plane/test/channel_protocol_alignment_test.dart` + `flutter_debug_control_plane/test/native_control_plane_bridge_test.dart` + `flutter_debug_control_plane/example/lib/main.dart` + `flutter_debug_control_plane/example/lib/src/acceptance_plane.dart` + `flutter_debug_control_plane/example/lib/src/acceptance_plane_host.dart` + `flutter_debug_control_plane/example/lib/src/acceptance_controller.dart` + `flutter_debug_control_plane/example/lib/src/android_native_plane.dart` + `flutter_debug_control_plane/example/integration_test/acceptance_pytest_driver_test.dart` + `flutter_debug_control_plane/example/integration_test/acceptance_integration_test.dart` + `flutter_debug_control_plane/example/test/acceptance_plane_test.dart` + `flutter_debug_control_plane/example/test/acceptance_controller_test.dart` + `.dev-flow/R008/test-overrides/R008-BF021/unit-flutter.sh`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF009", "R008-BF013", "R008-BF015", "R008-BF026", "R008-BF027"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF302", "BF303", "BF304", "BF305"]
- sourceSlices: ["S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["Dart/Flutter/example 构建与测试同轮通过，公开授权符号与请求链删除，legacy HTTP 无 token 可用"]
- test_tasks:
  - type: unit
    layer: unit
    domain: flutter
    description: "Dart/Flutter/example 构建与测试同轮通过，公开授权符号与请求链删除，legacy HTTP 无 token 可用"
    scenarios: ["Dart 和 Flutter 测试", "example 无授权 UI 调用", "移除公开授权 store 和 export", "legacy HTTP 无 token", "unit.flutter override 依序实际运行 dart、Flutter plugin、example 相关测试", "Flutter 专用 override 调用隔离工作区 helper，验证 plugin 实际依赖本地 Dart core，不改真实工作区 override 或锁文件"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF021.1 原子删除 Dart core 和 Flutter Dart 的授权公开 API、store、导出、example 授权 UI 与受影响测试，保留显式 legacy HTTP 无授权；R008-BF021.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  // 移除 DebugAuthManager、DebugAuthStore、AuthPolicy 及调用方
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF022：README.md — 迁移根及各包文档、示例和 CHANGELOG，列明旧入口、授权 API 移除和新配置 `✅ 已完成`

- 文件: `README.md` + `CHANGELOG.md` + `PROTOCOL.md` + `dart/README.md` + `dart/GETTING_STARTED.md` + `python/README.md` + `flutter_debug_control_plane/README.md` + `flutter_debug_control_plane/GETTING_STARTED.md` + `ci/README.md` + `fixtures/hello-auth-required.json` + `fixtures/hello-auth-authorized.json` + `fixtures/error-403-authorization-denied.json` + `fixtures/error-401-token-expired.json` + `fixtures/error-401-authorization-required.json` + `fixtures/auth-claim-approved.json`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF014", "R008-BF015", "R008-BF021"]
- priority: 3
- risk_tags: []
- smoke_required: true
- mode: direct
- status: completed
- sourceCapabilities: ["BF301", "BF302", "BF303", "BF304", "BF305"]
- sourceSlices: ["S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["文档和示例覆盖兼容矩阵及明确迁移步骤，公开示例不再引导授权或使用旧参数"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "文档和示例覆盖兼容矩阵及明确迁移步骤，公开示例不再引导授权或使用旧参数"
    scenarios: ["迁移示例无 authPolicy", "新旧 API 映射和版本变更", "工具文档与协议保持一致"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF022.1 迁移根及各包文档、示例和 CHANGELOG，列明旧入口、授权 API 移除和新配置；R008-BF022.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  // 新版迁移指南及旧 API 映射
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF025：flutter_debug_control_plane/example/integration_test/hub_channel_test.dart — 在具有 integration_test 依赖的 Flutter example 可运行宿主实现真实 Android MethodChannel 驱动；task override 调用 BF027 隔离 helper，在临时 example 目录运行 fvm flutter test integration_test/hub_channel_test.dart -d <serial>；明确选择唯一在线设备或指定 DCP_TEST_DEVICE，缺设备按 BF026 协议写 deferred `✅ 已完成`

- 文件: `flutter_debug_control_plane/example/integration_test/hub_channel_test.dart` + `.dev-flow/R008/test-overrides/R008-BF025/integration-flutter.sh` + `flutter_debug_control_plane/example/android/app/src/androidTest/kotlin/com/pantas/debug/controlplane/example/TwoEngineLifecycleTest.kt` + `flutter_debug_control_plane/example/android/app/src/debug/kotlin/com/pantas/debug/controlplane/example/TwoEngineTestHost.kt` + `flutter_debug_control_plane/example/android/app/build.gradle.kts`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R008-BF012", "R008-BF013", "R008-BF021", "R008-BF026", "R008-BF027", "R008-BF028", "R008-BF024"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF203", "BF204", "BF304"]
- sourceSlices: ["S01-connection", "S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["真实 Flutter example Android 宿主使用本地 Kotlin composite 及本地 Dart core，覆盖跨 MethodChannel 注册和注销竞态；无设备时正式日志为 device_required deferred", "真实双 engine 中 A detach 后 B 继续调用收事件，最后引用未确认 handler 保持 closing 直到确认屏障完成", "同 key 重注册后旧 eventToken 被拒而新 token 可投递"]
- test_tasks:
  - type: integration
    layer: integration
    domain: flutter
    description: "真实 Flutter example Android 宿主使用本地 Kotlin composite 及本地 Dart core，覆盖跨 MethodChannel 注册和注销竞态；无设备时正式日志为 device_required deferred"
    scenarios: ["临时 example 宿主执行 fvm flutter test integration_test/hub_channel_test.dart -d 指定 serial", "example/android/settings.gradle.kts dependencyInsight 确认本地 Kotlin composite、package_config 验证本地 Dart", "提交后响应前回调与 snapshot、迟到 register tombstone", "跨 channel 自注销、engine detach 清理", "设备缺席产生正式 deferred/device_required 而非 pass", "真实双 engine A detach 后 B 调用及事件成功", "最后引用未确认 handler 隔离，确认终止后释放", "同 key 重注册后释放旧 token 事件被拒", "先注册后启动和旧 operation 迟到拒绝"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF025.1 在具有 integration_test 依赖的 Flutter example 可运行宿主实现真实 Android MethodChannel 驱动；task override 调用 BF027 隔离 helper，在临时 example 目录运行 fvm flutter test integration_test/hub_channel_test.dart -d <serial>；明确选择唯一在线设备或指定 DCP_TEST_DEVICE，缺设备按 BF026 协议写 deferred；R008-BF025.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。；真实双 engine A detach 后 B 仍可调用、最后引用未确认 handler 保持 closing；旧 eventToken 同 key 重注册 barrier 和先注册/旧状态竞态；新增 Android debug-only host/ instrumentation fixture：在同一进程创建 FlutterEngine A/B 并各自注册 plugin，经测试 MethodChannel 控制 attach/start、注册 handler、detach A、调用和收事件 B、暂停并释放 B handler；以 Android instrumentation 调用和断言两个真实 engine。在 app build.gradle.kts 配置 androidx.test.runner.AndroidJUnitRunner、AndroidX runner/junit 依赖及现有两个 flavor 的测试变体；integration-flutter.sh 在 BF027 隔离 example 中通过 ANDROID_SERIAL 指定唯一设备，分别执行 ./gradlew connected<Flavor>DebugAndroidTest（以实际配置 flavor 名解析并先通过 Gradle tasks 核验）和 Flutter integration_test，两者均通过才完成，缺设备写 device_required deferred
- 关键代码片段：
  ```text
  testWidgets("late register cannot commit after abort", (tester) async {});
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF016：ci/r008-hub-e2e.sh — 创建跨栈真实 hub 协调与 task 专属 integration.cross_stack override；中心 --port 0，Kotlin/JVM 与 Flutter Android 原生 driver 接同一中心，双 MCP 会话、真实 provider/handler 与故障控制；正式日志直接运行 ci/r008-hub-e2e.sh 而非等待 BF017 `✅ 已完成`

- 文件: `ci/r008-hub-e2e.sh` + `python/tests/test_r008_hub_e2e.py` + `.dev-flow/R008/test-overrides/R008-BF016/integration-cross_stack.sh`
- 改动类型: 新建
- domain: integration
- task_layer: acceptance
- depends_on: ["R008-BF006", "R008-BF014", "R008-BF015", "R008-BF021", "R008-BF022", "R008-BF023", "R008-BF024", "R008-BF025", "R008-BF026"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF103", "BF104", "BF105", "BF106", "BF201", "BF202", "BF203", "BF204", "BF301", "BF302", "BF303", "BF304", "BF305"]
- sourceSlices: ["S01-connection", "S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["Kotlin/JVM 与 Flutter Android 原生 driver 以可达地址同时注册，两个 MCP 会话及真实 provider/handler 绑定分别调用并验证状态回调；中心及原生客户端 fixtures、epoch 竞态、事件 ack 与故障清理均通过"]
- test_tasks:
  - type: integration
    layer: integration
    domain: cross_stack
    description: "Kotlin/JVM 与 Flutter Android 原生 driver 以可达地址同时注册，两个 MCP 会话及真实 provider/handler 绑定分别调用并验证状态回调；中心及原生客户端 fixtures、epoch 竞态、事件 ack 与故障清理均通过"
    scenarios: ["中心 port 0 后电脑使用实际地址，Android 通过 adb reverse 使用设备可达端口并等待各自真实 ready", "Kotlin driver 走 stdin JSON，Android driver 走 BF024 adb forward 测试控制 HTTP；两端 id 关联与超时明确，finally 清理自有进程和映射", "真实 provider/handler 经两条 MCP 会话绑定不同实例并验证状态回调", "A 查询期间选 B barrier，旧结果不得覆盖", "事件确认超时与安静 1 秒", "Python/Kotlin 原生连接消费相同协议 fixtures；Flutter 用真实 MethodChannel 不创建 Dart socket", "integration.cross_stack 专属 override 直接调用新增 ci/r008-hub-e2e.sh，不依赖 BF017 才修改的主 CI", "两个不同 applicationId 在同设备分别安装启动并断言实例身份", "设备控制端口由 ready 取得后 adb forward tcp:0，中心使用 adb reverse", "未确认 handler 与双 engine 最后引用屏障真实验收"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF016.1 创建跨栈真实 hub 协调与 task 专属 integration.cross_stack override；中心 --port 0，Kotlin/JVM 与 Flutter Android 原生 driver 接同一中心，双 MCP 会话、真实 provider/handler 与故障控制；正式日志直接运行 ci/r008-hub-e2e.sh 而非等待 BF017；R008-BF016.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。；新增两个不同 applicationId 同设备并行、电脑原生项目与模拟器并存；finally 仅删除测试创建的 adb reverse 映射及进程；协调整个双应用构建安装、读取每个 ready 与测试控制端口、各自 adb forward 和中心 adb reverse，断线注入和结果断言，finally 只清理测试自有应用及映射
- 关键代码片段：
  ```text
  def test_two_sessions_two_apps_and_binding_epoch(): ...
  def test_flutter_registration_tombstone_race(): ...
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。

## R008-BF017：ci/ci-check-all.sh — 纳入 R008 真实跨栈验证并将原先会覆盖/删除工作区 pubspec_overrides.yaml 的 plugin 测试步骤改为 BF027 隔离 helper；保留真实 Android plugin 本地 Kotlin composite 构建和设备验收证据 `✅ 已完成`

- 文件: `ci/ci-check-all.sh`
- 改动类型: 修改
- domain: integration
- task_layer: acceptance
- depends_on: ["R008-BF016"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF101", "BF102", "BF104", "BF203", "BF204", "BF305"]
- sourceSlices: ["S01-connection", "S02-mcp", "S03-migration"]
- sourceDesigns: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-backend.md", ".dev-flow/R008/analysis/2026-11-26--central-hub-basic-client.md"]
- sourceTests: [".dev-flow/R008/analysis/2026-11-26--central-hub-basic-test.md"]
- acceptance_criteria: ["全量 CI 可复现执行新增端到端测试并记录真机实测或 device_required deferred"]
- test_tasks:
  - type: integration
    layer: integration
    domain: cross_stack
    description: "全量 CI 可复现执行新增端到端测试并记录真机实测或 device_required deferred"
    scenarios: ["全量 CI 脚本覆盖新增互通入口", "真机可用时执行 Android driver", "不可用时 device_required deferred", "CI 测试前后用户已有 pubspec_overrides.yaml 与 lock 字节完全不变，plugin 解析隔离副本的本地 Dart core"]
- contract_refs: []
- decision_refs: ["DEC-R008-01", "DEC-R008-02", "DEC-R008-03", "DEC-R008-04", "DEC-R008-05"]
- blocked_files: []
- 具体改动点: R008-BF017.1 纳入 R008 真实跨栈验证并将原先会覆盖/删除工作区 pubspec_overrides.yaml 的 plugin 测试步骤改为 BF027 隔离 helper；保留真实 Android plugin 本地 Kotlin composite 构建和设备验收证据；R008-BF017.2 添加或更新针对该行为的测试，沿用关联设计的并发及失败用例。
- 关键代码片段：
  ```text
  bash ci/r008-hub-e2e.sh
  ```
- 改动理由/上下文：实现来源功能节点，接口及失败边界以已审查 design 和 test 设计为准，保持可独立验证。
