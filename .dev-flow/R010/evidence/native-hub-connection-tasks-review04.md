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

> 草稿，尚未通过 plan-review：跨平台证据、构建骨架与运行顺序已按 review 03 补充，尚待独立复审；未登记队列。
前置门：R008、R009 必须实际完成实现、独立验收及交付，核对其归档证据、协议 v2 和 Flutter 通道，再执行 R010；该前置不作为 R010 内任务，避免循环等待。BF401–406、FF401–403 的 Android/中心实现由 R008 承担，BF407–409 的通知链由 R009 承担；本包覆盖其他原生平台和跨平台真实验收，不重复实现中心。入队时 rc_queue[R010].depends_on 必须为 [R008, R009]，激活前核查 archived_requirement_cycles 的两项及其各任务独立验收/归档证据；缺一不可执行。当前两包尚未完成。Web 排除，Dart 不发起中心 socket；无鉴权、多实例与会话隔离、未知副作用不重放。历史草案保存在 evidence 中，不视为执行证据。
各任务须提供对应平台真实可执行测试入口或 task override，不能以 Python 后端单测替代平台测试；BF012–BF016 的本机契约测试仅为驱动准备，四平台真实构建与运行由 BF025–BF028 独立执行、BF029 聚合；对应系统、SDK、设备或共享 Android 被占用时保持未完成，不伪造通过。仅停止本任务启动的进程。所有条目均为待处理。
## 跨平台验收快照与证据契约

BF013/BF014 创建真实集成测试程序与宿主，但该两项自身仅验证脚本和驱动契约；不得把其本机替身测试记作各平台端到端通过。BF023 先交付并测试冻结、平台执行、证据校验程序及 BF024–BF029 的 task override；BF024 在 BF023 实际提交后冻结该 HEAD。冻结快照记录 `baseline_commit`、完整 git tree OID、源代码投影 SHA-256、四平台 driver 和 BF025–BF029 override 的精确 SHA-256；基线中的版本和测试入口均必须已提交。源代码投影对 baseline commit 的 `git ls-tree -r -z --full-tree` 排序条目（mode/type/object/path，保留 NUL 与路径原字节）哈希，排除 `.dev-flow/` 运行态元数据；另外在基线中显式哈希 `.dev-flow/R010/test-overrides/R010-BF025..BF029/integration-backend.sh`，不得排除或忽略其他源代码。source 投影文件和四个 override 的工作区、index 必须分别与 baseline 完全相同，存在未跟踪且会参与构建/测试的文件时阻断；允许 `.dev-flow` 下与目标无关的现有用户文件，不清理或覆盖。冻结记录为 `.dev-flow/R010/platform-results/candidate.json`，它属于运行证据，不进入源代码投影，避免自引用。若代码/协议/依赖/测试或列出的 override 任一变化，旧快照和全部结果作废，重新冻结并在四平台重跑；仅任务状态、日志和证据提交推进 HEAD 不使相同投影失效。baseline commit 必须可达且能在接收环境读取，不能只用分支名、工作区或未验证的字符串。实际运行时会消费的仓库外符号链接目标和构建配置必须逐项登记其解析后内容 SHA-256、逻辑名称和来源版本；各平台复核预期值，缺失或漂移失败，不能仅哈希指向目标的链接字符串。SDK/工具链按平台分别记录实际版本与程序摘要。

