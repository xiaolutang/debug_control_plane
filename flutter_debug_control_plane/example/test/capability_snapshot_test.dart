import 'dart:async';
import 'package:debug_control_plane_acceptance_example/src/legacy_http/control_plane.dart';
import 'package:debug_control_plane_acceptance_example/src/legacy_http/transport.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';
import 'package:flutter_test/flutter_test.dart';

class TestTransport implements Transport {
  bool failClose = false;
  @override
  Future<Uri?> bind({required Object address, required int port}) async => null;
  @override
  void listen(Future<RouteResult> Function(RouteRequest) h) {}
  @override
  void broadcast(DebugEvent event) {}
  @override
  Future<Map<String, Object?>> serverInfo(Object? request) async => {};
  @override
  Future<void> close() async {
    if (failClose) throw StateError("transport_close_failed");
  }
}

class Page implements ScopedCapability {
  Page(this.handler, {this.eventsOverride});
  final Stream<DebugEvent>? eventsOverride;
  final Future<Map<String, Object?>> Function(RouteContext) handler;
  final List<String> path = ['page'];
  @override
  String get id => 'sample';
  @override
  CapabilityScope get scope => CapabilityScope.page(pageId: 'p');
  @override
  List<Resource> get resources =>
      [Resource(method: 'GET', path: path, handler: handler)];
  @override
  List<Command> get commands => [];
  @override
  Stream<DebugEvent> get events => eventsOverride ?? const Stream.empty();
  @override
  Map<String, Object?> state() =>
      throw StateError('snapshot must not call state');
}

void check(bool ok, String message) {
  if (!ok) throw StateError(message);
}

