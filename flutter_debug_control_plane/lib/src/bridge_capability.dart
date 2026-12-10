import 'capability.dart';
import 'debug_event.dart';

/// Adapts a Dart capability for native registration. Handlers execute in Dart.
class BridgeCapability implements Capability {
  /// Wrap a business capability for registration.
  BridgeCapability(this._inner);

  final Capability _inner;
  bool _eventsTaken = false;
  CapabilityScope? _boundScope;

  /// Scope assigned at registration, or null until the bridge binds it.
  CapabilityScope? get boundScope => _boundScope;

  /// Record the scope used by the bridge for this registration.
  void bindScope(CapabilityScope scope) {
    _boundScope = scope;
  }

  @override
  String get id => _inner.id;

  @override
  List<Resource> get resources => _inner.resources;

  @override
  List<Command> get commands => _inner.commands;

  @override
  Map<String, Object?> state() => _inner.state();

  /// Reading this getter consumes the single opportunity to obtain the stream,
  /// even if the caller never listens. Subsequent reads throw [StateError].
  @override
  Stream<DebugEvent> get events {
    if (_eventsTaken) {
      throw StateError(
        'BridgeCapability.events is single-subscription (D2): '
        'already collected for capability "${id}".',
      );
    }
    _eventsTaken = true;
    return _inner.events;
  }
}