各平台分别执行 BF025–BF028：在对应 OS 从同一 baseline 运行 `python3 tools/r010/platform_run.py --platform <ios|macos|windows|linux> --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/<platform>`。运行器先校验 baseline、投影、override、目标 OS/SDK、真实设备/模拟器及无未跟踪构建输入，再执行该平台真实构建、中心+两个 MCP session、页面增删/变化通知和重查、同配置双 engine 与 detach/未确认 handler、混版和断线重连；Windows 额外校验静默 pending I/O、关闭与迟到回调；Linux 检查 libsoup-3.0 和 context；Apple 校验部署版本边界。每个平台运行器在隔离临时目录用已记录版本的 Flutter SDK 创建当前平台 host，将基线中 `tools/r010/host/` 的 pubspec、入口和 integration_test、以及基线中的对应 SharedEngineHost 源应用到生成 host；不得改写仓库用户文件，并在 receipt 记录生成 host 源清单、插件本地依赖解析与构建产物摘要。每项执行都产生固定路径 `build.log`、`integration.log`、`shared-engine.log` 和 `receipt.json`，receipt 记录 schema、平台、baseline_commit/tree、投影及入口哈希、OS/CPU、SDK/Flutter/依赖版本、设备/模拟器身份、命令与 exit code、非零测试数量、逐场景 pass/fail、日志 SHA-256、执行起止时间；必须严格检查实际 OS 与目标对应、成功不允许 skip/null/mock 替代。由运行该平台的真实环境产生并带回四个精确文件；传输后由 aggregator 重新哈希，不接受只靠口述或截图。若 Android 设备被其他终端使用或不能确认空闲，任何涉及 Android 的补充共存测试必须等待，绝不抢占。

BF029 只接受四平台各一份结果；验证候选快照和实际 baseline 对象、严格 schema/平台唯一、所有源码及 override 摘要相等、各日志 hash 和命令退出码、真实 engine/中心和两个独立 session 的场景计数、无缺失/跳过/空测试、日志与 receipt 的实例/generation/revision/binding 证据一致。拒绝旧快照、不同代码、缺文件、重复平台、伪造字段或仅运行 mock；缺平台时不通过。聚合日志和结果写入固定路径并由独立验收者复核。上述文件当前均为拟创建路径，不代表已执行。源码以 R008/R009 交付及本 RC 对应任务提交为前提；RC 真正入队时由调用方在 `rc_queue[R010].depends_on` 写入 `["R008", "R009"]` 并按归档依赖规则检查（`queueDependsOn` 仅计划声明，不能代替队列字段）。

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
- 文件: `flutter_debug_control_plane/darwin/Classes/HubTransport.swift` + `flutter_debug_control_plane/darwin/Tests/HubTransportTests.swift` + `.dev-flow/R010/test-overrides/R010-BF002/unit-backend.sh` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/project.pbxproj`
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
- 具体改动点: BF002.1 使用 Foundation URLSessionWebSocketTask 实现握手、读写、generation、重连、停机与迟到回调隔离；iOS 13/macOS 10.15 可用性检查。；BF002.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。
- 关键代码片段：
  ```text
  在 Darwin 原生测试 target 运行 HubTransportTests
  ```
- 改动理由/上下文：实现 Darwin 原生 WebSocket 与生命周期；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF003：flutter_debug_control_plane/darwin/Classes/HubRegistry.swift — 实现 Darwin 原生注册表与变更水位 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/darwin/Classes/HubRegistry.swift` + `flutter_debug_control_plane/darwin/Tests/HubRegistryTests.swift` + `.dev-flow/R010/test-overrides/R010-BF003/unit-backend.sh` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/project.pbxproj`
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
- 具体改动点: BF003.1 以同锁事务实现声明、revision、观察者、执行租约和成功写入确认；处理上界耗尽和迟到 handler。；BF003.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。
- 关键代码片段：
  ```text
  在 Darwin 原生测试 target 运行 HubRegistryTests
  ```
- 改动理由/上下文：实现 Darwin 原生注册表与变更水位；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF004：flutter_debug_control_plane/ios/Classes/DebugControlPlaneFlutterPlugin.swift — 接入 iOS engine 与原生控制面 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/ios/Classes/DebugControlPlaneFlutterPlugin.swift` + `flutter_debug_control_plane/ios/Tests/HubPluginTests.swift` + `.dev-flow/R010/test-overrides/R010-BF004/unit-backend.sh` + `flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj/project.pbxproj`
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
- 具体改动点: BF004.1 实现 Flutter plugin 注册、通道、engine epoch、共享 owner 引用、service ownership 和 handler 生命周期；连接由 Darwin 传输发起。；BF004.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。
- 关键代码片段：
  ```text
  flutter build ios --debug --no-codesign 后运行 iOS 集成测试
  ```
