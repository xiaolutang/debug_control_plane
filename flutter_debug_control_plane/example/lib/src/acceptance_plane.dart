import 'dart:io';

import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';

import 'legacy_http/control_plane.dart';
import 'legacy_http/http_sse_transport.dart';

typedef AcceptanceRequestLogSink = void Function(AcceptanceRequestLogEntry);

/// No-authorization acceptance plane (R008-BF021): the plane mounts a bare
/// `ControlPlane` (no auth manager) and exposes the fixed 4-capability set
/// for unguarded acceptance traffic. Request logs flow through a single
/// sink channel.
class AcceptancePlane {
  AcceptancePlane({AcceptanceRequestLogSink? onRequestLog})
      : _onRequestLog = onRequestLog;

  final AcceptanceRequestLogSink? _onRequestLog;
  int _logSequence = 0;

  ControlPlane? _plane;
  Uri? _endpoint;

  Uri? get endpoint => _endpoint;

  bool get isRunning => _endpoint != null;

  Future<Uri> startDartPlane({
    Object? address,
    int port = 0,
  }) async {
    if (_endpoint != null) return _endpoint!;

    final transport = HttpSseTransport();
    final plane = ControlPlane(
      transport: transport,
      appMeta: () => <String, Object?>{
        'app': 'flutter-auth-acceptance-app',
        'deviceId': 'acceptance-simulator',
        'deviceName': 'Acceptance Simulator',
        'platform': Platform.operatingSystem,
      },
    );
    for (final capability in buildCapabilities()) {
      plane.register(capability);
    }

    final bound = await plane.start(
      address: address ?? InternetAddress.loopbackIPv4,
      port: port,
    );
    if (bound == null) {
      throw StateError('HttpSseTransport did not return an endpoint.');
    }
    _plane = plane;
    _endpoint = bound;
    _record(
      method: 'SYSTEM',
      route: '/plane/start',
      statusCode: 200,
      result: 'plane_started',
      message: bound.toString(),
    );
    return bound;
  }

  Future<void> stop() async {
    final plane = _plane;
    _plane = null;
    _endpoint = null;
    await plane?.stop();
  }

  List<Capability> buildCapabilities() => <Capability>[
        _EchoCapability(this),
        _DeviceInfoCapability(this, () => _endpoint),
        _SecureActionCapability(this),
        _ErrorCaseCapability(this),
      ];

  void _record({
    required String method,
    required String route,
    required int statusCode,
    required String result,
    String? capability,
    String? message,
  }) {
    _onRequestLog?.call(AcceptanceRequestLogEntry(
      sequence: _logSequence++,
      timestamp: DateTime.now(),
      method: method,
      route: route,
      statusCode: statusCode,
      capability: capability,
      result: result,
      message: message,
    ));
  }
}

class AcceptanceRequestLogEntry {
  const AcceptanceRequestLogEntry({
    required this.sequence,
    required this.timestamp,
    required this.method,
    required this.route,
    required this.statusCode,
    required this.result,
    this.capability,
    this.message,
  });

  final int sequence;
  final DateTime timestamp;
  final String method;
  final String route;
  final int statusCode;
  final String result;
  final String? capability;
  final String? message;

  /// Returns a copy with [sequence] overridden.
  ///
  /// Used by the controller to re-stamp the controller-global sequence on
  /// entries arriving from independent channel-scoped counters (native mode
  /// has two active log channels; R002-FF003 real-device fix).
  AcceptanceRequestLogEntry copyWith({int? sequence}) =>
      AcceptanceRequestLogEntry(
        sequence: sequence ?? this.sequence,
        timestamp: timestamp,
        method: method,
        route: route,
        statusCode: statusCode,
        capability: capability,
        result: result,
        message: message,
      );

  Map<String, Object?> toJson() => <String, Object?>{
        'sequence': sequence,
        'timestamp': timestamp.toUtc().toIso8601String(),
        'method': method,
        'route': route,
        if (capability != null) 'capability': capability,
        'statusCode': statusCode,
        'result': result,
        if (message != null) 'message': message,
      };
}

