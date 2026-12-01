/// FF001-1: 双 channel 协议常量（Dart 端）。
///
/// 真理源：repo 根 [PROTOCOL.md]（HTTP/SSE 层）+ 本文件（channel 层）。
/// Kotlin 端对应文件 `ChannelProtocol.kt` 与本文件字符串**逐字对齐**
///（两端 diff 必须零差异，见 FF001-1 test）。
///
/// Channel 组合（design §3.2.2）：
/// - [kMethodChannel]：命令双向（Dart→native 正向 7 个方法 + native→Dart
///   反向 3 个 invoke）。授权方法族（auth.approve/deny/revoke/status 与
///   auth.request）已随 R008-BF021 删除；Kotlin 侧同名常量保留为旧宿主
///   二进制的明确拒绝路径（Kotlin-only，见 ChannelProtocol.kt 注释）。
/// - [kEventChannel]：native→Dart 事件广播，**默认不订阅**（YAGNI——Dart
///   是事件生产者非消费者；契约预留，onListen 时才订阅 native eventBus）。

/// MethodChannel 名。
const String kMethodChannel = 'debug_control_plane/method';

/// EventChannel 名（默认 off，YAGNI）。
const String kEventChannel = 'debug_control_plane/event';

// ---------------------------------------------------------------------------
// Dart → native 正向方法（7 个）
// ---------------------------------------------------------------------------

/// 启动 native ControlPlane。args: `{address, port, appMeta?}`。
///
/// 授权策略参数已随 R008-BF021 删除：plane 恒无授权挂载。仍发送授权
/// 策略键的旧宿主二进制会被 native 侧以 `unsupported_auth_policy`
/// fail-fast 拒绝。
///
/// reply: `{uri: String?}`；bind 失败经 PlatformException 回
/// SocketException 语义（FF002-3 R024 降级承接，code=`bind_failed`）。
const String kMethodPlaneStart = 'plane.start';

/// 停止 native ControlPlane。args: `{}`，reply: `null`。
const String kMethodPlaneStop = 'plane.stop';

/// 注册 capability。args:
/// `{capId, resources: [Decl], commands: [Decl]}`。
///
/// Decl schema（**path 是 JSON 数组**，跨语言坑 PROTOCOL.md §2.3）：
/// ```jsonc
/// {"method": "GET", "path": ["profiles", "{id}"], "description": "..."}
/// ```
/// 重复 id → error `duplicate`。
const String kMethodCapabilityRegister = 'capability.register';

/// 注销 capability。args: `{capId}`，reply: `null`。
const String kMethodCapabilityUnregister = 'capability.unregister';

/// events 上行（Dart→native 每帧通知）。args:
/// `{capId, event: {type, payload}}`，reply: `null`（sequence 由 native
/// 分配，Dart 侧 sequence 被丢弃，PROTOCOL.md §3.1）。
const String kMethodEventsEmit = 'events.emit';

/// state 缓存主动 push（design §3.2.4：state 拉取 = 缓存快照 + Dart 主动
/// push，避免 runBlocking ANR）。args: `{capId, state: Map}`，reply: `null`。
const String kMethodCapabilityStateUpdate = 'capability.state.update';

/// Dart 回填反向调用结果。args:
/// `{reqId, result | error: {statusCode, code, message}}`，reply: `null`。
const String kMethodCapabilityInvokeResult = 'capability.invoke.result';

// ---------------------------------------------------------------------------
// native → Dart 反向 invoke（MethodChannel 反向 invokeMethod）
// ---------------------------------------------------------------------------

/// 反向调用（resource/command handler 留在 Dart 侧——闭包不可序列化）。
/// args:
/// `{reqId, capId, routeKind: "resource"|"command", routeIndex, pathParams, body}`。
///
/// [routeIndex] 定位 handler（register 时声明的列表下标），避免 path
/// 字符串二次匹配。Dart 处理完回填 [kMethodCapabilityInvokeResult]。
/// 超时：native 侧 30s withTimeout 未回填 → 500 `internal_error`（B4）。
const String kMethodCapabilityInvoke = 'capability.invoke';

/// native 主动拉 state（rare；默认走 Dart 主动 push 缓存）。args:
/// `{reqId, capId}`，Dart 回填 `capability.state.result`。
const String kMethodCapabilityStatePull = 'capability.state.pull';

/// [kMethodCapabilityStatePull] 的回填方法名。
const String kMethodCapabilityStateResult = 'capability.state.result';

// R008 hub and two-phase capability lifecycle wire contract.
const String kMethodPlaneStartHub = 'plane.startHub';
const String kMethodPlaneStopHub = 'plane.stopHub';
const String kMethodEngineDescribe = 'engine.describe';
const String kMethodPlaneHubState = 'plane.hubState';
const String kMethodPlaneHubStateChanged = 'plane.hubStateChanged';
const String kMethodCapabilityResolveOrAbort = 'capability.resolveOrAbort';
const String kMethodCapabilityCloseBegin = 'capability.closeBegin';
const String kMethodCapabilityCloseAwait = 'capability.closeAwait';
const String kRegistrationId = 'registrationId';
const String kEngineEpoch = 'engineEpoch';
const String kOperationId = 'operationId';
const String kGeneration = 'generation';
const String kEventToken = 'eventToken';
const String kInvocationId = 'invocationId';
const String kCloseId = 'closeId';
const String kHubUrl = 'hubUrl';
const String kDeviceId = 'deviceId';
const String kDeviceName = 'deviceName';
const String kAppId = 'appId';
const String kAppName = 'appName';
const String kRegistrationCommitted = 'committed';
const String kRegistrationAborted = 'aborted';
const String kRegistrationIndeterminate = 'indeterminate';
const String kErrorCodeRegistrationLimit = 'registration_limit';
const String kErrorCodeScopeCloseReentrant = 'scope_close_reentrant';

// ---------------------------------------------------------------------------
// routeKind 枚举（channel 字面量）
// ---------------------------------------------------------------------------

/// routeKind：resource（GET）。
const String kRouteKindResource = 'resource';

/// routeKind：command（POST）。
const String kRouteKindCommand = 'command';

// ---------------------------------------------------------------------------
// PlatformException code（正向方法错误）
// ---------------------------------------------------------------------------

/// 重复注册 capability（映射 Dart 核心 ControlPlane.register 的 StateError）。
const String kErrorCodeDuplicate = 'duplicate';

/// capability 未注册（unregister 未知 id / emit 未知 capId）。
const String kErrorCodeNotRegistered = 'not_registered';

/// bind 失败（FF002-3 映射成 Dart SocketException(errorCode=98) 的来源）。
const String kErrorCodeBindFailed = 'bind_failed';

/// 非法参数（native 侧 fail-fast，plane 不挂载）。R008-BF021 删除授权
/// 策略参数后 Dart 侧已无可触发该码的参数面；Kotlin 侧另有
/// `unsupported_auth_policy` 拒绝旧宿主二进制（Kotlin-only 常量）。
const String kErrorCodeInvalidArguments = 'invalid_arguments';