- 改动理由/上下文：接入 iOS engine 与原生控制面；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF005：flutter_debug_control_plane/macos/Classes/DebugControlPlaneFlutterPlugin.swift — 接入 macOS engine 与原生控制面 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/macos/Classes/DebugControlPlaneFlutterPlugin.swift` + `flutter_debug_control_plane/macos/Tests/HubPluginTests.swift` + `.dev-flow/R010/test-overrides/R010-BF005/unit-backend.sh` + `flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj/project.pbxproj`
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
- 具体改动点: BF005.1 实现 Flutter macOS 插件通道与共享 owner，使用 Darwin 原生传输和 registry，隔离每个 engine。；BF005.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。
- 关键代码片段：
  ```text
  flutter build macos --debug 后运行 macOS 集成测试
  ```
- 改动理由/上下文：接入 macOS engine 与原生控制面；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF006：flutter_debug_control_plane/windows/hub_transport.cpp — 实现 Windows WinHTTP 原生连接 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/hub_transport.cpp` + `flutter_debug_control_plane/windows/hub_transport.h` + `flutter_debug_control_plane/windows/test/hub_transport_test.cpp` + `.dev-flow/R010/test-overrides/R010-BF006/unit-backend.sh` + `flutter_debug_control_plane/windows/test/CMakeLists.txt`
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
    description: "运行 .dev-flow/R010/test-overrides/R010-BF006/unit-backend.sh；cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_transport --output-on-failure"
    scenarios: ["Windows 原生测试静默 pending receive、pending send/receive、重复 stop 和关闭后迟到回调；真实中心互通。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF006/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_transport --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF006.1 实现 WinHTTP 异步 WebSocket、generation 和重连；stop 取消 pending I/O，注册非空 context 与 WINHTTP_CALLBACK_FLAG_HANDLES，最终关闭通知及所有回调完成后释放资源。；BF006.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。
- 关键代码片段：
  ```text
  Windows CMake/CTest 运行 hub_transport_test
  ```
- 改动理由/上下文：实现 Windows WinHTTP 原生连接；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF007：flutter_debug_control_plane/windows/hub_registry.cpp — 实现 Windows 原生 registry 与租约 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/hub_registry.cpp` + `flutter_debug_control_plane/windows/hub_registry.h` + `flutter_debug_control_plane/windows/test/hub_registry_test.cpp` + `.dev-flow/R010/test-overrides/R010-BF007/unit-backend.sh` + `flutter_debug_control_plane/windows/test/CMakeLists.txt`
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
    description: "运行 .dev-flow/R010/test-overrides/R010-BF007/unit-backend.sh；cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_registry --output-on-failure"
    scenarios: ["Windows 原生测试并发快照与写确认、旧代次、注销在途及耗尽。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF007/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_registry --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF007.1 实现原子 registry/revision、outbox 成功写水位、执行租约与耗尽关闭，不在锁内执行网络 I/O。；BF007.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。
- 关键代码片段：
  ```text
  Windows CMake/CTest 运行 hub_registry_test
  ```
- 改动理由/上下文：实现 Windows 原生 registry 与租约；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF008：flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.cpp — 接入 Windows engine 与通道 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.cpp` + `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/windows/test/hub_plugin_test.cpp` + `.dev-flow/R010/test-overrides/R010-BF008/unit-backend.sh` + `flutter_debug_control_plane/windows/test/CMakeLists.txt`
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
    description: "运行 .dev-flow/R010/test-overrides/R010-BF008/unit-backend.sh；cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_plugin --output-on-failure"
    scenarios: ["Windows 真 engine 集成覆盖双 engine、注册响应丢失、旧事件 token 和动态通知。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF008/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build && ctest --test-dir flutter_debug_control_plane/windows/build --no-tests=error -R hub_plugin --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF008.1 实现 MethodChannel 协议、共享 owner、engine 与注册身份、detach 屏障和可识别错误。；BF008.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。
- 关键代码片段：
  ```text
  flutter build windows --debug 后运行 Windows 集成测试
  ```
- 改动理由/上下文：接入 Windows engine 与通道；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF009：flutter_debug_control_plane/linux/hub_transport.cc — 实现 Linux libsoup 原生连接 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/hub_transport.cc` + `flutter_debug_control_plane/linux/hub_transport.h` + `flutter_debug_control_plane/linux/test/hub_transport_test.cc` + `.dev-flow/R010/test-overrides/R010-BF009/unit-backend.sh` + `flutter_debug_control_plane/linux/test/CMakeLists.txt`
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
    description: "运行 .dev-flow/R010/test-overrides/R010-BF009/unit-backend.sh；cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_transport --output-on-failure"
    scenarios: ["Linux 原生测试静默连接取消、重连、写失败和最终释放；与真实中心互通。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF009/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_transport --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF009.1 使用 libsoup 3 异步 WebSocket 和单一 GLib main context 实现连接、收发、重连、取消及迟到回调隔离。；BF009.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。
- 关键代码片段：
  ```text
  Linux CMake/CTest 运行 hub_transport_test
  ```
- 改动理由/上下文：实现 Linux libsoup 原生连接；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF010：flutter_debug_control_plane/linux/hub_registry.cc — 实现 Linux 原生 registry 与租约 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/hub_registry.cc` + `flutter_debug_control_plane/linux/hub_registry.h` + `flutter_debug_control_plane/linux/test/hub_registry_test.cc` + `.dev-flow/R010/test-overrides/R010-BF010/unit-backend.sh` + `flutter_debug_control_plane/linux/test/CMakeLists.txt`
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
    description: "运行 .dev-flow/R010/test-overrides/R010-BF010/unit-backend.sh；cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_registry --output-on-failure"
    scenarios: ["Linux 原生测试并发快照、outbox、水位确认、在途调用和耗尽关闭。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF010/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_registry --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF010.1 同锁维护声明与 revision，独立网络发送水位，关闭等待执行租约并处理耗尽。；BF010.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。
- 关键代码片段：
  ```text
  Linux CMake/CTest 运行 hub_registry_test
  ```
- 改动理由/上下文：实现 Linux 原生 registry 与租约；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF011：flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.cc — 接入 Linux engine 与通道 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.cc` + `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/linux/test/hub_plugin_test.cc` + `.dev-flow/R010/test-overrides/R010-BF011/unit-backend.sh` + `flutter_debug_control_plane/linux/test/CMakeLists.txt`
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
    description: "运行 .dev-flow/R010/test-overrides/R010-BF011/unit-backend.sh；cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_plugin --output-on-failure"
    scenarios: ["Linux 真 engine 集成覆盖双 engine、注册丢回复、旧事件 token 和动态通知。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF011/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_plugin --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF011.1 实现 Flutter Linux 通道、共享 owner、engine epoch、注册与 detach；所有网络由原生 transport 发起。；BF011.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。
- 关键代码片段：
  ```text
  flutter build linux --debug 后运行 Linux 集成测试
  ```
- 改动理由/上下文：接入 Linux engine 与通道；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF012：flutter_debug_control_plane/pubspec.yaml — 校验平台插件配置与依赖声明 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/pubspec.yaml` + `flutter_debug_control_plane/ios/debug_control_plane.podspec` + `flutter_debug_control_plane/macos/debug_control_plane.podspec` + `flutter_debug_control_plane/windows/CMakeLists.txt` + `flutter_debug_control_plane/linux/CMakeLists.txt` + `.dev-flow/R010/test-overrides/R010-BF012/unit-backend.sh` + `tools/r010/check-platform-builds.sh` + `tools/r010/test_platform_config.py`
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
- acceptance_criteria: ["平台注册和构建依赖检查脚本可执行并覆盖缺依赖错误；四平台真实构建由 BF025–BF028 分平台验收，不以本任务测试代替。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "python3 -m unittest tools.r010.test_platform_config"
    scenarios: ["平台入口、依赖缺失、目标系统不匹配"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF012/unit-backend.sh` 运行 `python3 -m unittest tools.r010.test_platform_config`；对平台声明、依赖和缺失分支做无设备结构测试；BF025–BF028 验证真实平台构建。
- 具体改动点: BF012.1 完成 pubspec 与 podspec/CMake 中平台入口和依赖检查；BF012.2 实现 check-platform-builds.sh 的目标平台真实构建入口并以 test_platform_config.py 测试参数、错误路径及 OS 不匹配拒绝；本任务不宣称四平台构建通过。
- 关键代码片段：
  ```text
python3 -m unittest tools.r010.test_platform_config
  ```
- 改动理由/上下文：注册实际支持的原生平台并配置构建；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF013：flutter_debug_control_plane/integration_test/native_platform_hub_test.dart — 编写真实中心与页面动态链路驱动 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/integration_test/native_platform_hub_test.dart` + `flutter_debug_control_plane/integration_test/support/hub_fixture.dart` + `tools/r010/verify_native_platform.sh` + `.dev-flow/R010/test-overrides/R010-BF013/integration-backend.sh` + `tools/r010/test_native_driver.py` + `tools/r010/native_platform_harness.py` + `tools/r010/host/pubspec.yaml` + `tools/r010/host/lib/main.dart` + `tools/r010/host/integration_test/native_platform_hub_test.dart`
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
- acceptance_criteria: ["驱动代码可装配真实中心、两个 MCP 会话和实际 engine，契约测试验证参数、故障注入与自身进程清理；真实平台结果由 BF025–BF028 产生。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 -m unittest tools.r010.test_native_driver"
    scenarios: ["驱动参数、故障注入协议和仅清理本任务进程"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF013/integration-backend.sh` 运行 `python3 -m unittest tools.r010.test_native_driver`；用独立测试子进程验证驱动契约和清理，真实 socket/engine 验收由 BF025–BF028 承担。
- 具体改动点: BF013.1 实现真实中心、两个 MCP 会话、页面注册/注销、持续变化、旧事件 token、混版和故障注入驱动；BF013.2 添加入参、错误处理及仅清理自身进程的契约测试；不能将替身测试报告为真实链路通过。
- 关键代码片段：
  ```text
python3 -m unittest tools.r010.test_native_driver
  ```
- 改动理由/上下文：验证各平台中心与页面动态链路；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF014：flutter_debug_control_plane/integration_test/shared_engine_hub_test.dart — 编写多 engine 与在途调用屏障驱动 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/integration_test/shared_engine_hub_test.dart` + `flutter_debug_control_plane/integration_test/support/shared_engine_fixture.dart` + `tools/r010/verify_shared_engine.sh` + `.dev-flow/R010/test-overrides/R010-BF014/integration-backend.sh` + `tools/r010/test_shared_engine_driver.py` + `tools/r010/host/integration_test/shared_engine_hub_test.dart` + `flutter_debug_control_plane/ios/Tests/SharedEngineHost.swift` + `flutter_debug_control_plane/macos/Tests/SharedEngineHost.swift` + `flutter_debug_control_plane/windows/test/shared_engine_host.cpp` + `flutter_debug_control_plane/linux/test/shared_engine_host.cc`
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
- acceptance_criteria: ["驱动与各平台真实双 engine 宿主装配接口及控制协议完整；本任务只验证脚本契约，实际各平台运行由 BF025–BF028 证明。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 -m unittest tools.r010.test_shared_engine_driver"
    scenarios: ["双 engine 控制协议、错误和进程清理"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF014/integration-backend.sh` 运行 `python3 -m unittest tools.r010.test_shared_engine_driver`；测试控制协议和进程清理，不把替身记作双 engine 真实验收。
- 具体改动点: BF014.1 基于 BF022 宿主骨架实现每平台真实双 engine 创建、分离、注册丢回复、旧 token、在途调用及结果未知注入；BF014.2 添加驱动控制协议测试，目标平台实际验证延后至 BF025–BF028。
- 关键代码片段：
  ```text
python3 -m unittest tools.r010.test_shared_engine_driver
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
- acceptance_criteria: ["文档列出依赖、最低版本、显式启动和逐平台验收命令，并注明验收结果以 BF029 为准，未验证平台不得声明已交付。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "bash tools/r010/check-doc-commands.sh"
    scenarios: ["逐平台命令与文档一致；无平台通过声明"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF015/unit-backend.sh` 必须调用 `bash tools/r010/check-doc-commands.sh`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF015.1 更新四平台依赖、最低版本、显式启停、无鉴权和验收命令；BF015.2 验证文档和脚本入口一致，真实平台结果由 BF029 汇总。
- 关键代码片段：
  ```text
bash tools/r010/check-doc-commands.sh
  ```
- 改动理由/上下文：更新原生平台接入与迁移说明；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF016：ci/ci-check-all.sh — 配置逐平台构建及验收作业入口 `⬜ 待处理`
- 文件: `ci/ci-check-all.sh` + `ci/r010-native-platform.sh` + `.dev-flow/R010/test-overrides/R010-BF016/integration-backend.sh` + `ci/test_r010_native_platform.py`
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
- acceptance_criteria: ["平台 CI 作业声明及无设备的脚本契约测试可运行；实际平台构建和真实 engine 结果以 BF025–BF029 为准。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 -m unittest ci.test_r010_native_platform"
    scenarios: ["CI 平台派发及错误路径；真实平台另行验收"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF016/integration-backend.sh` 运行 `python3 -m unittest ci.test_r010_native_platform`；校验平台命令派发和错误处理，真实平台运行由 BF025–BF028 承担。
- 具体改动点: BF016.1 配置各平台 CI 作业入口并输出可核对日志，缺系统或设备时返回失败；BF016.2 用 CI 脚本契约测试模拟错误及派发，不宣称已运行真实平台。
- 关键代码片段：
  ```text
python3 -m unittest ci.test_r010_native_platform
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

## R010-BF023：tools/r010/platform_run.py — 实现并验证跨平台快照、驱动及收据工具 `⬜ 待处理`
- 文件: `tools/r010/platform_run.py` + `tools/r010/platform_receipt.py` + `tools/r010/test_platform_receipt.py` + `tools/r010/test_platform_run.py` + `tools/r010/freeze_candidate.py` + `tools/r010/verify_receipts.py` + `.dev-flow/R010/test-overrides/R010-BF024/integration-backend.sh` + `.dev-flow/R010/test-overrides/R010-BF025/integration-backend.sh` + `.dev-flow/R010/test-overrides/R010-BF026/integration-backend.sh` + `.dev-flow/R010/test-overrides/R010-BF027/integration-backend.sh` + `.dev-flow/R010/test-overrides/R010-BF028/integration-backend.sh` + `.dev-flow/R010/test-overrides/R010-BF029/integration-backend.sh` + `.dev-flow/R010/test-overrides/R010-BF023/integration-backend.sh`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF016"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["实现源代码投影、已提交 baseline 校验、四平台真实驱动派发和固定路径 receipt/log 生成；验证缺输入、脏源码、错误目标 OS、空测试、旧 SHA、篡改日志、错平台和缺场景均失败；提前写入 BF024–BF029 override。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 -m unittest tools.r010.test_platform_receipt tools.r010.test_platform_run"
    scenarios: ["实现源代码投影、已提交 baseline 校验、四平台真实驱动派发和固定路径 receipt/log 生成；验证缺输入、脏源码、错误目标 OS、空测试、旧 SHA、篡改日志、错平台和缺场景均失败；提前写入 BF024–BF029 override。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF023/integration-backend.sh` 执行 `python3 -m unittest tools.r010.test_platform_receipt tools.r010.test_platform_run`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF023.1 实现源代码投影、已提交 baseline 校验、四平台真实驱动派发和固定路径 receipt/log 生成；验证缺输入、脏源码、错误目标 OS、空测试、旧 SHA、篡改日志、错平台和缺场景均失败；提前写入 BF024–BF029 override。；BF023.2 运行对应入口，保存真实日志并按上述契约验证。
- 关键代码片段：
  ```text
  python3 -m unittest tools.r010.test_platform_receipt tools.r010.test_platform_run
  ```
- 改动理由/上下文：实现并验证跨平台快照、驱动及收据工具；不以任何模拟结果代替真实平台验收。

## R010-BF024：.dev-flow/R010/platform-results/candidate.json — 冻结待验收源码及测试入口 `⬜ 待处理`
- 文件: `.dev-flow/R010/platform-results/candidate.json` + `.dev-flow/R010/test-overrides/R010-BF024/integration-backend.sh`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF023"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["以已提交 BF023 的 HEAD 为 baseline，校验基线对象可达、相关源代码与 override 的工作区和 index 干净且无未跟踪构建输入，写入精确 git tree、源代码投影、四平台驱动及 BF025–BF029 override 哈希；任何源码变化使本快照和所有结果失效。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/freeze_candidate.py --output .dev-flow/R010/platform-results/candidate.json --verify"
    scenarios: ["以已提交 BF023 的 HEAD 为 baseline，校验基线对象可达、相关源代码与 override 的工作区和 index 干净且无未跟踪构建输入，写入精确 git tree、源代码投影、四平台驱动及 BF025–BF029 override 哈希；任何源码变化使本快照和所有结果失效。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF024/integration-backend.sh` 执行 `python3 tools/r010/freeze_candidate.py --output .dev-flow/R010/platform-results/candidate.json --verify`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF024.1 以已提交 BF023 的 HEAD 为 baseline，校验基线对象可达、相关源代码与 override 的工作区和 index 干净且无未跟踪构建输入，写入精确 git tree、源代码投影、四平台驱动及 BF025–BF029 override 哈希；任何源码变化使本快照和所有结果失效。；BF024.2 运行对应入口，保存真实日志并按上述契约验证。
- 关键代码片段：
  ```text
  python3 tools/r010/freeze_candidate.py --output .dev-flow/R010/platform-results/candidate.json --verify
  ```
- 改动理由/上下文：冻结待验收源码及测试入口；不以任何模拟结果代替真实平台验收。

## R010-BF025：.dev-flow/R010/platform-results/ios/receipt.json — ios 实际宿主构建与全链路验收 `⬜ 待处理`
- 文件: `.dev-flow/R010/platform-results/ios/receipt.json` + `.dev-flow/R010/platform-results/ios/build.log` + `.dev-flow/R010/platform-results/ios/integration.log` + `.dev-flow/R010/platform-results/ios/shared-engine.log` + `.dev-flow/R010/test-overrides/R010-BF025/integration-backend.sh`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF024"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["在对应 ios 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/platform_run.py --platform ios --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/ios"
    scenarios: ["在对应 ios 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF025/integration-backend.sh` 执行 `python3 tools/r010/platform_run.py --platform ios --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/ios`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF025.1 在对应 ios 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。；BF025.2 运行对应入口，保存真实日志并按上述契约验证。
- 关键代码片段：
  ```text
  python3 tools/r010/platform_run.py --platform ios --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/ios
  ```
- 改动理由/上下文：ios 实际宿主构建与全链路验收；不以任何模拟结果代替真实平台验收。

## R010-BF026：.dev-flow/R010/platform-results/macos/receipt.json — macos 实际宿主构建与全链路验收 `⬜ 待处理`
- 文件: `.dev-flow/R010/platform-results/macos/receipt.json` + `.dev-flow/R010/platform-results/macos/build.log` + `.dev-flow/R010/platform-results/macos/integration.log` + `.dev-flow/R010/platform-results/macos/shared-engine.log` + `.dev-flow/R010/test-overrides/R010-BF026/integration-backend.sh`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF024"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["在对应 macos 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/platform_run.py --platform macos --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/macos"
    scenarios: ["在对应 macos 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF026/integration-backend.sh` 执行 `python3 tools/r010/platform_run.py --platform macos --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/macos`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF026.1 在对应 macos 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。；BF026.2 运行对应入口，保存真实日志并按上述契约验证。
- 关键代码片段：
  ```text
  python3 tools/r010/platform_run.py --platform macos --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/macos
  ```
- 改动理由/上下文：macos 实际宿主构建与全链路验收；不以任何模拟结果代替真实平台验收。

## R010-BF027：.dev-flow/R010/platform-results/windows/receipt.json — windows 实际宿主构建与全链路验收 `⬜ 待处理`
- 文件: `.dev-flow/R010/platform-results/windows/receipt.json` + `.dev-flow/R010/platform-results/windows/build.log` + `.dev-flow/R010/platform-results/windows/integration.log` + `.dev-flow/R010/platform-results/windows/shared-engine.log` + `.dev-flow/R010/test-overrides/R010-BF027/integration-backend.sh`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF024"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["在对应 windows 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/platform_run.py --platform windows --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/windows"
    scenarios: ["在对应 windows 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF027/integration-backend.sh` 执行 `python3 tools/r010/platform_run.py --platform windows --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/windows`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF027.1 在对应 windows 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。；BF027.2 运行对应入口，保存真实日志并按上述契约验证。
- 关键代码片段：
  ```text
  python3 tools/r010/platform_run.py --platform windows --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/windows
  ```
- 改动理由/上下文：windows 实际宿主构建与全链路验收；不以任何模拟结果代替真实平台验收。

## R010-BF028：.dev-flow/R010/platform-results/linux/receipt.json — linux 实际宿主构建与全链路验收 `⬜ 待处理`
- 文件: `.dev-flow/R010/platform-results/linux/receipt.json` + `.dev-flow/R010/platform-results/linux/build.log` + `.dev-flow/R010/platform-results/linux/integration.log` + `.dev-flow/R010/platform-results/linux/shared-engine.log` + `.dev-flow/R010/test-overrides/R010-BF028/integration-backend.sh`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF024"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["在对应 linux 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/platform_run.py --platform linux --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/linux"
    scenarios: ["在对应 linux 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF028/integration-backend.sh` 执行 `python3 tools/r010/platform_run.py --platform linux --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/linux`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF028.1 在对应 linux 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。；BF028.2 运行对应入口，保存真实日志并按上述契约验证。
- 关键代码片段：
  ```text
  python3 tools/r010/platform_run.py --platform linux --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/linux
  ```
- 改动理由/上下文：linux 实际宿主构建与全链路验收；不以任何模拟结果代替真实平台验收。

## R010-BF029：.dev-flow/R010/platform-results/aggregate.json — 验证四平台同版本验收证据 `⬜ 待处理`
- 文件: `.dev-flow/R010/platform-results/aggregate.json` + `.dev-flow/R010/platform-results/aggregate.log` + `.dev-flow/R010/test-overrides/R010-BF029/integration-backend.sh`
- 改动类型: 新建
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF025", "R010-BF026", "R010-BF027", "R010-BF028"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["读取固定 candidate 和四组固定 receipt/log，独立复核源码投影及完整 baseline、平台/环境、非零真实测试、所有场景与日志摘要，生成汇总；任何缺失、旧版本、混用或 skip 一律失败。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/verify_receipts.py --candidate .dev-flow/R010/platform-results/candidate.json --root .dev-flow/R010/platform-results --output .dev-flow/R010/platform-results/aggregate.json"
    scenarios: ["读取固定 candidate 和四组固定 receipt/log，独立复核源码投影及完整 baseline、平台/环境、非零真实测试、所有场景与日志摘要，生成汇总；任何缺失、旧版本、混用或 skip 一律失败。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF029/integration-backend.sh` 执行 `python3 tools/r010/verify_receipts.py --candidate .dev-flow/R010/platform-results/candidate.json --root .dev-flow/R010/platform-results --output .dev-flow/R010/platform-results/aggregate.json`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF029.1 读取固定 candidate 和四组固定 receipt/log，独立复核源码投影及完整 baseline、平台/环境、非零真实测试、所有场景与日志摘要，生成汇总；任何缺失、旧版本、混用或 skip 一律失败。；BF029.2 运行对应入口，保存真实日志并按上述契约验证。
- 关键代码片段：
  ```text
  python3 tools/r010/verify_receipts.py --candidate .dev-flow/R010/platform-results/candidate.json --root .dev-flow/R010/platform-results --output .dev-flow/R010/platform-results/aggregate.json
  ```
- 改动理由/上下文：验证四平台同版本验收证据；不以任何模拟结果代替真实平台验收。