abstract class _AcceptanceCapability implements Capability {
  _AcceptanceCapability(this._plane);

  final AcceptancePlane _plane;

  @override
  Stream<DebugEvent> get events => const Stream<DebugEvent>.empty();

  void recordCapabilityLog({
    required String method,
    required String route,
    required int statusCode,
    required String result,
    String? message,
  }) {
    _plane._record(
      method: method,
      route: route,
      statusCode: statusCode,
      result: result,
      capability: id,
      message: message,
    );
  }
}

class _EchoCapability extends _AcceptanceCapability {
  _EchoCapability(super.plane);

  @override
  String get id => 'debug.echo';

  @override
  List<Resource> get resources => const <Resource>[];

  @override
  List<Command> get commands => <Command>[
        Command(
          method: 'POST',
          path: const ['debug', 'echo'],
          description: 'Returns the posted payload for acceptance testing.',
          handler: (ctx) async {
            recordCapabilityLog(
              method: 'POST',
              route: '/debug/echo',
              statusCode: 200,
              result: 'allowed',
            );
            return <String, Object?>{
              'ok': true,
              'capability': id,
              'payload': ctx.body,
            };
          },
        ),
      ];

  @override
  Map<String, Object?> state() => const <String, Object?>{};
}

class _DeviceInfoCapability extends _AcceptanceCapability {
  _DeviceInfoCapability(super.plane, this._endpoint);

  final Uri? Function() _endpoint;

  @override
  String get id => 'debug.deviceInfo';

  @override
  List<Resource> get resources => <Resource>[
        Resource(
          method: 'GET',
          path: const ['debug', 'device-info'],
          description: 'Returns fixed acceptance app device metadata.',
          handler: (_) async {
            recordCapabilityLog(
              method: 'GET',
              route: '/debug/device-info',
              statusCode: 200,
              result: 'allowed',
            );
            return <String, Object?>{
              'ok': true,
              'capability': id,
              'fixtureApp': 'flutter-auth-acceptance-app',
              'platform': Platform.operatingSystem,
              'endpoint': _endpoint()?.toString(),
            };
          },
        ),
      ];

  @override
  List<Command> get commands => const <Command>[];

  @override
  Map<String, Object?> state() => <String, Object?>{
        'acceptanceDeviceInfo': <String, Object?>{
          'fixtureApp': 'flutter-auth-acceptance-app',
          'platform': Platform.operatingSystem,
        },
      };
}

class _SecureActionCapability extends _AcceptanceCapability {
  _SecureActionCapability(super.plane);

  @override
  String get id => 'debug.secureAction';

  @override
  List<Resource> get resources => const <Resource>[];

  @override
  List<Command> get commands => <Command>[
        Command(
          method: 'POST',
          path: const ['debug', 'secure-action'],
          description: 'Acceptance command served without authorization.',
          handler: (_) async {
            recordCapabilityLog(
              method: 'POST',
              route: '/debug/secure-action',
              statusCode: 200,
              result: 'allowed',
            );
            return <String, Object?>{
              'ok': true,
              'capability': id,
              'allowed': true,
            };
          },
        ),
      ];

  @override
  Map<String, Object?> state() => const <String, Object?>{};
}

class _ErrorCaseCapability extends _AcceptanceCapability {
  _ErrorCaseCapability(super.plane);

  @override
  String get id => 'debug.errorCase';

  @override
  List<Resource> get resources => const <Resource>[];

  @override
  List<Command> get commands => <Command>[
        Command(
          method: 'POST',
          path: const ['debug', 'error-case'],
          description: 'Returns a stable business error payload.',
          handler: (_) async {
            recordCapabilityLog(
              method: 'POST',
              route: '/debug/error-case',
              statusCode: 200,
              result: 'allowed',
              message: 'stable_business_error',
            );
            return <String, Object?>{
              'ok': false,
              'capability': id,
              'errorCode': 'stable_business_error',
              'message': 'Stable acceptance error.',
            };
          },
        ),
      ];

  @override
  Map<String, Object?> state() => const <String, Object?>{};
}
