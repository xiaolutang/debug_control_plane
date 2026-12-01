import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart'
    show BridgeCapability, NativeControlPlaneBridge;

import 'acceptance_plane.dart';
import 'acceptance_plane_host.dart';

/// [PlaneHost] running the debug plane in the Android native process via
/// the plugin's [NativeControlPlaneBridge] (R002-FF003).
///
/// Ownership & mode semantics (contract decisions):
///  - Capabilities: registers the acceptance plane's fixed 4-capability set
///    as native declarations. Each register wraps the Dart [Capability] in a
///    FRESH [BridgeCapability] (single-subscription `events`, D2) and the
///    wrapped handlers stay active on the Dart side — native reverse-invokes
///    them over the channel, so the real capability HTTP behavior (including
///    request-log emission through the plane's log sink) keeps working.
///    The Dart plane itself is never started in this mode.
///  - Request log: capability HTTP logs flow through [AcceptancePlane]'s
///    log sink into the single controller channel.
///  - No retry/auto-reconnect logic.
///
/// R008-BF021 removed the authorization surface: the bridge start payload
/// never carries a policy key and the pending-request callback wiring is
/// gone (native stopped emitting it in BF015).
class AndroidNativePlane implements PlaneHost {
  /// Creates a native host over [bridge] owning a fresh acceptance plane
  /// (capability declarations + Dart-side handlers). The plane's Dart
  /// HTTP server is never started in this mode; its log sink relays into
  /// the sink installed via [setOnRequestLog].
  AndroidNativePlane({NativeControlPlaneBridge? bridge})
      : _bridge = bridge ?? NativeControlPlaneBridge() {
    plane = AcceptancePlane(onRequestLog: (entry) => _planeSink?.call(entry));
  }

  final NativeControlPlaneBridge _bridge;

  /// R003-FB002 (contract Q1): the demo pages must attach their page
  /// capabilities to THE SAME bridge the host attached — creating a second
  /// bridge over the one channel would steal the native reverse-invoke
  /// handler. Read-only exposure; ownership stays with this plane
  /// (`stop()` still disposes it).
  NativeControlPlaneBridge get bridge => _bridge;

  @override
  late final AcceptancePlane plane;

  AcceptanceRequestLogSink? _planeSink;

  @override
  int get capabilityCount => plane.buildCapabilities().length;

  @override
  void setOnRequestLog(AcceptanceRequestLogSink? sink) {
    // The plane's constructor-time sink (capability handler logs) relays
    // into the single controller entry point.
    _planeSink = sink;
  }

  /// Test-only hook: re-attach must surface the bridge's StateError
  /// (attach is not idempotent; one channel, one handler).
  void attachAgain() => _bridge.attach();

  @override
  Future<Uri?> start() async {
    _bridge.attach();
    final uri = await _bridge.start(
      address: '0.0.0.0',
      port: 0,
      appMeta: _appMeta,
    );
    for (final capability in plane.buildCapabilities()) {
      // Fresh BridgeCapability per registration (D2 single-subscription).
      await _bridge.register(BridgeCapability(capability));
    }
    return uri;
  }

  @override
  Future<void> stop() async {
    try {
      for (final capId in _bridge.registeredIds.toList().reversed) {
        await _bridge.unregister(capId);
      }
      await _bridge.stop();
    } finally {
      await _bridge.dispose();
    }
  }

  Map<String, Object?> _appMeta() => <String, Object?>{
        'app': 'flutter-auth-acceptance-app',
        'deviceId': 'acceptance-android-device',
        'deviceName': 'Android Native Plane',
        'platform': 'android',
      };
}
