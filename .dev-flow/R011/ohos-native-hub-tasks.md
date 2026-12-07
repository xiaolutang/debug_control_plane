---
version: "1.0"
type: tasks
topic: ohos-native-hub
requirement_cycle: R011
taskPackageVersion: "1.8"
workflow:
  evaluate_provider: direct_subagent
  mode: user-invoked
status: archived
analysisManifestPath: ".dev-flow/R011/analysis/manifest.json"
analysisManifestRevision: 4
analysisManifestDigest: "cb8701dab7a9bedff75f4a5d60cdcbe58b756b0136a64edae0bf8dce2229c219"
queueDependsOn: ["R008", "R009"]
analysisIntegrationPath: ".dev-flow/R011/analysis/integration.md"
bootstrapLegacy: false
analysisSourceMdPaths: [".dev-flow/R011/analysis/manifest.json", ".dev-flow/R011/analysis/S01-native.md", ".dev-flow/R011/analysis/S02-host.md", ".dev-flow/R011/analysis/integration.md"]
designMdPaths: [".dev-flow/R011/analysis/ohos-native-hub-design.md"]
testMdPaths: [".dev-flow/R011/analysis/ohos-native-hub-test.md"]
contextMdPaths: [".dev-flow/architecture.md", ".dev-flow/R011/analysis/manifest.json", ".dev-flow/R011/analysis/S01-native.md", ".dev-flow/R011/analysis/S02-host.md", ".dev-flow/R011/analysis/integration.md", ".dev-flow/R011/analysis/ohos-native-hub-design.md", ".dev-flow/R011/analysis/ohos-native-hub-test.md"]
---
# R011 鸿蒙 Flutter 原生中心连接

## journey_acceptance
Mac 使用指定 FVM 构建独立鸿蒙宿主，HDC 在选定目标启动。插件显式连接真实中心，两个 MCP 会话分别完成发现、页面并发回显与退出后撤销；同进程引擎独立释放。正式设备结果由 BF003 汇集。台账区分测试环境、回归代码与真实目标结果。

