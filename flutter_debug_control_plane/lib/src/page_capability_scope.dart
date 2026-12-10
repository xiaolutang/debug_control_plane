import 'capability.dart';

import 'bridge_capability.dart';
import 'native_control_plane_bridge.dart';

/// Registers capabilities belonging to one Flutter page.
/// Call [registerAll] on entry and await [dispose] when closing the page.
final class PageCapabilityScope {
  /// Create a page scope with a stable, non-blank [pageId].
  PageCapabilityScope({
    required NativeControlPlaneBridge bridge,
    required String pageId,
    String? pageName,
  })  : _bridge = bridge,
        _scope = CapabilityScope.page(pageId: pageId, pageName: pageName);

  final NativeControlPlaneBridge _bridge;
  final CapabilityScope _scope;

  /// Successful registrations in declaration order.
  final List<String> _registeredCapIds = <String>[];

  bool _disposed = false;

  /// The stable page identity used in every payload and registry key.
  String get pageId => _scope.pageId!;

  /// Number of capabilities currently registered under this page's scope.
  ///
  /// During a partially failed [registerAll] this reflects the actually
  /// successful subset.
  int get registeredCount => _registeredCapIds.length;

  /// Whether [dispose] has completed for this scope (terminal state — the
  /// scope cannot be revived).
  bool get isDisposed => _disposed;

  /// An identical sequence of IDs is idempotent. Duplicate or overlapping IDs
  /// are rejected before sending. If a registration fails partway through,
  /// earlier successful registrations remain available for [dispose].
  Future<void> registerAll(List<BridgeCapability> capabilities) async {
    if (_disposed) {
      throw StateError(
        'PageCapabilityScope($pageId) is disposed; '
        'cannot register capabilities.',
      );
    }
    final seen = <String>{};
    for (final cap in capabilities) {
      if (!seen.add(cap.id)) {
        throw StateError(
          'Duplicate capability id "${cap.id}" inside the input list '
          'for page "$pageId".',
        );
      }
    }
    final current = List<String>.of(_registeredCapIds);
    var sameSequence = current.length == capabilities.length;
    for (var i = 0; sameSequence && i < current.length; i++) {
      if (current[i] != capabilities[i].id) sameSequence = false;
    }
    if (sameSequence) {
      // Idempotent replay of the identical list — no-op, zero messages.
      return;
    }
    for (final capId in capabilities) {
      if (current.contains(capId.id)) {
        throw StateError(
          'Capability "$capId" is already registered for page "$pageId"; '
          'incremental registration is not supported.',
        );
      }
    }

    for (final cap in capabilities) {
      try {
        await _bridge.register(cap, scope: _scope);
      } catch (error) {
        throw StateError(
          'Failed to register capability "${cap.id}" for page "$pageId": '
          '$error. Successfully registered before the failure: '
          '${current.isEmpty ? '<none>' : current.join(', ')}',
        );
      }
      current.add(cap.id);
      _registeredCapIds.add(cap.id);
    }
  }

  /// Unregister this page’s capabilities. Subsequent calls do nothing.
  Future<void> dispose() async {
    if (_disposed) {
      return;
    }
    _disposed = true;
    for (final capId in List<String>.of(_registeredCapIds)) {
      await _bridge.unregister(capId, scope: _scope);
    }
    _registeredCapIds.clear();
  }
}
