import 'dart:async';
import 'dart:math';

import 'capability.dart';
import 'debug_event.dart';
import 'route_failure.dart';
import 'package:flutter/services.dart';

import 'bridge_capability.dart';
import 'channel_protocol.dart';

part 'capability_registry.dart';

/// Native registration outcome is unknown; retain the prepared handler and
/// resolve it using [NativeControlPlaneBridge.resolveRegistration].
class RegistrationIndeterminate implements Exception {
  const RegistrationIndeterminate(this.registrationId);
  final String registrationId;
  @override
  String toString() => 'RegistrationIndeterminate($registrationId)';
}

/// A failure forwarding a capability event to the native plane.
class CapabilityEventForwardError {
  const CapabilityEventForwardError(
      this.capabilityId, this.error, this.stackTrace);
  final String capabilityId;
  final Object error;
  final StackTrace stackTrace;
}

/// Identity captured by a capability owner for later event emission.
class CapabilityEventBinding {
  const CapabilityEventBinding(this.registrationId, this.engineEpoch);
  final String registrationId;
  final int engineEpoch;
}

/// Connects this Flutter engine's Dart capabilities to its native control plane.
/// Starting the plane or registering a capability attaches the bridge.
/// Native requests are dispatched to the Dart
/// handlers captured at registration time.
class NativeControlPlaneBridge {
  /// Create a bridge over [channel] (defaults to [kMethodChannel]).
  NativeControlPlaneBridge({MethodChannel? channel})
      : _channel = channel ?? const MethodChannel(kMethodChannel);

  final MethodChannel _channel;

  late final _registry = _CapabilityRegistry(this);

  /// Per-capability event pump subscriptions keyed by the same scope-aware
  /// key as [_registry.byScope] (unregister/dispose cancels them — otherwise the
  /// `await for` loops outlive the registration and keep forwarding frames
  /// for an unregistered capId).
  final Map<_ScopedCapabilityKey, StreamSubscription<DebugEvent>> _eventPumps =
      <_ScopedCapabilityKey, StreamSubscription<DebugEvent>>{};

  bool _attached = false;
  int? _hubEpoch;
  bool _hubRunning = false;
  bool _startingHub = false;
  int _hubOperation = 0;
  bool _hubSelected = false;
  bool _stoppingHub = false;
  bool _cleanupPending = false;
  String? _operationId;
  int? _latestGeneration;
  Map<String, Object?>? _hubState;
  final _states = StreamController<Map<String, Object?>>.broadcast();

  /// Most recently observed native connection state.
  Map<String, Object?>? get lastHubState => _hubState;

  /// Native connection state transitions for this bridge's active operation.
  Stream<Map<String, Object?>> get hubStates => _states.stream;
  static final Object _invocationZoneKey = Object();
  final Random _registrationRandom = Random.secure();
  final _eventErrors =
      StreamController<CapabilityEventForwardError>.broadcast(sync: true);
  CapabilityEventForwardError? _lastEventError;

  /// Errors from background event forwarding, including stale and overflow errors.
  Stream<CapabilityEventForwardError> get eventErrors => _eventErrors.stream;

  /// Most recent forwarding failure, retained even when no listener is attached.
  CapabilityEventForwardError? get lastEventError => _lastEventError;

  void _reportEventError(String capId, Object error, StackTrace stackTrace) {
    final failure = CapabilityEventForwardError(capId, error, stackTrace);
    _lastEventError = failure;
    _eventErrors.add(failure);
  }

  String _newRegistrationId() => List.generate(
      16,
      (_) => _registrationRandom
          .nextInt(256)
          .toRadixString(16)
          .padLeft(2, '0')).join();

  /// IDs of registered application capabilities, in registration order.
  Set<String> get registeredIds => Set<String>.unmodifiable(_registry.appIds);

  /// Install the native → Dart reverse-invoke handler (`capability.invoke`
  /// / `capability.state.pull`).
  ///
  /// Not idempotent: attaching while already attached throws [StateError]
  /// (one channel, one handler — avoids silently dropping the previous one).
  /// [dispose] releases the handler and allows attaching again.
  void attach() {
    if (_attached) {
      throw StateError('NativeControlPlaneBridge already attached.');
    }
    _attached = true;
    _channel.setMethodCallHandler(_handleNativeCall);
  }

  void _ensureAttached() {
    if (!_attached) attach();
  }