void main() {
  test('snapshot, close and stop preserve admitted page calls', () async {
    final plane = ControlPlane(transport: TestTransport());
    final entered = Completer<void>(), release = Completer<void>();
    final page = Page((ctx) async {
      entered.complete();
      await release.future;
      return {'ok': true};
    });
    plane.register(page);
    final snap = plane.capabilitySnapshot();
    final items = snap['capabilities'] as List;
    final declaration = items.single as Map;
    final revision = declaration['scopeRevision'] as int;
    page.path.add('changed');
    check(
        ((declaration['resources'] as List).single['path'] as List).length == 1,
        'snapshot aliases declarations');
    (declaration['resources'] as List).clear();
    check(
        ((plane.capabilitySnapshot()['capabilities'] as List)
                    .single['resources'] as List)
                .length ==
            1,
        'snapshot mutation leaks');
    page.path.removeLast();
    final request = RouteRequest(
        method: 'GET',
        segments: ['page'],
        body: {},
        request: null,
        headers: {
          'X-DCP-Capability-Id': 'sample',
          'X-DCP-Capability-Scope': 'page',
          'X-DCP-Page-Id': 'p',
          'X-DCP-Scope-Revision': '$revision'
        });
    final inFlight = plane.dispatch(request);
    await entered.future;
    final close = plane.closeBegin(scope: page.scope, capabilityId: page.id);
    var finished = false;
    final awaited = plane.closeAwait(close).then((_) {
      finished = true;
    });
    await Future<void>.delayed(Duration.zero);
    check(!finished, 'close did not wait');
    check(
        (await plane.dispatch(request)).body['code'] == 'page_capability_gone',
        'closing still routable');
    release.complete();
    check((await inFlight).statusCode == 200, 'admitted call failed');
    await awaited;
    check(
        (plane.capabilitySnapshot()['registryRevision'] as int) >
            (snap['registryRevision'] as int),
        'revision unchanged');
    late String selfClose;
    final self = Page((ctx) async {
      selfClose = plane.closeBegin(
          scope: CapabilityScope.page(pageId: 'p'), capabilityId: 'sample');
      try {
        await plane.closeAwait(selfClose);
        throw StateError('self await accepted');
      } on StateError catch (e) {
        check(e.toString().contains('scope_close_reentrant'),
            'wrong self-close error');
      }
      return {};
    });
    plane.register(self);
    check(
        (await plane.dispatch(request)).body['code'] ==
            'capability_scope_expired',
        'old revision accepted after re-register');
    final fresh = RouteRequest(
        method: 'GET',
        segments: ['page'],
        body: {},
        request: null,
        headers: {
          'X-DCP-Capability-Id': 'sample',
          'X-DCP-Capability-Scope': 'page',
          'X-DCP-Page-Id': 'p'
        });
    check(
        (await plane.dispatch(fresh)).statusCode == 200, 'self-close dispatch');
    await plane.closeAwait(selfClose);
    final failedEnter = Completer<void>(), failRelease = Completer<void>();
    final failing = Page((ctx) async {
      failedEnter.complete();
      await failRelease.future;
      throw StateError('handler failed');
    });
    plane.register(failing);
    final failingRun = plane.dispatch(fresh);
    await failedEnter.future;
    final failedClose =
        plane.closeBegin(scope: failing.scope, capabilityId: failing.id);
    failRelease.complete();
    check((await failingRun).statusCode == 500, 'handler error not reported');
    await plane.closeAwait(failedClose).timeout(const Duration(seconds: 1));
    var oldCloseRejected = false;
    try {
      await plane.closeAwait(failedClose);
    } on StateError {
      oldCloseRejected = true;
    }
    check(oldCloseRejected, 'completed close retained capability');
    final stopEntered = Completer<void>(), stopRelease = Completer<void>();
    final stoppingPage = Page((ctx) async {
      stopEntered.complete();
      await stopRelease.future;
      return {};
    });
    plane.register(stoppingPage);
    final pending = plane.dispatch(fresh);
    await stopEntered.future;
    var stopped = false;
    final stopFuture = plane.stop().then((_) {
      stopped = true;
    });
    final secondStop = plane.stop();
    await Future<void>.delayed(Duration.zero);
    check(!stopped, 'stop returned before page lease released');
    var blockedRegister = false;
    try {
      plane.register(Page((_) async => {}));
    } on StateError {
      blockedRegister = true;
    }
    check(blockedRegister, 'register accepted while stopping');
    stopRelease.complete();
    await pending;
    await stopFuture.timeout(const Duration(seconds: 1));
    await secondStop;
    final selfStop = Page((ctx) async {
      try {
        await plane.stop();
        throw StateError('self stop accepted');
      } on StateError catch (e) {
        check(e.toString().contains('scope_close_reentrant'),
            'wrong self-stop error');
      }
      return {};
    });
    plane.register(selfStop);
    check((await plane.dispatch(fresh)).statusCode == 200, 'self stop failed');
    await plane.stop();
    final cancelling = Completer<void>();
    final eventSource = StreamController<DebugEvent>(onCancel: () async {
      await cancelling.future;
      throw StateError('cancel_failed');
    });
    final cancelPage =
        Page((_) async => {}, eventsOverride: eventSource.stream);
    plane.register(cancelPage);
    final cancelId =
        plane.closeBegin(scope: cancelPage.scope, capabilityId: cancelPage.id);
    var closeSettled = false;
    final closeResult = plane
        .closeAwait(cancelId)
        .then((_) => 'ok', onError: (Object e) => e.toString())
        .then((v) {
      closeSettled = true;
      return v;
    });
    await Future<void>.delayed(Duration.zero);
    check(!closeSettled, 'closeAwait did not wait for cancellation');
    cancelling.complete();
    check((await closeResult).contains('cancel_failed'),
        'cancel error not propagated');
    final broken = TestTransport()..failClose = true;
    final failedPlane = ControlPlane(transport: broken);
    final hold = Completer<void>(), enteredFailed = Completer<void>();
    final heldPage = Page((_) async {
      enteredFailed.complete();
      await hold.future;
      return {};
    });
    failedPlane.register(heldPage);
    final held = failedPlane.dispatch(fresh);
    await enteredFailed.future;
    var failedStopSettled = false;
    final failedStop = failedPlane
        .stop()
        .then((_) => 'ok', onError: (Object e) => e.toString())
        .then((v) {
      failedStopSettled = true;
      return v;
    });
    await Future<void>.delayed(Duration.zero);
    check(!failedStopSettled, 'failed stop skipped lease');
    hold.complete();
    await held;
    check((await failedStop).contains('transport_close_failed'),
        'stop error not propagated');
    final cancelStopSource = StreamController<DebugEvent>(onCancel: () async {
      throw StateError('stop_cancel_failed');
    });
    final cancelStopPlane = ControlPlane(transport: TestTransport());
    final holdCancel = Completer<void>(), enterCancel = Completer<void>();
    final cancelStopPage = Page((_) async {
      enterCancel.complete();
      await holdCancel.future;
      return {};
    }, eventsOverride: cancelStopSource.stream);
    cancelStopPlane.register(cancelStopPage);
    final activeCancel = cancelStopPlane.dispatch(fresh);
    await enterCancel.future;
    var cancelStopSettled = false;
    final cancelStop = cancelStopPlane
        .stop()
        .then((_) => 'ok', onError: (Object e) => e.toString())
        .then((v) {
      cancelStopSettled = true;
      return v;
    });
    await Future<void>.delayed(Duration.zero);
    check(!cancelStopSettled, 'cancel failure skipped active lease');
    holdCancel.complete();
    await activeCancel;
    check((await cancelStop).contains('stop_cancel_failed'),
        'stop cancel failure not propagated');
    print(
        'PASS: snapshot isolation, close barrier, stale page, reentrant close');
  });
}
