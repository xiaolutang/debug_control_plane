import 'debug_event.dart';

enum CapabilityScopeType {
  app,

  page,
}

/// Registration identity. The page name is display metadata.
class CapabilityScope {
  const CapabilityScope.app()
      : type = CapabilityScopeType.app,
        pageId = null,
        pageName = null,
        revision = null;

  const CapabilityScope._({
    required this.type,
    required this.pageId,
    required this.pageName,
    required this.revision,
  });

  factory CapabilityScope.page({
    String? pageId,
    String? pageName,
    int? revision,
  }) {
    if (pageId == null || pageId.trim().isEmpty) {
      throw ArgumentError.value(
        pageId,
        'pageId',
        'must be a non-blank string for page capability scope',
      );
    }
    return CapabilityScope._(
      type: CapabilityScopeType.page,
      pageId: pageId,
      pageName: pageName,
      revision: revision,
    );
  }

  final CapabilityScopeType type;

  final String? pageId;

  final String? pageName;

  final int? revision;

  @override
  bool operator ==(Object other) =>
      identical(this, other) ||
      other is CapabilityScope &&
          other.type == type &&
          other.pageId == pageId &&
          other.pageName == pageName &&
          other.revision == revision;

  @override
  int get hashCode => Object.hash(type, pageId, pageName, revision);
}

class RouteContext {
  const RouteContext({
    required this.pathParams,
    required this.body,
    required this.request,
  });

  final Map<String, String> pathParams;

  final Map<String, Object?> body;

  /// Transport-specific request handle, when available.
  final Object? request;
}

class Resource {
  const Resource({
    required this.method,
    required this.path,
    required this.handler,
    this.description,
  });

  final String method;

  /// Segments may include named parameters such as `{id}`.
  final List<String> path;

  final Future<Map<String, Object?>> Function(RouteContext ctx) handler;

  final String? description;
}

class Command {
  const Command({
    required this.method,
    required this.path,
    required this.handler,
    this.description,
  });

  final String method;

  /// Segments may include named parameters such as `{id}`.
  final List<String> path;

  final Future<Map<String, Object?>> Function(RouteContext ctx) handler;

  final String? description;
}

/// Declares the routes, events and state exposed by a capability.
abstract interface class Capability {
  String get id;

  List<Resource> get resources;

  List<Command> get commands;

  /// The bridge subscribes once per registration.
  Stream<DebugEvent> get events;

  Map<String, Object?> state();
}

abstract interface class ScopedCapability implements Capability {
  CapabilityScope get scope;
}

/// Capabilities without an explicit scope use the application scope.
extension CapabilityScopeDefault on Capability {
  CapabilityScope get scope {
    final capability = this;
    if (capability is ScopedCapability) {
      return capability.scope;
    }
    return const CapabilityScope.app();
  }
}