  /// Detach the handler and drop all registered capabilities.
  Future<void> dispose() async {
    if (_startingHub ||
        _hubRunning ||
        _stoppingHub ||
        _cleanupPending ||
        _registry.hasRegistrations) {
      throw StateError('Close hub registrations before disposing the bridge.');
    }
    _channel.setMethodCallHandler(null);
    _attached = false;
    await _cancelEventPumps(_registry.byScope.keys.toList());
    _registry.clear();
    _hubState = null;
    _operationId = null;
    _hubSelected = false;
    ++_hubOperation;
    _hubEpoch = null;
    _hubRunning = false;
  }

  // ---------------------------------------------------------------------------
  // Lifecycle (forward)
  // ---------------------------------------------------------------------------

  /// Start the native HTTP plane and return its bound URI, if available.
  /// A bind failure is reported as a [PlatformException] with
  /// code [kErrorCodeBindFailed].
  Future<Uri?> start({
    required Object address,
    required int port,
    Map<String, Object?> Function()? appMeta,
  }) async {
    _ensureAttached();
    final raw = await _channel.invokeMethod<dynamic>(kMethodPlaneStart, {
      'address': '$address',
      'port': port,
      if (appMeta != null) 'appMeta': appMeta(),
    });
    if (!_hubRunning && !_cleanupPending && !_registry.hasRegistrations)
      _hubSelected = false;
    final uri = (raw is Map) ? raw['uri'] : raw;
    return uri == null ? null : Uri.parse(uri as String);
  }

  Future<Object?> _invokeHub(String method, [Object? arguments]) async {
    try {
      return await _channel.invokeMethod<Object?>(method, arguments);
    } on MissingPluginException {
      throw PlatformException(code: 'unsupported_platform', message: method);
    }
  }

  Future<int> _describeEngine(int operation) async {
    final raw = await _invokeHub(kMethodEngineDescribe);
    final epoch = raw is Map ? raw[kEngineEpoch] : null;
    if (operation != _hubOperation ||
        epoch is! int ||
        epoch < 1 ||
        (_hubEpoch != null && _hubEpoch != epoch)) {
      throw StateError('invalid or superseded engine description');
    }
    return _hubEpoch = epoch;
  }

  /// Start the independent center connection. Native returns its engine epoch.
  /// This API requires the matching native R008 channel implementation.
  Future<int> startHub(
      {required Uri hubUrl,
      required String deviceId,
      required String deviceName,
      required String appId,
      required String appName}) async {
    if (_hubRunning || _startingHub || _stoppingHub)
      throw PlatformException(code: 'hub_already_started');
    if (!['ws', 'wss'].contains(hubUrl.scheme) ||
        hubUrl.host.isEmpty ||
        hubUrl.path != '/app' ||
        hubUrl.userInfo.isNotEmpty ||
        hubUrl.hasQuery ||
        hubUrl.hasFragment ||
        [deviceId, deviceName, appId, appName].any((v) => v.trim().isEmpty)) {
      throw PlatformException(
          code: kErrorCodeInvalidArguments,
          message: 'Invalid hub configuration.');
    }
    _ensureAttached();
    _startingHub = true;
    _hubSelected = true;
    final operation = ++_hubOperation;
    try {
      final epoch = _hubEpoch ?? await _describeEngine(operation);
      if (operation != _hubOperation) throw StateError('hub start superseded');
      final result = await _invokeHub(kMethodPlaneStartHub, {
        kEngineEpoch: epoch,
        kOperationId: _newRegistrationId(),
        kHubUrl: hubUrl.toString(),
        kDeviceId: deviceId,
        kDeviceName: deviceName,
        kAppId: appId,
        kAppName: appName,
      });
      if (operation != _hubOperation) throw StateError('hub start superseded');
      final state = _parseHubState(result);
      if (state[kOperationId] == null || state[kEngineEpoch] != epoch) {
        throw StateError('invalid hub start identity');
      }
      _latestGeneration = null;
      _operationId = state[kOperationId] as String;
      _hubRunning = true;
      _publishState(state);
      try {
        // A successful native start after pending cleanup confirms the previous
        // lease has drained. The new operation needs fresh registration ids.
        if (_cleanupPending) await _registry.finishStop();
        for (final entry in _registry.byScope.values.toList()) {
          if (operation != _hubOperation)
            throw StateError('hub start superseded');
          if (entry.hub && entry.registrationId == null && !entry.closing) {
            await _registry.publish(entry, restoring: true);
          }
        }
        if (operation != _hubOperation)
          throw StateError('hub start superseded');
      } catch (_) {
        if (operation == _hubOperation) await stopHub();
        rethrow;
      }
      return epoch;
    } finally {
      if (operation == _hubOperation) _startingHub = false;
    }
  }

