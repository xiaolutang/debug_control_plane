import 'dart:async';

import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';
import 'package:debug_control_plane_acceptance_example/src/legacy_http/transport.dart';
import 'package:debug_control_plane_acceptance_example/src/legacy_http/http_sse_transport.dart';
import 'package:debug_control_plane_acceptance_example/src/legacy_http/control_plane.dart';
import 'package:flutter_test/flutter_test.dart';

class _Page implements ScopedCapability {
  _Page(this.handler,
      {this.id = 'panel',
      this.events = const Stream.empty(),
      CapabilityScope? scope})
      : scope = scope ?? CapabilityScope.page(pageId: 'page');

  final Future<Map<String, Object?>> Function(RouteContext) handler;
  @override
  final String id;
  @override
  final Stream<DebugEvent> events;
  @override
  final CapabilityScope scope;
  @override
  List<Resource> get resources => [];
  @override
  List<Command> get commands => [
        Command(method: 'POST', path: ['use'], handler: handler)
      ];
  @override
  Map<String, Object?> state() => {};
}

class _MutableScope implements CapabilityScope {
  @override
  CapabilityScopeType type = CapabilityScopeType.page;
  @override
  String pageId = 'page';
  @override
  String pageName = 'original';
  @override
  int? revision;
}

class _RejectUnregistration extends HttpSseTransport {
  @override
  void broadcast(DebugEvent event) {
    if (event.payload['change'] == 'unregistered')
      throw StateError('notify failed');
    super.broadcast(event);
  }
}

RouteRequest _call(_Page page, int revision) => RouteRequest(
      method: 'POST',
      segments: ['use'],
      headers: {
        'X-DCP-Capability-Id': page.id,
        'X-DCP-Capability-Scope': 'page',
        'X-DCP-Page-Id': page.scope.pageId!,
        'X-DCP-Scope-Revision': '$revision',
      },
      body: {},
      request: null,
    );

