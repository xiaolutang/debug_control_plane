// Wire names shared by the Flutter bridge and native plugins.

const String kMethodChannel = 'debug_control_plane/method';
const String kEventChannel = 'debug_control_plane/event';

// Dart → native 正向方法

const String kMethodPlaneStart = 'plane.start';
const String kMethodPlaneStop = 'plane.stop';

/// Route paths are encoded as arrays of segments.
const String kMethodCapabilityRegister = 'capability.register';
const String kMethodCapabilityUnregister = 'capability.unregister';
const String kMethodEventsEmit = 'events.emit';
const String kMethodCapabilityStateUpdate = 'capability.state.update';
const String kMethodCapabilityInvokeResult = 'capability.invoke.result';

// native → Dart 反向 invoke（MethodChannel 反向 invokeMethod）

/// The native caller supplies the handler index captured at registration.
const String kMethodCapabilityInvoke = 'capability.invoke';
const String kMethodCapabilityStatePull = 'capability.state.pull';
const String kMethodCapabilityStateResult = 'capability.state.result';

// Hub and two-phase capability lifecycle wire contract.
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

// routeKind 枚举（channel 字面量）

const String kRouteKindResource = 'resource';
const String kRouteKindCommand = 'command';

// PlatformException code（正向方法错误）

const String kErrorCodeDuplicate = 'duplicate';
const String kErrorCodeNotRegistered = 'not_registered';
const String kErrorCodeBindFailed = 'bind_failed';
const String kErrorCodeInvalidArguments = 'invalid_arguments';