  Map<String, Object?> _parseHubState(Object? raw) {
    final state = _requiredMap(raw, 'hub state');
    final epoch = state[kEngineEpoch];
    final operation = state[kOperationId];
    final phase = state['phase'];
    if (epoch is! int ||
        epoch < 1 ||
        !state.containsKey(kOperationId) ||
        phase is! String ||
        !const {
          'stopped',
          'connecting',
          'awaiting_welcome',
          'connected',
          'online',
          'offline',
          'incompatible',
          'exhausted',
          'retrying',
          'stopping'
        }.contains(phase) ||
        (operation == null
            ? phase != 'stopped'
            : operation is! String || operation.isEmpty) ||
        (state[kGeneration] != null && state[kGeneration] is! int) ||
        (state['error'] != null && state['error'] is! String)) {
      throw StateError('invalid native hub state');
    }
    return Map.unmodifiable(state);
  }

  void _publishState(Map<String, Object?> state) {
    _latestGeneration = state[kGeneration] as int? ?? _latestGeneration;
    _hubState = state;
    _states.add(state);
  }

  bool _isOlderGeneration(Map<String, Object?> state) {
    final generation = state[kGeneration] as int?;
    final latest = _latestGeneration;
    return generation != null && latest != null && generation < latest;
  }

  /// Query the native owner, rejecting responses from superseded operations.
  Future<Map<String, Object?>> hubState() async {
    final operation = _hubOperation;
    final before = _hubState;
    final epoch = _hubEpoch ?? await _describeEngine(operation);
    if (operation != _hubOperation) throw StateError('stale hub state');
    final state = _parseHubState(await _invokeHub(kMethodPlaneHubState, {
      kEngineEpoch: epoch,
      kOperationId: _operationId,
    }));
    if (operation != _hubOperation ||
        state[kOperationId] != _operationId ||
        state[kEngineEpoch] != epoch ||
        _isOlderGeneration(state)) {
      throw StateError('stale hub state');
    }
    if (!identical(_hubState, before)) return _hubState!;
    _publishState(state);
    return state;
  }

  /// Stop the selected native plane. For details about pending hub cleanup use [stopHub].
  Future<void> stop() async {
    if (_hubSelected) {
      await stopHub();
    } else {
      await _channel.invokeMethod<void>(kMethodPlaneStop);
    }
  }

  /// Returns the native pending-cleanup report, or null after confirmed drain.
  Future<Map<String, Object?>?> stopHub() async {
    if (_stoppingHub) throw StateError('hub stop in progress');
    final wasSelected = _hubSelected;
    final mayHaveLease = _startingHub ||
        _hubRunning ||
        _cleanupPending ||
        _registry.hasRegistrations ||
        _registry.hasCloses;
    ++_hubOperation;
    _startingHub = false;
    _stoppingHub = true;
    _hubSelected = true;
    _cleanupPending = true;
    try {
      final result = await _invokeHub(kMethodPlaneStopHub, {
        if (_hubEpoch != null) kEngineEpoch: _hubEpoch,
        if (_operationId != null) kOperationId: _operationId,
      });
      _hubRunning = false;
      _latestGeneration = null;
      _operationId = null;
      if (_hubEpoch != null) {
        _publishState(Map.unmodifiable(
            {kEngineEpoch: _hubEpoch, kOperationId: null, 'phase': 'stopped'}));
      }
      if (result != null) {
        final report = _requiredMap(result, 'hub stop');
        if (report['pendingCleanup'] != true ||
            report['outcomeUnknown'] != true) {
          throw StateError('invalid hub stop result');
        }
        return Map.unmodifiable(report);
      }
      await _registry.finishStop();
      return null;
    } on PlatformException catch (error) {
      if (error.code == 'unsupported_platform' && !mayHaveLease) {
        _cleanupPending = false;
        _hubSelected = wasSelected;
      }
      rethrow;
    } finally {
      _stoppingHub = false;
    }
  }

  // ---------------------------------------------------------------------------
  // Registry (forward)
  // ---------------------------------------------------------------------------

