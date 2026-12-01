import 'dart:async';

import 'package:flutter/foundation.dart';

import 'acceptance_plane.dart';
import 'acceptance_plane_host.dart';

enum AcceptancePlaneStatus { stopped, starting, running, failed }

/// Single source of truth for the acceptance app UI.
///
/// Owns a [PlaneHost] (Dart plane or Android native plane — R002-FF003),
/// subscribes to its request-log sink, derives [endpoint]/[requestLog]/
/// [planeStatus] from it and notifies listeners. UI must not cache any of
/// these locally. Mode differences live inside the host; the controller
/// contains no mode branches.
///
/// R008-BF021 removed the authorization surface: no auth state machine, no
/// token or pending-request tracking — the log channel is append-only.
class AcceptanceController extends ChangeNotifier {
  AcceptanceController._(this.host) {
    host.setOnRequestLog((entry) {
      _applyLog(entry);
      scheduleMicrotask(notifyListeners);
    });
  }

  /// Creates a controller owning a fresh Dart plane host (FB001 default).
  factory AcceptanceController() =>
      AcceptanceController.withHost(DartPlaneHost());

  /// Creates a controller over an explicit host (native mode injection).
  factory AcceptanceController.withHost(PlaneHost host) =>
      AcceptanceController._(host);

  final PlaneHost host;

  /// The acceptance plane behind the host (capability declarations source).
  AcceptancePlane get plane => host.plane;

  final List<AcceptanceRequestLogEntry> _requestLog =
      <AcceptanceRequestLogEntry>[];

  AcceptancePlaneStatus planeStatus = AcceptancePlaneStatus.stopped;
  Uri? endpoint;

  List<AcceptanceRequestLogEntry> get requestLog =>
      List.unmodifiable(_requestLog);

  int get capabilityCount => host.capabilityCount;

  bool get planeRunning => planeStatus == AcceptancePlaneStatus.running;

  /// Last log entry's result text, or empty-state text when no requests yet.
  String get lastResultText =>
      _requestLog.isEmpty ? 'No requests yet' : _requestLog.last.result;

  Future<void>? _startingFuture;

  /// Starts the debug plane. On success updates [endpoint] and sets
  /// planeStatus=running; on failure sets planeStatus=failed without throwing.
  ///
  /// Re-entrant safe (R002-FF003 fix): while a start is in flight a second
  /// call joins the in-flight future instead of issuing a second
  /// host.start() — the native bridge attach is one-shot and would throw
  /// `already attached` on double start.
  Future<void> start() {
    if (planeStatus == AcceptancePlaneStatus.running) {
      return Future<void>.value();
    }
    final inFlight = _startingFuture;
    if (inFlight != null) return inFlight;
    _startingFuture = _doStart();
    return _startingFuture!;
  }

  Future<void> _doStart() async {
    planeStatus = AcceptancePlaneStatus.starting;
    notifyListeners();
    try {
      endpoint = await host.start();
      planeStatus = AcceptancePlaneStatus.running;
    } catch (error) {
      planeStatus = AcceptancePlaneStatus.failed;
      _requestLog.add(AcceptanceRequestLogEntry(
        sequence: _requestLog.length,
        timestamp: DateTime.now(),
        method: 'SYSTEM',
        route: '/plane/start',
        result: 'failed',
        statusCode: 500,
        message: error.toString(),
      ));
    }
    _startingFuture = null;
    notifyListeners();
  }

  Future<void> stop() async {
    await host.stop();
    planeStatus = AcceptancePlaneStatus.stopped;
    endpoint = null;
    notifyListeners();
  }

  /// R003-FB002: refresh_tools_button local semantics — re-reads the
  /// current controller state (capabilityCount) and drops one request-log
  /// entry over the EXISTING single log channel. No new protocol fields,
  /// no new MethodChannel traffic.
  void refreshToolList() {
    _requestLog.add(AcceptanceRequestLogEntry(
      sequence: _requestLog.length,
      timestamp: DateTime.now(),
      method: 'GET',
      route: '/state',
      result: 'ok',
      statusCode: 200,
      message: 'capabilityCount=$capabilityCount',
    ));
    notifyListeners();
  }

  /// Runtime state snapshot for acceptance collectors (DEC-002).
  Map<String, dynamic> toAcceptanceSnapshot() => <String, dynamic>{
        'planeRunning': planeRunning,
        'endpoint': endpoint?.toString(),
        'capabilityCount': capabilityCount,
        'lastResult': lastResultText,
        'requestLogSize': _requestLog.length,
      };

  void _applyLog(AcceptanceRequestLogEntry entry) {
    // Re-stamp the sequence with the controller-global counter: in native
    // mode two log channels (native bridge + plane capability HTTP) each
    // carry their own channel-scoped counter and both start at 0, which
    // produced duplicate ValueKeys in the request list (R002-FF003 fix).
    _requestLog.add(entry.copyWith(sequence: _requestLog.length));
  }
}
