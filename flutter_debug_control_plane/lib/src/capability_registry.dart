part of 'native_control_plane_bridge.dart';

/// Registration state for one engine, shared by forward calls and reverse dispatch.
class _CapabilityRegistry {
  _CapabilityRegistry(this.bridge);

  final NativeControlPlaneBridge bridge;
  final Map<_ScopedCapabilityKey, _RegisteredCapability> byScope = {};
  final Set<String> appIds = {};
  final Map<String, _RegisteredCapability> _registrations = {};
  final Map<String, _RegisteredCapability> _closes = {};

  bool get hasRegistrations => _registrations.isNotEmpty;
  bool get hasCloses => _closes.isNotEmpty;

  void clear() {
    byScope.clear();
    appIds.clear();
    _registrations.clear();
    _closes.clear();
  }

  Future<void> register(BridgeCapability cap,
      {CapabilityScope scope = const CapabilityScope.app()}) async {
    if (scope.type == CapabilityScopeType.page &&
        (scope.pageId == null || scope.pageId!.trim().isEmpty)) {
      throw ArgumentError.value(
        scope.pageId,
        'pageId',
        'must be a non-blank string for page capability scope',
      );
    }
    final key = _ScopedCapabilityKey.fromScope(scope, cap.id);
    if (byScope.containsKey(key)) {
      throw StateError('Capability already registered: $key');
    }
    final entry = _RegisteredCapability(cap, scope, hub: bridge._hubSelected);
    if (bridge._hubSelected) {
      await registerHub(entry);
      return;
    }

    await bridge._channel
        .invokeMethod<void>(kMethodCapabilityRegister, entry.declaration);
    byScope[key] = entry;
    if (scope.type == CapabilityScopeType.app) {
      appIds.add(cap.id);
    }

    cap.bindScope(scope);
    bridge._startEventPump(entry);
    unawaited(bridge.pushState(cap.id, cap.state(), scope: scope));
  }

  Future<void> unregister(String id, {CapabilityScope? scope}) async {
    final effective = scope ?? const CapabilityScope.app();
    final key = _ScopedCapabilityKey.fromScope(effective, id);
    final entry = byScope[key];
    if (entry != null && entry.hub && entry.registrationId == null) {
      await forget(entry);
      return;
    }
    if (bridge._hubSelected && bridge._hubEpoch != null) {
      final closeId = await bridge.closeBegin(id, scope: effective);
      await bridge.closeAwait(closeId);
      return;
    }
    await bridge._channel.invokeMethod<void>(kMethodCapabilityUnregister, {
      'capId': id,
      'scope': effective.type.name,
      if (effective.pageId != null) 'pageId': effective.pageId,
    });
    byScope.remove(key);
    if (effective.type == CapabilityScopeType.app) {
      appIds.remove(id);
    }
    await bridge._cancelEventPumps([key]);
  }

  Future<void> finishStop() async {
    final cancellations = <Future<void>>[];
    for (final entry in byScope.values.where((e) => e.hub).toList()) {
      if (entry.closing) {
        cancellations.add(forget(entry));
      } else {
        _registrations.remove(entry.registrationId);
        entry.registrationId = null;
        entry.active = false;
        if (entry.key.scopeType == CapabilityScopeType.app)
          appIds.remove(entry.id);
      }
    }
    bridge._cleanupPending = false;
    await Future.wait(cancellations);
  }

  Future<void> registerHub(_RegisteredCapability entry) async {
    if (bridge._stoppingHub || bridge._cleanupPending)
      throw StateError('hub_closing');
    final operation = bridge._hubOperation;
    if (bridge._hubEpoch == null) await bridge._describeEngine(operation);
    if (operation != bridge._hubOperation)
      throw StateError('registration superseded');
    if (byScope.containsKey(entry.key))
      throw StateError('Capability already registered: ${entry.key}');
    byScope[entry.key] = entry;
    await publish(entry);
  }

  Future<void> publish(_RegisteredCapability entry,
      {bool restoring = false}) async {
    final epoch = bridge._hubEpoch!;
    final id = bridge._newRegistrationId();
    final operation = bridge._hubOperation;
    entry.cap.bindScope(entry.scope);
    entry.registrationId = id;
    _registrations[id] = entry;
    String outcome;
    try {
      final raw = _requiredMap(
          await bridge._channel
              .invokeMethod<Object?>(kMethodCapabilityRegister, {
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
        (bridge._cleanupPending && operation != bridge._hubOperation)) {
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
      final raw = await bridge._channel.invokeMethod<Object?>(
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
    final outcome = await _resolveNative(registrationId, bridge._hubEpoch!);
    if (!identical(_registrations[registrationId], entry))
      throw StateError('superseded registration');
    await _applyOutcome(registrationId, entry, outcome);
    return outcome;
  }

  Future<void> _applyOutcome(
      String id, _RegisteredCapability entry, String outcome) async {
    if (outcome == kRegistrationAborted) {
      await forget(entry);
    } else if (outcome == kRegistrationCommitted &&
        !entry.active &&
        !entry.closing &&
        !bridge._cleanupPending) {
      entry.active = true;
      if (entry.key.scopeType == CapabilityScopeType.app) appIds.add(entry.id);
      if (!bridge._eventPumps.containsKey(entry.key))
        bridge._startEventPump(entry);
    }
  }

  Future<void> forget(_RegisteredCapability entry) async {
    if (!identical(byScope[entry.key], entry)) return;
    byScope.remove(entry.key);
    _closes.removeWhere((_, target) => identical(target, entry));
    _registrations.remove(entry.registrationId);
    entry.registrationId = null;
    entry.active = false;
    if (entry.key.scopeType == CapabilityScopeType.app) appIds.remove(entry.id);
    await bridge._cancelEventPumps([entry.key]);
  }

  /// First phase hides native registration without waiting for active handlers.
  Future<String> closeBegin(String id, {CapabilityScope? scope}) async {
    final epoch = bridge._hubEpoch;
    if (epoch == null) throw StateError('hub not started');
    final effective = scope ?? const CapabilityScope.app();
    final key = _ScopedCapabilityKey.fromScope(effective, id);
    final entry = byScope[key];
    if (entry == null || (entry.hub && entry.registrationId == null))
      throw StateError('capability not registered');
    entry.closing = true;
    final result = await bridge._channel
        .invokeMethod<dynamic>(kMethodCapabilityCloseBegin, {
      'capId': id,
      if (entry.registrationId != null) kRegistrationId: entry.registrationId,
      'scope': effective.type.name,
      if (effective.pageId != null) 'pageId': effective.pageId,
      kEngineEpoch: epoch,
      if (Zone.current[NativeControlPlaneBridge._invocationZoneKey] != null)
        kInvocationId:
            Zone.current[NativeControlPlaneBridge._invocationZoneKey],
    });
    if (bridge._hubEpoch != epoch ||
        !identical(byScope[key], entry) ||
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
    final epoch = bridge._hubEpoch;
    final entry = _closes[closeId];
    if (epoch == null || entry == null) throw StateError('unknown close');
    final response = await bridge._channel
        .invokeMethod<Object?>(kMethodCapabilityCloseAwait, {
      kCloseId: closeId,
      kEngineEpoch: epoch,
      if (Zone.current[NativeControlPlaneBridge._invocationZoneKey] != null)
        kInvocationId:
            Zone.current[NativeControlPlaneBridge._invocationZoneKey],
    });
    if (response != null) throw StateError('unconfirmed close');
    if (identical(_closes[closeId], entry)) await forget(entry);
  }
}

/// Page names are display metadata. Identity uses scope, page ID and capability ID.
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
