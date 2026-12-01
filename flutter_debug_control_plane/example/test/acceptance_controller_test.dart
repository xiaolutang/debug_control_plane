import 'dart:async';

import 'package:debug_control_plane_acceptance_example/src/acceptance_controller.dart';
import 'package:debug_control_plane_acceptance_example/src/acceptance_plane.dart';
import 'package:debug_control_plane_acceptance_example/src/acceptance_plane_host.dart';
import 'package:flutter_test/flutter_test.dart';

/// Fake host emitting entries from two independent channel-scoped log
/// counters (simulating native mode: bridge channel + plane capability
/// HTTP channel, both starting at sequence 0).
class _DualChannelFakeHost implements PlaneHost {
  AcceptanceRequestLogSink? _sink;

  void emit(int channel, String route) {
    _sink?.call(AcceptanceRequestLogEntry(
      sequence: channel, // both channels replay their own counter from 0
      timestamp: DateTime.now(),
      method: 'GET',
      route: route,
      statusCode: 200,
      result: 'allowed',
    ));
  }

  @override
  late final AcceptancePlane plane = AcceptancePlane();

  @override
  Future<Uri?> start() async => null;

  @override
  Future<void> stop() async {}

  @override
  int get capabilityCount => 4;

  @override
  void setOnRequestLog(AcceptanceRequestLogSink? sink) {
    _sink = sink;
  }
}

/// Host whose start() only completes when the test lets it, counting calls.
class _GatedFakeHost implements PlaneHost {
  int startCallCount = 0;
  final Completer<void> _gate = Completer<void>();

  void releaseStart() => _gate.complete();

  @override
  late final AcceptancePlane plane = AcceptancePlane();

  @override
  Future<Uri?> start() async {
    startCallCount++;
    await _gate.future;
    return Uri.parse('http://127.0.0.1:12345');
  }

  @override
  Future<void> stop() async {}

  @override
  int get capabilityCount => 4;

  @override
  void setOnRequestLog(AcceptanceRequestLogSink? sink) {}
}

/// Host whose start() always fails.
class _FailingFakeHost implements PlaneHost {
  @override
  late final AcceptancePlane plane = AcceptancePlane();

  @override
  Future<Uri?> start() async => throw StateError('bind failed');

  @override
  Future<void> stop() async {}

  @override
  int get capabilityCount => 4;

  @override
  void setOnRequestLog(AcceptanceRequestLogSink? sink) {}
}

void main() {
  group('AcceptanceController lifecycle', () {
    late AcceptanceController controller;

    setUp(() async {
      controller = AcceptanceController();
      await controller.start();
    });

    tearDown(() async {
      await controller.stop();
      controller.dispose();
    });

    test('1. start() sets planeStatus=running and endpoint non-null', () async {
      expect(controller.planeStatus, AcceptancePlaneStatus.running);
      expect(controller.endpoint, isNotNull);
      expect(controller.endpoint!.port, greaterThan(0));
      expect(controller.planeRunning, isTrue);
    });

    test('7. requestLog appends entries with route/statusCode/result',
        () async {
      // The auto-start on the real Dart plane already logged plane_started.
      final startEntry = controller.requestLog.firstWhere(
        (e) => e.route == '/plane/start' && e.result == 'plane_started',
      );
      expect(startEntry.statusCode, 200);
      expect(startEntry.method, 'SYSTEM');

      controller.refreshToolList();
      final refreshEntry = controller.requestLog.last;
      expect(refreshEntry.route, '/state');
      expect(refreshEntry.result, 'ok');
      expect(refreshEntry.message, 'capabilityCount=4');
      expect(controller.lastResultText, 'ok');
    });

    test('capabilityCount reflects registered capabilities', () {
      expect(controller.capabilityCount, 4);
    });
  });

  group('AcceptanceController failure path', () {
    test('start() failure sets planeStatus=failed and logs the error', () async {
      final controller = AcceptanceController.withHost(_FailingFakeHost());
      addTearDown(controller.dispose);

      await controller.start();

      expect(controller.planeStatus, AcceptancePlaneStatus.failed);
      expect(controller.planeRunning, isFalse);
      final failure = controller.requestLog.singleWhere(
        (e) => e.route == '/plane/start' && e.result == 'failed',
      );
      expect(failure.statusCode, 500);
      expect(failure.message, contains('bind failed'));
      expect(controller.lastResultText, 'failed');
    });

    test('stop() returns to stopped and clears the endpoint', () async {
      final controller = AcceptanceController();
      addTearDown(controller.dispose);
      await controller.start();
      expect(controller.planeRunning, isTrue);

      await controller.stop();
      expect(controller.planeStatus, AcceptancePlaneStatus.stopped);
      expect(controller.endpoint, isNull);
    });
  });

  group('R002-FF003 fix: dual-channel sequence dedup', () {
    test(
        'entries with colliding channel sequences get unique controller sequences',
        () {
      final host = _DualChannelFakeHost();
      final controller = AcceptanceController.withHost(host);
      addTearDown(controller.dispose);

      // Both channels emit their first entry — both carry sequence=0.
      host.emit(0, '/native/bridge');
      host.emit(0, '/capability/http');

      expect(controller.requestLog.length, 2);
      expect(controller.requestLog.map((e) => e.sequence), [0, 1]);
      expect(
        controller.requestLog.map((e) => e.sequence).toSet().length,
        2,
        reason: 'sequences must be unique for ValueKey use in the UI',
      );
      // Payload fields survive the re-stamp.
      expect(controller.requestLog[0].route, '/native/bridge');
      expect(controller.requestLog[1].route, '/capability/http');
    });
  });

  group('R002-FF003 fix: start() re-entrancy', () {
    test('concurrent start() calls issue a single host.start() and join',
        () async {
      final host = _GatedFakeHost();
      final controller = AcceptanceController.withHost(host);
      addTearDown(controller.dispose);

      final first = controller.start();
      final second = controller.start();
      expect(host.startCallCount, 1,
          reason: 'second start must join the in-flight one, not re-issue');

      host.releaseStart();
      await Future.wait(<Future<void>>[first, second]);

      expect(controller.planeRunning, isTrue);
      expect(controller.endpoint, isNotNull);
    });
  });
}
