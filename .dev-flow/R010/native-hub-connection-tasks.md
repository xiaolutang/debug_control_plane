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

> 本计划的独立审查和队列登记状态以对应审查报告及 `.dev-flow/config.json` 为准；规划通过不代表实现或平台验收完成。
前置门：R008、R009 必须实际完成实现、独立验收及交付，核对其归档证据、协议 v2 和 Flutter 通道，再执行 R010；该前置不作为 R010 内任务，避免循环等待。BF401–406、FF401–403 的 Android/中心实现由 R008 承担，BF407–409 的通知链由 R009 承担；本包覆盖其他原生平台和跨平台真实验收，不重复实现中心。入队时 rc_queue[R010].depends_on 必须为 [R008, R009]，激活前核查 archived_requirement_cycles 的两项及其各任务独立验收/归档证据；缺一不可执行。R008、R009 已归档。Web 排除，Dart 不发起中心 socket；无鉴权、多实例与会话隔离、未知副作用不重放。历史草案保存在 evidence 中，不视为执行证据。
各原生 XCTest override 必须检查真实测试结果包中执行数大于零；缺 SDK、XCTest 目标、目标架构或 simulator 时失败，不把空测试/构建成功记作测试通过。Windows 的 BF019、BF006、BF007、BF008、BF032、BF033 均固定 Ninja 单配置 Debug，使用同一个任务专用 build/r010-ninja-debug，先配置再构建，CTest 启用 --no-tests=error；已存在不兼容生成器缓存时不删除用户文件并失败。各任务须提供对应平台真实可执行测试入口或 task override，不能以 Python 后端单测替代平台测试；BF012–BF016 的本机契约测试仅为驱动准备，四平台真实构建与运行由 BF025–BF028 独立执行、BF029 聚合；对应系统、SDK、设备或共享 Android 被占用时保持未完成，不伪造通过。仅停止本任务启动的进程。各任务的执行状态见条目和检查点。
## 平台 plugin 装配契约

Flutter 包名为 `flutter_debug_control_plane`。Apple 使用 `pubspec.yaml` 两平台均为 `pluginClass: DebugControlPlaneFlutterPlugin` 和 `sharedDarwinSource: true`，同一 `darwin/flutter_debug_control_plane.podspec` 的 `s.name = flutter_debug_control_plane`、`s.source_files = 'Classes/**/*'`，分别声明 Flutter / FlutterMacOS 依赖、iOS 13 和 macOS 10.15 部署目标。共享传输、codec、registry、dispatcher 与按 `#if os(iOS)` / `#if os(macOS)` 区分的插件入口均位于 `darwin/Classes/`，确保 CocoaPods 实际包含源码；不得让 iOS/macOS podspec 引用目录外的 darwin 文件，也不只靠 XCTest 通过证明打包。用临时生成的两个真实 Flutter host 分别执行依赖解析、`pod install`（或平台约定的 CocoaPods 集成）、验证编译输入与插件注册和设备运行，冻结 Flutter SDK 版本及生成 host 源摘要。

Windows 的 pubspec 为 `pluginClass: DebugControlPlaneFlutterPluginCApi`；公开头 `windows/include/flutter_debug_control_plane/debug_control_plane_flutter_plugin_c_api.h` 声明 `extern "C"` 导出 `DebugControlPlaneFlutterPluginCApiRegisterWithRegistrar(FlutterDesktopPluginRegistrarRef)`，由 `windows/debug_control_plane_flutter_plugin_c_api.cpp` 调用 C++ 插件注册。Linux 的 pubspec 为 `pluginClass: DebugControlPlaneFlutterPlugin`；公开头 `linux/include/flutter_debug_control_plane/debug_control_plane_flutter_plugin.h` 声明 `debug_control_plane_flutter_plugin_register_with_registrar(FlPluginRegistrar*)` 和类型函数。两平台 CMake 导出公开 include、编译注册实现并链接原生库；真实 host 的 Flutter 生成注册器必须编译链接并实际经 MethodChannel 调用，缺符号/头文件必须失败。不得将不匹配的私有 header 当作自动注册证据。上述字段对照项目当前使用的 Flutter SDK 模板，运行时 SDK 版本须实际记录并验证。

## 跨平台验收快照与证据契约

BF004/005/008/011 只验证各自原生组件与 registrar/channel 替身，BF038–BF040 在 Mac 上实跑 Apple 开发联调，BF025–BF028 在冻结后的同一候选版本上独立运行全部场景。BF013/BF014 创建真实集成测试程序与宿主，但该两项自身仅验证脚本和驱动契约；不得把其本机替身测试记作各平台端到端通过。BF023 先交付并测试冻结、平台执行、证据校验程序及 BF024–BF029 的 task override；BF024 在 BF023 实际提交后冻结该 HEAD。冻结快照记录 `baseline_commit`、完整 git tree OID、源代码投影 SHA-256、四平台 driver 和 BF025–BF029 override 的精确 SHA-256；基线中的版本和测试入口均必须已提交。源代码投影对 baseline commit 的 `git ls-tree -r -z --full-tree` 排序条目（mode/type/object/path，保留 NUL 与路径原字节）哈希，排除 `.dev-flow/` 运行态元数据；另外在基线中显式哈希 `.dev-flow/R010/test-overrides/R010-BF025..BF029/integration-backend.sh`，不得排除或忽略其他源代码。source 投影文件和五个 override 的工作区、index 必须分别与 baseline 完全相同，存在未跟踪且会参与构建/测试的文件时阻断；允许 `.dev-flow` 下与目标无关的现有用户文件，不清理或覆盖。冻结记录为 `.dev-flow/R010/platform-results/candidate.json`，它属于运行证据，不进入源代码投影，避免自引用。若代码/协议/依赖/测试或列出的 override 任一变化，旧快照和全部结果作废，重新冻结并在四平台重跑；仅任务状态、日志和证据提交推进 HEAD 不使相同投影失效。baseline commit 必须可达且能在接收环境读取，不能只用分支名、工作区或未验证的字符串。实际运行时会消费的仓库外符号链接目标和构建配置必须逐项登记其解析后内容 SHA-256、逻辑名称和来源版本；各平台复核预期值，缺失或漂移失败，不能仅哈希指向目标的链接字符串。SDK/工具链按平台分别记录实际版本与程序摘要。

BF038–BF040 的运行日志归入各自 evidence，并记录源码和构建输入摘要；正式 platform-results 和冻结 receipt 只由 BF024–BF029 产生。

各平台分别执行 BF025–BF028：iOS 的 host 必须是 macOS/Darwin，target 为真实 iOS 设备或 iOS Simulator，记录 Xcode、iOS SDK、目标 runtime/设备 ID 及签名或 simulator 模式；macOS 的 host 为 macOS 且 target 为 macOS；Windows 的 host/target 均为 Windows；Linux 的 host/target 均为 Linux。不可要求 iOS host 是 iOS，也不能把 macOS 桌面进程当 iOS 运行。从同一 baseline 在对应宿主运行 `python3 tools/r010/platform_run.py --platform <ios|macos|windows|linux> --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/<platform>`。运行器先校验 baseline、投影、override、宿主 OS 与目标平台/SDK 的合法组合、真实设备/模拟器及无未跟踪构建输入，再执行该平台真实构建、中心+两个 MCP session、页面增删/变化通知和重查、同配置双 engine 与 detach/未确认 handler、混版和断线重连；各平台还须消费 R008/R009 v1/v2 正反例、测试非法帧关闭、双向混版、真实请求/响应和订阅释放，以及注册/快照/发送/确认四个 barrier。Windows 额外校验静默 pending I/O、关闭与迟到回调；Linux 检查 libsoup-3.0 和 context；Apple 校验部署版本边界。每个平台运行器在隔离临时目录用已记录版本的 Flutter SDK 创建当前平台 host，将基线中 `tools/r010/host/` 的 pubspec、入口和 integration_test、以及基线中的对应 SharedEngineHost 源应用到生成 host；不得改写仓库用户文件，并在 receipt 记录生成 host 源清单、插件本地依赖解析与构建产物摘要。每项执行都产生固定路径 `build.log`、`integration.log`、`shared-engine.log` 和 `receipt.json`，receipt 记录 schema、host_os、target_platform、target_runtime、target_device_id、baseline_commit/tree、投影及入口哈希、OS/CPU、SDK/Flutter/依赖版本、设备/模拟器身份、命令与 exit code、非零测试数量、逐场景 pass/fail、日志 SHA-256、执行起止时间；必须严格检查 host/target 合法组合（Darwin→iOS、Darwin→macOS、Windows→Windows、Linux→Linux）、成功不允许 skip/null/mock 替代。由运行该平台的真实环境产生并带回四个精确文件；传输后由 aggregator 重新哈希，不接受只靠口述或截图。若 Android 设备被其他终端使用或不能确认空闲，任何涉及 Android 的补充共存测试必须等待，绝不抢占。

BF025–BF028 的混版测试应使用可复现的 R008 v1 App 和 v1 Hub 历史构建或从已归档源码构建的真实产物，记录源码提交和二进制 SHA-256；v2 App 必须为对应平台本次 baseline 的真实 plugin/host，v2 Hub 为 R009 已交付实现。逆向的 v1 App→v2 Hub 可复用 R008 的真实 v1 Android/JVM App，不得虚构尚不存在的 iOS 或桌面 v1 plugin；无法取得真实版本时该平台验收失败。上述历史产物与其构建元数据须由 BF023 的 `platform_run.py` 消费与验证并记录在各平台 integration.log/receipt，外部 artifact 变化使对应结果失效。