  /// Register the capability in [scope] and forward its events to native.
  /// Hub registration may throw [RegistrationIndeterminate] if the native
  /// outcome cannot be confirmed.
  Future<void> register(BridgeCapability cap,
      {CapabilityScope scope = const CapabilityScope.app()}) async {
    _ensureAttached();
    await _registry.register(cap, scope: scope);
  }

  /// Prepare a hub capability on the attached engine, even before [startHub].
  Future<void> registerHub(BridgeCapability cap,
      {CapabilityScope scope = const CapabilityScope.app()}) async {
    _hubSelected = true;
    await register(cap, scope: scope);
  }

  /// Resolve an uncertain registration using its original ID.
  Future<String> resolveRegistration(String registrationId) =>
      _registry.resolveRegistration(registrationId);

  /// Hide the registration from new calls and return its close ID.
  Future<String> closeBegin(String id, {CapabilityScope? scope}) =>
      _registry.closeBegin(id, scope: scope);

  /// Release local handlers once native confirms that admitted calls have drained.
  Future<void> closeAwait(String closeId) => _registry.closeAwait(closeId);

  /// Unregister this exact scope and capability ID. Omitting [scope] targets
  /// the application registration.
  Future<void> unregister(String id, {CapabilityScope? scope}) =>
      _registry.unregister(id, scope: scope);

  /// Capture the active registration identity for emitting hub events.
  CapabilityEventBinding eventBinding(String capId, {CapabilityScope? scope}) {
    final epoch = _hubEpoch;
    final key = _ScopedCapabilityKey.fromScope(
        scope ?? const CapabilityScope.app(), capId);
    final entry = _registry.byScope[key];
    final id = entry?.registrationId;
    if (epoch == null ||
        id == null ||
        entry?.active != true ||
        entry!.closing ||
        _cleanupPending) {
      throw StateError('active hub registration required');
    }
    return CapabilityEventBinding(id, epoch);
  }

  Future<void> emitEvent(String capId, DebugEvent event,
      {CapabilityScope? scope,
      String? registrationId,
      int? engineEpoch}) async {
    final effective = scope ?? _scopeFor(capId) ?? const CapabilityScope.app();
    final key = _ScopedCapabilityKey.fromScope(effective, capId);
    final entry = _registry.byScope[key];
    if ((entry?.hub == true || registrationId != null || engineEpoch != null) &&
        (registrationId == null ||
            engineEpoch != _hubEpoch ||
            entry?.registrationId != registrationId ||
            entry?.active != true ||
            entry!.closing ||
            _cleanupPending)) {
      throw StateError('matching hub registration identity required');
    }
    await _emitEvent(capId, event, effective, registrationId, engineEpoch);
  }

  Future<void> _emitEvent(String capId, DebugEvent event,
      CapabilityScope effective, String? registrationId, int? epoch) async {
    if (epoch != null && registrationId == null)
      throw StateError('unknown hub registration');
    await _channel.invokeMethod<void>(kMethodEventsEmit, {
      'capId': capId,
      'event': {
        'type': event.type,
        'payload': event.payload,
      },
      'scope': effective.type.name,
      if (effective.pageId != null) 'pageId': effective.pageId,
      if (registrationId != null) kRegistrationId: registrationId,
      if (registrationId != null) kEventToken: registrationId,
      if (epoch != null) kEngineEpoch: epoch,
    });
  }

  /// Push a state snapshot into the native cached aggregate
  /// (`capability.state.update`, legacy HTTP mode).
  ///
  /// [scope] overrides the registration-time scope snapshot; when omitted,
  /// the first registration matching [capId] (app entries first) supplies the
  /// scope identity.
  Future<void> pushState(String capId, Map<String, Object?> state,
      {CapabilityScope? scope}) async {
    final effective = scope ?? _scopeFor(capId) ?? const CapabilityScope.app();
    await _channel.invokeMethod<void>(kMethodCapabilityStateUpdate, {
      'capId': capId,
      'state': state,
      'scope': effective.type.name,
      if (effective.pageId != null) 'pageId': effective.pageId,
    });
  }

  /// Resolve the registration-time scope for [capId] (app entries win over
  /// page entries — the eager state push and event pump both target app
  /// registration first). Returns `null` for an unregistered capId.
  CapabilityScope? _scopeFor(String capId) {
    for (final entry in _registry.byScope.entries) {
      if (entry.value.id != capId) continue;
      final key = entry.key;
      if (key.scopeType == CapabilityScopeType.app) {
        return const CapabilityScope.app();
      }
    }
    for (final entry in _registry.byScope.entries) {
      if (entry.value.id != capId) continue;
      final key = entry.key;
      if (key.pageId case final pageId?) {
        return CapabilityScope.page(pageId: pageId);
      }
    }
    return null;
  }

