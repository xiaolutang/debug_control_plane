import 'acceptance_plane.dart';

/// Minimal plane-host abstraction consumed by [AcceptanceController]
/// (R002-FF003 contract option a).
///
/// Two implementations:
///  - [DartPlaneHost]: thin wrapper around the existing [AcceptancePlane]
///    (FB001/BF006 behavior, zero regression);
///  - `AndroidNativePlane`: orchestrates the plugin/native bridge.
///
/// The controller must not branch on the running mode; every mode difference
/// is encapsulated here. Request logs are communicated exclusively through
/// [AcceptanceRequestLogEntry]s pushed into the request-log sink — the same
/// single entry point the controller already uses for the Dart plane.
/// (R008-BF021 removed the authorization surface; hosts expose only plane
/// lifecycle, capability count and the log channel.)
abstract class PlaneHost {
  /// The acceptance plane providing the fixed 4-capability set
  /// (`buildCapabilities()`). Native mode uses it only as the capability
  /// declaration source.
  AcceptancePlane get plane;

  /// Starts the plane and returns the bound endpoint Uri (null when the
  /// transport is connection-less).
  Future<Uri?> start();

  /// Stops the plane and releases registrations.
  Future<void> stop();

  /// Number of capabilities the host registers (both modes: 4).
  int get capabilityCount;

  /// Installs (or clears) the request-log sink. Every log entry must flow
  /// through this single channel into the controller.
  void setOnRequestLog(AcceptanceRequestLogSink? sink);
}

/// Thin [PlaneHost] adapter over the existing [AcceptancePlane].
///
/// Pure delegation: plane lifecycle and the single request-log channel.
class DartPlaneHost implements PlaneHost {
  /// Creates a host owning a fresh plane whose log entries relay to the
  /// sink installed via [setOnRequestLog].
  DartPlaneHost() {
    plane = AcceptancePlane(onRequestLog: (entry) => _sink?.call(entry));
  }

  AcceptanceRequestLogSink? _sink;

  @override
  late final AcceptancePlane plane;

  @override
  Future<Uri?> start() => plane.startDartPlane();

  @override
  Future<void> stop() => plane.stop();

  @override
  int get capabilityCount => plane.buildCapabilities().length;

  @override
  void setOnRequestLog(AcceptanceRequestLogSink? sink) {
    _sink = sink;
  }
}
