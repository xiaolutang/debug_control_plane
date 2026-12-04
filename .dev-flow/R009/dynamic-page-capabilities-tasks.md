---
version: "1.0"
type: tasks
topic: dynamic-page-capabilities
requirement_cycle: R009
taskPackageVersion: "1.8"
workflow:
  evaluate_provider: direct_subagent
  mode: user-invoked
status: archived
analysisManifestPath: ".dev-flow/R009/analysis/manifest.json"
analysisManifestRevision: 11
analysisManifestDigest: "a0b8591b346144f88b3d49bce7006dd0a3eaa435239e66c1ffee9885e8fa339c"
analysisIntegrationPath: ".dev-flow/R009/analysis/integration.md"
bootstrapLegacy: false
analysisSourceMdPaths: [".dev-flow/R009/analysis/manifest.json", ".dev-flow/R009/analysis/S01-dynamic-capabilities.md", ".dev-flow/R009/analysis/integration.md"]
designMdPaths: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
testMdPaths: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
contextMdPaths: [".dev-flow/architecture.md", ".dev-flow/R009/analysis/manifest.json", ".dev-flow/R009/analysis/S01-dynamic-capabilities.md", ".dev-flow/R009/analysis/integration.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
---

# R009 页面能力动态更新任务清单

前置门：R008 全部实现和验收通过，确认其握手、快照、租约及代码路径与设计一致，才允许执行本 RC；路径在 R008 完成后必须复核。无鉴权，显式启用，中心连接和变化信号由原生端发起，Flutter Dart 仅负责页面桥；按 instance、generation、binding epoch 隔离；禁止自动重放副作用。最终协议 v2 仅匹配 v2，两方向混版握手拒绝，v1 客户端重连行为不作虚构承诺。实施过渡期先使中心兼容 v1/v2、客户端保留 v1 默认并使用受控 v2 测试，BF013 原子切换所有默认路径及回归测试到 v2-only；过渡状态不可发布。

## journey_acceptance

两个真实 MCP 会话绑定同一实例，另一个会话绑定另一实例。App 页面进入、退出及重建时，前两个会话收到有界通知并重列到最新工具，第三个不受影响；一个会话先主动查询也不能吞掉另一个通知。持续变更、快照乱序、绑定切换、断线重连和版本混用均维持隔离；已过期页面调用不产生副作用。不支持通知的客户端主动列表可恢复。真实 Kotlin/JVM 与 Flutter Android 原生宿主的 provider 和 handler 调用携带独立实例回调与状态，验证旧页面调用无错误副作用；重连恢复通知，离线及快照失败时调用和列表明确不可用。

## R009-BF001：PROTOCOL.md — 版本 2 握手、变化帧、错误和 revision 合同与跨语言 fixtures 同步 `✅ 已完成`

- 文件: `PROTOCOL.md` + `fixtures/hub-v2/hello.json` + `fixtures/hub-v2/capabilities-changed.json` + `fixtures/hub-v2/invalid.json` + `.dev-flow/R009/test-overrides/R009-BF001/unit-backend.sh` + `ci/r009-protocol-static-check.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: []
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF206", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["协议文档和 fixtures 静态声明版本、合法边界与双向混版拒绝，不要求尚未实现的新握手通过"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "协议文档和 fixtures 静态声明版本、合法边界与双向混版拒绝，不要求尚未实现的新握手通过"
    scenarios: ["v2/v1 兼容矩阵静态检查", "安全整数上下界、负数小数及非法字段", "页面 selector 与过期错误合同与 R008 一致"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF001.1 版本 2 握手、变化帧、错误和 revision 合同与跨语言 fixtures 同步；R009-BF001.2 实现对应场景测试与错误路径。
- 关键代码片段：
  ```text
  hubProtocol=2; capabilitiesChanged(instanceId,generation,registryRevision)
  ```
- 执行与测试入口: 任务专属 unit.backend override 执行 ci/r009-protocol-static-check.py，检查所有 fixtures 的 JSON、字段类型、整数边界、version=2 和正反例分类，并核对 PROTOCOL.md 显式列出双向混版拒绝；本任务只校验协议文档和 fixtures 的静态结构，不提前接入依赖未来实现的跨语言运行测试；中心与原生客户端消费 wire fixtures，Flutter Dart 验证平台通道契约，真实混版握手在 BF010。若 R008 实际文件名不同先修订任务并重审。
- 改动理由/上下文：遵循已审查设计与测试矩阵，使用 R008 实际交付的协议和路径；禁止以 mock 代替端到端验证。

## R009-BF002：python/debug_control_plane/hub/protocol.py — 中心 v2 变化帧编解码和严格验证 `✅ 已完成`

- 文件: `python/debug_control_plane/hub/protocol.py` + `python/tests/test_hub_protocol.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R009-BF001"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["协议解码器过渡期解析 v1/v2；对 v2 合法和非法帧给出正确解析与协议错误"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "协议解码器过渡期解析 v1/v2；对 v2 合法和非法帧给出正确解析与协议错误"
    scenarios: ["正反例 fixtures", "错误代次、非法值、未知帧", "v1 协议版本错误在解码层可辨识"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF002.1 中心 v2 变化帧编解码和严格验证；R009-BF002.2 实现对应场景测试与错误路径。
- 关键代码片段：
  ```text
  def decode_capabilities_changed(frame): ...
  ```
- 执行与测试入口: 为上述测试文件增加可运行的失败、边界和并发场景；确认对应配置 runner 实际运行。
- 改动理由/上下文：遵循已审查设计与测试矩阵，使用 R008 实际交付的协议和路径；禁止以 mock 代替端到端验证。

## R009-BF003：kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt — Kotlin registry 同锁 revision、待发水位与溢出 fail-closed `✅ 已完成`

- 文件: `kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/ControlPlaneTest.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R009-BF001"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF206", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["提交和 snapshot 同序；revision 达安全整数上界进入不可恢复的耗尽状态，拒绝新增和旧调用，允许销毁且不回绕，并向连接层提供可测试的耗尽通知"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "提交和 snapshot 同序；溢出拒绝新注册、旧调用拒绝且允许本地销毁"
    scenarios: ["提交 snapshot 并发 barrier", "关闭再注册 schema", "revision 上界进入耗尽状态并发出通知", "旧调用与新增注册被拒、销毁仍可完成且不回绕；真实 socket 关闭由 BF005 验证"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF003.1 Kotlin registry 同锁 revision、待发水位与溢出 fail-closed；R009-BF003.2 实现对应场景测试与错误路径。
- 关键代码片段：
  ```text
  fun snapshot(): RegistrySnapshot; fun observeCommittedRevision(listener: (Long) -> Unit); fun observeRevisionExhausted(listener: () -> Unit)
  ```
- 执行与测试入口: 为上述测试文件增加可运行的失败、边界和并发场景；确认对应配置 runner 实际运行。
- 改动理由/上下文：遵循已审查设计与测试矩阵，使用 R008 实际交付的协议和路径；禁止以 mock 代替端到端验证。

## R009-BF004：flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart — Flutter Dart 页面声明和生命周期桥 `✅ 已完成`

- 文件: `flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart` + `.dev-flow/R009/test-overrides/R009-BF004/unit-flutter.sh` + `flutter_debug_control_plane/test/native_hub_bridge_test.dart`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R009-BF003"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF206", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["页面声明通过原生提交点生效；prepare、失败和中止不伪造变化，旧页面 handler 关闭与租约保持安全"]
- test_tasks:
  - type: unit
    layer: unit
    domain: flutter
    description: "页面声明通过原生提交点生效；prepare、失败和中止不伪造变化，旧页面 handler 关闭与租约保持安全"
    scenarios: ["提交前准备 handler", "失败或 abort 不产生原生成功变化", "旧 engine/registration 和旧 selector 被拒", "隔离 helper 运行 Flutter bridge 测试"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF004.1 仅桥接声明、注册身份和生命周期，不创建中心 socket；变更由原生 registry 产生 revision；R009-BF004.2 创建任务专属测试 override，验证正常、异常及并发路径。
- 关键代码片段：
  ```text
  Future<void> register(BridgeCapability cap); Future<void> closeAwait(String closeId);
  ```
- 执行与测试入口: override 使用 R008 隔离 helper 和对应实际测试套件，不将 Python 或 mock 冒充原生设备验收。；unit-flutter.sh 调用 R008 ci/r008-local-flutter-test.sh plugin 模式运行 native_hub_bridge_test.dart，验证页面桥而非 Dart socket
- 改动理由/上下文：原生 registry 是中心能力版本的唯一生效点，Flutter Dart 不建立中心连接。

## R009-BF005：kotlin/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt — Kotlin v2 观察者、同代次有界信号 outbox 和重连 `✅ 已完成`

- 文件: `kotlin/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/HubClientTest.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R009-BF002", "R009-BF003", "R009-BF012"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["快照不清信号；写失败关闭连接，最后连接引用 stop 无重连，单 engine stop 不影响其他用户；受控 v2 模式的版本拒绝停止重试；过渡默认仍为 v1", "HubClient 接收 registry 耗尽通知后关闭实际当前 socket，拒绝旧连接操作；进程重启以新实例恢复"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "快照不清信号；写失败关闭连接，最后连接引用 stop 无重连，单 engine stop 不影响其他用户；受控 v2 模式的版本拒绝停止重试；过渡默认仍为 v1"
    scenarios: ["快照抢先于信号", "写失败和旧 socket", "观察安装快照发送确认窗口并发", "使用真实 WebSocket 触发 revision 耗尽并观察当前连接关闭，重启以新实例恢复"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF005.1 Kotlin v2 观察者、同代次有界信号 outbox 和重连；R009-BF005.2 实现对应场景测试与错误路径。
- 关键代码片段：
  ```text
  suspend fun sendRevision(generation: Long, revision: Long)
  ```
- 执行与测试入口: 为上述测试文件增加可运行的失败、边界和并发场景；确认对应配置 runner 实际运行。；覆盖 A stop 后 B 持续发送，当前 socket 写成功才确认水位及旧 socket 确认被拒
- 改动理由/上下文：遵循已审查设计与测试矩阵，使用 R008 实际交付的协议和路径；禁止以 mock 代替端到端验证。

## R009-BF006：flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt — Android 共享连接与页面变化桥状态 `✅ 已完成`

- 文件: `flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPlugin.kt` + `.dev-flow/R009/test-overrides/R009-BF006/unit-android.sh` + `flutter_debug_control_plane/android/src/test/kotlin/com/pantas/debug/controlplane/flutter/DebugControlPlaneFlutterPluginTest.kt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R009-BF003", "R009-BF004", "R009-BF005"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["单个 engine stop 不取消其他使用者的共享 outbox；最后引用释放后才停止发送，旧事件或旧 generation 不进入新连接"]
- test_tasks:
  - type: unit
    layer: unit
    domain: android
    description: "单个 engine stop 不取消其他使用者的共享 outbox；最后引用释放后才停止发送，旧事件或旧 generation 不进入新连接"
    scenarios: ["A stop 后 B 提交仍通知", "最后引用停止", "旧 engine token 与迟到确认拒绝", "独立 plugin JVM 测试使用真实 Flutter embedding jar"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF006.1 接入 R008 共享 owner 和原生 revision/outbox，新增 unit-android.sh 指向独立 plugin testDebugUnitTest 并验证 flutter.jar；R009-BF006.2 创建任务专属测试 override，验证正常、异常及并发路径。
- 关键代码片段：
  ```text
  onEngineStop(epoch); owner.release(engine);
  ```
- 执行与测试入口: override 使用 R008 隔离 helper 和对应实际测试套件，不将 Python 或 mock 冒充原生设备验收。；unit-android.sh 运行 ./gradlew -p flutter_debug_control_plane/android testDebugUnitTest -PflutterDebugJar=<实际 Flutter SDK android-arm/flutter.jar>，缺 jar 明确失败
- 改动理由/上下文：原生 registry 是中心能力版本的唯一生效点，Flutter Dart 不建立中心连接。

## R009-BF007：python/debug_control_plane/hub/registry.py — 中心每实例同步器和独立事件水位 `✅ 已完成`

- 文件: `python/debug_control_plane/hub/registry.py` + `python/tests/test_hub_registry.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R009-BF002"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["事件与快照各自单调；旧快照旧代次不得覆盖；失败明确不可用", "实例锁内仅提交 snapshotRevision 不小于 observedRevision 且不小于 committedRevision 的快照，过低快照丢弃重取"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "事件与快照各自单调；旧快照旧代次不得覆盖；失败明确不可用"
    scenarios: ["主动快照先于同 revision 事件", "持续变化使快照持续落后", "重复缺口、断线重连及静默丢失主动恢复", "committed=5、observed=7、snapshot=6 的 barrier 必须丢弃并重取", "主动查询返回前复核 generation 与 binding epoch"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF007.1 中心每实例同步器和独立事件水位；R009-BF007.2 实现对应场景测试与错误路径。
- 关键代码片段：
  ```text
  class CapabilitySync: observed_revision: int; event_watermark: int
  ```
- 执行与测试入口: 为上述测试文件增加可运行的失败、边界和并发场景；确认对应配置 runner 实际运行。
- 改动理由/上下文：遵循已审查设计与测试矩阵，使用 R008 实际交付的协议和路径；禁止以 mock 代替端到端验证。


## R009-BF012：python/debug_control_plane/hub/server.py — 过渡期 v1/v2 握手和 v2 变化帧路由 `✅ 已完成`

- 文件: `python/debug_control_plane/hub/server.py` + `python/tests/test_hub_server.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R009-BF002", "R009-BF007"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["过渡期兼容 v1/v2，仅 v2 的有效变化帧进入对应实例同步器"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "真实连接测试过渡期 v1/v2 握手、v2 变化帧分发、旧代次 socket 拒绝及断线"
    scenarios: ["不支持版本拒绝和限流", "变化帧到当前实例同步器", "旧 socket 和代次帧不得写入", "写失败关闭连接"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03"]
- blocked_files: []
- 具体改动点: R009-BF012.1 适配过渡期 v1/v2 握手和当前连接映射；R009-BF012.2 将合法变化帧交同步器并测试失败分支。
- 关键代码片段：
  ```text
  async def on_capabilities_changed(connection, message): ...
  ```
- 改动理由/上下文：协议解析和同步器无法代替 WebSocket 服务端接线。

## R009-BF008：python/debug_control_plane/hub/mcp_session.py — 会话 epoch 串行通知和动态列表错误隔离 `✅ 已完成`

- 文件: `python/debug_control_plane/hub/mcp_session.py` + `python/tests/test_hub_mcp_session.py`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R009-BF007", "R009-BF012"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF206", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["事件在 200ms 窗口合并且正常调度 3 秒内通知；切换后旧通知不得发出"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "事件在 200ms 窗口合并且正常调度 3 秒内通知；切换后旧通知不得发出"
    scenarios: ["两会话同实例和第三会话另一实例", "A→B→A、重建、绑定切换竞态", "失败关闭会话及有界队列", "未绑定静态工具和 target_not_selected"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF008.1 会话 epoch 串行通知和动态列表错误隔离；R009-BF008.2 实现对应场景测试与错误路径。
- 关键代码片段：
  ```text
  async def notify_tools_changed(instance_id: str, binding_epoch: int): ...
  ```
- 执行与测试入口: 为上述测试文件增加可运行的失败、边界和并发场景；确认对应配置 runner 实际运行。
- 改动理由/上下文：遵循已审查设计与测试矩阵，使用 R008 实际交付的协议和路径；禁止以 mock 代替端到端验证。

## R009-BF009：flutter_debug_control_plane/example/integration_test/hub_channel_test.dart — 真实 Flutter Android MethodChannel 原生提交边界 `✅ 已完成`

- 文件: `flutter_debug_control_plane/example/integration_test/hub_channel_test.dart` + `.dev-flow/R009/test-overrides/R009-BF009/integration-cross_stack.sh` + `flutter_debug_control_plane/example/android/app/src/androidTest/kotlin/com/pantas/debug/controlplane/example/TwoEngineLifecycleTest.kt` + `flutter_debug_control_plane/example/android/app/src/debug/kotlin/com/pantas/debug/controlplane/example/TwoEngineTestHost.kt` + `python/tests/test_r009_flutter_dynamic_e2e.py`
- 改动类型: 修改
- domain: integration
- task_layer: acceptance
- depends_on: ["R009-BF003", "R009-BF004", "R009-BF005", "R009-BF006", "R009-BF012", "R009-BF013"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF206"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["prepare abort 不产生信号；native commit、页面关闭与过期调用可观察", "真实双 FlutterEngine 中 A stop 后 B 提交页面变化，绑定 B 的真实 MCP 会话收到 list_changed，其他实例会话不受影响"]
- test_tasks:
  - type: integration
    layer: integration
    domain: cross_stack
    description: "prepare abort 不产生信号；native commit、页面关闭与过期调用可观察"
    scenarios: ["prepare abort 和迟到响应", "snapshot/commit barrier", "旧租约拒绝及设备缺失 deferred", "instrumentation host 创建与控制两个真实 FlutterEngine", "真实 MCP 初始化并等待 list_changed，A stop 后 B 修改页面", "通知和设备控制均有超时并清理本测试自有进程及 adb 映射"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF009.1 真实 Flutter Android MethodChannel 原生提交边界；R009-BF009.2 实现对应场景测试与错误路径。
- 关键代码片段：
  ```text
  testWidgets("only native commit emits revision", (tester) async {});
  ```
- 执行与测试入口: 任务专属 integration.cross_stack override 使用 R008 隔离 helper 的 example 模式运行真实 Android integration_test/hub_channel_test.dart，先验证非设备 Hub 链路，再以动态端口启动真实 v2 Hub，通过 adb reverse 映射中心端口后向设备传入设备自身 127.0.0.1 映射端口，或传设备可达的电脑 IP；不得把未映射的设备 loopback 当成电脑，等待 App 握手 ready 和 MCP 通知后断言；finally 清理进程。DCP_TEST_DEVICE 或唯一在线设备；无设备仅 exit 77 加精确 XLF_DEFERRED:device_required，其他失败为 fail。；沿用 R008 测试自有 adb reverse/forward 和 ready 控制；双 engine 中 A stop 后 B 变化仍通知会话。用户设备有其他终端操作时不得争用或中断，等待空闲；不可用时按 device_required 留待重跑；扩展 R008 双 engine instrumentation host 和 Python 真实 MCP 协调器，在可用设备上通过独占测试控制通道触发 A stop、B 变更并等待 list_changed；检查其他终端占用，不能确认空闲时等待或保持真实验收未完成，绝不停止其他终端任务
- 改动理由/上下文：遵循已审查设计与测试矩阵，使用 R008 实际交付的协议和路径；禁止以 mock 代替端到端验证。


## R009-BF013：协议 v2 原子切换与旧测试迁移 `✅ 已完成`

- 文件: `python/debug_control_plane/hub/server.py` + `python/debug_control_plane/hub/protocol.py` + `kotlin/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt` + `python/tests/test_hub_server.py` + `python/tests/test_hub_protocol.py` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/HubClientTest.kt` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/HubIntegrationTest.kt` + `ci/r008-hub-e2e.sh` + `.dev-flow/R009/test-overrides/R009-BF013/integration-cross_stack.sh` + `python/tests/test_r008_hub_e2e.py` + `flutter_debug_control_plane/example/integration_test/hub_native_driver_test.dart` + `flutter_debug_control_plane/example/integration_test/hub_channel_test.dart`
- 改动类型: 修改
- domain: integration
- task_layer: acceptance
- depends_on: ["R009-BF005", "R009-BF006", "R009-BF008", "R009-BF012"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF206", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["中心和原生 App 原子切换为 v2 默认，现有全栈回归通过，双向混版握手拒绝且真实 v2 链路可用"]
- test_tasks:
  - type: integration
    layer: integration
    domain: cross_stack
    description: "执行任务专属跨栈入口，验证 v2 默认、旧回归迁移和双向混版"
    scenarios: ["真实 v2 中心与 Kotlin/JVM 及 Flutter Android 原生 App 及原 R008 入口互通", "v2 App 与 R008 v1 Hub、R008 v1 App 与 v2 Hub 双向拒绝", "Python Kotlin Dart Flutter 全部实际回归", "中心只接受 v2，过渡 v1 默认路径完全移除"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF013.1 在一个任务内切换中心及原生客户端默认版本并迁移受影响的现有 v1 测试、驱动和 CI；R009-BF013.2 task override 调用切换后 ci/r008-hub-e2e.sh、Python pytest、Gradle 与 R008 隔离 helper Dart/Flutter 模式，并从 R008 最终验收记录中唯一可验证的 commit 通过 git archive 导出真实旧 Hub/App 双向验证；测试记录完整 commit SHA 并验证提交与 R008 最终验收记录匹配，缺失或浅克隆无法获取时显式失败，禁止 stub，最后清理所有临时进程和目录。若 R008 实际影响路径不在本清单，先补精确文件并重审任务。；Flutter 测试通过原生平台通道，Dart 不参与中心协议编解码；混版真实旧 App 从 R008 已验收原生构建提取；执行前按 R008 最终实际交付逐文件核对写集，缺失路径先重规划审查；调用 R008 e2e 前检查设备是否被其他终端使用，无法确认空闲时等待或保留设备验收未完成，不抢占、不停止别人的进程
- 关键代码片段：
  ```text
  SUPPORTED_HUB_PROTOCOL = 2
  ```
- 改动理由/上下文：过渡期不可发布，原子切换保证旧回归与最终 v2-only 同步。

## R009-BF010：ci/r009-dynamic-e2e.sh — 真实跨语言中心、多 MCP 会话与故障注入验收 `✅ 已完成`

- 文件: `ci/r009-dynamic-e2e.sh` + `python/tests/test_r009_dynamic_e2e.py` + `flutter_debug_control_plane/example/integration_test/hub_native_driver_test.dart` + `kotlin/src/test/kotlin/com/pantas/debug/controlplane/HubIntegrationTest.kt` + `.dev-flow/R009/test-overrides/R009-BF010/integration-cross_stack.sh`
- 改动类型: 新建
- domain: integration
- task_layer: acceptance
- depends_on: ["R009-BF005", "R009-BF006", "R009-BF008", "R009-BF009", "R009-BF012", "R009-BF013"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF206", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["v2 原生实例与真实 MCP 客户端验证通知、重列、隔离、重连和混版"]
- test_tasks:
  - type: integration
    layer: integration
    domain: cross_stack
    description: "v2 原生实例与真实 MCP 客户端验证通知、重列、隔离、重连和混版"
    scenarios: ["同实例两会话以及另一个实例", "主动快照先于事件、持续变化、切换 epoch", "双向混版、静默丢失主动刷新、关闭页面租约", "进程清理及动态端口"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF010.1 真实跨语言中心、多 MCP 会话与故障注入验收；R009-BF010.2 实现对应场景测试与错误路径。
- 关键代码片段：
  ```text
  bash ci/r009-dynamic-e2e.sh
  ```
- 执行与测试入口: 任务专属 integration.cross_stack override 直接执行 ci/r009-dynamic-e2e.sh，不等待 BF011 修改主 CI；扩展上述真实 Kotlin/JVM 与 Flutter Android 原生 driver 的 setPage、pause、resume、disconnect barrier，验证真实 provider/handler 回调、两会话与隔离。v1 Hub 和 v1 App 从 R008 最终验收记录中唯一可验证的 commit 通过 git archive 导出临时目录构建，和 v2 实现双向联测；测试记录完整 commit SHA 并验证与 R008 最终验收记录一致，缺提交或浅克隆显式失败且禁止 stub；finally 清理进程/临时副本。；复用 R008 真机 driver、adb reverse/forward、独立 applicationId 和安全清理；设备被其他终端使用时等待，绝不停止其他终端活动
- 改动理由/上下文：遵循已审查设计与测试矩阵，使用 R008 实际交付的协议和路径；禁止以 mock 代替端到端验证。

## R009-BF014：ci/r009-coverage.sh — 跨语言新增代码覆盖率采集 `✅ 已完成`

- 文件: `ci/r009-coverage.sh` + `kotlin/build.gradle.kts` + `dart/pubspec.yaml` + `flutter_debug_control_plane/pubspec.yaml` + `.dev-flow/R009/test-overrides/R009-BF014/integration-cross_stack.sh`
- 改动类型: 修改
- domain: integration
- task_layer: acceptance
- depends_on: ["R009-BF013"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF206", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["可复现采集 Python Kotlin Dart Flutter 新增代码行覆盖率，各语言新增可执行行不少于 80% 并保留报告"]
- test_tasks:
  - type: integration
    layer: integration
    domain: cross_stack
    description: "任务专属 override 运行覆盖率脚本，检查每端变更行的可执行分母和达到率"
    scenarios: ["pytest-cov 输出 Python 覆盖数据", "Gradle JaCoCo 输出 Kotlin 覆盖 XML", "Dart 和 Flutter flutter test --coverage 输出 LCOV", "与 R008 验收 commit 的 diff 求新增可执行行分母，四端各至少 80%，空分母须说明并由验收裁判确认", "报告保存且对未执行、工具缺失或覆盖低于门槛明确失败"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF014.1 加 JaCoCo 并配置 coverage 脚本在隔离工作区运行 Python pytest --cov、Gradle jacocoTestReport 和各 Dart/Flutter flutter test --coverage；R009-BF014.2 将 XML/LCOV 中受测新增可执行行与 R008 已验收 commit diff 求交，按语言计算覆盖率并保存原始及汇总报告；缺工具或未执行不能当 100%。
- 关键代码片段：
  ```text
  covered_changed_lines / executable_changed_lines >= 0.80
  ```
- 改动理由/上下文：独立量化测试设计要求；设备缺席不能代替非设备覆盖采集。

## R009-BF011：ci/ci-check-all.sh — 将动态能力真实互通测试接入现有 CI `✅ 已完成`

- 文件: `ci/ci-check-all.sh`
- 改动类型: 修改
- domain: integration
- task_layer: acceptance
- depends_on: ["R009-BF010", "R009-BF014"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF205", "BF206", "BF207"]
- sourceSlices: ["S01-dynamic-capabilities"]
- sourceDesigns: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-backend.md", ".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-client.md"]
- sourceTests: [".dev-flow/R009/analysis/2026-11-26--dynamic-page-capabilities-test.md"]
- acceptance_criteria: ["完整 CI 可重跑且明确记录真实设备缺失，不更改用户工作区测试配置"]
- test_tasks:
  - type: integration
    layer: integration
    domain: cross_stack
    description: "完整 CI 可重跑且明确记录真实设备缺失，不更改用户工作区测试配置"
    scenarios: ["全量 CI 包含 R009 集成入口", "设备不可用为 device_required deferred", "保持原本地配置与 lock 字节"]
- contract_refs: []
- decision_refs: ["DEC-R009-01", "DEC-R009-02", "DEC-R009-03", "DEC-R009-04", "DEC-R009-05"]
- blocked_files: []
- 具体改动点: R009-BF011.1 将动态能力真实互通测试接入现有 CI；R009-BF011.2 实现对应场景测试与错误路径。
- 关键代码片段：
  ```text
  bash ci/r009-dynamic-e2e.sh
  ```
- 执行与测试入口: 执行完整 CI 与覆盖率测量，新增单元代码覆盖率不低于 80%，关键联调链路和端到端主场景全覆盖，缺设备按正式 runner 的 deferred 协议记录。；完整 CI 若触发 Android 设备测试，先核查共享设备是否被其他终端使用，忙或无法确认空闲时等待或记录 device_required、保留真实验收未完成，不干扰其他活动
- 改动理由/上下文：遵循已审查设计与测试矩阵，使用 R008 实际交付的协议和路径；禁止以 mock 代替端到端验证。