## R011-BF001：flutter_debug_control_plane/pubspec.yaml — 原生插件装配与中心连接 `✅ 已完成`
- 文件: `flutter_debug_control_plane/pubspec.yaml` + `flutter_debug_control_plane/ohos/index.ets` + `flutter_debug_control_plane/ohos/oh-package.json5` + `flutter_debug_control_plane/ohos/build-profile.json5` + `flutter_debug_control_plane/ohos/hvigorfile.ts` + `flutter_debug_control_plane/ohos/src/main/module.json5` + `flutter_debug_control_plane/ohos/src/main/ets/components/plugin/DebugControlPlaneFlutterPlugin.ets` + `flutter_debug_control_plane/ohos/src/main/ets/components/plugin/HubOwner.ets` + `flutter_debug_control_plane/ohos/src/main/ets/components/plugin/HubTransport.ets` + `tools/r011/test_connection.mjs` + `.dev-flow/R011/test-overrides/R011-BF001/integration-backend.sh`
- 改动类型: 新建 / 修改
- domain: integration
- task_layer: foundation
- depends_on: []
- priority: 3
- risk_tags: ["cross_stack","network"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF001"]
- sourceSlices: ["S01-native"]
- sourceDesigns: [".dev-flow/R011/analysis/ohos-native-hub-design.md"]
- sourceTests: [".dev-flow/R011/analysis/ohos-native-hub-test.md"]
- acceptance_criteria: ["鸿蒙 SDK 编译并装配实际 HAR，生成注册器引用本插件；仅 attach 不连接，显式启动后 v2 握手，同配置共用连接，配置冲突或不兼容按协议报错。", "对原连接和 engine 身份进行约束；可恢复断线退避，新连接不接收旧结果；最后引用释放后停止重试并关闭。", "测试运行生产 ArkTS 状态核心并产出可核对的行覆盖率报告，目标至少 80%。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "bash .dev-flow/R011/test-overrides/R011-BF001/integration-backend.sh"
    scenarios: ["真实 HAR 编译", "连接共享、旧回调、重连与版本不兼容", "停止及清理", "生产核心覆盖报告"]
- contract_refs: []
- decision_refs: ["DEC-R011-01"]
- blocked_files: []
- 测试入口: `bash .dev-flow/R011/test-overrides/R011-BF001/integration-backend.sh`，从仓库根目录执行，必须运行真实测试并打印正数 passed。
- 具体改动点: BF001.1 实现 ArkTS 模板与现有 Dart 通道的 describe、startHub、stop、state 处理，在原生边界管理 epoch、operationId、WebSocket 和状态回调。只接收显式配置并验证连接参数；独立于中心记录 current socket 与连接序号。 BF001.2 校验上述场景并记录退出状态。
- 关键代码片段：
  ```text
  attach(binding): epoch → start(epoch, config) → onFrame(socket, frame) → release(epoch)
  ```
- 改动理由/上下文: 原生插件装配与中心连接。真实设备接入与行为在 BF003 统一核对。

## R011-BF002：flutter_debug_control_plane/ohos/src/main/ets/components/plugin/HubRegistry.ets — 注册表、页面调用与两阶段关闭 `✅ 已完成`
- 文件: `flutter_debug_control_plane/ohos/src/main/ets/components/plugin/HubRegistry.ets` + `flutter_debug_control_plane/ohos/src/main/ets/components/plugin/HubDispatcher.ets` + `flutter_debug_control_plane/ohos/src/main/ets/components/plugin/DebugControlPlaneFlutterPlugin.ets` + `flutter_debug_control_plane/ohos/src/main/ets/components/plugin/HubOwner.ets` + `tools/r011/test_registry.mjs` + `.dev-flow/R011/test-overrides/R011-BF002/integration-backend.sh`
- 改动类型: 新建 / 修改
- domain: integration
- task_layer: foundation
- depends_on: ["R011-BF001"]
- priority: 3
- risk_tags: ["cross_stack","network"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF002"]
- sourceSlices: ["S01-native"]
- sourceDesigns: [".dev-flow/R011/analysis/ohos-native-hub-design.md"]
- sourceTests: [".dev-flow/R011/analysis/ohos-native-hub-test.md"]
- acceptance_criteria: ["同一登记操作幂等；中心读取真实声明快照，revision 单调正确；原 engine 的 MethodChannel 分发请求与回填，单次请求只调用一次。", "覆盖注册对账、陈旧 selector、关闭等待已准入调用、回调内关闭、订阅和状态清理。代次相同但 socket 不同的旧回调丢弃，不能重放。", "生产 ArkTS 注册/分发核心目标行覆盖率至少 80%，提交覆盖报告。同 pageId 重新登记后新 selector 成功，旧 selector 拒绝且不增加计数。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "bash .dev-flow/R011/test-overrides/R011-BF002/integration-backend.sh"
    scenarios: ["页面/应用登记与 revision", "路由/订阅/状态关联", "在途关闭及重试", "同名重开与新旧选择器", "生产核心覆盖报告"]
- contract_refs: []
- decision_refs: ["DEC-R011-01"]
- blocked_files: []
- 测试入口: `bash .dev-flow/R011/test-overrides/R011-BF002/integration-backend.sh`，从仓库根目录执行，必须运行真实测试并打印正数 passed。
- 具体改动点: BF002.1 接入原生 registry 与 dispatcher；按声明、scope、pageId、routing method/path 分配请求，关闭和回填按原 lease 匹配。使用本次实现实际逻辑的测试覆盖争用、错误及迟到回调。 BF002.2 校验上述场景并记录退出状态。
- 关键代码片段：
  ```text
  register(epoch, id, declaration) → snapshot() → dispatch(selector) → closeBegin(id) → closeAwait(id)
  ```
- 改动理由/上下文: 注册表、页面调用与两阶段关闭。真实设备接入与行为在 BF003 统一核对。

## R011-BF003：tools/r011/run_ohos.py — 设备宿主、双 MCP 与双引擎验收 `✅ 已完成`
- 文件: `tools/r011/run_ohos.py` + `tools/r011/host/lib/main.dart` + `tools/r011/host/SharedEngineRunner.ets` + `tools/r011/test_host.py` + `tools/r010/native_platform_harness.py` + `flutter_debug_control_plane/GETTING_STARTED.md` + `.dev-flow/R011/test-overrides/R011-BF003/integration-backend.sh`
- 改动类型: 新建 / 修改
- domain: integration
- task_layer: foundation
- depends_on: ["R011-BF001", "R011-BF002"]
- priority: 3
- risk_tags: ["cross_stack","network"]
- smoke_required: true
- mode: negotiated
- status: completed
- sourceCapabilities: ["BF003", "BF001", "BF002"]
- sourceSlices: ["S01-native", "S02-host"]
- sourceDesigns: [".dev-flow/R011/analysis/ohos-native-hub-design.md"]
- sourceTests: [".dev-flow/R011/analysis/ohos-native-hub-test.md"]
- acceptance_criteria: ["在指定鸿蒙目标构建并运行实际 Flutter 宿主，以动态 loopback 中心和两条独占回程映射验证两会话并发发起不同 ticket，分别核对返回的实例、会话 epoch、页面标识及回显；退出后两视图撤回，旧 selector 拒绝，页面计数未增加。", "同宿主使用真实双 engine，各登记、定向回调、退出时不影响另一个 engine，最后释放原连接；日志记录 FVM/设备/包/构建输入与退出、清理及测试计数。缺目标或没有执行命名场景应非零退出。", "两个会话各自收到进入和退出通知，分别主动复查 tools/list 和资源能力快照，其他工具可保留；不能仅靠轮询。映射冲突换端口，耗尽、安装失败、超时退出非零；既有映射和预存包保留，仅移除本轮资源并验证可重跑。"]
- test_tasks:
  - type: integration
    layer: integration
    domain: backend
    description: "bash .dev-flow/R011/test-overrides/R011-BF003/integration-backend.sh"
    scenarios: ["HDC 目标与 HAP 实装", "双会话并发回显及撤回", "双 engine 独立释放", "故障清理和再次运行", "双会话进入/退出通知与分别主动重查两视图", "端口换端耗尽、安装错误、限时退出与既有资源保留、复跑"]
- contract_refs: []
- decision_refs: ["DEC-R011-01", "DEC-R011-02", "DEC-R011-03"]
- blocked_files: []
- 测试入口: `bash .dev-flow/R011/test-overrides/R011-BF003/integration-backend.sh`，从仓库根目录执行，必须运行真实测试并打印正数 passed。
- 具体改动点: BF003.1 复用现有双会话 runner（抽取可选设备身份并保留 Mac 默认值），按唯一包名在临时工程生成 OHOS 宿主，经 HDC 设置/清理逐条回程。采用正常 Hvigor 工具链并记录开发目标实际安装策略，文档给出本地入口。 BF003.2 校验上述场景并记录退出状态。
- 关键代码片段：
  ```text
  python3 tools/r011/run_ohos.py --scenario all
  ```
- 改动理由/上下文: 设备宿主、双 MCP 与双引擎验收。真实设备接入与行为在 BF003 统一核对。
