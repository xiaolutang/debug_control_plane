import 'dart:async';
import 'dart:math';

import 'package:debug_control_plane/debug_control_plane.dart';
import 'package:flutter/services.dart';

import 'auth_policy.dart';
import 'bridge_capability.dart';
import 'channel_protocol.dart';

/// Called when native reports a pending debug-plane authorization request.
typedef DebugAuthRequestHandler = Future<void> Function(
    DebugAuthRequest request);

/// Native -> Dart pending authorization request.
class DebugAuthRequest {
  const DebugAuthRequest({
    required this.requestId,
    this.reqId,
    this.clientLabel,
    this.endpoint,
    this.method,
    this.createdAt,
  });

  factory DebugAuthRequest.fromChannel(Object? raw) {
    final args = _requiredMap(raw, 'DebugAuthRequest');
    return DebugAuthRequest(
      requestId: _requiredString(args, 'requestId'),
      reqId: _optionalInt(args['reqId']),
      clientLabel: _optionalString(args['clientLabel']),
      endpoint: _optionalString(args['endpoint']),
      method: _optionalString(args['method']),
      createdAt: _optionalDateTime(args['createdAt']),
    );
  }

  final String requestId;
  final int? reqId;
  final String? clientLabel;
  final String? endpoint;
  final String? method;
  final DateTime? createdAt;
}

/// Authorization status exposed to Flutter hosts.
class DebugAuthStatus {
  const DebugAuthStatus({
    required this.status,
    this.requestId,
    this.expiresAt,
    this.clientLabel,
  });

  factory DebugAuthStatus.fromChannel(Object? raw) {
    final args = _requiredMap(raw, 'DebugAuthStatus');
    return DebugAuthStatus(
      status: _requiredString(args, 'status'),
      requestId: _optionalString(args['requestId']),
      expiresAt: _optionalDateTime(args['expiresAt']),
      clientLabel: _optionalString(args['clientLabel']),
    );
  }

  final String status;
  final String? requestId;
  final DateTime? expiresAt;
  final String? clientLabel;
}

/// Token claim data returned by an authorization approval.
class DebugAuthClaim {
  const DebugAuthClaim({
    this.token,
    this.tokenId,
    this.expiresAt,
    this.status,
  });

  factory DebugAuthClaim.fromChannel(Object? raw) {
    final args = _requiredMap(raw, 'DebugAuthClaim');
    return DebugAuthClaim(
      token: _optionalString(args['token']),
      tokenId: _optionalString(args['tokenId']),
      expiresAt: _optionalDateTime(args['expiresAt']),
      status: _optionalString(args['status']),
    );
  }

  final String? token;
  final String? tokenId;
  final DateTime? expiresAt;
  final String? status;
}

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

/// FF001-3: Dart 侧 native ControlPlane 桥接（Android）。
///
/// 一个 app 一个 server（server 实体在 native，由 FF002-2 Service 载体
/// 装配），本类只经 MethodChannel 转发注册/生命周期/事件/状态（design
/// §3.2.1 公共 API 子集）。iOS / 桌面不使用本类（FF002 走
/// DartControlPlaneHandle 薄转发，零回归）。
///
/// 反向调用（native → Dart `capability.invoke`）：handler 闭包留在 Dart
/// 侧（闭包不可序列化），native dispatch 命中声明后带 `reqId + capId +
/// routeKind + routeIndex` 反向 invokeMethod；本类按
/// `(capId, routeKind, routeIndex)` 查回注册时快照的声明，取其 `handler`
/// 执行后经 `capability.invoke.result` 回填。routeIndex 是注册列表下标，
/// 避免 path 字符串二次匹配（design §3.2.1）。
///
/// 一个实例持有唯一 MethodCallHandler（第二次 attach 未 detach 前直接
/// 抛 [StateError]）；[dispose] 释放 handler。
class NativeControlPlaneBridge {
  /// Create a bridge over [channel] (defaults to [kMethodChannel]).
  NativeControlPlaneBridge({MethodChannel? channel})
      : _channel = channel ?? const MethodChannel(kMethodChannel);