BF029 只接受四平台各一份结果；验证候选快照和实际 baseline 对象、严格 schema/平台唯一、所有源码及 override 摘要相等、各日志 hash 和命令退出码、真实 engine/中心和两个独立 session 的场景计数、无缺失/跳过/空测试、日志与 receipt 的实例/generation/revision/binding 证据一致。拒绝旧快照、不同代码、缺文件、重复平台、伪造字段或仅运行 mock；缺平台时不通过。聚合日志和结果写入固定路径并由独立验收者复核。上述文件当前均为拟创建路径，不代表已执行。源码以 R008/R009 交付及本 RC 对应任务提交为前提；RC 真正入队时由调用方在 `rc_queue[R010].depends_on` 写入 `["R008", "R009"]` 并按归档依赖规则检查（`queueDependsOn` 仅计划声明，不能代替队列字段）。

## journey_acceptance
四个平台各自真实运行 Flutter engine 与原生连接，中心和两个 MCP 会话完成实例选择、页面注册/注销、列表变化与主动重查；多 engine detach、重连、旧调用、混版和资源释放通过。Android 设备其他终端优先。
## R010-BF001：flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart — 核验跨平台通道契约与稳定错误 `✅ 已完成`
- 文件: `flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart` + `flutter_debug_control_plane/test/native_hub_bridge_test.dart` + `.dev-flow/R010/test-overrides/R010-BF001/unit-backend.sh`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF017"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF401", "BF405", "FF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["在 Flutter 单元测试中使用真实 MethodChannel 编码和测试 BinaryMessenger 核对参数、错误和旧代次过滤；平台未实现时明确 unsupported；真实平台 channel 由 BF025–BF028 运行验收。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF001/unit-backend.sh；cd flutter_debug_control_plane && flutter test test/native_hub_bridge_test.dart"
    scenarios: ["在 Flutter 单元测试中使用真实 MethodChannel 编码和测试 BinaryMessenger 核对参数、错误和旧代次过滤；平台未实现时明确 unsupported；真实平台 channel 由 BF025–BF028 运行验收。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF001/unit-backend.sh` 必须调用 `cd flutter_debug_control_plane && flutter test test/native_hub_bridge_test.dart`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF001.1 落实 describe、start/stop、状态代次、注册与调用结果编码的跨平台契约；保留 Dart 页面 handler，禁止建立中心 socket。；BF001.2 运行 Flutter channel 与测试 messenger 契约测试，记录命令和输出；不能称作真实平台验收。
- 关键代码片段：
  ```text
  flutter test test/native_hub_bridge_test.dart
  ```
- 改动理由/上下文：核验跨平台通道契约与稳定错误；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF002：flutter_debug_control_plane/darwin/Classes/HubTransport.swift — 实现 Darwin 原生 WebSocket 与生命周期 `✅ 已完成`
- 文件: `flutter_debug_control_plane/darwin/Classes/HubTransport.swift` + `flutter_debug_control_plane/darwin/Tests/HubTransportTests.swift` + `.dev-flow/R010/test-overrides/R010-BF002/unit-backend.sh` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/project.pbxproj`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF001", "R010-BF018", "R010-BF030"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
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

## R010-BF003：flutter_debug_control_plane/darwin/Classes/HubRegistry.swift — 实现 Darwin 原生注册表与变更水位 `✅ 已完成`
- 文件: `flutter_debug_control_plane/darwin/Classes/HubRegistry.swift` + `flutter_debug_control_plane/darwin/Tests/HubRegistryTests.swift` + `.dev-flow/R010/test-overrides/R010-BF003/unit-backend.sh` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/project.pbxproj`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF002"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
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
- 具体改动点: BF003.1 以同锁事务实现声明、revision、观察者、执行租约和成功写入确认；处理上界耗尽和迟到 handler。；BF003.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。 在同一 registry 提交边界安装观察者并维护每连接 generation 的待发 revision；覆盖观察者安装、快照复制、发送及成功确认四个 barrier 的并发提交；仅成功写入确认水位，失败关闭连接且高水位不丢失。
- 关键代码片段：
  ```text
  在 Darwin 原生测试 target 运行 HubRegistryTests
  ```
- 改动理由/上下文：实现 Darwin 原生注册表与变更水位；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF004：flutter_debug_control_plane/darwin/Classes/DebugControlPlaneFlutterPlugin.swift — 接入 iOS engine 与原生控制面 `✅ 已完成`
- 文件: `flutter_debug_control_plane/darwin/Classes/DebugControlPlaneFlutterPlugin.swift` + `flutter_debug_control_plane/ios/Tests/HubPluginTests.swift` + `.dev-flow/R010/test-overrides/R010-BF004/unit-backend.sh` + `flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj/project.pbxproj` + `flutter_debug_control_plane/darwin/Classes/HubRegistry.swift` + `flutter_debug_control_plane/darwin/Classes/HubDispatcher.swift`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF003", "R010-BF030", "R010-BF031"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["iOS 原生组件在测试替身 registrar/channel 下正确编解码 MethodChannel 参数、engine epoch/operationId、注册解析、关闭和稳定错误；该测试独立于真实 Flutter engine 和后续真实宿主。真实双 engine、注册丢回复、旧 token、动态通知和连接生命周期由 BF025 实际运行验收。", "已交付的调用遇 engine detach 时，中心收到一次 result_unknown，原注册立即隐藏，原执行租约保留到可靠的结束确认。Dart RouteFailure 的 statusCode、code、message 经同一 requestId 传至中心。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF004/unit-backend.sh；xcodebuild test -project flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj -scheme HubPluginTests"
    scenarios: ["组件测试：通道参数与错误码", "组件测试：engine epoch/operationId 与旧事件 token 拒绝", "组件测试：注册解析、关闭与 detach 状态", "真实双 engine、丢回复及动态通知由 BF025 完成，此任务不声称已运行", "组件测试：通过实际 dispatcher 和 registry 以及替身通道挂起已交付调用，detach 后断言只有一次未知结果、旧 selector 无法再调用、原 closeAwait 限时未完成且其他 engine 继续可用；正确的执行结束或宿主终止确认可排空租约，迟到或重复确认不再次应答。以非默认错误验证三个错误字段和 requestId。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF004/unit-backend.sh` 必须调用 `xcodebuild test -project flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj -scheme HubPluginTests`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF004.1 实现 Flutter plugin 注册、通道、engine epoch、共享 owner 引用、service ownership 和 handler 生命周期；连接由 Darwin 传输发起。；BF004.2 实现并运行原生组件及通道替身测试，记录命令和输出；真实 engine 与中心链路由 BF025 验收。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。 单测 target 仅装配平台组件及可编译 registrar/channel 替身；缺所需 SDK 或测试为零时失败，真实 Flutter host 不作为前置。 共享 Swift 插件入口实现 iOS 平台适配，真实 iOS target 平台通道和共享协议后续由 BF025 执行。
  - BF004.3 在 HubRegistry 分别记录一次回复与同一调用的执行终态。保留原生 handler 已确认完成时的调用方式；detach、超时及 channel 取消均不足以解除租约。HubDispatcher 按原请求清账并编码结构化通道错误，验证错误 epoch 的回填不能释放其他调用。
- 关键代码片段：
  ```text
  xcodebuild test -project flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj -scheme HubPluginTests
  ```
- 改动理由/上下文：接入 iOS engine 与原生控制面；本任务为组件验证，真实平台验收由 BF025 承接。

## R010-BF005：flutter_debug_control_plane/darwin/Classes/DebugControlPlaneFlutterPlugin.swift — 接入 macOS engine 与原生控制面 `✅ 已完成`
- 文件: `flutter_debug_control_plane/darwin/Classes/DebugControlPlaneFlutterPlugin.swift` + `flutter_debug_control_plane/macos/Tests/HubPluginTests.swift` + `.dev-flow/R010/test-overrides/R010-BF005/unit-backend.sh` + `flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj/project.pbxproj`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF004", "R010-BF030", "R010-BF031"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["macOS 原生组件在测试替身 registrar/channel 下正确编解码 MethodChannel 参数、engine epoch/operationId、注册解析、关闭和稳定错误；该测试独立于真实 Flutter engine 和后续真实宿主。真实双 engine、注册丢回复、旧 token、动态通知和连接生命周期由 BF026 实际运行验收。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF005/unit-backend.sh；xcodebuild test -project flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj -scheme HubPluginTests"
    scenarios: ["组件测试：通道参数与错误码", "组件测试：engine epoch/operationId 与旧事件 token 拒绝", "组件测试：注册解析、关闭与 detach 状态", "真实双 engine、丢回复及动态通知由 BF026 完成，此任务不声称已运行"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF005/unit-backend.sh` 必须调用 `xcodebuild test -project flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj -scheme HubPluginTests`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF005.1 实现 Flutter macOS 插件通道与共享 owner，使用 Darwin 原生传输和 registry，隔离每个 engine。；BF005.2 实现并运行原生组件及通道替身测试，记录命令和输出；真实 engine 与中心链路由 BF026 验收。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。 单测 target 仅装配平台组件及可编译 registrar/channel 替身；缺所需 SDK 或测试为零时失败，真实 Flutter host 不作为前置。 同一共享 Swift 插件入口以 macOS 条件编译实现该平台适配，真实 macOS 平台验收由 BF026 执行。
- 关键代码片段：
  ```text
  xcodebuild test -project flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj -scheme HubPluginTests
  ```
- 改动理由/上下文：接入 macOS engine 与原生控制面；本任务为组件验证，真实平台验收由 BF026 承接。

## R010-BF006：flutter_debug_control_plane/windows/hub_transport.cpp — 实现 Windows WinHTTP 原生连接 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/hub_transport.cpp` + `flutter_debug_control_plane/windows/hub_transport.h` + `flutter_debug_control_plane/windows/test/hub_transport_test.cpp` + `.dev-flow/R010/test-overrides/R010-BF006/unit-backend.sh` + `flutter_debug_control_plane/windows/test/CMakeLists.txt`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF001", "R010-BF019", "R010-BF032"]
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
    description: "运行 .dev-flow/R010/test-overrides/R010-BF006/unit-backend.sh；cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_transport --output-on-failure"
    scenarios: ["Windows 原生测试静默 pending receive、pending send/receive、重复 stop 和关闭后迟到回调；真实中心互通。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF006/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_transport --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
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
    description: "运行 .dev-flow/R010/test-overrides/R010-BF007/unit-backend.sh；cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_registry --output-on-failure"
    scenarios: ["Windows 原生测试并发快照与写确认、旧代次、注销在途及耗尽。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF007/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_registry --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF007.1 实现原子 registry/revision、outbox 成功写水位、执行租约与耗尽关闭，不在锁内执行网络 I/O。；BF007.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。 在同一 registry 提交边界安装观察者并维护每连接 generation 的待发 revision；覆盖观察者安装、快照复制、发送及成功确认四个 barrier 的并发提交；仅成功写入确认水位，失败关闭连接且高水位不丢失。
- 关键代码片段：
  ```text
  Windows CMake/CTest 运行 hub_registry_test
  ```
- 改动理由/上下文：实现 Windows 原生 registry 与租约；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF008：flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.cpp — 接入 Windows engine 与通道 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.cpp` + `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/windows/test/hub_plugin_test.cpp` + `.dev-flow/R010/test-overrides/R010-BF008/unit-backend.sh` + `flutter_debug_control_plane/windows/test/CMakeLists.txt` + `flutter_debug_control_plane/windows/include/flutter_debug_control_plane/debug_control_plane_flutter_plugin_c_api.h` + `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin_c_api.cpp` + `flutter_debug_control_plane/windows/CMakeLists.txt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF007", "R010-BF032", "R010-BF033"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Windows 原生组件在测试替身 registrar/channel 下正确编解码 MethodChannel 参数、engine epoch/operationId、注册解析、关闭和稳定错误；该测试独立于真实 Flutter engine 和后续真实宿主。真实双 engine、注册丢回复、旧 token、动态通知和连接生命周期由 BF027 实际运行验收。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF008/unit-backend.sh；cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_plugin --output-on-failure"
    scenarios: ["组件测试：通道参数与错误码", "组件测试：engine epoch/operationId 与旧事件 token 拒绝", "组件测试：注册解析、关闭与 detach 状态", "真实双 engine、丢回复及动态通知由 BF027 完成，此任务不声称已运行"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF008/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_plugin --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF008.1 实现 MethodChannel 协议、共享 owner、engine 与注册身份、detach 屏障和可识别错误。；BF008.2 实现并运行原生组件及通道替身测试，记录命令和输出；真实 engine 与中心链路由 BF027 验收。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。 单测 target 仅装配平台组件及可编译 registrar/channel 替身；缺所需 SDK 或测试为零时失败，真实 Flutter host 不作为前置。 实现并导出 DebugControlPlaneFlutterPluginCApiRegisterWithRegistrar，CMake 暴露 include 并编译 C API；生成 host 实际注册和 channel 调用由 BF027 验证。
- 关键代码片段：
  ```text
  cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_plugin --output-on-failure
  ```
- 改动理由/上下文：接入 Windows engine 与通道；本任务为组件验证，真实平台验收由 BF027 承接。

## R010-BF009：flutter_debug_control_plane/linux/hub_transport.cc — 实现 Linux libsoup 原生连接 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/hub_transport.cc` + `flutter_debug_control_plane/linux/hub_transport.h` + `flutter_debug_control_plane/linux/test/hub_transport_test.cc` + `.dev-flow/R010/test-overrides/R010-BF009/unit-backend.sh` + `flutter_debug_control_plane/linux/test/CMakeLists.txt`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF001", "R010-BF020", "R010-BF034"]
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
- 具体改动点: BF010.1 同锁维护声明与 revision，独立网络发送水位，关闭等待执行租约并处理耗尽。；BF010.2 实现并运行上述真实平台测试，记录命令和输出。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。 在同一 registry 提交边界安装观察者并维护每连接 generation 的待发 revision；覆盖观察者安装、快照复制、发送及成功确认四个 barrier 的并发提交；仅成功写入确认水位，失败关闭连接且高水位不丢失。
- 关键代码片段：
  ```text
  Linux CMake/CTest 运行 hub_registry_test
  ```
- 改动理由/上下文：实现 Linux 原生 registry 与租约；不得以未运行的平台测试或其他端 mock 代替。

## R010-BF011：flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.cc — 接入 Linux engine 与通道 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.cc` + `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/linux/test/hub_plugin_test.cc` + `.dev-flow/R010/test-overrides/R010-BF011/unit-backend.sh` + `flutter_debug_control_plane/linux/test/CMakeLists.txt` + `flutter_debug_control_plane/linux/include/flutter_debug_control_plane/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin_private.h` + `flutter_debug_control_plane/linux/CMakeLists.txt`
- 改动类型: 修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF010", "R010-BF034", "R010-BF035"]
- priority: 3
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["Linux 原生组件在测试替身 registrar/channel 下正确编解码 MethodChannel 参数、engine epoch/operationId、注册解析、关闭和稳定错误；该测试独立于真实 Flutter engine 和后续真实宿主。真实双 engine、注册丢回复、旧 token、动态通知和连接生命周期由 BF028 实际运行验收。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "运行 .dev-flow/R010/test-overrides/R010-BF011/unit-backend.sh；cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_plugin --output-on-failure"
    scenarios: ["组件测试：通道参数与错误码", "组件测试：engine epoch/operationId 与旧事件 token 拒绝", "组件测试：注册解析、关闭与 detach 状态", "真实双 engine、丢回复及动态通知由 BF028 完成，此任务不声称已运行"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF011/unit-backend.sh` 必须调用 `cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_plugin --output-on-failure`，检查系统及依赖，缺环境返回非零；不允许 skipped/null 作为平台通过。
- 具体改动点: BF011.1 实现 Flutter Linux 通道、共享 owner、engine epoch、注册与 detach；所有网络由原生 transport 发起。；BF011.2 实现并运行原生组件及通道替身测试，记录命令和输出；真实 engine 与中心链路由 BF028 验收。 同步上述测试 target 工程文件注册本任务测试源；骨架阶段不得引用尚不存在的源码。 单测 target 仅装配平台组件及可编译 registrar/channel 替身；缺所需 SDK 或测试为零时失败，真实 Flutter host 不作为前置。 公开 debug_control_plane_flutter_plugin_register_with_registrar 和 get_type，CMake 暴露 package include；BF028 用生成 host 验证自动注册及 channel 调用。
- 关键代码片段：
  ```text
  cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_plugin --output-on-failure
  ```
- 改动理由/上下文：接入 Linux engine 与通道；本任务为组件验证，真实平台验收由 BF028 承接。

## R010-BF012：flutter_debug_control_plane/pubspec.yaml — 校验平台插件配置与依赖声明 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/pubspec.yaml` + `flutter_debug_control_plane/darwin/flutter_debug_control_plane.podspec` + `flutter_debug_control_plane/windows/CMakeLists.txt` + `flutter_debug_control_plane/linux/CMakeLists.txt` + `.dev-flow/R010/test-overrides/R010-BF012/unit-backend.sh` + `tools/r010/check-platform-builds.sh` + `tools/r010/test_platform_config.py`
- 改动类型: 配置
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF004", "R010-BF005", "R010-BF008", "R010-BF011", "R010-BF040"]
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
- 具体改动点: Apple 平台复用 BF038/BF040 已跑通的生成宿主与 CocoaPods 构建入口，补齐 Windows/Linux 检查和四平台统一派发。 BF012.1 完成 pubspec 与 podspec/CMake 中平台入口和依赖检查；BF012.2 实现 check-platform-builds.sh 的目标平台真实构建入口并以 test_platform_config.py 测试参数、错误路径及 OS 不匹配拒绝；本任务不宣称四平台构建通过。 校验 podspec 名称/共享源码和 pubspec、Windows C API/Linux 公开头及 CMake 注册；真实 host 上的生成注册器和自动调用由 BF025–BF028 验收。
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
- depends_on: ["R010-BF012", "R010-BF021", "R010-BF038"]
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
- 具体改动点: 复用 BF038 的宿主 pubspec、Dart 入口和中心/会话驱动，扩充其余动态变化、恢复和混版场景。 BF013.1 实现真实中心、两个 MCP 会话、页面注册/注销、持续变化、旧事件 token、混版和故障注入驱动；BF013.2 添加入参、错误处理及仅清理自身进程的契约测试；不能将替身测试报告为真实链路通过。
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
- depends_on: ["R010-BF012", "R010-BF022", "R010-BF039", "R010-BF040"]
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
- 具体改动点: Apple 端复用已交付的真实 engine 装配和基础生命周期场景，补齐故障屏障与 Windows/Linux 接入。 BF014.1 基于 BF022 宿主骨架实现每平台真实双 engine 创建、分离、注册丢回复、旧 token、在途调用及结果未知注入；BF014.2 添加驱动控制协议测试，目标平台实际验证延后至 BF025–BF028。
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


## R010-BF017：flutter_debug_control_plane/pubspec.yaml — 构建共同平台注册及归档前置检查 `✅ 已完成`
- 文件: `flutter_debug_control_plane/pubspec.yaml` + `.dev-flow/config.json` + `tools/r010/check-prerequisites.py` + `tools/r010/test_scaffolds.py` + `.dev-flow/R010/test-overrides/R010-BF017/unit-backend.sh`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: []
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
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
- 具体改动点: BF017.1 在 pubspec 声明平台与插件入口，配置非 null unit.backend；新增前置检查精确验证 R008/R009 已归档及其证据，缺失时阻断；只验证声明结构及前置检查，不要求此任务构建四平台；各平台入口由 BF018–BF020 创建。；BF017.2 创建并执行所列测试和 override。 pubspec 使用 Apple sharedDarwinSource、Windows CApi 和 Linux pluginClass 的精确注册字段（见平台 plugin 装配契约），只添加声明不依赖尚未创建的源码。
- 关键代码片段：
  ```text
  python3 tools/r010/check-prerequisites.py --require-archived R008 R009 && python3 tools/r010/test_scaffolds.py --shared
  ```
- 改动理由/上下文：为后续平台实现提供可用的前置构建和验证。

## R010-BF018：flutter_debug_control_plane/darwin/flutter_debug_control_plane.podspec — 创建 Darwin 构建和测试骨架 `✅ 已完成`
- 文件: `flutter_debug_control_plane/darwin/flutter_debug_control_plane.podspec` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/project.pbxproj` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/xcshareddata/xcschemes/HubTransportTests.xcscheme` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/xcshareddata/xcschemes/HubRegistryTests.xcscheme` + `flutter_debug_control_plane/darwin/Tests/SmokeTests.swift` + `flutter_debug_control_plane/darwin/Classes/HubTransport.swift` + `flutter_debug_control_plane/darwin/Classes/HubRegistry.swift` + `flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj/project.pbxproj` + `flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj/xcshareddata/xcschemes/HubPluginTests.xcscheme` + `flutter_debug_control_plane/ios/Tests/SmokeTests.swift` + `flutter_debug_control_plane/darwin/Classes/DebugControlPlaneFlutterPlugin.swift` + `flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj/project.pbxproj` + `flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj/xcshareddata/xcschemes/HubPluginTests.xcscheme` + `flutter_debug_control_plane/macos/Tests/SmokeTests.swift` + `tools/r010/setup-darwin-tests.sh` + `.dev-flow/R010/test-overrides/R010-BF018/unit-backend.sh`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF017"]
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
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
- 具体改动点: BF018.1 配置 iOS 13/macOS 10.15、共享 Swift 编译入口及 XCTest targets；空骨架独立构建运行 smoke，测试目标和 scheme 不依赖后续业务实现。；BF018.2 创建并执行所列测试和 override。 在 darwin/flutter_debug_control_plane.podspec 定义包名、共享 `Classes/**/*`、各平台依赖与部署目标；创建共享 Swift 插件入口骨架，两个平台编译各自分支。
- 关键代码片段：
  ```text
  bash tools/r010/setup-darwin-tests.sh --smoke
  ```
- 改动理由/上下文：为后续平台实现提供可用的前置构建和验证。

## R010-BF019：flutter_debug_control_plane/windows/CMakeLists.txt — 创建 Windows 原生构建与测试骨架 `⛔ 待 Windows 实机`
- 文件: `flutter_debug_control_plane/windows/CMakeLists.txt` + `flutter_debug_control_plane/windows/test/CMakeLists.txt` + `flutter_debug_control_plane/windows/test/smoke_test.cpp` + `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin.cpp` + `flutter_debug_control_plane/windows/hub_transport.h` + `flutter_debug_control_plane/windows/hub_transport.cpp` + `flutter_debug_control_plane/windows/hub_registry.h` + `flutter_debug_control_plane/windows/hub_registry.cpp` + `tools/r010/setup-windows-tests.sh` + `.dev-flow/R010/test-overrides/R010-BF019/unit-backend.sh` + `flutter_debug_control_plane/windows/include/flutter_debug_control_plane/debug_control_plane_flutter_plugin_c_api.h` + `flutter_debug_control_plane/windows/debug_control_plane_flutter_plugin_c_api.cpp`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF017"]
- priority: 0
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: blocked
- resume_hint: 用户安排其他平台优先；换到 Windows 后从原生 CTest 恢复，已实现文件和证据见 R010-BF019.md。
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["配置 Winhttp.lib 与 CTest targets、Flutter 插件入口及空 smoke 测试；固定 Ninja 单配置、CMAKE_BUILD_TYPE=Debug 和 build/r010-ninja-debug 目录，检查 CMake/Ninja/编译器可用；既有缓存生成器不同则明确失败，不清理用户目录。运行时机位于具体实现之前。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "bash tools/r010/setup-windows-tests.sh --smoke"
    scenarios: ["配置 Winhttp.lib 与 CTest targets、Flutter 插件入口及空 smoke 测试；固定 Ninja 单配置、CMAKE_BUILD_TYPE=Debug 和 build/r010-ninja-debug 目录，检查 CMake/Ninja/编译器可用；既有缓存生成器不同则明确失败，不清理用户目录。运行时机位于具体实现之前。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF019/unit-backend.sh` 运行 `bash tools/r010/setup-windows-tests.sh --smoke`，环境不具备必须失败而非跳过。
- 具体改动点: BF019.1 配置 Winhttp.lib 与 CTest targets、Flutter 插件入口及空 smoke 测试；固定 Ninja 单配置、CMAKE_BUILD_TYPE=Debug 和 build/r010-ninja-debug 目录，检查 CMake/Ninja/编译器可用；既有缓存生成器不同则明确失败，不清理用户目录。运行时机位于具体实现之前。；BF019.2 创建并执行所列测试和 override。 骨架包含公开 C API header、导出函数及 CMake 接线；允许后续 BF008 修改同一文件，真实生成注册器在 host 验证。
- 关键代码片段：
  ```text
  bash tools/r010/setup-windows-tests.sh --smoke
  ```
- 改动理由/上下文：为后续平台实现提供可用的前置构建和验证。

## R010-BF020：flutter_debug_control_plane/linux/CMakeLists.txt — 创建 Linux 原生构建与测试骨架 `⛔ 待 Linux 环境`
- 文件: `flutter_debug_control_plane/linux/CMakeLists.txt` + `flutter_debug_control_plane/linux/test/CMakeLists.txt` + `flutter_debug_control_plane/linux/test/smoke_test.cc` + `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin.cc` + `flutter_debug_control_plane/linux/hub_transport.h` + `flutter_debug_control_plane/linux/hub_transport.cc` + `flutter_debug_control_plane/linux/hub_registry.h` + `flutter_debug_control_plane/linux/hub_registry.cc` + `tools/r010/setup-linux-tests.sh` + `.dev-flow/R010/test-overrides/R010-BF020/unit-backend.sh` + `flutter_debug_control_plane/linux/include/flutter_debug_control_plane/debug_control_plane_flutter_plugin.h` + `flutter_debug_control_plane/linux/debug_control_plane_flutter_plugin_private.h`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF017"]
- priority: 0
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: blocked
- resume_hint: 用户指定 Linux 与 Windows 一同后置；已完成合同协商，恢复时从实现开始。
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
- 具体改动点: BF020.1 配置 pkg-config、libsoup-3.0、CTest targets 及插件入口；缺依赖明确失败，空 smoke 不依赖后续实现。；BF020.2 创建并执行所列测试和 override。 骨架包含公开 registrar header、private header、导出函数及 CMake include 配置，后续 BF011 实现。
- 关键代码片段：
  ```text
  bash tools/r010/setup-linux-tests.sh --smoke
  ```
- 改动理由/上下文：为后续平台实现提供可用的前置构建和验证。

## R010-BF021：tools/r010/native_platform_harness.py — 构建真实中心与双会话验收协调器 `✅ 已完成`
- 文件: `tools/r010/native_platform_harness.py` + `tools/r010/native_platform_harness_test.py` + `flutter_debug_control_plane/integration_test/support/hub_fixture.dart` + `.dev-flow/R010/test-overrides/R010-BF021/unit-backend.sh`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF017"]
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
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

## R010-BF022：flutter_debug_control_plane/windows/test/shared_engine_host.cpp — 补齐 Windows、Linux 双 engine 宿主骨架并核对四端协议 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/test/shared_engine_host.cpp` + `flutter_debug_control_plane/linux/test/shared_engine_host.cc` + `tools/r010/shared_engine_harness_test.py` + `.dev-flow/R010/test-overrides/R010-BF022/unit-backend.sh`
- 改动类型: 新建
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF019", "R010-BF020", "R010-BF036", "R010-BF037"]
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "FF401"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["按 BF036 的共用命令协议创建 Windows 和 Linux 宿主骨架，消费 BF036/BF037 的 Apple 成果，验证四端命令及回复一致；无需提前运行真实插件或 handler。BF014 在平台实现完成后装配真实双 engine、故障注入和确认屏障，未知结果不伪称释放。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "python3 -m unittest tools.r010.shared_engine_harness_test"
    scenarios: ["按 BF036 的共用命令协议创建 Windows 和 Linux 宿主骨架，消费 BF036/BF037 的 Apple 成果，验证四端命令及回复一致；无需提前运行真实插件或 handler。BF014 在平台实现完成后装配真实双 engine、故障注入和确认屏障，未知结果不伪称释放。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF022/unit-backend.sh` 运行 `python3 -m unittest tools.r010.shared_engine_harness_test`，环境不具备必须失败而非跳过。
- 具体改动点: BF022.1 按 BF036 的共用命令协议创建 Windows 和 Linux 宿主骨架，消费 BF036/BF037 的 Apple 成果，验证四端命令及回复一致；无需提前运行真实插件或 handler。BF014 在平台实现完成后装配真实双 engine、故障注入和确认屏障，未知结果不伪称释放。；BF022.2 创建并执行所列测试和 override。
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
- acceptance_criteria: ["在 macOS/Darwin 宿主对 iOS Simulator 或真实 iOS 设备目标校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。", "真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/platform_run.py --platform ios --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/ios"
    scenarios: ["在 macOS/Darwin 宿主对 iOS Simulator 或真实 iOS 设备目标校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。", "真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF025/integration-backend.sh` 执行 `python3 tools/r010/platform_run.py --platform ios --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/ios`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF025.1 在 macOS/Darwin 宿主对 iOS Simulator 或真实 iOS 设备目标校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。；BF025.2 运行对应入口，保存真实日志并按上述契约验证。 host_os=macOS/Darwin，target_platform=iOS，target_runtime=iOS Simulator 或真实 iOS；分别记录 Xcode/iOS SDK、runtime、设备 ID 和签名/模拟器模式，不要求 host OS 为 iOS。 真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。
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
- acceptance_criteria: ["在对应 macos 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。", "真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/platform_run.py --platform macos --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/macos"
    scenarios: ["在对应 macos 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。", "真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF026/integration-backend.sh` 执行 `python3 tools/r010/platform_run.py --platform macos --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/macos`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF026.1 在对应 macos 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。；BF026.2 运行对应入口，保存真实日志并按上述契约验证。 host_os=macOS/Darwin，target_platform=macOS；记录 target 构建及运行方式。 真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。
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
- acceptance_criteria: ["在对应 windows 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。", "真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/platform_run.py --platform windows --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/windows"
    scenarios: ["在对应 windows 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。", "真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF027/integration-backend.sh` 执行 `python3 tools/r010/platform_run.py --platform windows --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/windows`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF027.1 在对应 windows 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。；BF027.2 运行对应入口，保存真实日志并按上述契约验证。 host_os=Windows，target_platform=Windows；核对 Flutter 生成的 C API 注册器、C API 链接及实际 channel。 真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。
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
- acceptance_criteria: ["在对应 linux 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。", "真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/platform_run.py --platform linux --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/linux"
    scenarios: ["在对应 linux 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。", "真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF028/integration-backend.sh` 执行 `python3 tools/r010/platform_run.py --platform linux --candidate .dev-flow/R010/platform-results/candidate.json --out .dev-flow/R010/platform-results/linux`；缺少对应系统、版本、真实宿主或证据时失败。
- 具体改动点: BF028.1 在对应 linux 系统校验同一 candidate；实际构建原生 plugin、启动真实中心与两个 MCP session、运行真实 engine 页面动态和双 engine 隔离、故障/混版测试；记录固定日志及带摘要的 receipt；目标系统、设备或依赖缺失时失败。；BF028.2 运行对应入口，保存真实日志并按上述契约验证。 host_os=Linux，target_platform=Linux；核对 Flutter 生成的 GObject 插件注册器、公开 include 及实际 channel。 真实宿主运行态必须分别验证：该平台原生 v2 App 对真实 v1 Hub 明确识别版本不兼容并停止自动重连；已归档的真实 v1 App 对 v2 Hub 明确拒绝、不注册；v2 App 与 v2 Hub 正常握手并互通；非法 JSON、字段错误、越界、超长和未知类型导致对应真实连接关闭；使用真实对端并记录断开、拒绝与停止重连证据，不能仅靠 codec 或伪造 socket。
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
- 具体改动点: BF029.1 读取固定 candidate 和四组固定 receipt/log，独立复核源码投影及完整 baseline、平台/环境、非零真实测试、所有场景与日志摘要，生成汇总；任何缺失、旧版本、混用或 skip 一律失败。；BF029.2 运行对应入口，保存真实日志并按上述契约验证。 逐平台验证 host_os/target_platform 组合：Darwin→iOS、Darwin→macOS、Windows→Windows、Linux→Linux，并校验 iOS SDK、target_runtime、设备/模拟器身份与真实执行证据。
- 关键代码片段：
  ```text
  python3 tools/r010/verify_receipts.py --candidate .dev-flow/R010/platform-results/candidate.json --root .dev-flow/R010/platform-results --output .dev-flow/R010/platform-results/aggregate.json
  ```
- 改动理由/上下文：验证四平台同版本验收证据；不以任何模拟结果代替真实平台验收。

## R010-BF030：flutter_debug_control_plane/darwin/Classes/HubProtocol.swift — Darwin 原生 v2 codec 与版本错误 `✅ 已完成`
- 文件: `flutter_debug_control_plane/darwin/Classes/HubProtocol.swift` + `flutter_debug_control_plane/darwin/Tests/HubProtocolTests.swift` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/project.pbxproj` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/xcshareddata/xcschemes/HubProtocolTests.xcscheme` + `.dev-flow/R010/test-overrides/R010-BF030/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF018"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "BF407"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["实现 R009 已交付的 hubProtocol=2 原生编解码：hello/welcome、request/response、snapshot/snapshotResult、subscribe/subscribed/event/unsubscribe/subscriptionEnd、capabilitiesChanged；严格解析 JSON 对象、字段集合/类型、字符串、整数安全范围、帧长度、instance/generation 和未知类型，返回可区分的格式错误或协议版本不兼容错误。消费 R008/R009 已归档的 PROTOCOL.md、fixtures/hub-v1 与 fixtures/hub-v2，构造缺失帧的正反例并检查序列化/反序列化和版本错误；本任务不建立 socket、不依赖 transport 或 plugin。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "xcodebuild test -project flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj -scheme HubProtocolTests"
    scenarios: ["v2 合法帧往返", "缺字段、多字段、错误类型、越界、超长及未知类型返回解析错误", "v1 帧返回可识别版本不兼容错误", "共享 fixtures 及缺失帧补充测试"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF030/unit-backend.sh` 执行 `xcodebuild test -project flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj -scheme HubProtocolTests`；缺对应 SDK/OS 或测试集合为空时失败。
- 具体改动点: BF030.1 实现 R009 已交付的 hubProtocol=2 原生编解码：hello/welcome、request/response、snapshot/snapshotResult、subscribe/subscribed/event/unsubscribe/subscriptionEnd、capabilitiesChanged；严格解析 JSON 对象、字段集合/类型、字符串、整数安全范围、帧长度、instance/generation 和未知类型，返回可区分的格式错误或协议版本不兼容错误。消费 R008/R009 已归档的 PROTOCOL.md、fixtures/hub-v1 与 fixtures/hub-v2，构造缺失帧的正反例并检查序列化/反序列化和版本错误；本任务不建立 socket、不依赖 transport 或 plugin。；BF030.2 更新测试 target，运行 fixture 与错误码测试；连接关闭和混版运行态由 BF025–BF028 验收。
- 关键代码片段：
  ```text
  xcodebuild test -project flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj -scheme HubProtocolTests
  ```
- 改动理由/上下文：Darwin 原生 v2 codec 与版本错误；无鉴权，不得以旧版 Dart socket 替代原生实现。

## R010-BF031：flutter_debug_control_plane/darwin/Classes/HubDispatcher.swift — Darwin 原生 dispatch、订阅及变化 outbox `✅ 已完成`
- 文件: `flutter_debug_control_plane/darwin/Classes/HubDispatcher.swift` + `flutter_debug_control_plane/darwin/Tests/HubDispatcherTests.swift` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/project.pbxproj` + `flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj/xcshareddata/xcschemes/HubDispatcherTests.xcscheme` + `.dev-flow/R010/test-overrides/R010-BF031/unit-backend.sh` + `flutter_debug_control_plane/darwin/Classes/HubTransport.swift`
- 改动类型: 新建与修改
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF002", "R010-BF003", "R010-BF030"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF403", "BF406", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["实现经原生 registry 的 request/response 和原子 snapshot 分发、页面 selector/租约与结果未知不重放；subscribe 先注册再确认，事件过滤与有界队列，unsubscribe、断线和停止释放消费者；capabilitiesChanged outbox 与当前 socket/generation 绑定，只在写入成功确认水位，失败关闭并重连。测试覆盖重复/乱序、跨 instance/generation、非法帧/队列溢出、迟到结果、在途调用关闭、注册/快照/写入/确认四个并发 barrier 和真实中心互通。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "xcodebuild test -project flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj -scheme HubDispatcherTests"
    scenarios: ["实现经原生 registry 的 request/response 和原子 snapshot 分发、页面 selector/租约与结果未知不重放；subscribe 先注册再确认，事件过滤与有界队列，unsubscribe、断线和停止释放消费者；capabilitiesChanged outbox 与当前 socket/generation 绑定，只在写入成功确认水位，失败关闭并重连。测试覆盖重复/乱序、跨 instance/generation、非法帧/队列溢出、迟到结果、在途调用关闭、注册/快照/写入/确认四个并发 barrier 和真实中心互通。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF031/unit-backend.sh` 执行 `xcodebuild test -project flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj -scheme HubDispatcherTests`；缺对应 SDK/OS 或测试集合为空时失败。
- 具体改动点: BF031.1 实现经原生 registry 的 request/response 和原子 snapshot 分发、页面 selector/租约与结果未知不重放；subscribe 先注册再确认，事件过滤与有界队列，unsubscribe、断线和停止释放消费者；capabilitiesChanged outbox 与当前 socket/generation 绑定，只在写入成功确认水位，失败关闭并重连。测试覆盖重复/乱序、跨 instance/generation、非法帧/队列溢出、迟到结果、在途调用关闭、注册/快照/写入/确认四个并发 barrier 和真实中心互通。；BF031.2 更新列出的 native target 工程文件、覆盖合法/非法 fixtures 与真实 socket；本机依赖缺失不可标记通过。
  - BF031.3 在现有 HubTransport 交付当前连接的建立、失效和实际写入完成通知。保留现有调用入口与重连所有权；通知携带原连接身份，分发器在锁外消费。写入入队后挂起底层完成回调，断言水位不动；分别释放成功、错误以及换代后的迟到回调，验证确认、清理和重连。用真实中心连接贯通该接口。
- 关键代码片段：
  ```text
  xcodebuild test -project flutter_debug_control_plane/darwin/Tests/HubTests.xcodeproj -scheme HubDispatcherTests
  ```
- 改动理由/上下文：Darwin 原生 dispatch、订阅及变化 outbox；无鉴权，不得以旧版 Dart socket 替代原生实现。

## R010-BF032：flutter_debug_control_plane/windows/hub_protocol.cpp — Windows 原生 v2 codec 与版本错误 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/hub_protocol.cpp` + `flutter_debug_control_plane/windows/hub_protocol.h` + `flutter_debug_control_plane/windows/test/hub_protocol_test.cpp` + `flutter_debug_control_plane/windows/test/CMakeLists.txt` + `.dev-flow/R010/test-overrides/R010-BF032/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF019"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "BF407"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["实现 R009 已交付的 hubProtocol=2 原生编解码：hello/welcome、request/response、snapshot/snapshotResult、subscribe/subscribed/event/unsubscribe/subscriptionEnd、capabilitiesChanged；严格解析 JSON 对象、字段集合/类型、字符串、整数安全范围、帧长度、instance/generation 和未知类型，返回可区分的格式错误或协议版本不兼容错误。消费 R008/R009 已归档的 PROTOCOL.md、fixtures/hub-v1 与 fixtures/hub-v2，构造缺失帧的正反例并检查序列化/反序列化和版本错误；本任务不建立 socket、不依赖 transport 或 plugin。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_protocol --output-on-failure"
    scenarios: ["v2 合法帧往返", "缺字段、多字段、错误类型、越界、超长及未知类型返回解析错误", "v1 帧返回可识别版本不兼容错误", "共享 fixtures 及缺失帧补充测试"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF032/unit-backend.sh` 执行 `cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_protocol --output-on-failure`；缺对应 SDK/OS 或测试集合为空时失败。
- 具体改动点: BF032.1 实现 R009 已交付的 hubProtocol=2 原生编解码：hello/welcome、request/response、snapshot/snapshotResult、subscribe/subscribed/event/unsubscribe/subscriptionEnd、capabilitiesChanged；严格解析 JSON 对象、字段集合/类型、字符串、整数安全范围、帧长度、instance/generation 和未知类型，返回可区分的格式错误或协议版本不兼容错误。消费 R008/R009 已归档的 PROTOCOL.md、fixtures/hub-v1 与 fixtures/hub-v2，构造缺失帧的正反例并检查序列化/反序列化和版本错误；本任务不建立 socket、不依赖 transport 或 plugin。；BF032.2 更新测试 target，运行 fixture 与错误码测试；连接关闭和混版运行态由 BF025–BF028 验收。
- 关键代码片段：
  ```text
  cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_protocol --output-on-failure
  ```
- 改动理由/上下文：Windows 原生 v2 codec 与版本错误；无鉴权，不得以旧版 Dart socket 替代原生实现。

## R010-BF033：flutter_debug_control_plane/windows/hub_dispatcher.cpp — Windows 原生 dispatch、订阅及变化 outbox `⬜ 待处理`
- 文件: `flutter_debug_control_plane/windows/hub_dispatcher.cpp` + `flutter_debug_control_plane/windows/hub_dispatcher.h` + `flutter_debug_control_plane/windows/test/hub_dispatcher_test.cpp` + `flutter_debug_control_plane/windows/test/CMakeLists.txt` + `.dev-flow/R010/test-overrides/R010-BF033/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF006", "R010-BF007", "R010-BF032"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF403", "BF406", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["实现经原生 registry 的 request/response 和原子 snapshot 分发、页面 selector/租约与结果未知不重放；subscribe 先注册再确认，事件过滤与有界队列，unsubscribe、断线和停止释放消费者；capabilitiesChanged outbox 与当前 socket/generation 绑定，只在写入成功确认水位，失败关闭并重连。测试覆盖重复/乱序、跨 instance/generation、非法帧/队列溢出、迟到结果、在途调用关闭、注册/快照/写入/确认四个并发 barrier 和真实中心互通。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_dispatcher --output-on-failure"
    scenarios: ["实现经原生 registry 的 request/response 和原子 snapshot 分发、页面 selector/租约与结果未知不重放；subscribe 先注册再确认，事件过滤与有界队列，unsubscribe、断线和停止释放消费者；capabilitiesChanged outbox 与当前 socket/generation 绑定，只在写入成功确认水位，失败关闭并重连。测试覆盖重复/乱序、跨 instance/generation、非法帧/队列溢出、迟到结果、在途调用关闭、注册/快照/写入/确认四个并发 barrier 和真实中心互通。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF033/unit-backend.sh` 执行 `cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_dispatcher --output-on-failure`；缺对应 SDK/OS 或测试集合为空时失败。
- 具体改动点: BF033.1 实现经原生 registry 的 request/response 和原子 snapshot 分发、页面 selector/租约与结果未知不重放；subscribe 先注册再确认，事件过滤与有界队列，unsubscribe、断线和停止释放消费者；capabilitiesChanged outbox 与当前 socket/generation 绑定，只在写入成功确认水位，失败关闭并重连。测试覆盖重复/乱序、跨 instance/generation、非法帧/队列溢出、迟到结果、在途调用关闭、注册/快照/写入/确认四个并发 barrier 和真实中心互通。；BF033.2 更新列出的 native target 工程文件、覆盖合法/非法 fixtures 与真实 socket；本机依赖缺失不可标记通过。
- 关键代码片段：
  ```text
  cmake -S flutter_debug_control_plane/windows -B flutter_debug_control_plane/windows/build/r010-ninja-debug -G Ninja -DCMAKE_BUILD_TYPE=Debug -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/windows/build/r010-ninja-debug && ctest --test-dir flutter_debug_control_plane/windows/build/r010-ninja-debug --no-tests=error -R hub_dispatcher --output-on-failure
  ```
- 改动理由/上下文：Windows 原生 dispatch、订阅及变化 outbox；无鉴权，不得以旧版 Dart socket 替代原生实现。

## R010-BF034：flutter_debug_control_plane/linux/hub_protocol.cc — Linux 原生 v2 codec 与版本错误 `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/hub_protocol.cc` + `flutter_debug_control_plane/linux/hub_protocol.h` + `flutter_debug_control_plane/linux/test/hub_protocol_test.cc` + `flutter_debug_control_plane/linux/test/CMakeLists.txt` + `.dev-flow/R010/test-overrides/R010-BF034/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF020"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF404", "BF405", "BF406", "BF407"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["实现 R009 已交付的 hubProtocol=2 原生编解码：hello/welcome、request/response、snapshot/snapshotResult、subscribe/subscribed/event/unsubscribe/subscriptionEnd、capabilitiesChanged；严格解析 JSON 对象、字段集合/类型、字符串、整数安全范围、帧长度、instance/generation 和未知类型，返回可区分的格式错误或协议版本不兼容错误。消费 R008/R009 已归档的 PROTOCOL.md、fixtures/hub-v1 与 fixtures/hub-v2，构造缺失帧的正反例并检查序列化/反序列化和版本错误；本任务不建立 socket、不依赖 transport 或 plugin。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_protocol --output-on-failure"
    scenarios: ["v2 合法帧往返", "缺字段、多字段、错误类型、越界、超长及未知类型返回解析错误", "v1 帧返回可识别版本不兼容错误", "共享 fixtures 及缺失帧补充测试"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF034/unit-backend.sh` 执行 `cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_protocol --output-on-failure`；缺对应 SDK/OS 或测试集合为空时失败。
- 具体改动点: BF034.1 实现 R009 已交付的 hubProtocol=2 原生编解码：hello/welcome、request/response、snapshot/snapshotResult、subscribe/subscribed/event/unsubscribe/subscriptionEnd、capabilitiesChanged；严格解析 JSON 对象、字段集合/类型、字符串、整数安全范围、帧长度、instance/generation 和未知类型，返回可区分的格式错误或协议版本不兼容错误。消费 R008/R009 已归档的 PROTOCOL.md、fixtures/hub-v1 与 fixtures/hub-v2，构造缺失帧的正反例并检查序列化/反序列化和版本错误；本任务不建立 socket、不依赖 transport 或 plugin。；BF034.2 更新测试 target，运行 fixture 与错误码测试；连接关闭和混版运行态由 BF025–BF028 验收。
- 关键代码片段：
  ```text
  cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_protocol --output-on-failure
  ```
- 改动理由/上下文：Linux 原生 v2 codec 与版本错误；无鉴权，不得以旧版 Dart socket 替代原生实现。

## R010-BF035：flutter_debug_control_plane/linux/hub_dispatcher.cc — Linux 原生 dispatch、订阅及变化 outbox `⬜ 待处理`
- 文件: `flutter_debug_control_plane/linux/hub_dispatcher.cc` + `flutter_debug_control_plane/linux/hub_dispatcher.h` + `flutter_debug_control_plane/linux/test/hub_dispatcher_test.cc` + `flutter_debug_control_plane/linux/test/CMakeLists.txt` + `.dev-flow/R010/test-overrides/R010-BF035/unit-backend.sh`
- 改动类型: 新建
- domain: backend
- task_layer: foundation
- depends_on: ["R010-BF009", "R010-BF010", "R010-BF034"]
- priority: 3
- risk_tags: ["network", "cross_stack"]
- smoke_required: true
- mode: negotiated
- status: pending
- sourceCapabilities: ["BF403", "BF406", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["实现经原生 registry 的 request/response 和原子 snapshot 分发、页面 selector/租约与结果未知不重放；subscribe 先注册再确认，事件过滤与有界队列，unsubscribe、断线和停止释放消费者；capabilitiesChanged outbox 与当前 socket/generation 绑定，只在写入成功确认水位，失败关闭并重连。测试覆盖重复/乱序、跨 instance/generation、非法帧/队列溢出、迟到结果、在途调用关闭、注册/快照/写入/确认四个并发 barrier 和真实中心互通。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_dispatcher --output-on-failure"
    scenarios: ["实现经原生 registry 的 request/response 和原子 snapshot 分发、页面 selector/租约与结果未知不重放；subscribe 先注册再确认，事件过滤与有界队列，unsubscribe、断线和停止释放消费者；capabilitiesChanged outbox 与当前 socket/generation 绑定，只在写入成功确认水位，失败关闭并重连。测试覆盖重复/乱序、跨 instance/generation、非法帧/队列溢出、迟到结果、在途调用关闭、注册/快照/写入/确认四个并发 barrier 和真实中心互通。"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `.dev-flow/R010/test-overrides/R010-BF035/unit-backend.sh` 执行 `cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_dispatcher --output-on-failure`；缺对应 SDK/OS 或测试集合为空时失败。
- 具体改动点: BF035.1 实现经原生 registry 的 request/response 和原子 snapshot 分发、页面 selector/租约与结果未知不重放；subscribe 先注册再确认，事件过滤与有界队列，unsubscribe、断线和停止释放消费者；capabilitiesChanged outbox 与当前 socket/generation 绑定，只在写入成功确认水位，失败关闭并重连。测试覆盖重复/乱序、跨 instance/generation、非法帧/队列溢出、迟到结果、在途调用关闭、注册/快照/写入/确认四个并发 barrier 和真实中心互通。；BF035.2 更新列出的 native target 工程文件、覆盖合法/非法 fixtures 与真实 socket；本机依赖缺失不可标记通过。
- 关键代码片段：
  ```text
  cmake -S flutter_debug_control_plane/linux -B flutter_debug_control_plane/linux/build -DBUILD_TESTING=ON && cmake --build flutter_debug_control_plane/linux/build && ctest --test-dir flutter_debug_control_plane/linux/build --no-tests=error -R hub_dispatcher --output-on-failure
  ```
- 改动理由/上下文：Linux 原生 dispatch、订阅及变化 outbox；无鉴权，不得以旧版 Dart socket 替代原生实现。

## R010-BF036：flutter_debug_control_plane/ios/Tests/SharedEngineHost.swift — iOS 双 engine 测试宿主与命令验证 `✅ 已完成`
- 文件: `flutter_debug_control_plane/integration_test/support/shared_engine_fixture.dart` + `flutter_debug_control_plane/ios/Tests/SharedEngineHost.swift` + `flutter_debug_control_plane/ios/Tests/SharedEngineHostTests.swift` + `flutter_debug_control_plane/ios/Tests/HubPluginTests.xcodeproj/project.pbxproj` + `.dev-flow/R010/test-overrides/R010-BF036/unit-backend.sh`
- 改动类型: 新建 / 修改（已有 XCTest 工程）
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF004", "R010-BF021"]
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF401", "FF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["定义可复用的 Dart 双 engine 宿主命令与回复类型，覆盖按 A/B 标识寻址、创建、分离、确认终止和错误回复。在 iOS 实现测试宿主命令入口，可注入创建、分离和终止确认操作；两实例状态隔离，重复创建、未知标识和错序确认有可观察结果。分离 A 后 B 仍可操作，确认必须对应已分离的原 attachment，旧确认不得作用于同名新实例。", "真实平台 SDK 编译宿主源码。通过注入替身验证命令和生命周期；BF014 接入真实 engine，BF025/BF026 在冻结基线上验证真实链路。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "bash .dev-flow/R010/test-overrides/R010-BF036/unit-backend.sh"
    scenarios: ["A、B 创建和单独分离", "过期或未知身份、重复创建、错序命令", "分离后保留原实例至匹配确认", "Dart 和 Swift 命令/回复往返"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `bash .dev-flow/R010/test-overrides/R010-BF036/unit-backend.sh` 驱动实际 Dart 编解码与 iOS Simulator XCTest，检查本次 xcresult 中指定用例均已执行、失败和跳过均为零；缺目标 SDK 或模拟器时失败。override 可在临时目录准备输入，使两侧处理同一组消息。
- 具体改动点: 定义可复用的 Dart 双 engine 宿主命令与回复类型，覆盖按 A/B 标识寻址、创建、分离、确认终止和错误回复。在 iOS 实现测试宿主命令入口，可注入创建、分离和终止确认操作；两实例状态隔离，重复创建、未知标识和错序确认有可观察结果。分离 A 后 B 仍可操作，确认必须对应已分离的原 attachment，旧确认不得作用于同名新实例。 将宿主与专用用例加入已有 HubPluginTests target，保留既有测试。该宿主只进入测试工程。
- 关键代码片段：
  ```text
  create(A) → detach(A, attachment) → confirmTerminated(A, attachment)
  ```
- 改动理由/上下文：从 BF022 提前交付 iOS 宿主骨架。BF022 仍负责四端一致性，BF024–BF029 的候选冻结与联合验收沿用原计划。

## R010-BF037：flutter_debug_control_plane/macos/Tests/SharedEngineHost.swift — macOS 双 engine 测试宿主与命令验证 `✅ 已完成`
- 文件: `flutter_debug_control_plane/macos/Tests/SharedEngineHost.swift` + `flutter_debug_control_plane/macos/Tests/SharedEngineHostTests.swift` + `flutter_debug_control_plane/macos/Tests/HubPluginTests.xcodeproj/project.pbxproj` + `.dev-flow/R010/test-overrides/R010-BF037/unit-backend.sh`
- 改动类型: 新建 / 修改（已有 XCTest 工程）
- domain: infra
- task_layer: foundation
- depends_on: ["R010-BF005", "R010-BF036"]
- priority: 4
- risk_tags: ["cross_stack"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF401", "FF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["消费 BF036 的 Dart 命令与回复类型，验证同一组正反例。在 macOS 实现测试宿主命令入口，可注入创建、分离和终止确认操作；两实例状态隔离，重复创建、未知标识和错序确认有可观察结果。分离 A 后 B 仍可操作，确认必须对应已分离的原 attachment，旧确认不得作用于同名新实例。", "真实平台 SDK 编译宿主源码。通过注入替身验证命令和生命周期；BF014 接入真实 engine，BF025/BF026 在冻结基线上验证真实链路。"]
- test_tasks:
  - type: unit
    layer: unit
    domain: backend
    description: "bash .dev-flow/R010/test-overrides/R010-BF037/unit-backend.sh"
    scenarios: ["A、B 创建和单独分离", "过期或未知身份、重复创建、错序命令", "分离后保留原实例至匹配确认", "Dart 和 Swift 命令/回复往返"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `bash .dev-flow/R010/test-overrides/R010-BF037/unit-backend.sh` 驱动实际 Dart 编解码与 macOS XCTest，检查本次 xcresult 中指定用例均已执行、失败和跳过均为零；缺 macOS SDK 或无法在 macOS 宿主执行时失败。override 可在临时目录准备输入，使两侧处理同一组消息。
- 具体改动点: 消费 BF036 的 Dart 命令与回复类型，验证同一组正反例。在 macOS 实现测试宿主命令入口，可注入创建、分离和终止确认操作；两实例状态隔离，重复创建、未知标识和错序确认有可观察结果。分离 A 后 B 仍可操作，确认必须对应已分离的原 attachment，旧确认不得作用于同名新实例。 将宿主与专用用例加入已有 HubPluginTests target，保留既有测试。该宿主只进入测试工程。
- 关键代码片段：
  ```text
  create(A) → detach(A, attachment) → confirmTerminated(A, attachment)
  ```
- 改动理由/上下文：从 BF022 提前交付 macOS 宿主骨架。BF022 仍负责四端一致性，BF024–BF029 的候选冻结与联合验收沿用原计划。

## R010-BF038：tools/r010/apple_host_run.py — macOS 生成宿主与真实中心、双会话联调 `✅ 已完成`
- 文件: `tools/r010/apple_host_run.py` + `tools/r010/native_platform_harness.py` + `tools/r010/host/pubspec.yaml` + `tools/r010/host/lib/main.dart` + `tools/r010/host/integration_test/native_platform_hub_test.dart` + `.dev-flow/R010/test-overrides/R010-BF038/integration-backend.sh`
- 改动类型: 新建 / 修改
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF005", "R010-BF021"]
- priority: 3
- risk_tags: ["cross_stack", "network"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF401", "BF402", "BF403", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["在隔离临时目录由本机 Flutter SDK 生成宿主、解析到当前仓库插件并编译生成注册器。记录 SDK、host/target、目标标识、输入摘要、进程退出码、命名场景和实际观察值；仅清理本次创建的资源。", "启动动态端口的本机真实中心和两个独立 MCP 会话，用真实 Flutter 页面登记测试能力；两个会话分别选择同一 instance，验证可发现、调用结果、页面退出后的通知及主动重查。按请求和会话身份比对结果，并验证释放。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/apple_host_run.py --platform macos --scenario page"
    scenarios: ["真实生成注册器和插件解析", "两个 MCP 会话发现与调用", "注销通知与主动重查", "超时及异常回收"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `bash .dev-flow/R010/test-overrides/R010-BF038/integration-backend.sh` 执行 `python3 tools/r010/apple_host_run.py --platform macos --scenario page`。缺目标、零实际场景、超时、跳过或断言失败均非零退出。
- 具体改动点: 在 BF021 的协调器上接入本地中心及会话；将测试页面和命名场景入口保存在可复制的 host 模板。对 macOS debug 宿主在临时工程配置必需的网络客户端 entitlement。运行器留存实际构建和场景输出。
- 关键代码片段：
  ```sh
  python3 tools/r010/apple_host_run.py --platform macos --scenario page
  ```
- 改动理由/上下文：提前交付可由 Apple 宿主独立验证的装配与驱动，供 BF012–BF014 复用。最终四平台收据仍使用 BF024 冻结版本。

## R010-BF039：tools/r010/host/macos/SharedEngineRunner.swift — macOS 真实双 FlutterEngine 生命周期联调 `✅ 已完成`
- 文件: `tools/r010/host/macos/SharedEngineRunner.swift` + `tools/r010/apple_host_run.py` + `tools/r010/host/lib/main.dart` + `tools/r010/host/integration_test/shared_engine_hub_test.dart` + `.dev-flow/R010/test-overrides/R010-BF039/integration-backend.sh`
- 改动类型: 新建 / 修改
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF038", "R010-BF037"]
- priority: 3
- risk_tags: ["cross_stack", "network"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF403", "BF405", "BF406", "FF401", "FF402", "FF403"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["在隔离临时目录由本机 Flutter SDK 生成宿主、解析到当前仓库插件并编译生成注册器。记录 SDK、host/target、目标标识、输入摘要、进程退出码、命名场景和实际观察值；仅清理本次创建的资源。", "同一宿主进程内创建两个真实 FlutterEngine，分别运行 Dart 入口并使用各自生成注册器。同配置只建立一条原生中心连接，两个 attachment 的 epoch 不同；A 分离后旧选择器不可用，B 仍可经中心调用，B 退出后最后引用释放。通过宿主退出顺序和中心日志核对原 attachment，独立确认执行结束后才能确认终止。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/apple_host_run.py --platform macos --scenario shared-engine"
    scenarios: ["生成宿主编入真实适配器", "两个不同 epoch 与一个中心连接", "旧 selector 失效与 B 继续服务", "最后引用释放"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `bash .dev-flow/R010/test-overrides/R010-BF039/integration-backend.sh` 执行 `python3 tools/r010/apple_host_run.py --platform macos --scenario shared-engine`。缺目标、零实际场景、超时、跳过或断言失败均非零退出。
- 具体改动点: 把 BF037 宿主状态机源码及 macOS 真实操作适配器装配到临时工程；逐实例提前持有发布对象，通道关闭前调用 beginDetach，独立确认原执行环境结束后才调用对应确认。保留真实调用返回值和中心登记/断开记录。
- 关键代码片段：
  ```sh
  python3 tools/r010/apple_host_run.py --platform macos --scenario shared-engine
  ```
- 改动理由/上下文：提前交付可由 Apple 宿主独立验证的装配与驱动，供 BF012–BF014 复用。最终四平台收据仍使用 BF024 冻结版本。

## R010-BF040：tools/r010/host/ios/SharedEngineRunner.swift — iOS Simulator 真实宿主页面和双 FlutterEngine 联调 `✅ 已完成`
- 文件: `tools/r010/host/ios/SharedEngineRunner.swift` + `tools/r010/apple_host_run.py` + `tools/r010/host/lib/main.dart` + `tools/r010/host/integration_test/native_platform_hub_test.dart` + `tools/r010/host/integration_test/shared_engine_hub_test.dart` + `.dev-flow/R010/test-overrides/R010-BF040/integration-backend.sh`
- 改动类型: 新建 / 修改
- domain: integration
- task_layer: foundation
- depends_on: ["R010-BF036", "R010-BF039"]
- priority: 3
- risk_tags: ["cross_stack", "network"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF401", "BF402", "BF403", "BF405", "BF406", "FF401", "FF402", "FF403", "BF407", "BF408", "BF409"]
- sourceSlices: ["S01-native", "S02-bridge"]
- sourceDesigns: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-design.md", ".dev-flow/R010/analysis/2026-11-27--native-hub-connection-frontend.md"]
- sourceTests: [".dev-flow/R010/analysis/2026-11-27--native-hub-connection-test.md"]
- acceptance_criteria: ["在隔离临时目录由本机 Flutter SDK 生成宿主、解析到当前仓库插件并编译生成注册器。记录 SDK、host/target、目标标识、输入摘要、进程退出码、命名场景和实际观察值；仅清理本次创建的资源。", "启动动态端口的本机真实中心和两个独立 MCP 会话，用真实 Flutter 页面登记测试能力；两个会话分别选择同一 instance，验证可发现、调用结果、页面退出后的通知及主动重查。按请求和会话身份比对结果，并验证释放。", "同一宿主进程内创建两个真实 FlutterEngine，分别运行 Dart 入口并使用各自生成注册器。同配置只建立一条原生中心连接，两个 attachment 的 epoch 不同；A 分离后旧选择器不可用，B 仍可经中心调用，B 退出后最后引用释放。通过宿主退出顺序和中心日志核对原 attachment，独立确认执行结束后才能确认终止。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "python3 tools/r010/apple_host_run.py --platform ios --scenario all"
    scenarios: ["真实 iOS 模拟器目标与注册器", "同组页面及双会话场景", "同进程双 engine 分离与释放"]
- contract_refs: []
- decision_refs: ["DEC-R010-01", "DEC-R010-02", "DEC-R010-03", "DEC-R010-04"]
- blocked_files: []
- 测试入口: `bash .dev-flow/R010/test-overrides/R010-BF040/integration-backend.sh` 执行 `python3 tools/r010/apple_host_run.py --platform ios --scenario all`。缺目标、零实际场景、超时、跳过或断言失败均非零退出。
- 具体改动点: 复用两个 Dart 场景、BF036 状态机和协调器；生成并构建 iOS 宿主，在单一已选 iOS Simulator 安装运行，记录 UDID、OS、Xcode 和实际 app 构建信息；两个场景均须成功，Mac 桌面执行结果不得计入。
- 关键代码片段：
  ```sh
  python3 tools/r010/apple_host_run.py --platform ios --scenario all
  ```
- 改动理由/上下文：提前交付可由 Apple 宿主独立验证的装配与驱动，供 BF012–BF014 复用。最终四平台收据仍使用 BF024 冻结版本。