  // ---------------------------------------------------------------------------
  // Reverse invoke handling (native → Dart)
  // ---------------------------------------------------------------------------

  Future<dynamic> _handleNativeCall(MethodCall call) async {
    switch (call.method) {
      case kMethodPlaneHubStateChanged:
        final state = _parseHubState(call.arguments);
        if (_hubRunning &&
            !_cleanupPending &&
            state[kEngineEpoch] == _hubEpoch &&
            state[kOperationId] == _operationId &&
            !_isOlderGeneration(state)) {
          _publishState(state);
        }
        return null;
      case kMethodCapabilityInvoke:
        return _handleCapabilityInvoke(call);
      case kMethodCapabilityStatePull:
        return _handleCapabilityStatePull(call);
      default:
        // Includes the removed auth.* reverse invokes — unknown methods must
        // keep failing loudly (MissingPluginException), never silently.
        throw MissingPluginException(call.method);
    }
  }

  Future<void> _handleCapabilityInvoke(MethodCall call) async {
    final args =
        (call.arguments as Map<Object?, Object?>).cast<String, Object?>();
    final reqId = args['reqId'] as int;
    final capId = args['capId'] as String;
    final routeKind = args['routeKind'] as String;
    final routeIndex = args['routeIndex'] as int;
    // A missing `scope` field is the legacy format — routed as the app
    // key. `scope='page'` with `pageId` routes to the page entry.
    final scopeName = args['scope'] as String?;
    final pageId = args['pageId'] as String?;
    final pathParamsRaw = args['pathParams'] as Map<Object?, Object?>?;
    final pathParams = (pathParamsRaw ?? const <Object?, Object?>{})
        .map((k, v) => MapEntry(k as String, v as String));
    final bodyRaw = args['body'] as Map<Object?, Object?>?;
    final body = bodyRaw?.cast<String, Object?>() ?? const <String, Object?>{};
    final registrationId = args[kRegistrationId] as String?;
    final epoch = args[kEngineEpoch];
    final invocationId = args[kInvocationId] as String?;

    Map<String, Object?>? result;
    ({int statusCode, String code, String message})? failure;
    try {
      final key = _routeKeyFromPayload(scopeName, pageId, capId);
      final entry = _registry.byScope[key];
      if ((entry?.hub == true || registrationId != null || epoch != null) &&
          (registrationId == null ||
              epoch != _hubEpoch ||
              entry?.registrationId != registrationId ||
              (key.scopeType == CapabilityScopeType.page &&
                  (invocationId == null || invocationId.isEmpty)))) {
        throw RouteFailure(
            410, 'page_capability_gone', 'Registration is unavailable.');
      }
      final cap = _registry.byScope[key];
      if (cap == null) {
        throw RouteFailure(404, 'not_registered',
            'Capability not registered on the Dart side: $capId');
      }
      final ctx =
          RouteContext(pathParams: pathParams, body: body, request: null);
      final Future<Map<String, Object?>> Function(RouteContext) handler;
      if (routeKind == kRouteKindResource) {
        handler = _handlerAt(cap.resources, routeIndex, capId).handler;
      } else if (routeKind == kRouteKindCommand) {
        handler = _handlerAt(cap.commands, routeIndex, capId).handler;
      } else {
        throw RouteFailure(
            500, 'internal_error', 'Unknown routeKind: $routeKind');
      }
      result = await runZoned(() => handler(ctx),
          zoneValues:
              invocationId == null ? null : {_invocationZoneKey: invocationId});
    } on RouteFailure catch (error) {
      failure = (
        statusCode: error.statusCode,
        code: error.code,
        message: error.message
      );
    } catch (error) {
      failure =
          (statusCode: 500, code: 'internal_error', message: error.toString());
    }
    await _fillInvokeResult(reqId,
        result: result,
        error: failure,
        registrationId: registrationId,
        epoch: epoch,
        invocationId: invocationId);
  }

