import 'dart:async';

import 'package:debug_control_plane/debug_control_plane.dart';
import 'package:flutter/services.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';
import 'package:flutter_test/flutter_test.dart';

typedef Frame = Map<String, Object?>;

class _Page implements Capability {
  _Page(this.id);
  @override
  final String id;
  int calls = 0;
  Future<void> Function()? onCommand;
  final source = StreamController<DebugEvent>(sync: true);
  @override
  Stream<DebugEvent> get events => source.stream;
  @override
  List<Resource> get resources => [];
  @override
  List<Command> get commands => [
        Command(
            method: 'POST',
            path: const ['touch'],
            handler: (_) async {
              calls++;
              await onCommand?.call();
              return {'calls': calls};
            })
      ];
  @override
  Frame state() => {'calls': calls};
  void emit() =>
      source.add(DebugEvent(type: 'changed', sequence: 0, payload: state()));
}

class _Native {
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  static const codec = StandardMethodCodec();
  static const channel = MethodChannel(kMethodChannel);
  static const epoch = 31;
  static final page = CapabilityScope.page(pageId: 'home');
  final live = <String, Frame>{};
  final closed = <String>{};
  final calls = <MethodCall>[];
  final replies = <Frame>[];
  final events = <Frame>[];
  final awaiting = <int>{};
  int nextRequest = 0;
  int nextOperation = 0;
  String? operation;
  String? resolution;
  bool loseResponse = false;
  Future<void> Function(Frame)? beforeCommit, afterCommit;
  Future<Frame>? delayedQuery;
  Frame state([String? id]) => {
        kEngineEpoch: epoch,
        kOperationId: id ?? operation,
        'phase': (id ?? operation) == null ? 'stopped' : 'connecting'
      };
  late final bridge = NativeControlPlaneBridge()..attach();
  void install() {
    messenger.setMockMethodCallHandler(channel, forward);
  }

  Future<int> start() => bridge.startHub(
      hubUrl: Uri.parse('ws://localhost:8765/app'),
      deviceId: 'd',
      deviceName: 'device',
      appId: 'a',
      appName: 'app');

  Future<Object?> forward(MethodCall call) async {
    calls.add(call);
    final args = (call.arguments as Map?)?.cast<String, Object?>() ?? {};
    switch (call.method) {
      case kMethodEngineDescribe:
        return {kEngineEpoch: epoch};
      case kMethodPlaneStartHub:
        if (awaiting.isNotEmpty && operation == null)
          throw PlatformException(code: 'hub_closing');
        operation = 'op-${++nextOperation}';
        return state();
      case kMethodPlaneHubState:
        expect(args[kOperationId], operation);
        return delayedQuery ?? state();
      case kMethodPlaneStopHub:
        if (args.containsKey(kOperationId) && args[kOperationId] != operation)
          throw PlatformException(code: 'stale_operation');
        closed.addAll(live.keys);
        live.clear();
        operation = null;
        return awaiting.isEmpty
            ? null
            : {'pendingCleanup': true, 'outcomeUnknown': true};
      case kMethodCapabilityRegister:
        final id = args[kRegistrationId] as String;
        expect(args[kEngineEpoch], epoch);
        expect(args[kEventToken], id);
        expect(closed, isNot(contains(id)));
        await beforeCommit?.call(args);
        live[id] = args;
        await afterCommit?.call(args);
        if (loseResponse) throw PlatformException(code: 'channel_lost');
        return {'status': 'committed', kEventToken: args[kEventToken]};
      case kMethodCapabilityResolveOrAbort:
        expect(args.keys, unorderedEquals([kRegistrationId, kEngineEpoch]));
        expect(args[kEngineEpoch], epoch);
        final id = args[kRegistrationId] as String;
        if (closed.contains(id))
          throw PlatformException(code: 'registration_closed');
        return {
          'status':
              resolution ?? (live.containsKey(id) ? 'committed' : 'aborted')
        };
      case kMethodCapabilityCloseBegin:
        expect(args[kEngineEpoch], epoch);
        final id = args[kRegistrationId] as String;
        final previous = live.remove(id)!;
        expect(args['capId'], previous['capId']);
        expect(args['scope'], previous['scope']);
        expect(args['pageId'], previous['pageId']);
        closed.add(id);
        return {kCloseId: 'close-$id'};
      case kMethodCapabilityCloseAwait:
        expect(args[kEngineEpoch], epoch);
        expect(closed, contains((args[kCloseId] as String).substring(6)));
        if (args[kInvocationId] != null)
          throw PlatformException(code: kErrorCodeScopeCloseReentrant);
        expect(awaiting, isEmpty);
        return null;
      case kMethodCapabilityInvokeResult:
        expect(args.containsKey('result'), isNot(args.containsKey('error')));
        expect(args['result'] ?? args['error'], isA<Map>());
        awaiting.remove(args['reqId']);
        replies.add(args);
        return null;
      case kMethodCapabilityStateResult:
        replies.add(args);
        return null;
      case kMethodEventsEmit:
        final binding = live[args[kRegistrationId]];
        if (binding == null ||
            args[kEventToken] != binding[kEventToken] ||
            args[kEngineEpoch] != epoch ||
            args['capId'] != binding['capId'] ||
            args['scope'] != binding['scope'] ||
            args['pageId'] != binding['pageId']) {
          throw PlatformException(code: 'invalid_request');
        }
        events.add(args);
        return null;
      default:
        throw MissingPluginException(call.method);
    }
  }