  final MethodChannel _channel;

  /// Scope-aware local registry (R003-FF001 KD-1): key =
  /// `(scope, pageId?, capId)` — field-for-field isomorphic with the
  /// R003-BF005 Kotlin `ScopedCapabilityKey`. App key = `(app, null, id)`,
  /// page key = `(page, pageId, id)` — app and page entries sharing a capId,
  /// and page entries with different pageIds sharing a capId, coexist.
  final Map<_ScopedCapabilityKey, _RegisteredCapability> _caps =
      <_ScopedCapabilityKey, _RegisteredCapability>{};

  /// Per-capability event pump subscriptions keyed by the same scope-aware
  /// key as [_caps] (unregister/dispose cancels them — otherwise the
  /// `await for` loops outlive the registration and keep forwarding frames
  /// for an unregistered capId).
  final Map<_ScopedCapabilityKey, StreamSubscription<DebugEvent>> _eventPumps =
      <_ScopedCapabilityKey, StreamSubscription<DebugEvent>>{};

  /// Legacy app-only debug view (R003-FF001 KD-2): contains ONLY app
  /// capability ids. Not a scoped identity source — scoped lookups go
  /// through [_caps] exclusively.
  final Set<String> _registeredIds = <String>{};
  bool _attached = false;
  int? _hubEpoch;
  bool _hubRunning = false;
  bool _startingHub = false;
  int _hubOperation = 0;
  bool _hubSelected = false;
  bool _stoppingHub = false;
  bool _cleanupPending = false;
  String? _operationId;
  Map<String, Object?>? _hubState;
  final _states = StreamController<Map<String, Object?>>.broadcast();
  final Map<String, _RegisteredCapability> _registrations = {};
  final Map<String, _RegisteredCapability> _closes = {};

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
  DebugAuthRequestHandler? _authRequestHandler;

  /// Registered app capability ids, in registration order (legacy app-only
  /// debug view — page capability ids are NOT listed; see KD-2).
  Set<String> get registeredIds => Set<String>.unmodifiable(_registeredIds);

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

