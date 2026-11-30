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
analysisManifestRevision: 13
analysisManifestDigest: "cf9edfb5b364af0ff554e9d1695c5046930ff44ea3f56484990e16d3c5e63643"
queueDependsOn: ["R008", "R009"]
analysisIntegrationPath: ".dev-flow/R010/analysis/integration.md"
bootstrapLegacy: false
analysisSourceMdPaths: [".dev-flow/R010/analysis/manifest.json", ".dev-flow/R010/analysis/S01-native.md", ".dev-flow/R010/analysis/S02-bridge.md", ".dev-flow/R010/analysis/integration.md"]
designMdPaths: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
testMdPaths: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
contextMdPaths: [".dev-flow/architecture.md", ".dev-flow/R010/analysis/manifest.json", ".dev-flow/R010/analysis/S01-native.md", ".dev-flow/R010/analysis/S02-bridge.md", ".dev-flow/R010/analysis/integration.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
---
# R010 原生中心连接任务清单

> 草稿，尚未通过 plan-review：跨操作系统的同一待验收版本证据收集与汇总机制仍需拆解，BF012–BF014、BF022 不得仅凭单机日志放行。review 03 修订尚待再次独立审查，未登记队列。
前置门：R008、R009 必须实际完成实现、独立验收及交付，核对其归档证据、协议 v2 和 Flutter 通道，再执行 R010；该前置不作为 R010 内任务，避免循环等待。BF401–406、FF401–403 的 Android/中心实现由 R008 承担，BF407–409 的通知链由 R009 承担；本包覆盖其他原生平台和跨平台真实验收，不重复实现中心。入队时 rc_queue[R010].depends_on 必须为 [R008, R009]，激活前核查 archived_requirement_cycles 的两项及其各任务独立验收/归档证据；缺一不可执行。当前两包尚未完成。Web 排除，Dart 不发起中心 socket；无鉴权、多实例与会话隔离、未知副作用不重放。历史草案保存在 evidence 中，不视为执行证据。
各任务须提供对应平台真实可执行测试入口或 task override，不能以 Python 后端单测替代平台测试；对应系统、SDK、设备或共享 Android 被占用时保持未完成，不伪造通过。仅停止本任务启动的进程。所有条目均为待处理。
## journey_acceptance
四个平台各自真实运行 Flutter engine 与原生连接，中心和两个 MCP 会话完成实例选择、页面注册/注销、列表变化与主动重查；多 engine detach、重连、旧调用、混版和资源释放通过。Android 设备其他终端优先。
## R010-BF001：flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart — 核验跨平台通道契约与稳定错误 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart` + `flutter_debug_control_plane/test/native_hub_bridge_test.dart` + `.dev-flow/R010/test-overrides/R010-BF001/unit-backend.sh`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF017"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF405", "FF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["在 Flutter 测试中核对真实 MethodChannel 参数、错误和旧代次过滤；平台未实现时明确 unsupported。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF001/unit-backend.sh；cd flutter_debug_control_plane && flutter test test/native_hub_bridge_test.dart"
    scenarios: ["在 Flutter 测试中核对真实 MethodChannel 参数、错误和旧代次过滤；平台未实现时明确 unsupported。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF001/unit-backend.sh` 必须调用 `cd flutter_debug_control_plane && flutter test test/native_hub_bridge_test.dart`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF001.1 落实 describe、start/stop、状态代次、注册与调用结果编码的跨平台契约；保留 Dart 页面 handler，禁止建立中心 socket。；BF001.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  flutter test test/native_hub_bridge_test.dart
  ```
- 改动理由/上下文：核验跨平台通道契约与稳定错误；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF002：flutter_debug_control_plane/darwin/Classes/HubTransport.swift — 实现 Darwin 原生 WebSocket 与生命周期 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/darwin/Classes/HubTransport.swift` + `flutter_debug_control_plane/darwin/Tests/HubTransportTests.swift` + `.dev-flow/R010/test-overrides/R010-BF002/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF001", "R010-BF018"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["原生测试覆盖连接失败、静默端关闭、旧回调与无副作用重放，真实中心互通。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF002/unit-backend.sh；xcodebuild test -project flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj -scheme HubTransportTests"
    scenarios: ["原生测试覆盖连接失败、静默端关闭、旧回调与无副作用重放，真实中心互通。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF002/unit-backend.sh` 必须调用 `xcodebuild test -project flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj -scheme HubTransportTests`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF002.1 使用 Foundation URLSessionWebSocketTask 实现握手、读写、generation、重连、停机与迟到回调隔离；iOS 13/macOS 10.15 可用性检查。；BF002.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  在 Darwin 原生测试 target 运行 HubTransportTests
  ```
- 改动理由/上下文：实现 Darwin 原生 WebSocket 与生命周期；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF003：flutter_debug_control_plane/darwin/Classes/HubRegistry.swift — 实现 Darwin 原生注册表与变更水位 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/darwin/Classes/HubRegistry.swift` + `flutter_debug_control_plane/darwin/Tests/HubRegistryTests.swift` + `.dev-flow/R010/test-overrides/R010-BF003/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF002"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["原生并发测试覆盖快照水位、重注册、close 与在途调用、写失败及 revision 耗尽。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF003/unit-backend.sh；xcodebuild test -project flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj -scheme HubRegistryTests"
    scenarios: ["原生并发测试覆盖快照水位、重注册、close 与在途调用、写失败及 revision 耗尽。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF003/unit-backend.sh` 必须调用 `xcodebuild test -project flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj -scheme HubRegistryTests`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF003.1 以同锁事务实现声明、revision、观察者、执行租约和成功写入确认；处理上界耗尽和迟到 handler。；BF003.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  在 Darwin 原生测试 target 运行 HubRegistryTests
  ```
- 改动理由/上下文：实现 Darwin 原生注册表与变更水位；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF004：flutter_debug_control_plane/ios/Classes/DebugControlPlaneFlutterPlugin.swift — 接入 iOS engine 与原生控制面 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/ios/Classes/DebugControlPlaneFlutterPlugin.swift` + `flutter_debug_control_plane/ios/Tests/HubPluginTests.swift` + `.dev-flow/R010/test-overrides/R010-BF004/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF003"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["iOS 真 engine 测试双 engine detach、注册丢回复、旧 selector 和中心动态通知。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF004/unit-backend.sh；xcodebuild test -project flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj -scheme HubPluginTests"
    scenarios: ["iOS 真 engine 测试双 engine detach、注册丢回复、旧 selector 和中心动态通知。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF004/unit-backend.sh` 必须调用 `xcodebuild test -project flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj -scheme HubPluginTests`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF004.1 实现 Flutter plugin 注册、通道、engine epoch、共享 owner 引用、service ownership 和 handler 生命周期；连接由 Darwin 传输发起。；BF004.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  flutter build ios --debug --no-codesign 后运行 iOS 集成测试
  ```
- 改动理由/上下文：接入 iOS engine 与原生控制面；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF005：flutter_debug_control_plane/macos/Classes/DebugControlPlaneFlutterPlugin.swift — 接入 macOS engine 与原生控制面 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/macos/Classes/DebugControlPlaneFlutterPlugin.swift` + `flutter_debug_control_plane/macos/Tests/HubPluginTests.swift` + `.dev-flow/R010/test-overrides/R010-BF005/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF003"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["macOS 真 engine 测试双 engine、注册竞态、断线重连及同机模拟器并存。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF005/unit-backend.sh；xcodebuild test -project flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj -scheme HubPluginTests"
    scenarios: ["macOS 真 engine 测试双 engine、注册竞态、断线重连及同机模拟器并存。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF005/unit-backend.sh` 必须调用 `xcodebuild test -project flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj -scheme HubPluginTests`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF005.1 实现 Flutter macOS 插件通道与共享 owner，使用 Darwin 原生传输和 registry，隔离每个 engine。；BF005.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  flutter build macos --debug 后运行 macOS 集成测试
  ```
- 改动理由/上下文：接入 macOS engine 与原生控制面；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF006：flutter_debug_control_plane/windows/hub_transport.cpp — 实现 Windows WinHTTP 原生连接 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/hub_transport.cpp` + `flutter_debug_control_plane/windows/hub_transport.h` + `flutter_debug_control_plane/windows/test/hub_transport_test.cpp` + `.dev-flow/R010/test-overrides/R010-BF006/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF001", "R010-BF019"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Windows 原生测试静默 pending receive、pending send/receive、重复 stop 和关闭后迟到回调；真实中心互通。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF006/unit-backend.sh；cmake -S flutter_debug_control_plane/windows/build/.. -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_transport --output-on-failure"
    scenarios: ["Windows 原生测试静默 pending receive、pending send/receive、重复 stop 和关闭后迟到回调；真实中心互通。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF006/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/windows/build/.. -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_transport --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF006.1 实现 WinHTTP 异步 WebSocket、generation 和重连；stop 取消 pending I/O，注册非空 context 与 WINHTTP_CALLBACK_FLAG_HANDLES，最终关闭通知及所有回调完成后释放资源。；BF006.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  Windows CMake/CTest 运行 hub_transport_test
  ```
- 改动理由/上下文：实现 Windows WinHTTP 原生连接；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF007：flutter_debug_control_plane/windows/hub_registry.cpp — 实现 Windows 原生 registry 与租约 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/hub_registry.cpp` + `flutter_debug_control_plane/windows/hub_registry.h` + `flutter_debug_control_plane/windows/test/hub_registry_test.cpp` + `.dev-flow/R010/test-overrides/R010-BF007/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF006"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Windows 原生测试并发快照与写确认、旧代次、注销在途及耗尽。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF007/unit-backend.sh；cmake -S flutter_debug_control_plane/windows/build/.. -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_registry --output-on-failure"
    scenarios: ["Windows 原生测试并发快照与写确认、旧代次、注销在途及耗尽。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF007/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/windows/build/.. -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_registry --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF007.1 实现原子 registry/revision、outbox 成功写水位、执行租约与耗尽关闭，不在锁内执行网络 I/O。；BF007.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  Windows CMake/CTest 运行 hub_registry_test
  ```
- 改动理由/上下文：实现 Windows 原生 registry 与租约；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF008：flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.cpp — 接入 Windows engine 与通道 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.cpp` + `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/windows/test/hub_plugin_test.cpp` + `.dev-flow/R010/test-overrides/R010-BF008/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF007"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Windows 真 engine 集成覆盖双 engine、注册响应丢失、旧事件 token 和动态通知。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF008/unit-backend.sh；cmake -S flutter_debug_control_plane/windows/build/.. -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_plugin --output-on-failure"
    scenarios: ["Windows 真 engine 集成覆盖双 engine、注册响应丢失、旧事件 token 和动态通知。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF008/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/windows/build/.. -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_plugin --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF008.1 实现 MethodChannel 协议、共享 owner、engine 与注册身份、detach 屏障和可识别错误。；BF008.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  flutter build windows --debug 后运行 Windows 集成测试
  ```
- 改动理由/上下文：接入 Windows engine 与通道；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF009：flutter_debug_control_plane/linux/hub_transport.cc — 实现 Linux libsoup 原生连接 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/hub_transport.cc` + `flutter_debug_control_plane/linux/hub_transport.h` + `flutter_debug_control_plane/linux/test/hub_transport_test.cc` + `.dev-flow/R010/test-overrides/R010-BF009/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF001", "R010-BF020"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Linux 原生测试静默连接取消、重连、写失败和最终释放；与真实中心互通。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF009/unit-backend.sh；cmake -S flutter_debug_control_plane/linux/build/.. -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_transport --output-on-failure"
    scenarios: ["Linux 原生测试静默连接取消、重连、写失败和最终释放；与真实中心互通。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF009/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/linux/build/.. -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_transport --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF009.1 使用 libsoup 3 异步 WebSocket 和单一 GLib main context 实现连接、收发、重连、取消及迟到回调隔离。；BF009.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  Linux CMake/CTest 运行 hub_transport_test
  ```
- 改动理由/上下文：实现 Linux libsoup 原生连接；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF010：flutter_debug_control_plane/linux/hub_registry.cc — 实现 Linux 原生 registry 与租约 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/hub_registry.cc` + `flutter_debug_control_plane/linux/hub_registry.h` + `flutter_debug_control_plane/linux/test/hub_registry_test.cc` + `.dev-flow/R010/test-overrides/R010-BF010/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF009"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Linux 原生测试并发快照、outbox、水位确认、在途调用和耗尽关闭。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF010/unit-backend.sh；cmake -S flutter_debug_control_plane/linux/build/.. -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_registry --output-on-failure"
    scenarios: ["Linux 原生测试并发快照、outbox、水位确认、在途调用和耗尽关闭。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF010/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/linux/build/.. -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_registry --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF010.1 同锁维护声明与 revision，独立网络发送水位，关闭等待执行租约并处理耗尽。；BF010.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  Linux CMake/CTest 运行 hub_registry_test
  ```
- 改动理由/上下文：实现 Linux 原生 registry 与租约；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF011：flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.cc — 接入 Linux engine 与通道 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.cc` + `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/linux/test/hub_plugin_test.cc` + `.dev-flow/R010/test-overrides/R010-BF011/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF010"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Linux 真 engine 集成覆盖双 engine、注册丢回复、旧事件 token 和动态通知。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF011/unit-backend.sh；cmake -S flutter_debug_control_plane/linux/build/.. -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_plugin --output-on-failure"
    scenarios: ["Linux 真 engine 集成覆盖双 engine、注册丢回复、旧事件 token 和动态通知。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF011/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/linux/build/.. -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_plugin --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF011.1 实现 Flutter Linux 通道、共享 owner、engine epoch、注册与 detach；所有网络由原生 transport 发起。；BF011.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  flutter build linux --debug 后运行 Linux 集成测试
  ```
- 改动理由/上下文：接入 Linux engine 与通道；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF012：flutter_debug_control_plane/pubspec.yaml — 注册实际支持的原生平台并配置构建 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/pubspec.yaml` + `flutter_debug_control_plane/ios/debug_control_plane.podspec` + `flutter_debug_control_plane/macos/debug_control_plane.podspec` + `flutter_debug_control_plane/windows/CMakeLists.txt` + `flutter_debug_control_plane/linux/CMakeLists.txt` + `.dev-flow/R010/test-overrides/R010-BF012/unit-backend.sh` + `tools/r010/check-platform-builds.sh`
- 改动类型: 配置
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF004", "R010-BF005", "R010-BF008", "R010-BF011"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["分别在对应操作系统执行 Flutter 原生构建并核验依赖与低版本行为；不可用环境保持未完成。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF012/unit-backend.sh；bash tools/r010/check-platform-builds.sh"
    scenarios: ["分别在对应操作系统执行 Flutter 原生构建并核验依赖与低版本行为；不可用环境保持未完成。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF012/unit-backend.sh` 必须调用 `bash tools/r010/check-platform-builds.sh`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF012.1 声明 iOS、macOS、Windows、Linux 原生 plugin，补齐 podspec、CMake 的 Foundation、Winhttp.lib、pkg-config 和 libsoup-3.0 依赖与版本检查；缺依赖构建明确失败。；BF012.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  各目标系统分别执行 flutter build ios/macos/windows/linux
  ```
- 改动理由/上下文：注册实际支持的原生平台并配置构建；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF013：flutter_debug_control_plane/integration_test/native_platform_hub_test.dart — 验证各平台中心与页面动态链路 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/integration_test/native_platform_hub_test.dart` + `flutter_debug_control_plane/integration_test/support/hub_fixture.dart` + `tools/r010/verify_native_platform.sh` + `.dev-flow/R010/test-overrides/R010-BF013/integration-backend.sh`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF012", "R010-BF021"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["每个平台在实际宿主记录实例、generation、revision 和 session；真实页面变更通知与主动重查成功，混版拒绝及无鉴权。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF013/integration-backend.sh；bash tools/r010/verify_native_platform.sh"
    scenarios: ["每个平台在实际宿主记录实例、generation、revision 和 session；真实页面变更通知与主动重查成功，混版拒绝及无鉴权。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF013/integration-backend.sh` 必须调用 `bash tools/r010/verify_native_platform.sh`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF013.1 构建可复现的真实中心与两个 MCP 会话测试，覆盖各平台真实 engine、注册/注销、通知、实例绑定、重连和旧调用拒绝；不使用 mock 替代真实 socket。；BF013.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  在各目标平台启动真实中心后运行 flutter test integration_test/native_platform_hub_test.dart -d <device>
  ```
- 改动理由/上下文：验证各平台中心与页面动态链路；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF014：flutter_debug_control_plane/integration_test/shared_engine_hub_test.dart — 验证多 engine 与在途调用屏障 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/integration_test/shared_engine_hub_test.dart` + `flutter_debug_control_plane/integration_test/support/shared_engine_fixture.dart` + `tools/r010/verify_shared_engine.sh` + `.dev-flow/R010/test-overrides/R010-BF014/integration-backend.sh`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF012", "R010-BF022"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF403", "BF405", "BF406", "FF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["A detach 后 B 仍可调用和接收；最后引用关闭，执行未确认不误释放；跨 engine 不串线。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF014/integration-backend.sh；bash tools/r010/verify_shared_engine.sh"
    scenarios: ["A detach 后 B 仍可调用和接收；最后引用关闭，执行未确认不误释放；跨 engine 不串线。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF014/integration-backend.sh` 必须调用 `bash tools/r010/verify_shared_engine.sh`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF014.1 使用各平台可运行的真实多 engine 宿主：A、B 共用 owner，交错 stop/detach，测试 service-owned plane、旧消息和结果未知。；BF014.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  在各目标平台运行 shared_engine_hub_test 对应原生宿主
  ```
- 改动理由/上下文：验证多 engine 与在途调用屏障；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF015：flutter_debug_control_plane/README.md — 更新原生平台接入与迁移说明 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/README.md` + `flutter_debug_control_plane/GETTING_STARTED.md` + `.dev-flow/R010/test-overrides/R010-BF015/unit-backend.sh` + `tools/r010/check-doc-commands.sh`
- 改动类型: 修改
- domain: docs
- task_layer: foundation
- depends_on: ["R010-BF013", "R010-BF014"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF405", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["文档命令与平台实际构建、真实中心验收证据逐项对应，未验证平台不可声明可用。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF015/unit-backend.sh；bash tools/r010/check-doc-commands.sh"
    scenarios: ["文档命令与平台实际构建、真实中心验收证据逐项对应，未验证平台不可声明可用。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF015/unit-backend.sh` 必须调用 `bash tools/r010/check-doc-commands.sh`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF015.1 记录四平台依赖、最低版本、显式启停、中心地址、无鉴权与平台验收命令；说明历史 Dart 直连移除及不支持 Web。；BF015.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  按 README 在每个平台重复构建和连接
  ```
- 改动理由/上下文：更新原生平台接入与迁移说明；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF016：ci/ci-check-all.sh — 落地各平台构建和真实集成验收入口 `⬜ 待处理`
- 文件: `ci/ci-check-all.sh` + `ci/r010-native-platform.sh` + `.dev-flow/R010/test-overrides/R010-BF016/integration-backend.sh`
- 改动类型: 修改
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF015"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["四平台构建与真实中心集成日志、双 engine、并存和混版结果均可追溯；缺环境不得放行整体目标。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF016/integration-backend.sh；bash ci/r010-native-platform.sh"
    scenarios: ["四平台构建与真实中心集成日志、双 engine、并存和混版结果均可追溯；缺环境不得放行整体目标。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF016/integration-backend.sh` 必须调用 `bash ci/r010-native-platform.sh`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF016.1 接入平台专属构建/测试作业及结果汇总；缺少目标系统或设备明确未完成，记录版本和证据；Android 使用前确认空闲，其他终端优先。；BF016.2 实现并运行上述真实平台测试，记录命令和输出。
- 关键代码片段：
  ```text
  各操作系统执行对应 CI job 和真实宿主验收
  ```
- 改动理由/上下文：落地各平台构建和真实集成验收入口；不得以未运行的平台测试或其他端 mock 代替。


## R010-BF017：flutter_debug_control_plane/pubspec.yaml — 构建共同平台注册及归档前置检查 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/pubspec.yaml` + `.dev-flow/config.json` + `tools/r010/check-prerequisites.py` + `tools/r010/test_scaffolds.py` + `.dev-flow/R010/test-overrides/R010-BF017/unit-backend.sh`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: []
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["在 pubspec 声明平台与插件入口，配置非 null unit.backend；新增前置检查精确验证 R008/R009 已归档及其证据，缺失时阻断；只验证声明结构及前置检查，不要求此任务构建四平台；各平台入口由 BF018–BF020 创建。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "python3 tools/r010/check-prerequisites.py --require-archived R008 R009 && python3 tools/r010/test_scaffolds.py --shared"
    scenarios: ["在 pubspec 声明平台与插件入口，配置非 null unit.backend；新增前置检查精确验证 R008/R009 已归档及其证据，缺失时阻断；只验证声明结构及前置检查，不要求此任务构建四平台；各平台入口由 BF018–BF020 创建。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF017/unit-backend.sh` 运行 `python3 tools/r010/check-prerequisites.py --require-archived R008 R009 && python3 tools/r010/test_scaffolds.py --shared`，环境不具备必须失败而非跳过。
- 具体改动点: BF017.1 在 pubspec 声明平台与插件入口，配置非 null unit.backend；新增前置检查精确验证 R008/R009 已归档及其证据，缺失时阻断；只验证声明结构及前置检查，不要求此任务构建四平台；各平台入口由 BF018–BF020 创建。；BF017.2 创建并执行所列测试和 override。
- 关键代码片段：
  ```text
  python3 tools/r010/check-prerequisites.py --require-archived R008 R009 && python3 tools/r010/test_scaffolds.py --shared
  ```
- 改动理由/上下文：为后续平台实现提供可用的前置构建和验证。

## R010-BF018：flutter_debug_control_plane/ios/debug_control_plane.podspec — 创建 Darwin 构建和测试骨架 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/ios/debug_control_plane.podspec` + `flutter_debug_control_plane/macos/debug_control_plane.podspec` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/project.pbxproj` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/xcshareddata/xcschemes/HubTransportTests.xcscheme` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/xcshareddata/xcschemes/HubRegistryTests.xcscheme` + `flutter_debug_control_plane/darwin/Tests/SmokeTests.swift` + `flutter_debug_control_plane/darwin/Classes/HubTransport.swift` + `flutter_debug_control_plane/darwin/Classes/HubRegistry.swift` + `flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj/project.pbxproj` + `flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj/xcshareddata/xcschemes/HubPluginTests.xcscheme` + `flutter_debug_control_plane/ios/Tests/SmokeTests.swift` + `flutter_debug_control_plane/ios/Classes/DebugControlPlaneFlutterPlugin.swift` + `flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj/project.pbxproj` + `flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj/xcshareddata/xcschemes/HubPluginTests.xcscheme` + `flutter_debug_control_plane/macos/Tests/SmokeTests.swift` + `flutter_debug_control_plane/macos/Classes/DebugControlPlaneFlutterPlugin.swift` + `tools/r010/setup-darwin-tests.sh` + `.dev-flow/R010/test-overrides/R010-BF018/unit-backend.sh`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF017"]
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["配置 iOS 13/macOS 10.15、共享 Swift 编译入口及 XCTest targets；空骨架独立构建运行 smoke，测试目标和 scheme 不依赖后续业务实现。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "bash tools/r010/setup-darwin-tests.sh --smoke"
    scenarios: ["配置 iOS 13/macOS 10.15、共享 Swift 编译入口及 XCTest targets；空骨架独立构建运行 smoke，测试目标和 scheme 不依赖后续业务实现。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF018/unit-backend.sh` 运行 `bash tools/r010/setup-darwin-tests.sh --smoke`，环境不具备必须失败而非跳过。
- 具体改动点: BF018.1 配置 iOS 13/macOS 10.15、共享 Swift 编译入口及 XCTest targets；空骨架独立构建运行 smoke，测试目标和 scheme 不依赖后续业务实现。；BF018.2 创建并执行所列测试和 override。
- 关键代码片段：
  ```text
  bash tools/r010/setup-darwin-tests.sh --smoke
  ```
- 改动理由/上下文：为后续平台实现提供可用的前置构建和验证。

## R010-BF019：flutter_debug_control_plane/windows/CMakeLists.txt — 创建 Windows 原生构建与测试骨架 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/CMakeLists.txt` + `flutter_debug_control_plane/windows/test/CMakeLists.txt` + `flutter_debug_control_plane/windows/test/smoke_test.cpp` + `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.cpp` + `flutter_debug_control_plane/windows/hub_transport.h` + `flutter_debug_control_plane/windows/hub_transport.cpp` + `flutter_debug_control_plane/windows/hub_registry.h` + `flutter_debug_control_plane/windows/hub_registry.cpp` + `tools/r010/setup-windows-tests.sh` + `.dev-flow/R010/test-overrides/R010-BF019/unit-backend.sh`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF017"]
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["配置 Winhttp.lib 与 CTest targets、Flutter 插件入口及空 smoke 测试；运行时机位于具体实现之前。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "bash tools/r010/setup-windows-tests.sh --smoke"
    scenarios: ["配置 Winhttp.lib 与 CTest targets、Flutter 插件入口及空 smoke 测试；运行时机位于具体实现之前。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF019/unit-backend.sh` 运行 `bash tools/r010/setup-windows-tests.sh --smoke`，环境不具备必须失败而非跳过。
- 具体改动点: BF019.1 配置 Winhttp.lib 与 CTest targets、Flutter 插件入口及空 smoke 测试；运行时机位于具体实现之前。；BF019.2 创建并执行所列测试和 override。
- 关键代码片段：
  ```text
  bash tools/r010/setup-windows-tests.sh --smoke
  ```
- 改动理由/上下文：为后续平台实现提供可用的前置构建和验证。

## R010-BF020：flutter_debug_control_plane/linux/CMakeLists.txt — 创建 Linux 原生构建与测试骨架 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/CMakeLists.txt` + `flutter_debug_control_plane/linux/test/CMakeLists.txt` + `flutter_debug_control_plane/linux/test/smoke_test.cc` + `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.cc` + `flutter_debug_control_plane/linux/hub_transport.h` + `flutter_debug_control_plane/linux/hub_transport.cc` + `flutter_debug_control_plane/linux/hub_registry.h` + `flutter_debug_control_plane/linux/hub_registry.cc` + `tools/r010/setup-linux-tests.sh` + `.dev-flow/R010/test-overrides/R010-BF020/unit-backend.sh`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF017"]
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["配置 pkg-config、libsoup-3.0、CTest targets 及插件入口；缺依赖明确失败，空 smoke 不依赖后续实现。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "bash tools/r010/setup-linux-tests.sh --smoke"
    scenarios: ["配置 pkg-config、libsoup-3.0、CTest targets 及插件入口；缺依赖明确失败，空 smoke 不依赖后续实现。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF020/unit-backend.sh` 运行 `bash tools/r010/setup-linux-tests.sh --smoke`，环境不具备必须失败而非跳过。
- 具体改动点: BF020.1 配置 pkg-config、libsoup-3.0、CTest targets 及插件入口；缺依赖明确失败，空 smoke 不依赖后续实现。；BF020.2 创建并执行所列测试和 override。
- 关键代码片段：
  ```text
  bash tools/r010/setup-linux-tests.sh --smoke
  ```
- 改动理由/上下文：为后续平台实现提供可用的前置构建和验证。

## R010-BF021：tools/r010/native_platform_harness.py — 构建真实中心与双会话验收协调器 `⬜ 待处理`
- 文件: `tools/r010/native_platform_harness.py` + `tools/r010/native_platform_harness_test.py` + `flutter_debug_control_plane/integration_test/support/hub_fixture.dart` + `.dev-flow/R010/test-overrides/R010-BF021/unit-backend.sh`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF017"]
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["实现可单独验证的协调器骨架和进程管理：允许注入测试子进程并仅清理自身启动的进程；真实中心、双会话和页面驱动由 BF013 在实现完成后接入；Android 使用前确认空闲。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "python3 -m unittest tools.r010.native_platform_harness_test"
    scenarios: ["实现可单独验证的协调器骨架和进程管理：允许注入测试子进程并仅清理自身启动的进程；真实中心、双会话和页面驱动由 BF013 在实现完成后接入；Android 使用前确认空闲。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF021/unit-backend.sh` 运行 `python3 -m unittest tools.r010.native_platform_harness_test`，环境不具备必须失败而非跳过。
- 具体改动点: BF021.1 实现可单独验证的协调器骨架和进程管理：允许注入测试子进程并仅清理自身启动的进程；真实中心、双会话和页面驱动由 BF013 在实现完成后接入；Android 使用前确认空闲。；BF021.2 创建并执行所列测试和 override。
- 关键代码片段：
  ```text
  python3 -m unittest tools.r010.native_platform_harness_test
  ```
- 改动理由/上下文：为后续平台实现提供可用的前置构建和验证。

## R010-BF022：flutter_debug_control_plane/integration_test/support/shared_engine_fixture.dart — 创建各平台真实双 engine 测试宿主 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/integration_test/support/shared_engine_fixture.dart` + `flutter_debug_control_plane/ios/Tests/SharedEngineHost.swift` + `flutter_debug_control_plane/macos/Tests/SharedEngineHost.swift` + `flutter_debug_control_plane/windows/test/shared_engine_host.cpp` + `flutter_debug_control_plane/linux/test/shared_engine_host.cc` + `tools/r010/shared_engine_harness_test.py` + `.dev-flow/R010/test-overrides/R010-BF022/unit-backend.sh`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF018", "R010-BF019", "R010-BF020"]
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["创建各平台宿主源码骨架和命令协议；无需提前运行真实插件或 handler。BF014 在平台实现完成后装配真实双 engine、故障注入和确认屏障，未知结果不伪称释放。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "python3 -m unittest tools.r010.shared_engine_harness_test"
    scenarios: ["创建各平台宿主源码骨架和命令协议；无需提前运行真实插件或 handler。BF014 在平台实现完成后装配真实双 engine、故障注入和确认屏障，未知结果不伪称释放。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF022/unit-backend.sh` 运行 `python3 -m unittest tools.r010.shared_engine_harness_test`，环境不具备必须失败而非跳过。
- 具体改动点: BF022.1 创建各平台宿主源码骨架和命令协议；无需提前运行真实插件或 handler。BF014 在平台实现完成后装配真实双 engine、故障注入和确认屏障，未知结果不伪称释放。；BF022.2 创建并执行所列测试和 override。
- 关键代码片段：
  ```text
  python3 -m unittest tools.r010.shared_engine_harness_test
  ```
- 改动理由/上下文：为后续平台实现提供可用的前置构建和验证。