  Future<void> send(String method, Frame args) async {
    final response = Completer<ByteData?>();
    await messenger.handlePlatformMessage(kMethodChannel,
        codec.encodeMethodCall(MethodCall(method, args)), response.complete);
    codec.decodeEnvelope((await response.future)!);
  }

  Frame identity(Frame registration) => {
        for (final k in [
          'capId',
          'scope',
          'pageId',
          kEngineEpoch,
          kRegistrationId
        ])
          if (registration.containsKey(k)) k: registration[k]
      };
  Future<Frame> invoke(Frame registration) async {
    final req = ++nextRequest;
    awaiting.add(req);
    final invocation = 'inv-$req';
    await send(kMethodCapabilityInvoke, {
      ...identity(registration),
      'reqId': req,
      kInvocationId: invocation,
      'routeKind': 'command',
      'routeIndex': 0,
      'body': {}
    });
    final reply = replies.singleWhere((r) => r['reqId'] == req);
    expect([
      reply[kRegistrationId],
      reply[kEngineEpoch],
      reply[kInvocationId]
    ], [
      registration[kRegistrationId],
      registration[kEngineEpoch],
      invocation
    ]);
    return reply;
  }

  Future<Frame> pull(Frame registration) async {
    final req = ++nextRequest;
    await send(
        kMethodCapabilityStatePull, {...identity(registration), 'reqId': req});
    return replies.singleWhere((r) => r['reqId'] == req);
  }

  Future<void> cleanup() async {
    beforeCommit = afterCommit = null;
    await bridge.stopHub();
    await bridge.dispose();
    messenger.setMockMethodCallHandler(channel, null);
  }
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late _Native native;
  late _Page cap;
  setUp(() {
    native = _Native()..install();
    cap = _Page('view');
  });
  tearDown(() async {
    await native.cleanup();
    if (cap.source.hasListener) fail('event subscription leaked');
    // A single-subscription source that never had a listener cannot finish close.
    unawaited(cap.source.close());
  });

  test(
      'prepare before start serves committed calls and live state before register reply',
      () async {
    native.beforeCommit = (registration) async {
      expect(native.live, isEmpty);
      expect(registration['commands'], [
        {
          'method': 'POST',
          'path': ['touch']
        }
      ]);
    };
    native.afterCommit = (registration) async {
      expect(native.operation, isNull);
      expect((await native.invoke(registration))['result'], {'calls': 1});
      expect(await native.pull(registration), {
        'reqId': 2,
        'state': {'calls': 1},
        kRegistrationId: registration[kRegistrationId],
        kEngineEpoch: _Native.epoch
      });
    };
    await native.bridge.registerHub(BridgeCapability(cap), scope: _Native.page);
    final original = native.live.values.single;
    expect(native.calls.first.method, kMethodEngineDescribe);
    expect(await native.start(), _Native.epoch);
    expect(native.live.values.single, same(original));
  });