void main() {
  late ControlPlane plane;
  setUp(() => plane = ControlPlane(transport: HttpSseTransport()));
  tearDown(() => plane.stop());

  test(
      'notification failure drains subscriptions and admitted handlers before reporting the error',
      () async {
    final local = ControlPlane(transport: _RejectUnregistration());
    final entered = Completer<void>(), release = Completer<void>();
    final cancelled = Completer<void>();
    final source = StreamController<DebugEvent>(onCancel: cancelled.complete);
    final page = _Page((_) async {
      entered.complete();
      await release.future;
      return {'finished': true};
    }, events: source.stream);
    local.register(page);
    final call = local.dispatch(_call(page, 1));
    await entered.future;
    try {
      final id = local.closeBegin(scope: page.scope, capabilityId: page.id);
      final failure = throwsA(isA<StateError>()
          .having((e) => e.message, 'reason', 'notify failed'));
      var finished = false;
      final closed = expectLater(local.closeAwait(id), failure)
          .then((_) => finished = true);
      final stopped = expectLater(local.stop(), failure);
      await cancelled.future.timeout(const Duration(seconds: 1));
      expect(finished, isFalse);
      expect(local.registeredIds, isEmpty);
      release.complete();
      expect((await call).body, {'finished': true});
      await closed.timeout(const Duration(seconds: 1));
      await stopped.timeout(const Duration(seconds: 1));
    } finally {
      if (!release.isCompleted) release.complete();
      await call;
      // A broken implementation can strand both the subscription and stop.
      // Keep this regression bounded even in its red state.
      await local.stop().timeout(const Duration(seconds: 1));
      await source.close();
    }
  });

  test(
      'stop publishes its shared operation before synchronous onCancel reenters',
      () async {
    final release = Completer<void>();
    Future<void>? joined;
    String? registrationError;
    final source = StreamController<DebugEvent>(onCancel: () {
      try {
        plane.register(_Page((_) async => {}, id: 'late'));
      } on StateError catch (error) {
        registrationError = error.message;
      }
      joined = plane.stop();
      return release.future;
    });
    plane.register(_Page((_) async => {}, events: source.stream));
    final stopped = plane.stop();
    try {
      expect(registrationError, 'plane_stopping');
      expect(identical(joined, stopped), isTrue);
      expect(plane.registeredIds, isEmpty);
    } finally {
      release.complete();
      await stopped;
      await joined;
      await source.close();
    }
  });

  test(
      'explicit inner invocation identity still protects the old ancestor registration',
      () async {
    final entered = Completer<void>(), release = Completer<void>();
    late _Page outer;
    final inner = _Page((_) async {
      try {
        // The plane allocates invocation-1 to outer and invocation-2 to inner.
        plane.closeBegin(
            scope: outer.scope,
            capabilityId: outer.id,
            invocationId: 'invocation-2');
      } on StateError catch (error) {
        return {'reason': error.message};
      }
      return {'removed': true};
    }, id: 'inner');
    outer = _Page((_) async {
      entered.complete();
      await release.future;
      return (await plane.dispatch(_call(inner, 2))).body;
    });
    plane.register(outer);
    plane.register(inner);
    final call = plane.dispatch(_call(outer, 1));
    await entered.future;
    final close = plane.closeBegin(scope: outer.scope, capabilityId: outer.id);
    final fresh = _Page((_) async => {'fresh': true});
    plane.register(fresh);
    release.complete();
    expect((await call).body, {'reason': 'capability_scope_expired'});
    await plane.closeAwait(close);
    expect((await plane.dispatch(_call(fresh, 4))).body, {'fresh': true});
  });

  test(
      'snapshots, gone notifications and stop use registration-time scope values',
      () async {
    final scope = _MutableScope();
    final events = <DebugEvent>[];
    final sub = plane.eventBus.listen(events.add);
    addTearDown(sub.cancel);
    plane.register(_Page((_) async => {}, scope: scope));
    final before = plane.capabilitySnapshot();
    scope.pageName = 'changed';
    scope.pageId = 'other';
    try {
      expect(plane.capabilitySnapshot(), before);
      await plane.stop();
      expect(events.last.payload['pageId'], 'page');
      expect(events.last.payload['pageName'], 'original');
      expect(plane.registeredIds, isEmpty);
    } finally {
      scope.pageId = 'page';
    }
  });

  test(
      'close hides the page and drains only the old registration after caller timeout',
      () async {
    final entered = Completer<void>();
    final release = [Completer<void>(), Completer<void>()];
    var calls = 0, newCalls = 0, exited = 0;
    var disposed = false;
    final page = _Page((_) async {
      final index = calls++;
      if (calls == release.length) entered.complete();
      await release[index].future;
      expect(disposed, isFalse);
      exited++;
      return {'call': index};
    });
    plane.register(page);
    final one = plane.dispatch(_call(page, 1));
    final two = plane.dispatch(_call(page, 1));
    await entered.future;
    final id = plane.closeBegin(scope: page.scope, capabilityId: page.id);
    final closed = plane.closeAwait(id).then((_) => disposed = true);
    try {
      expect(plane.capabilitySnapshot(),
          {'registryRevision': 2, 'capabilities': []});
      final gone = await plane.dispatch(_call(page, 1));
      expect(
          [gone.statusCode, gone.body['code']], [410, 'page_capability_gone']);
      final replacement = _Page((_) async => {'newCalls': ++newCalls});
      plane.register(replacement);
      final stale = await plane.dispatch(_call(page, 1));
      expect([stale.statusCode, stale.body['code']],
          [409, 'capability_scope_expired']);
      expect([calls, newCalls], [2, 0]);
      await expectLater(
          two.timeout(Duration.zero), throwsA(isA<TimeoutException>()));
      release[0].complete();
      expect((await one).body, {'call': 0});
      await Future<void>.delayed(Duration.zero);
      expect([disposed, exited], [false, 1]);
      expect(
          (await plane.dispatch(_call(replacement, 3))).body, {'newCalls': 1});
    } finally {
      for (final gate in release) {
        if (!gate.isCompleted) gate.complete();
      }
    }
    expect((await two).body, {'call': 1});
    await closed;
    expect([disposed, exited, calls], [true, 2, 2]);
    expect((await plane.dispatch(_call(page, 3))).body, {'newCalls': 2});
  });

  test('subscription failure waits for the throwing handler before surfacing',
      () async {
    final entered = Completer<void>(), release = Completer<void>();
    final cancelled = Completer<void>();
    final source = StreamController<DebugEvent>(onCancel: () async {
      cancelled.complete();
      throw StateError('subscription failed');
    });
    final page = _Page((_) async {
      entered.complete();
      await release.future;
      throw const RouteFailure(409, 'handler_failed', 'Handler failed');
    }, events: source.stream);
    plane.register(page);
    final call = plane.dispatch(_call(page, 1));
    await entered.future;
    final id = plane.closeBegin(scope: page.scope, capabilityId: page.id);
    var settled = false;
    final closed = expectLater(
            plane.closeAwait(id),
            throwsA(isA<StateError>()
                .having((e) => e.message, 'reason', 'subscription failed')))
        .then((_) => settled = true);
    try {
      await cancelled.future;
      await Future<void>.delayed(Duration.zero);
      expect(settled, isFalse);
    } finally {
      release.complete();
    }
    final result = await call;
    expect([result.statusCode, result.body['code']], [409, 'handler_failed']);
    await closed;
    await source.close();
  });

  test('an old handler cannot unregister a replacement under the same key',
      () async {
    final entered = Completer<void>(), release = Completer<void>();
    late _Page old;
    old = _Page((_) async {
      entered.complete();
      await release.future;
      try {
        plane.closeBegin(scope: old.scope, capabilityId: old.id);
      } on StateError catch (error) {
        return {'reason': error.message};
      }
      return {'closed': true};
    });
    plane.register(old);
    final inFlight = plane.dispatch(_call(old, 1));
    await entered.future;
    final close = plane.closeBegin(scope: old.scope, capabilityId: old.id);
    final fresh = _Page((_) async => {'replacement': true});
    plane.register(fresh);
    release.complete();
    expect((await inFlight).body, {'reason': 'capability_scope_expired'});
    await plane.closeAwait(close);
    expect((await plane.dispatch(_call(fresh, 3))).body, {'replacement': true});
  });

  test('nested page handler cannot await an ancestor lease after an await',
      () async {
    late _Page outer, inner;
    late String close;
    outer = _Page((_) async => (await plane.dispatch(_call(inner, 2))).body);
    inner = _Page((_) async {
      await Future<void>.delayed(Duration.zero);
      close = plane.closeBegin(scope: outer.scope, capabilityId: outer.id);
      try {
        await plane.closeAwait(close).timeout(const Duration(seconds: 1));
      } on StateError catch (error) {
        return {'reason': error.message};
      }
      return {};
    }, id: 'inner');
    plane.register(outer);
    plane.register(inner);
    final result = await plane.dispatch(_call(outer, 1));
    await plane.closeAwait(close);
    expect(result.body, {'reason': 'scope_close_reentrant'});
  });

  test('handler can begin its own close after await and the host finishes it',
      () async {
    late _Page page;
    late String close;
    var calls = 0;
    page = _Page((_) async {
      calls++;
      await Future<void>.delayed(Duration.zero);
      close = plane.closeBegin(scope: page.scope, capabilityId: page.id);
      await expectLater(
          plane.closeAwait(close).timeout(const Duration(seconds: 1)),
          throwsA(isA<StateError>()
              .having((e) => e.message, 'reason', 'scope_close_reentrant')));
      return {'finished': true};
    });
    plane.register(page);
    expect((await plane.dispatch(_call(page, 1))).body, {'finished': true});
    await plane.closeAwait(close);
    expect(calls, 1);
  });
}