  /// Detach the handler and drop all registered capabilities.
  Future<void> dispose() async {
    if (_startingHub ||
        _hubRunning ||
        _stoppingHub ||
        _cleanupPending ||
        _registrations.isNotEmpty) {
      throw StateError('Close hub registrations before disposing the bridge.');
    }
    _channel.setMethodCallHandler(null);
    _attached = false;
    _authRequestHandler = null;
    await _cancelEventPumps(_caps.keys.toList());
    _caps.clear();
    _registeredIds.clear();
    _closes.clear();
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

  /// Start the native plane (`plane.start`).
  ///
  /// [authPolicy] (R006-FF001, optional) selects the assembly-time
  /// authorization policy: omitted → the param stays absent from the
  /// channel payload (byte-compatible with 0.5.1, native assembles the
  /// default policy); non-null → serialized as its lowercase
  /// [AuthPolicy.wireName] and an unknown value fails fast natively with
  /// `invalid_arguments` (the plane is not mounted).
  ///
  /// Returns the bound URI, or `null` if the transport is connection-less.
  /// Native bind failure (EADDRINUSE) resurfaces as a [SocketException]
  /// shaped [PlatformException] (code [kErrorCodeBindFailed], errorCode=98)
  /// — FF002-3 maps it onto the R024 degradation catch.
  Future<Uri?> start({
    required Object address,
    required int port,
    Map<String, Object?> Function()? appMeta,
    AuthPolicy? authPolicy,
  }) async {
    final raw = await _channel.invokeMethod<dynamic>(kMethodPlaneStart, {
      'address': '$address',
      'port': port,
      if (appMeta != null) 'appMeta': appMeta(),
      if (authPolicy != null) kAuthPolicyArgName: authPolicy.wireName,
    });
    if (!_hubRunning && !_cleanupPending && _registrations.isEmpty)
      _hubSelected = false;
    final uri = (raw is Map) ? raw['uri'] : raw;
    return uri == null ? null : Uri.parse(uri as String);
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
      throw StateError('hub already started');
    if (!['ws', 'wss'].contains(hubUrl.scheme) ||
        hubUrl.host.isEmpty ||
        hubUrl.path != '/app' ||
        hubUrl.userInfo.isNotEmpty ||
        hubUrl.hasQuery ||
        hubUrl.hasFragment ||
        [deviceId, deviceName, appId, appName].any((v) => v.trim().isEmpty)) {
      throw ArgumentError('invalid hub configuration');
    }
    _startingHub = true;
    _hubSelected = true;
    final operation = ++_hubOperation;
    try {
      final result =
          await _channel.invokeMethod<dynamic>(kMethodPlaneStartHub, {
        if (_hubEpoch != null) kEngineEpoch: _hubEpoch,
        kHubUrl: hubUrl.toString(),
        kDeviceId: deviceId,
        kDeviceName: deviceName,
        kAppId: appId,
        kAppName: appName,
      });
      if (operation != _hubOperation) throw StateError('hub start superseded');
      final state = _parseHubState(result);
      final epoch = state[kEngineEpoch] as int;
      if (state[kOperationId] == null ||
          (_hubEpoch != null && _hubEpoch != epoch)) {
        throw StateError('invalid hub start identity');
      }
      _hubEpoch = epoch;
      _operationId = state[kOperationId] as String;
      _hubRunning = true;
      _publishState(state);
      try {
        // A successful native start after pending cleanup confirms the previous
        // lease has drained. The new operation needs fresh registration ids.
        if (_cleanupPending) await _finishStop();
        for (final entry in _caps.values.toList()) {
          if (operation != _hubOperation)
            throw StateError('hub start superseded');
          if (entry.hub && entry.registrationId == null && !entry.closing) {
            await _publishRegistration(entry, restoring: true);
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
    _hubState = state;
    _states.add(state);
  }

  /// Query the native owner, rejecting responses from superseded operations.
  Future<Map<String, Object?>> hubState() async {
    final operation = _hubOperation;
    final before = _hubState;
    final state = _parseHubState(
        await _channel.invokeMethod<Object?>(kMethodPlaneHubState, {
      if (_hubEpoch != null) kEngineEpoch: _hubEpoch,
      kOperationId: _operationId,
    }));
    if (operation != _hubOperation ||
        state[kOperationId] != _operationId ||
        (_hubEpoch != null && state[kEngineEpoch] != _hubEpoch))
      throw StateError('stale hub state');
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
    ++_hubOperation;
    _startingHub = false;
    _stoppingHub = true;
    _hubSelected = true;
    _cleanupPending = true;
    try {
      final result = await _channel.invokeMethod<Object?>(kMethodPlaneStopHub, {
        if (_hubEpoch != null) kEngineEpoch: _hubEpoch,
        if (_operationId != null) kOperationId: _operationId,
      });
      _hubRunning = false;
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
      await _finishStop();
      return null;
    } finally {
      _stoppingHub = false;
    }
  }

  Future<void> _finishStop() async {
    final cancellations = <Future<void>>[];
    for (final entry in _caps.values.where((e) => e.hub).toList()) {
      if (entry.closing) {
        cancellations.add(_forget(entry));
      } else {
        _registrations.remove(entry.registrationId);
        entry.registrationId = null;
        entry.active = false;
        if (entry.key.scopeType == CapabilityScopeType.app)
          _registeredIds.remove(entry.id);
      }
    }
    _cleanupPending = false;
    await Future.wait(cancellations);
  }

  // ---------------------------------------------------------------------------
  // Registry (forward)
  // ---------------------------------------------------------------------------

  /// Register [cap] (`capability.register`).
  ///
  /// [cap] must be a [BridgeCapability]-compatible [Capability]: its
  /// `resources` / `commands` declarations are serialized as Decl maps
  /// (**path is a JSON array**, PROTOCOL.md §2.3) and its `events` stream is
  /// collected once (D2) — each frame is forwarded upstream via
  /// `events.emit`. Its current `state()` snapshot is pushed eagerly so the
  /// native cached aggregate is warm from the start (§3.2.4).
  Future<void> register(BridgeCapability cap,
      {CapabilityScope scope = const CapabilityScope.app()}) async {
    // Defensive pageId guard (R003-FF001 KD-3): validation proper lives in
    // the `CapabilityScope.page()` factory (BF002) — this only rejects a
    // malformed page scope before any channel traffic.
    if (scope.type == CapabilityScopeType.page &&
        (scope.pageId == null || scope.pageId!.trim().isEmpty)) {
      throw ArgumentError.value(
        scope.pageId,
        'pageId',
        'must be a non-blank string for page capability scope',
      );
    }
    final key = _ScopedCapabilityKey.fromScope(scope, cap.id);
    if (_caps.containsKey(key)) {
      throw StateError('Capability already registered: $key');
    }
    final entry = _RegisteredCapability(cap, scope, hub: _hubSelected);
    if (_hubSelected) {
      await _registerHub(entry);
      return;
    }

    await _channel.invokeMethod<void>(
        kMethodCapabilityRegister, entry.declaration);
    _caps[key] = entry;
    // KD-2: legacy app-only debug view — page capability ids never enter.
    if (scope.type == CapabilityScopeType.app) {
      _registeredIds.add(cap.id);
    }

    cap.bindScope(scope);
    _startEventPump(entry);
    unawaited(pushState(cap.id, cap.state(), scope: scope));
  }

  /// Prepare a hub capability on the attached engine, even before [startHub].
  Future<void> registerHub(BridgeCapability cap,
      {CapabilityScope scope = const CapabilityScope.app()}) async {
    _hubSelected = true;
    await register(cap, scope: scope);
  }

  Future<void> _registerHub(_RegisteredCapability entry) async {
    if (_stoppingHub || _cleanupPending) throw StateError('hub_closing');
    final operation = _hubOperation;
    if (_hubEpoch == null) {
      final description = _requiredMap(
          await _channel.invokeMethod<Object?>(kMethodEngineDescribe),
          'engine.describe');
      final epoch = description[kEngineEpoch];
      if (operation != _hubOperation ||
          epoch is! int ||
          epoch < 1 ||
          (_hubEpoch != null && _hubEpoch != epoch)) {
        throw StateError('invalid or superseded engine description');
      }
      _hubEpoch = epoch;
    }
    if (_caps.containsKey(entry.key))
      throw StateError('Capability already registered: ${entry.key}');
    _caps[entry.key] = entry;
    await _publishRegistration(entry);
  }

  Future<void> _publishRegistration(_RegisteredCapability entry,
      {bool restoring = false}) async {
    final epoch = _hubEpoch!;
    final id = _newRegistrationId();
    final operation = _hubOperation;
    entry.cap.bindScope(entry.scope);
    entry.registrationId = id;
    _registrations[id] = entry;
    String outcome;
    try {
      final raw = _requiredMap(
          await _channel.invokeMethod<Object?>(kMethodCapabilityRegister, {
            ...entry.declaration,
            kEngineEpoch: epoch,
            kRegistrationId: id,
            kEventToken: id,
          }),
          'capability.register');
      if (raw['status'] != kRegistrationCommitted || raw[kEventToken] != id) {
        throw StateError('unconfirmed registration');
      }
      outcome = kRegistrationCommitted;
    } catch (_) {
      outcome = await _resolveNative(id, epoch);
    }
    if (!identical(_registrations[id], entry) ||
        (_cleanupPending && operation != _hubOperation)) {
      throw RegistrationIndeterminate(id);
    }
    if (outcome == kRegistrationAborted && restoring) {
      _registrations.remove(id);
      entry.registrationId = null;
    } else {
      await _applyOutcome(id, entry, outcome);
    }
    if (outcome == kRegistrationAborted)
      throw StateError('registration_aborted');
    if (outcome != kRegistrationCommitted) throw RegistrationIndeterminate(id);
  }

  Future<String> _resolveNative(String id, int epoch) async {
    try {
      final raw = await _channel.invokeMethod<Object?>(
          kMethodCapabilityResolveOrAbort,
          {kRegistrationId: id, kEngineEpoch: epoch});
      final status = raw is Map ? raw['status'] : null;
      if (status == kRegistrationCommitted || status == kRegistrationAborted)
        return status as String;
      return kRegistrationIndeterminate;
    } on PlatformException catch (error) {
      if (error.code == 'registration_closed') rethrow;
      return kRegistrationIndeterminate;
    } on MissingPluginException {
      return kRegistrationIndeterminate;
    }
  }

  /// Query the original native registration without re-executing a command.
  Future<String> resolveRegistration(String registrationId) async {
    final entry = _registrations[registrationId];
    if (entry == null) throw StateError('unknown registration');
    final outcome = await _resolveNative(registrationId, _hubEpoch!);
    if (!identical(_registrations[registrationId], entry))
      throw StateError('superseded registration');
    await _applyOutcome(registrationId, entry, outcome);
    return outcome;
  }

  Future<void> _applyOutcome(
      String id, _RegisteredCapability entry, String outcome) async {
    if (outcome == kRegistrationAborted) {
      await _forget(entry);
    } else if (outcome == kRegistrationCommitted &&
        !entry.active &&
        !entry.closing &&
        !_cleanupPending) {
      entry.active = true;
      if (entry.key.scopeType == CapabilityScopeType.app)
        _registeredIds.add(entry.id);
      if (!_eventPumps.containsKey(entry.key)) _startEventPump(entry);
    }
  }

  Future<void> _forget(_RegisteredCapability entry) async {
    if (!identical(_caps[entry.key], entry)) return;
    _caps.remove(entry.key);
    _closes.removeWhere((_, target) => identical(target, entry));
    _registrations.remove(entry.registrationId);
    entry.registrationId = null;
    entry.active = false;
    if (entry.key.scopeType == CapabilityScopeType.app)
      _registeredIds.remove(entry.id);
    await _cancelEventPumps([entry.key]);
  }

  /// First phase hides native registration without waiting for active handlers.
  Future<String> closeBegin(String id, {CapabilityScope? scope}) async {
    final epoch = _hubEpoch;
    if (epoch == null) throw StateError('hub not started');
    final effective = scope ?? const CapabilityScope.app();
    final key = _ScopedCapabilityKey.fromScope(effective, id);
    final entry = _caps[key];
    if (entry == null || (entry.hub && entry.registrationId == null))
      throw StateError('capability not registered');
    entry.closing = true;
    final result =
        await _channel.invokeMethod<dynamic>(kMethodCapabilityCloseBegin, {
      'capId': id,
      if (entry.registrationId != null) kRegistrationId: entry.registrationId,
      'scope': effective.type.name,
      if (effective.pageId != null) 'pageId': effective.pageId,
      kEngineEpoch: epoch,
      if (Zone.current[_invocationZoneKey] != null)
        kInvocationId: Zone.current[_invocationZoneKey],
    });
    if (_hubEpoch != epoch ||
        !identical(_caps[key], entry) ||
        result is! Map ||
        result[kCloseId] is! String ||
        (result[kCloseId] as String).isEmpty)
      throw StateError('invalid close result');
    final closeId = result[kCloseId] as String;
    _closes[closeId] = entry;
    return closeId;
  }

  /// Second phase removes local handlers only after native confirms drain.
  Future<void> closeAwait(String closeId) async {
    final epoch = _hubEpoch;
    final entry = _closes[closeId];
    if (epoch == null || entry == null) throw StateError('unknown close');
    final response =
        await _channel.invokeMethod<Object?>(kMethodCapabilityCloseAwait, {
      kCloseId: closeId,
      kEngineEpoch: epoch,
      if (Zone.current[_invocationZoneKey] != null)
        kInvocationId: Zone.current[_invocationZoneKey],
    });
    if (response != null) throw StateError('unconfirmed close');
    if (identical(_closes[closeId], entry)) await _forget(entry);
  }

  /// Unregister the capability with [id] (`capability.unregister`).
  ///
  /// [scope] defaults to app-only (KD-4): the legacy `unregister(id)` call
  /// removes ONLY the `(app, id)` entry — a page capability sharing the same
  /// capId is never touched. Passing a page scope removes exactly that
  /// scope-aware key.
  Future<void> unregister(String id, {CapabilityScope? scope}) async {
    final effective = scope ?? const CapabilityScope.app();
    final key = _ScopedCapabilityKey.fromScope(effective, id);
    final entry = _caps[key];
    if (entry != null && entry.hub && entry.registrationId == null) {
      await _forget(entry);
      return;
    }
    if (_hubSelected && _hubEpoch != null) {
      final closeId = await closeBegin(id, scope: effective);
      await closeAwait(closeId);
      return;
    }
    await _channel.invokeMethod<void>(kMethodCapabilityUnregister, {
      'capId': id,
      'scope': effective.type.name,
      if (effective.pageId != null) 'pageId': effective.pageId,
    });
    _caps.remove(key);
    if (effective.type == CapabilityScopeType.app) {
      _registeredIds.remove(id);
    }
    await _cancelEventPumps([key]);
  }

  /// Forward one event frame upstream (`events.emit`).
  ///
  /// The Dart-side `sequence` value is discarded — the native bus assigns the
  /// global monotonic sequence (PROTOCOL.md §3.1). [scope] overrides the
  /// registration-time scope snapshot; when omitted, the first registration
  /// matching [capId] (app entries first) supplies the scope identity.
  /// In hub mode callers must pass the identity captured for their registration.
  CapabilityEventBinding eventBinding(String capId, {CapabilityScope? scope}) {
    final epoch = _hubEpoch;
    final key = _ScopedCapabilityKey.fromScope(
        scope ?? const CapabilityScope.app(), capId);
    final entry = _caps[key];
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
    final entry = _caps[key];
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
  /// (`capability.state.update`, design §3.2.4 — no runBlocking pull).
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
    for (final entry in _caps.entries) {
      if (entry.value.id != capId) continue;
      final key = entry.key;
      if (key.scopeType == CapabilityScopeType.app) {
        return const CapabilityScope.app();
      }
    }
    for (final entry in _caps.entries) {
      if (entry.value.id != capId) continue;
      final key = entry.key;
      if (key.pageId case final pageId?) {
        return CapabilityScope.page(pageId: pageId);
      }
    }
    return null;
  }

  // ---------------------------------------------------------------------------
  // Authorization (forward + native pending callback)
  // ---------------------------------------------------------------------------

  /// Register or clear the native -> Dart pending authorization handler.
  void setAuthorizationHandler(DebugAuthRequestHandler? handler) {
    _authRequestHandler = handler;
  }

  /// Approve a pending authorization request.
  Future<DebugAuthClaim?> approveAuthorization(
    String requestId, {
    Duration? ttl,
    String? clientLabel,
  }) async {
    final raw = await _channel.invokeMethod<dynamic>(kMethodAuthApprove, {
      'requestId': requestId,
      if (ttl != null) 'ttlSeconds': ttl.inSeconds,
      if (clientLabel != null) 'clientLabel': clientLabel,
    });
    return raw == null ? null : DebugAuthClaim.fromChannel(raw);
  }

  /// Deny a pending authorization request.
  Future<void> denyAuthorization(String requestId, {String? reason}) async {
    await _channel.invokeMethod<void>(kMethodAuthDeny, {
      'requestId': requestId,
      if (reason != null) 'reason': reason,
    });
  }

  /// Revoke a single token or all tokens.
  Future<void> revokeAuthorization({String? tokenId, bool all = false}) async {
    if (tokenId == null && !all) {
      throw ArgumentError(
          'Either tokenId must be provided or all must be true.');
    }
    await _channel.invokeMethod<void>(kMethodAuthRevoke, {
      if (tokenId != null) 'tokenId': tokenId,
      if (all) 'all': true,
    });
  }

  /// Read the current authorization status.
  Future<DebugAuthStatus> authorizationStatus({String? requestId}) async {
    final raw = await _channel.invokeMethod<dynamic>(kMethodAuthStatus, {
      if (requestId != null) 'requestId': requestId,
    });
    return DebugAuthStatus.fromChannel(raw);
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
            state[kOperationId] == _operationId) {
          _publishState(state);
        }
        return null;
      case kMethodCapabilityInvoke:
        return _handleCapabilityInvoke(call);
      case kMethodCapabilityStatePull:
        return _handleCapabilityStatePull(call);
      case kMethodAuthRequest:
        return _handleAuthRequest(call);
      default:
        throw MissingPluginException(call.method);
    }
  }

  Future<void> _handleAuthRequest(MethodCall call) async {
    final handler = _authRequestHandler;
    if (handler == null) {
      return;
    }
    try {
      await handler(DebugAuthRequest.fromChannel(call.arguments));
    } catch (_) {
      // Auth pending is intentionally independent from capability.invoke fill-in
      // semantics; native owns pending expiry and status transitions.
    }
  }

  Future<void> _handleCapabilityInvoke(MethodCall call) async {
    final args =
        (call.arguments as Map<Object?, Object?>).cast<String, Object?>();
    final reqId = args['reqId'] as int;
    final capId = args['capId'] as String;
    final routeKind = args['routeKind'] as String;
    final routeIndex = args['routeIndex'] as int;
    // KD-4: a missing `scope` field is the legacy format — routed as the app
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
      final entry = _caps[key];
      if ((entry?.hub == true || registrationId != null || epoch != null) &&
          (registrationId == null ||
              epoch != _hubEpoch ||
              entry?.registrationId != registrationId ||
              (key.scopeType == CapabilityScopeType.page &&
                  (invocationId == null || invocationId.isEmpty)))) {
        throw RouteFailure(
            410, 'page_capability_gone', 'Registration is unavailable.');
      }
      final cap = _caps[key];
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

  /// Fill one reverse invoke back to native (`capability.invoke.result`).
  ///
  /// Exactly one of [result] / [error] is present — the single construction
  /// site of the fill-in payload (previously three near-identical copies).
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
    // Same legacy-compatible routing as `capability.invoke` (KD-4): missing
    // `scope` reads the app entry.
    final scopeName = args['scope'] as String?;
    final pageId = args['pageId'] as String?;
    final key = _routeKeyFromPayload(scopeName, pageId, capId);
    if ((_caps[key]?.hub == true ||
            args.containsKey(kRegistrationId) ||
            args.containsKey(kEngineEpoch)) &&
        (args[kEngineEpoch] != _hubEpoch ||
            args[kRegistrationId] is! String ||
            _caps[key]?.registrationId != args[kRegistrationId])) {
      throw PlatformException(
          code: 'page_capability_gone',
          message: 'Registration is unavailable.');
    }
    final state = _caps[key]?.state() ?? const <String, Object?>{};
    await _channel.invokeMethod<void>(kMethodCapabilityStateResult, {
      'reqId': reqId,
      'state': state,
      if (args[kRegistrationId] != null) kRegistrationId: args[kRegistrationId],
      if (args[kEngineEpoch] != null) kEngineEpoch: args[kEngineEpoch],
    });
    return null;
  }

  /// Build the lookup key from a native→Dart payload (KD-4): a missing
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
      // D2 single-subscription: the producer's events stream was already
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

/// Scope-aware local registry key (R003-FF001 KD-1) — field-for-field
/// isomorphic with the R003-BF005 Kotlin `ScopedCapabilityKey(scope,
/// pageId?, capabilityId)`. App key = `(app, null, id)`; page key =
/// `(page, pageId, id)`. `pageName` is NOT part of the key (display metadata
/// only).
class _ScopedCapabilityKey {
  const _ScopedCapabilityKey({
    required this.scopeType,
    required this.pageId,
    required this.capId,
  });

  factory _ScopedCapabilityKey.fromScope(CapabilityScope scope, String capId) =>
      _ScopedCapabilityKey(
        scopeType: scope.type,
        pageId: scope.pageId,
        capId: capId,
      );

  final CapabilityScopeType scopeType;
  final String? pageId;
  final String capId;

  @override
  bool operator ==(Object other) =>
      identical(this, other) ||
      other is _ScopedCapabilityKey &&
          other.scopeType == scopeType &&
          other.pageId == pageId &&
          other.capId == capId;

  @override
  int get hashCode => Object.hash(scopeType, pageId, capId);

  @override
  String toString() =>
      '(scope: ${scopeType.name}, pageId: $pageId, capId: $capId)';
}

/// Registration-time snapshot backing reverse-invoke lookup.
class _RegisteredCapability {
  _RegisteredCapability(this.cap, this.scope, {required this.hub})
      : key = _ScopedCapabilityKey.fromScope(scope, cap.id),
        resources = List.unmodifiable(cap.resources),
        commands = List.unmodifiable(cap.commands);

  final BridgeCapability cap;
  final CapabilityScope scope;
  final _ScopedCapabilityKey key;
  String get id => key.capId;
  final bool hub;
  String? registrationId;
  bool active = false;
  bool closing = false;
  final List<Resource> resources;
  final List<Command> commands;
  Map<String, Object?> state() => cap.state();
  late final Map<String, Object?> declaration = {
    'capId': id,
    'scope': scope.type.name,
    if (scope.pageId != null) 'pageId': scope.pageId,
    if (scope.pageName != null) 'pageName': scope.pageName,
    'resources': [
      for (final r in resources)
        {
          'method': r.method,
          'path': List<String>.of(r.path),
          if (r.description != null) 'description': r.description
        }
    ],
    'commands': [
      for (final c in commands)
        {
          'method': c.method,
          'path': List<String>.of(c.path),
          if (c.description != null) 'description': c.description
        }
    ],
  };
}

Map<String, Object?> _requiredMap(Object? raw, String label) {
  if (raw is! Map) {
    throw ArgumentError('$label payload must be a map.');
  }
  return raw.cast<String, Object?>();
}

String _requiredString(Map<String, Object?> args, String key) {
  final value = args[key];
  if (value is String && value.isNotEmpty) {
    return value;
  }
  throw ArgumentError('Missing required string field: $key.');
}

String? _optionalString(Object? value) => value is String ? value : null;

int? _optionalInt(Object? value) => value is int ? value : null;

DateTime? _optionalDateTime(Object? value) {
  if (value is DateTime) {
    return value;
  }
  if (value is int) {
    return DateTime.fromMillisecondsSinceEpoch(value, isUtc: true);
  }
  if (value is String) {
    return DateTime.tryParse(value);
  }
  return null;
}