  /// Complete the native request with either a result or an error.
  Future<void> _fillInvokeResult(
    int reqId, {
    Map<String, Object?>? result,
    ({int statusCode, String code, String message})? error,
    String? registrationId,
    Object? epoch,
    String? invocationId,
  }) async {
    await _channel.invokeMethod<void>(kMethodCapabilityInvokeResult, {
      'reqId': reqId,
      if (registrationId != null) kRegistrationId: registrationId,
      if (epoch != null) kEngineEpoch: epoch,
      if (registrationId != null || invocationId != null)
        kInvocationId: invocationId,
      if (error == null) 'result': result ?? const <String, Object?>{},
      if (error != null)
        'error': {
          'statusCode': error.statusCode,
          'code': error.code,
          'message': error.message,
        },
    });
  }

  Future<void> _handleCapabilityStatePull(MethodCall call) async {
    final args =
        (call.arguments as Map<Object?, Object?>).cast<String, Object?>();
    final reqId = args['reqId'] as int;
    final capId = args['capId'] as String;
    // Same legacy-compatible routing as `capability.invoke`: missing
    // `scope` reads the app entry.
    final scopeName = args['scope'] as String?;
    final pageId = args['pageId'] as String?;
    final key = _routeKeyFromPayload(scopeName, pageId, capId);
    if ((_registry.byScope[key]?.hub == true ||
            args.containsKey(kRegistrationId) ||
            args.containsKey(kEngineEpoch)) &&
        (args[kEngineEpoch] != _hubEpoch ||
            args[kRegistrationId] is! String ||
            _registry.byScope[key]?.registrationId != args[kRegistrationId])) {
      throw PlatformException(
          code: 'page_capability_gone',
          message: 'Registration is unavailable.');
    }
    final state = _registry.byScope[key]?.state() ?? const <String, Object?>{};
    await _channel.invokeMethod<void>(kMethodCapabilityStateResult, {
      'reqId': reqId,
      'state': state,
      if (args[kRegistrationId] != null) kRegistrationId: args[kRegistrationId],
      if (args[kEngineEpoch] != null) kEngineEpoch: args[kEngineEpoch],
    });
    return null;
  }

  /// Build the lookup key from a native→Dart payload: a missing
  /// `scope` field is the legacy format — routed as the app key.
  /// `scope='page'` with `pageId` routes to the page entry.
  _ScopedCapabilityKey _routeKeyFromPayload(
      String? scopeName, String? pageId, String capId) {
    return (scopeName == CapabilityScopeType.page.name)
        ? _ScopedCapabilityKey(
            scopeType: CapabilityScopeType.page, pageId: pageId, capId: capId)
        : _ScopedCapabilityKey(
            scopeType: CapabilityScopeType.app, pageId: null, capId: capId);
  }

  R _handlerAt<R>(List<R> list, int index, String capId) {
    if (index < 0 || index >= list.length) {
      throw RouteFailure(500, 'internal_error',
          'routeIndex $index out of range for capability $capId');
    }
    return list[index];
  }

  /// Start the events-upstream pump for [cap] (one per capability).
  ///
  /// Subscription-based (not a bare `await for`): unregister/dispose cancels
  /// it via [_cancelEventPumps], so frames stop crossing the channel for an
  /// unregistered capId and the capability's source stream can be released.
  void _startEventPump(_RegisteredCapability entry) {
    final cap = entry.cap;
    late final StreamSubscription<DebugEvent> subscription;
    try {
      subscription = cap.events.listen(
        (event) {
          if (entry.hub && (!entry.active || entry.closing || _cleanupPending))
            return;
          // Snapshot this frame's identity before any asynchronous send.
          unawaited(_emitEvent(cap.id, event, entry.scope, entry.registrationId,
                  entry.hub ? _hubEpoch : null)
              .catchError((Object error, StackTrace stackTrace) {
            _reportEventError(cap.id, error, stackTrace);
          }));
        },
        onError: (Object error, StackTrace stackTrace) {
          _reportEventError(cap.id, error, stackTrace);
        },
      );
    } on StateError {
      // The producer's events stream was already
      // collected (e.g. the capability is also registered elsewhere) —
      // nothing to forward, not a bridge failure.
      return;
    }
    _eventPumps[entry.key] = subscription;
  }

  Future<void> _cancelEventPumps(List<_ScopedCapabilityKey> keys) async {
    for (final key in keys) {
      await _eventPumps.remove(key)?.cancel();
    }
  }
}

Map<String, Object?> _requiredMap(Object? raw, String label) {
  if (raw is! Map) {
    throw ArgumentError('$label payload must be a map.');
  }
  return raw.cast<String, Object?>();
}