  test(
      'lost commit and absent resolution keep original handler; committed activates exactly once',
      () async {
    native.loseResponse = true;
    native.resolution = 'absent';
    await expectLater(
        native.bridge.registerHub(BridgeCapability(cap), scope: _Native.page),
        throwsA(isA<RegistrationIndeterminate>()));
    final registration = native.live.values.single;
    final id = registration[kRegistrationId] as String;
    await expectLater(
        native.bridge
            .registerHub(BridgeCapability(_Page('view')), scope: _Native.page),
        throwsStateError);
    expect((await native.invoke(registration))['result'], {'calls': 1});
    expect(await native.bridge.resolveRegistration(id),
        kRegistrationIndeterminate);
    native.resolution = null;
    expect(await native.bridge.resolveRegistration(id), 'committed');
    expect(await native.bridge.resolveRegistration(id), 'committed');
    cap.emit();
    await Future<void>.delayed(Duration.zero);
    expect(native.events.single[kEventToken], id);
    final close = await native.bridge.closeBegin(cap.id, scope: _Native.page);
    await expectLater(
        native.bridge.resolveRegistration(id),
        throwsA(isA<PlatformException>()
            .having((e) => e.code, 'code', 'registration_closed')));
    await native.bridge.closeAwait(close);
  });

  test(
      'Zone sends the original invocation through both close phases after await',
      () async {
    await native.bridge.registerHub(BridgeCapability(cap), scope: _Native.page);
    final registration = native.live.values.single;
    late String close;
    cap.onCommand = () async {
      await Future<void>.delayed(Duration.zero);
      close = await native.bridge.closeBegin(cap.id, scope: _Native.page);
      expect(native.live, isEmpty);
      await expectLater(
          native.bridge.closeAwait(close),
          throwsA(isA<PlatformException>()
              .having((e) => e.code, 'code', kErrorCodeScopeCloseReentrant)));
    };
    expect((await native.invoke(registration))['result'], {'calls': 1});
    await native.bridge.closeAwait(close);
    final phases = native.calls.where((c) => [
          kMethodCapabilityCloseBegin,
          kMethodCapabilityCloseAwait
        ].contains(c.method));
    expect(phases.map((c) => (c.arguments as Map)[kInvocationId]),
        ['inv-1', 'inv-1', null]);
    expect(cap.calls, 1);
  });

  test(
      'pending stop retains admitted handler; restart publishes only desired declarations and rotates event identities',
      () async {
    await native.start();
    await native.bridge.register(BridgeCapability(cap), scope: _Native.page);
    final old = native.live.values.single;
    final removed = _Page('removed');
    await native.bridge.register(BridgeCapability(removed));
    await native.bridge.unregister('removed');
    await removed.source.close();
    final entered = Completer<void>(), release = Completer<void>();
    cap.onCommand = () async {
      entered.complete();
      await release.future;
    };
    final inFlight = native.invoke(old);
    await entered.future;
    expect(await native.bridge.stopHub(),
        {'pendingCleanup': true, 'outcomeUnknown': true});
    expect(native.live, isEmpty);
    expect((await native.bridge.stopHub())?['pendingCleanup'], true);
    await expectLater(
        native.start(),
        throwsA(isA<PlatformException>()
            .having((e) => e.code, 'code', 'hub_closing')));
    release.complete();
    expect((await inFlight)['result'], {'calls': 1});
    expect(await native.bridge.stopHub(), isNull);
    await native.start();
    final fresh = native.live.values.single;
    expect(fresh['capId'], cap.id);
    expect(fresh[kEventToken], isNot(old[kEventToken]));
    expect(fresh[kRegistrationId], isNot(old[kRegistrationId]));
    cap.onCommand = null;
    expect((await native.invoke(old))['error'],
        containsPair('code', 'page_capability_gone'));
    await expectLater(native.pull(old), throwsA(isA<PlatformException>()));
    expect((await native.invoke(fresh))['result'], {'calls': 2});
    cap.emit();
    await Future<void>.delayed(Duration.zero);
    expect(native.events.single[kEventToken], fresh[kEventToken]);
  });

  test(
      'queries and notifications reject stale native operations and epochs before handshake',
      () async {
    final states = <Frame>[];
    final sub = native.bridge.hubStates.listen(states.add);
    addTearDown(sub.cancel);
    await native.start();
    final old = native.state();
    final delayed = Completer<Frame>();
    native.delayedQuery = delayed.future;
    final lateQuery = expectLater(native.bridge.hubState(), throwsStateError);
    await native.bridge.stopHub();
    await native.start();
    final now = native.state();
    delayed.complete(old);
    await lateQuery;
    await native.send(kMethodPlaneHubStateChanged, old);
    await native.send(kMethodPlaneHubStateChanged, {...now, kEngineEpoch: 99});
    expect(native.bridge.lastHubState, now);
    await native.send(kMethodPlaneHubStateChanged,
        {...now, 'phase': 'connected', kGeneration: 4});
    expect(native.bridge.lastHubState?[kGeneration], 4);
    expect(states.last['phase'], 'connected');
  });
}
