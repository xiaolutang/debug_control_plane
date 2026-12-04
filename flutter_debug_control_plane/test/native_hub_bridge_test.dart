import 'dart:async';

import 'package:debug_control_plane/debug_control_plane.dart';
import 'package:flutter/services.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';
import 'package:flutter_test/flutter_test.dart';

class _Cap implements Capability {
  _Cap([this.capId = 'demo']);
  final String capId;
  final eventsController = StreamController<DebugEvent>.broadcast(sync: true);
  @override
  String get id => capId;
  @override
  List<Resource> get resources => [];
  @override
  List<Command> get commands => [];
  @override
  Map<String, Object?> state() => {};
  @override
  Stream<DebugEvent> get events => eventsController.stream;
}

class _RouteCap extends _Cap {
  int calls = 0;
  @override
  List<Resource> get resources => [
        Resource(
            method: 'GET',
            path: const ['test'],
            handler: (_) async {
              calls++;
              return {'ok': true};
            })
      ];
}

class _CommandCap extends _Cap {
  final calls = <RouteContext>[];
  @override
  List<Command> get commands => [
        Command(
            method: 'POST',
            path: const ['apply'],
            handler: (context) async {
              calls.add(context);
              return {'applied': true};
            })
      ];
}

/// Resource handler that parks on a gate until the test releases it — holds
/// one reverse invoke in flight across a concurrent page close.
class _GatedCap extends _Cap {
  final gate = Completer<void>();
  bool started = false;
  @override
  List<Resource> get resources => [
        Resource(
            method: 'GET',
            path: const ['slow'],
            handler: (_) async {
              started = true;
              await gate.future;
              return {'drained': true};
            })
      ];
}

/// The `capability.invoke.result` frame the bridge filled for [reqId].
Map<String, Object?> _invokeReply(List<MethodCall> sent, int reqId) => (sent
        .lastWhere((c) =>
            c.method == kMethodCapabilityInvokeResult &&
            (c.arguments as Map)['reqId'] == reqId)
        .arguments as Map)
    .cast<String, Object?>();

int _operation = 0;
Map<String, Object?> _starting(int epoch) => {
      'engineEpoch': epoch,
      'operationId': 'start-${++_operation}',
      'phase': 'connecting'
    };

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  const channel = MethodChannel(kMethodChannel);
  Future<int> start(NativeControlPlaneBridge bridge) => bridge.startHub(
      hubUrl: Uri.parse('ws://localhost:8765/app'),
      deviceId: 'd',
      deviceName: 'device',
      appId: 'a',
      appName: 'app');

  /// Deliver one native -> Dart reverse call and decode its direct envelope
  /// (error envelopes surface as PlatformException).
  Future<Object?> deliver(String method, Map<String, Object?> args) async {
    final response = Completer<ByteData?>();
    await messenger.handlePlatformMessage(
        kMethodChannel,
        const StandardMethodCodec().encodeMethodCall(MethodCall(method, args)),
        response.complete);
    final data = await response.future;
    return data == null
        ? null
        : const StandardMethodCodec().decodeEnvelope(data);
  }

  /// One page-scope reverse invoke (`capability.invoke`); the answer is the
  /// filled `capability.invoke.result` frame, not the direct envelope.
  Future<void> pageInvoke(int reqId,
      {String? registrationId,
      Object? engineEpoch,
      String? invocationId}) async {
    await deliver(kMethodCapabilityInvoke, {
      'reqId': reqId,
      'capId': 'demo',
      'routeKind': 'resource',
      'routeIndex': 0,
      'scope': 'page',
      'pageId': 'home',
      if (registrationId != null) kRegistrationId: registrationId,
      if (engineEpoch != null) kEngineEpoch: engineEpoch,
      kInvocationId: invocationId,
    });
    await Future<void>.delayed(Duration.zero);
  }

  Matcher channelError(String code) =>
      throwsA(isA<PlatformException>().having((e) => e.code, 'code', code));

  tearDown(() {
    messenger.setMockMethodCallHandler(channel, null);
    channel.setMethodCallHandler(null);
  });

  test('missing stop on an idle bridge permits registration and disposal', () async {
    for (final missing in ['fresh', 'describe', 'start']) {
      final bridge = NativeControlPlaneBridge()..attach();
      var available = false;
      messenger.setMockMethodCallHandler(channel, (call) async {
        if (call.method == kMethodEngineDescribe && (available || missing == 'start')) {
          return {kEngineEpoch: 7};
        }
        if (!available) throw MissingPluginException();
        if (call.method == kMethodCapabilityRegister) {
          return {'status': 'committed', 'eventToken': (call.arguments as Map)[kEventToken]};
        }
        if (call.method == kMethodCapabilityCloseBegin) return {kCloseId: 'c'};
        return null;
      });
      if (missing != 'fresh') {
        await expectLater(start(bridge), channelError('unsupported_platform'));
      }
      await expectLater(bridge.stopHub(), channelError('unsupported_platform'));
      await expectLater(bridge.stopHub(), channelError('unsupported_platform'));
      await bridge.dispose();
      bridge.attach();
      await expectLater(bridge.stopHub(), channelError('unsupported_platform'));
      available = true;
      final cap = _Cap();
      await bridge.registerHub(BridgeCapability(cap));
      await bridge.unregister(cap.id);
      await bridge.dispose();
      await cap.eventsController.close();
    }
  });

  test('missing stop with a prepared registration retains pending cleanup', () async {
    final bridge = NativeControlPlaneBridge()..attach();
    var canStop = false;
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == kMethodEngineDescribe) return {kEngineEpoch: 7};
      if (call.method == kMethodCapabilityRegister) {
        return {'status': 'committed', 'eventToken': (call.arguments as Map)[kEventToken]};
      }
      if (call.method == kMethodPlaneStopHub && !canStop) throw MissingPluginException();
      return null;
    });
    final cap = _Cap();
    await bridge.registerHub(BridgeCapability(cap));
    await expectLater(bridge.stopHub(), channelError('unsupported_platform'));
    await expectLater(bridge.dispose(), throwsStateError);
    expect(() => bridge.eventBinding(cap.id), throwsStateError);
    canStop = true;
    await bridge.stopHub();
    await bridge.dispose();
    await cap.eventsController.close();
  });

  test('missing and invalid engine descriptions prevent registration and start',
      () async {
    for (final registerFirst in [true, false]) {
      for (final epoch in [null, 0, 1.5]) {
        final calls = <String>[];
        messenger.setMockMethodCallHandler(channel, (call) async {
          calls.add(call.method);
          if (epoch == null) throw MissingPluginException();
          return {kEngineEpoch: epoch};
        });
        final bridge = NativeControlPlaneBridge();
        final action = registerFirst
            ? bridge.registerHub(BridgeCapability(_Cap()))
            : start(bridge);
        await expectLater(
            action,
            epoch == null
                ? channelError('unsupported_platform')
                : throwsStateError);
        expect(calls, [kMethodEngineDescribe]);
        expect(bridge.lastHubState, isNull);
        await bridge.dispose();
      }
    }
  });

  test(
      'invalid config, conflict, missing start and mismatched epoch fail explicitly',
      () async {
    final bridge = NativeControlPlaneBridge()..attach();
    final wrongEngine = _starting(8);
    var failure = 'hub_config_conflict';
    final calls = <String>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call.method);
      if (call.method == kMethodEngineDescribe) return {kEngineEpoch: 7};
      if (failure == 'epoch') return wrongEngine;
      if (failure == 'missing') throw MissingPluginException();
      throw PlatformException(code: failure);
    });
    await expectLater(
        bridge.startHub(
            hubUrl: Uri.parse('https://localhost/app'),
            deviceId: 'd',
            deviceName: 'd',
            appId: 'a',
            appName: 'a'),
        channelError('invalid_arguments'));
    expect(calls, isEmpty);
    await expectLater(start(bridge), channelError('hub_config_conflict'));
    failure = 'missing';
    await expectLater(start(bridge), channelError('unsupported_platform'));
    failure = 'epoch';
    await expectLater(start(bridge), throwsStateError);
    await deliver(kMethodPlaneHubStateChanged, wrongEngine);
    expect(bridge.lastHubState, isNull);
    await bridge.dispose();
  });

  test(
      'operation identity and generation fence queries and events across restart',
      () async {
    final bridge = NativeControlPlaneBridge()..attach();
    final seen = <Map<String, Object?>>[];
    final sub = bridge.hubStates.listen(seen.add);
    final requests = <String>[];
    final stops = <Object?>[];
    var effective = '';
    var response = <String, Object?>{};
    Completer<Map<String, Object?>>? delayedQuery;
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == kMethodEngineDescribe) return {kEngineEpoch: 7};
      final args = call.arguments as Map;
      switch (call.method) {
        case kMethodPlaneStartHub:
          final requested = args[kOperationId] as String;
          expect(requested, isNotEmpty);
          expect(args, {
            kHubUrl: 'ws://localhost:8765/app',
            kDeviceId: 'd',
            kDeviceName: 'device',
            kAppId: 'a',
            kAppName: 'app',
            kEngineEpoch: 7,
            kOperationId: requested
          });
          requests.add(requested);
          effective = requests.length == 1 ? requested : 'android-assigned';
          return {
            kEngineEpoch: 7,
            kOperationId: effective,
            'phase': 'connecting'
          };
        case kMethodPlaneHubState:
          expect(args, {kEngineEpoch: 7, kOperationId: effective});
          return delayedQuery?.future ?? response;
        case kMethodPlaneStopHub:
          stops.add(args[kOperationId]);
          return null;
      }
      throw MissingPluginException();
    });
    for (var i = 0; i < 2; i++) {
      await start(bridge);
      expect(bridge.lastHubState?['phase'], 'connecting');
      final current = {
        kEngineEpoch: 7,
        kOperationId: effective,
        'phase': 'online',
        kGeneration: 5
      };
      delayedQuery = Completer<Map<String, Object?>>();
      final pendingQuery = bridge.hubState();
      await Future<void>.delayed(Duration.zero);
      await deliver(kMethodPlaneHubStateChanged, current);
      delayedQuery.complete({kEngineEpoch: 7, kOperationId: effective, 'phase': 'connecting'});
      expect(await pendingQuery, current);
      delayedQuery = null;
      expect(bridge.lastHubState, current);
      final stale = [
        {...current, kEngineEpoch: 6},
        {
          kEngineEpoch: 7,
          kOperationId: i == 1 ? requests.last : 'wrong',
          'phase': 'connecting'
        },
        {...current, kGeneration: 4},
      ];
      await Future<void>.delayed(Duration.zero);
      final count = seen.length;
      for (final state in stale) {
        await deliver(kMethodPlaneHubStateChanged, state);
        response = state;
        await expectLater(bridge.hubState(), throwsStateError);
      }
      expect(seen, hasLength(count));
      expect(bridge.lastHubState, current);
      for (final phase in ['offline', 'retrying', 'awaiting_welcome']) {
        await deliver(kMethodPlaneHubStateChanged,
            {kEngineEpoch: 7, kOperationId: effective, 'phase': phase});
        expect(bridge.lastHubState?['phase'], phase);
      }
      response = {...current, kGeneration: 4};
      await expectLater(bridge.hubState(), throwsStateError);
      response = {...current, kGeneration: 6, 'phase': 'connected'};
      expect(await bridge.hubState(), response);
      await deliver(
          kMethodPlaneHubStateChanged, {...response, 'phase': 'incompatible'});
      expect(bridge.lastHubState?['phase'], 'incompatible');
      await bridge.stopHub();
      expect(stops.last, effective);
      await deliver(kMethodPlaneHubStateChanged, current);
      expect(bridge.lastHubState?['phase'], 'stopped');
    }
    expect(requests.toSet(), hasLength(2));
    await bridge.stopHub();
    expect(bridge.lastHubState?['phase'], 'stopped');
    await sub.cancel();
    await bridge.dispose();
  });

  test('start uses native channel and rejects concurrent start', () async {
    final pending = Completer<Object?>();
    var starts = 0;
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == kMethodEngineDescribe) return {kEngineEpoch: 7};
      if (call.method == kMethodPlaneStartHub) {
        starts++;
        return pending.future;
      }
      return null;
    });
    final bridge = NativeControlPlaneBridge();
    final first = start(bridge);
    await expectLater(start(bridge), channelError('hub_already_started'));
    pending.complete(_starting(7));
    expect(await first, 7);
    await expectLater(start(bridge), channelError('hub_already_started'));
    expect(starts, 1);
    await bridge.stop();
    await bridge.dispose();
  });

  test('hub stop and restart preserve engine identity and registrations',
      () async {
    final sent = <String>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      sent.add(call.method);
      switch (call.method) {
        case kMethodEngineDescribe:
          return {kEngineEpoch: 7};
        case kMethodPlaneStartHub:
          return _starting(7);
        case kMethodCapabilityRegister:
          return {
            'status': 'committed',
            'eventToken': (call.arguments as Map)['eventToken']
          };
        case kMethodCapabilityCloseBegin:
          return {'closeId': 'c'};
        default:
          return null;
      }
    });
    final bridge = NativeControlPlaneBridge();
    await start(bridge);
    await bridge.register(BridgeCapability(_Cap()));
    await bridge.stop();
    expect(sent, contains('plane.stopHub'));
    expect(await start(bridge), 7);
    expect(bridge.registeredIds, contains('demo'));
    await bridge.closeAwait(await bridge.closeBegin('demo'));
    await bridge.stop();
    await bridge.dispose();
  });

  test('legacy registration survives hub start and waits for close drain',
      () async {
    final calls = <MethodCall>[];
    final closeReply = Completer<Object?>();
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call);
      switch (call.method) {
        case kMethodEngineDescribe:
          return {kEngineEpoch: 7};
        case kMethodPlaneStartHub:
          return _starting(7);
        case kMethodCapabilityCloseBegin:
          return {'closeId': 'legacy-close'};
        case kMethodCapabilityCloseAwait:
          return closeReply.future;
        default:
          return null;
      }
    });
    final bridge = NativeControlPlaneBridge()..attach();
    final cap = _RouteCap();
    await bridge.register(BridgeCapability(cap));
    await start(bridge);
    final data = const StandardMethodCodec()
        .encodeMethodCall(MethodCall(kMethodCapabilityInvoke, {
      'reqId': 42,
      'capId': 'demo',
      'scope': 'app',
      'routeKind': 'resource',
      'routeIndex': 0,
      'invocationId': null,
    }));
    await messenger.handlePlatformMessage(kMethodChannel, data, (_) {});
    await Future<void>.delayed(Duration.zero);
    expect(cap.calls, 1);
    cap.eventsController
        .add(DebugEvent(type: 'legacy', sequence: 0, payload: {}));
    await Future<void>.delayed(Duration.zero);
    final event =
        calls.lastWhere((c) => c.method == kMethodEventsEmit).arguments as Map;
    expect(event.containsKey('registrationId'), false);
    final closing = await bridge.closeBegin('demo');
    final drain = bridge.closeAwait(closing);
    expect(bridge.registeredIds, contains('demo'));
    closeReply.complete(null);
    await drain;
    await bridge.stop();
    await bridge.dispose();
    await cap.eventsController.close();
  });

  test('stop fences an outstanding start reply after a new start succeeds',
      () async {
    final entered = Completer<void>();
    final pending = Completer<Object?>();
    final current = _starting(7);
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == kMethodEngineDescribe) return {kEngineEpoch: 7};
      if (call.method == kMethodPlaneStartHub) {
        if (entered.isCompleted) return current;
        entered.complete();
        return pending.future;
      }
      if (call.method == kMethodPlaneHubState) {
        expect((call.arguments as Map)[kOperationId], current[kOperationId]);
        return current;
      }
      return null;
    });
    final bridge = NativeControlPlaneBridge()..attach();
    final seen = <Map<String, Object?>>[];
    final sub = bridge.hubStates.listen(seen.add);
    final error = expectLater(start(bridge), throwsStateError);
    await entered.future;
    await bridge.stop();
    await start(bridge);
    final old = _starting(7);
    pending.complete(old);
    await error;
    expect(await bridge.hubState(), current);
    await Future<void>.delayed(Duration.zero);
    expect(seen, isNot(contains(old)));
    await sub.cancel();
    await bridge.stop();
    await bridge.dispose();
  });

  test(
      'register before start resolves committed and failed command delivery never replays',
      () async {
    final sent = <MethodCall>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      sent.add(call);
      switch (call.method) {
        case kMethodEngineDescribe:
          return {kEngineEpoch: 11};
        case kMethodCapabilityRegister:
          throw PlatformException(code: 'lost_register_response');
        case kMethodCapabilityResolveOrAbort:
          return {'status': 'committed'};
        case kMethodCapabilityInvokeResult:
          throw PlatformException(code: 'lost_result');
        case kMethodCapabilityCloseBegin:
          return {kCloseId: 'closed'};
        default:
          return null;
      }
    });
    final bridge = NativeControlPlaneBridge()..attach();
    final cap = _CommandCap();
    final page = CapabilityScope.page(pageId: 'editor');
    await bridge.registerHub(BridgeCapability(cap), scope: page);
    final id = bridge.eventBinding('demo', scope: page).registrationId;
    expect(id, isNotEmpty);
    expect(sent.map((c) => c.method), [
      kMethodEngineDescribe,
      kMethodCapabilityRegister,
      kMethodCapabilityResolveOrAbort
    ]);
    expect((sent[1].arguments as Map)['commands'], [
      {
        'method': 'POST',
        'path': ['apply']
      }
    ]);
    expect(sent[2].arguments, {kRegistrationId: id, kEngineEpoch: 11});
    final identity = {
      kEngineEpoch: 11,
      kRegistrationId: id,
      kInvocationId: 'invoke-1',
      'reqId': 88
    };
    await expectLater(
        deliver(kMethodCapabilityInvoke, {
          ...identity,
          'scope': 'page',
          'pageId': 'editor',
          'capId': 'demo',
          'routeKind': 'command',
          'routeIndex': 0,
          'pathParams': {'id': '7'},
          'body': {'quantity': 3}
        }),
        channelError('lost_result'));
    expect(cap.calls.single.pathParams, {'id': '7'});
    expect(cap.calls.single.body, {'quantity': 3});
    expect(_invokeReply(sent, 88), {
      ...identity,
      'result': {'applied': true}
    });
    await expectLater(
        deliver(kMethodCapabilityInvoke, {
          ...identity,
          kRegistrationId: 'old',
          'reqId': 89,
          'scope': 'page',
          'pageId': 'editor',
          'capId': 'demo',
          'routeKind': 'command',
          'routeIndex': 0
        }),
        channelError('lost_result'));
    final stale = _invokeReply(sent, 89);
    expect(stale.containsKey('result'), isFalse);
    expect(stale['error'], {
      'statusCode': 410,
      'code': 'page_capability_gone',
      'message': 'Registration is unavailable.'
    });
    expect(cap.calls, hasLength(1));
    expect(sent.where((c) => c.method == kMethodCapabilityInvokeResult),
        hasLength(2));
    await bridge.unregister('demo', scope: page);
    await bridge.dispose();
    await cap.eventsController.close();
  });

  test('queued event retains original registration across re-registration',
      () async {
    final sent = <Map>[];
    final pendingEvent = Completer<Object?>();
    var closes = 0;
    messenger.setMockMethodCallHandler(channel, (call) async {
      switch (call.method) {
        case kMethodEngineDescribe:
          return {kEngineEpoch: 7};
        case kMethodPlaneStartHub:
          return _starting(7);
        case kMethodCapabilityRegister:
          sent.add(Map.from(call.arguments as Map));
          return {
            'status': 'committed',
            'eventToken': (call.arguments as Map)['eventToken']
          };
        case kMethodEventsEmit:
          sent.add(Map.from(call.arguments as Map));
          return pendingEvent.future;
        case kMethodCapabilityCloseBegin:
          return {'closeId': 'c${++closes}'};
        default:
          return null;
      }
    });
    final bridge = NativeControlPlaneBridge();
    final old = _Cap();
    await start(bridge);
    await bridge.register(BridgeCapability(old));
    final oldBinding = bridge.eventBinding('demo');
    old.eventsController
        .add(DebugEvent(type: 'changed', sequence: 0, payload: {}));
    await Future<void>.delayed(Duration.zero);
    await bridge.closeAwait(await bridge.closeBegin('demo'));
    await bridge.register(BridgeCapability(_Cap()));
    await expectLater(
        bridge.emitEvent(
            'demo', DebugEvent(type: 'late', sequence: 0, payload: {}),
            registrationId: oldBinding.registrationId,
            engineEpoch: oldBinding.engineEpoch),
        throwsStateError);
    await expectLater(
        bridge.emitEvent(
            'demo', DebugEvent(type: 'late', sequence: 0, payload: {})),
        throwsStateError);
    expect(sent[1]['registrationId'], sent[0]['registrationId']);
    expect(sent[1]['engineEpoch'], 7);
    expect(sent[0]['eventToken'], oldBinding.registrationId);
    expect(sent[1]['eventToken'], oldBinding.registrationId);
    expect(sent[2]['registrationId'], isNot(sent[0]['registrationId']));
    pendingEvent.complete(null);
    await bridge.closeAwait(await bridge.closeBegin('demo'));
    await bridge.stop();
    await bridge.dispose();
    await old.eventsController.close();
  });

  test(
      'event pump exposes native rejection and overflow without uncaught errors',
      () async {
    var code = 'invalid_request';
    messenger.setMockMethodCallHandler(channel, (call) async {
      switch (call.method) {
        case kMethodEngineDescribe:
          return {kEngineEpoch: 7};
        case kMethodPlaneStartHub:
          return _starting(7);
        case kMethodCapabilityRegister:
          return {
            'status': 'committed',
            'eventToken': (call.arguments as Map)['eventToken']
          };
        case kMethodCapabilityCloseBegin:
          return {'closeId': 'c'};
        case kMethodEventsEmit:
          throw PlatformException(code: code);
        default:
          return null;
      }
    });
    final bridge = NativeControlPlaneBridge();
    final cap = _Cap();
    final failures = <CapabilityEventForwardError>[];
    final subscription = bridge.eventErrors.listen(failures.add);
    await start(bridge);
    await bridge.register(BridgeCapability(cap));
    cap.eventsController
        .add(DebugEvent(type: 'first', sequence: 0, payload: {}));
    await Future<void>.delayed(Duration.zero);
    code = 'event_overflow';
    cap.eventsController
        .add(DebugEvent(type: 'second', sequence: 0, payload: {}));
    await Future<void>.delayed(Duration.zero);
    expect(failures.map((e) => (e.error as PlatformException).code),
        ['invalid_request', 'event_overflow']);
    expect(bridge.lastEventError, same(failures.last));
    await bridge.closeAwait(await bridge.closeBegin('demo'));
    await bridge.stop();
    await bridge.dispose();
    await subscription.cancel();
    await cap.eventsController.close();
  });

  test('unknown registration retains handler until native abort is confirmed',
      () async {
    var resolution = 'indeterminate';
    String? registrationId;
    messenger.setMockMethodCallHandler(channel, (call) async {
      if (call.method == kMethodEngineDescribe) return {kEngineEpoch: 7};
      if (call.method == kMethodPlaneStartHub) return _starting(7);
      if (call.method == kMethodCapabilityRegister) {
        registrationId = (call.arguments as Map)['registrationId'] as String;
        throw PlatformException(code: 'lost_response');
      }
      if (call.method == kMethodCapabilityResolveOrAbort)
        return {'status': resolution};
      return null;
    });
    final bridge = NativeControlPlaneBridge();
    await start(bridge);
    await expectLater(bridge.register(BridgeCapability(_Cap())),
        throwsA(isA<RegistrationIndeterminate>()));
    await expectLater(bridge.dispose(), throwsStateError);
    await expectLater(
        bridge.register(BridgeCapability(_Cap())), throwsStateError);
    resolution = 'aborted';
    expect(await bridge.resolveRegistration(registrationId!), 'aborted');
    await bridge.stop();
    await bridge.dispose();
  });

  test('committed registration is retained until closeAwait completes',
      () async {
    final pending = Completer<Object?>();
    messenger.setMockMethodCallHandler(channel, (call) async {
      switch (call.method) {
        case kMethodEngineDescribe:
          return {kEngineEpoch: 9};
        case kMethodPlaneStartHub:
          return _starting(9);
        case kMethodCapabilityRegister:
          return {
            'status': 'committed',
            'eventToken': (call.arguments as Map)['eventToken']
          };
        case kMethodCapabilityCloseBegin:
          return {'closeId': 'close-1'};
        case kMethodCapabilityCloseAwait:
          return pending.future;
        default:
          return null;
      }
    });
    final bridge = NativeControlPlaneBridge();
    await start(bridge);
    await bridge.register(BridgeCapability(_Cap()));
    final close = await bridge.closeBegin('demo');
    final wait = bridge.closeAwait(close);
    await expectLater(bridge.dispose(), throwsStateError);
    pending.complete(null);
    await wait;
    expect(bridge.registeredIds, isEmpty);
    await bridge.stop();
    await bridge.dispose();
  });

  test(
      'prepared handler accepts matching callback before commit reply and rejects stale epoch',
      () async {
    final pending = Completer<Object?>();
    final calls = <MethodCall>[];
    String? registrationId;
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call);
      switch (call.method) {
        case kMethodEngineDescribe:
          return {kEngineEpoch: 5};
        case kMethodPlaneStartHub:
          return _starting(5);
        case kMethodCapabilityRegister:
          registrationId = (call.arguments as Map)['registrationId'] as String;
          return pending.future;
        case kMethodCapabilityCloseBegin:
          return {'closeId': 'c'};
        default:
          return null;
      }
    });
    final bridge = NativeControlPlaneBridge()..attach();
    await start(bridge);
    final cap = _RouteCap();
    final registering = bridge.register(BridgeCapability(cap));
    await Future<void>.delayed(Duration.zero);
    Future<void> invoke(int epoch) async {
      final data = const StandardMethodCodec()
          .encodeMethodCall(MethodCall(kMethodCapabilityInvoke, {
        'reqId': epoch,
        'capId': 'demo',
        'routeKind': 'resource',
        'routeIndex': 0,
        'scope': 'app',
        'registrationId': registrationId,
        'engineEpoch': epoch,
        'invocationId': null,
      }));
      await messenger.handlePlatformMessage(kMethodChannel, data, (_) {});
      await Future<void>.delayed(Duration.zero);
    }

    await invoke(5);
    expect(cap.calls, 1);
    final stateCall = const StandardMethodCodec()
        .encodeMethodCall(MethodCall(kMethodCapabilityStatePull, {
      'reqId': 20,
      'capId': 'demo',
      'scope': 'app',
      'registrationId': registrationId,
      'engineEpoch': 5,
    }));
    await messenger.handlePlatformMessage(kMethodChannel, stateCall, (_) {});
    await Future<void>.delayed(Duration.zero);
    final state = calls
        .where((call) => call.method == kMethodCapabilityStateResult)
        .last
        .arguments as Map;
    expect(state['registrationId'], registrationId);
    expect(state['engineEpoch'], 5);
    await invoke(4);
    expect(cap.calls, 1);
    final stale = calls
        .where((call) => call.method == kMethodCapabilityInvokeResult)
        .last
        .arguments as Map;
    expect((stale['error'] as Map)['code'], 'page_capability_gone');
    pending.complete({'status': 'committed', 'eventToken': registrationId});
    await registering;
    final close = await bridge.closeBegin('demo');
    await bridge.closeAwait(close);
    await bridge.stop();
    await bridge.dispose();
  });

  test(
    'page scope prepared window serves matching identity and rejects stale epoch or missing invocationId',
    () async {
      final pending = Completer<Object?>();
      final sent = <MethodCall>[];
      String? registrationId;
      messenger.setMockMethodCallHandler(channel, (call) async {
        sent.add(call);
        switch (call.method) {
          case kMethodEngineDescribe:
            return {kEngineEpoch: 6};
          case kMethodPlaneStartHub:
            return _starting(6);
          case kMethodCapabilityRegister:
            registrationId =
                (call.arguments as Map)[kRegistrationId] as String;
            return pending.future;
          case kMethodCapabilityCloseBegin:
            return {'closeId': 'page-close'};
          default:
            return null;
        }
      });
      final bridge = NativeControlPlaneBridge()..attach();
      await start(bridge);
      final cap = _RouteCap();
      final page = CapabilityScope.page(pageId: 'home', pageName: 'Home');
      final registering = bridge.register(BridgeCapability(cap), scope: page);
      await Future<void>.delayed(Duration.zero);

      // The register frame bridges the page declaration plus the registration
      // identity the native commit point must confirm.
      final declaration =
          (sent.lastWhere((c) => c.method == kMethodCapabilityRegister)
                  .arguments as Map)
              .cast<String, Object?>();
      expect(declaration['capId'], 'demo');
      expect(declaration['scope'], 'page');
      expect(declaration['pageId'], 'home');
      expect(declaration['pageName'], 'Home');
      expect(declaration[kEngineEpoch], 6);
      expect(declaration[kRegistrationId], registrationId);
      expect(declaration[kEventToken], registrationId);

      // PREPARED window: a matching identity routes to the page handler...
      await pageInvoke(1,
          registrationId: registrationId,
          engineEpoch: 6,
          invocationId: 'inv-1');
      // ...and a concurrent second invoke is served as well.
      await pageInvoke(2,
          registrationId: registrationId,
          engineEpoch: 6,
          invocationId: 'inv-2');
      expect(cap.calls, 2);
      expect(_invokeReply(sent, 1)['result'], {'ok': true});
      expect(_invokeReply(sent, 2)['result'], {'ok': true});
      expect(_invokeReply(sent, 2)[kRegistrationId], registrationId);
      expect(_invokeReply(sent, 2)[kEngineEpoch], 6);
      expect(_invokeReply(sent, 2)[kInvocationId], 'inv-2');

      // A stale engine epoch is rejected with the 410 family.
      await pageInvoke(3,
          registrationId: registrationId,
          engineEpoch: 5,
          invocationId: 'inv-3');
      final stale = _invokeReply(sent, 3)['error'] as Map;
      expect(stale['statusCode'], 410);
      expect(stale['code'], 'page_capability_gone');
      expect(cap.calls, 2);

      // A page invoke without invocationId is rejected the same way.
      await pageInvoke(4,
          registrationId: registrationId, engineEpoch: 6, invocationId: null);
      expect((_invokeReply(sent, 4)['error'] as Map)['code'],
          'page_capability_gone');
      expect(cap.calls, 2);

      // Matching state.pull is served with the registration identity.
      await deliver(kMethodCapabilityStatePull, {
        'reqId': 20,
        'capId': 'demo',
        'scope': 'page',
        'pageId': 'home',
        kRegistrationId: registrationId,
        kEngineEpoch: 6,
      });
      await Future<void>.delayed(Duration.zero);
      final state =
          (sent.lastWhere((c) => c.method == kMethodCapabilityStateResult)
                  .arguments as Map)
              .cast<String, Object?>();
      expect(state['reqId'], 20);
      expect(state[kRegistrationId], registrationId);
      expect(state[kEngineEpoch], 6);

      // A stale state.pull is rejected before any state.result is filled.
      await expectLater(
          deliver(kMethodCapabilityStatePull, {
            'reqId': 21,
            'capId': 'demo',
            'scope': 'page',
            'pageId': 'home',
            kRegistrationId: registrationId,
            kEngineEpoch: 5,
          }),
          throwsA(isA<PlatformException>()
              .having((e) => e.code, 'code', 'page_capability_gone')));

      // Before the commit confirmation the entry is not active: no binding,
      // and no identity-carrying event forwarding (the pump does not exist).
      expect(() => bridge.eventBinding('demo', scope: page), throwsStateError);
      cap.eventsController
          .add(DebugEvent(type: 'premature', sequence: 0, payload: {}));
      await Future<void>.delayed(Duration.zero);
      expect(sent.where((c) => c.method == kMethodEventsEmit), isEmpty);

      // The confirmed commit is the single activation point.
      pending.complete({'status': 'committed', 'eventToken': registrationId});
      await registering;
      final binding = bridge.eventBinding('demo', scope: page);
      expect(binding.registrationId, registrationId);
      expect(binding.engineEpoch, 6);
      // KD-2: page ids never enter the app-only debug view.
      expect(bridge.registeredIds, isNot(contains('demo')));

      // After commit the pump forwards frames carrying the identity.
      cap.eventsController.add(
          DebugEvent(type: 'changed', sequence: 0, payload: {'n': 1}));
      await Future<void>.delayed(Duration.zero);
      final frame =
          (sent.lastWhere((c) => c.method == kMethodEventsEmit).arguments
                  as Map)
              .cast<String, Object?>();
      expect(frame['capId'], 'demo');
      expect(frame['scope'], 'page');
      expect(frame['pageId'], 'home');
      expect(frame[kRegistrationId], registrationId);
      expect(frame[kEventToken], registrationId);
      expect(frame[kEngineEpoch], 6);

      // Two-phase close carries the page scope identity both ways.
      final close = await bridge.closeBegin('demo', scope: page);
      final closeArgs =
          (sent.lastWhere((c) => c.method == kMethodCapabilityCloseBegin)
                  .arguments as Map)
              .cast<String, Object?>();
      expect(closeArgs['scope'], 'page');
      expect(closeArgs['pageId'], 'home');
      expect(closeArgs[kRegistrationId], registrationId);
      expect(closeArgs[kEngineEpoch], 6);
      await bridge.closeAwait(close);
      await bridge.stop();
      await bridge.dispose();
      await cap.eventsController.close();
    });

  test(
    'page scope lost register reply with aborted resolution leaves no committed change and allows re-register',
    () async {
      var resolution = 'aborted';
      final sent = <MethodCall>[];
      var registers = 0;
      String? firstRegistrationId;
      messenger.setMockMethodCallHandler(channel, (call) async {
        sent.add(call);
        switch (call.method) {
          case kMethodEngineDescribe:
            return {kEngineEpoch: 6};
          case kMethodPlaneStartHub:
            return _starting(6);
          case kMethodCapabilityRegister:
            registers++;
            final id = (call.arguments as Map)[kRegistrationId] as String;
            if (registers == 1) {
              firstRegistrationId = id;
              throw PlatformException(code: 'lost_response');
            }
            return {'status': 'committed', 'eventToken': id};
          case kMethodCapabilityResolveOrAbort:
            return {'status': resolution};
          case kMethodCapabilityCloseBegin:
            return {'closeId': 'page-close'};
          default:
            return null;
        }
      });
      final bridge = NativeControlPlaneBridge()..attach();
      await start(bridge);
      final page = CapabilityScope.page(pageId: 'home');
      final cap = _RouteCap();
      await expectLater(bridge.register(BridgeCapability(cap), scope: page),
          throwsStateError);

      // No committed-change residue: not active, identity unusable for
      // binding/emit, nothing forwarded, and the page id never listed (KD-2).
      expect(() => bridge.eventBinding('demo', scope: page), throwsStateError);
      await expectLater(
          bridge.emitEvent(
              'demo', DebugEvent(type: 'late', sequence: 0, payload: {}),
              scope: page,
              registrationId: firstRegistrationId,
              engineEpoch: 6),
          throwsStateError);
      cap.eventsController
          .add(DebugEvent(type: 'dropped', sequence: 0, payload: {}));
      await Future<void>.delayed(Duration.zero);
      expect(sent.where((c) => c.method == kMethodEventsEmit), isEmpty);
      expect(bridge.registeredIds, isEmpty);

      // The aborted identity is dead for reverse invokes too.
      await pageInvoke(1,
          registrationId: firstRegistrationId,
          engineEpoch: 6,
          invocationId: 'inv-1');
      expect((_invokeReply(sent, 1)['error'] as Map)['code'],
          'page_capability_gone');
      expect(cap.calls, 0);

      // Re-registration under the same page key succeeds (no local residue).
      final fresh = _RouteCap();
      await bridge.register(BridgeCapability(fresh), scope: page);
      final secondId =
          (sent.lastWhere((c) => c.method == kMethodCapabilityRegister)
                  .arguments as Map)[kRegistrationId] as String;
      expect(secondId, isNot(firstRegistrationId));
      await pageInvoke(2,
          registrationId: secondId, engineEpoch: 6, invocationId: 'inv-2');
      expect(_invokeReply(sent, 2)['result'], {'ok': true});
      expect(fresh.calls, 1);

      // The page unregister path keeps the two-phase close semantics.
      await bridge.unregister('demo', scope: page);
      expect(
          sent.where((c) => c.method == kMethodCapabilityCloseBegin),
          hasLength(1));
      await bridge.stop();
      await bridge.dispose();
      await cap.eventsController.close();
      await fresh.eventsController.close();
    });

  test(
    'page scope indeterminate outcome retains the handler until native resolution',
    () async {
      var resolution = 'indeterminate';
      final sent = <MethodCall>[];
      var registers = 0;
      String? registrationId;
      messenger.setMockMethodCallHandler(channel, (call) async {
        sent.add(call);
        switch (call.method) {
          case kMethodEngineDescribe:
            return {kEngineEpoch: 6};
          case kMethodPlaneStartHub:
            return _starting(6);
          case kMethodCapabilityRegister:
            registers++;
            registrationId =
                (call.arguments as Map)[kRegistrationId] as String;
            if (registers == 1) throw PlatformException(code: 'lost_response');
            return {'status': 'committed', 'eventToken': registrationId};
          case kMethodCapabilityResolveOrAbort:
            return {'status': resolution};
          case kMethodCapabilityCloseBegin:
            return {'closeId': 'page-close'};
          default:
            return null;
        }
      });
      final bridge = NativeControlPlaneBridge()..attach();
      await start(bridge);
      final page = CapabilityScope.page(pageId: 'home');
      final cap = _RouteCap();
      await expectLater(bridge.register(BridgeCapability(cap), scope: page),
          throwsA(isA<RegistrationIndeterminate>()));

      // The prepared handler is retained: a matching reverse invoke is still
      // served, but the entry is not committed (no binding, no event pump).
      await pageInvoke(1,
          registrationId: registrationId,
          engineEpoch: 6,
          invocationId: 'inv-1');
      expect(_invokeReply(sent, 1)['result'], {'ok': true});
      expect(cap.calls, 1);
      expect(() => bridge.eventBinding('demo', scope: page), throwsStateError);
      cap.eventsController
          .add(DebugEvent(type: 'held', sequence: 0, payload: {}));
      await Future<void>.delayed(Duration.zero);
      expect(sent.where((c) => c.method == kMethodEventsEmit), isEmpty);

      // dispose refuses while the outcome is unresolved.
      await expectLater(bridge.dispose(), throwsStateError);

      // A native abort resolution cleans the local handler; the page can
      // re-open the same capability key.
      resolution = 'aborted';
      expect(await bridge.resolveRegistration(registrationId!), 'aborted');
      expect(() => bridge.eventBinding('demo', scope: page), throwsStateError);
      await bridge.register(BridgeCapability(_RouteCap()), scope: page);
      await bridge.unregister('demo', scope: page);
      await bridge.stop();
      await bridge.dispose();
      await cap.eventsController.close();
    });

  test(
    'page scope rejects stale epoch, superseded registration identity, and old binding',
    () async {
      final sent = <MethodCall>[];
      final ids = <String>[];
      messenger.setMockMethodCallHandler(channel, (call) async {
        sent.add(call);
        switch (call.method) {
          case kMethodEngineDescribe:
            return {kEngineEpoch: 6};
          case kMethodPlaneStartHub:
            return _starting(6);
          case kMethodCapabilityRegister:
            final id = (call.arguments as Map)[kRegistrationId] as String;
            ids.add(id);
            return {'status': 'committed', 'eventToken': id};
          case kMethodCapabilityCloseBegin:
            return {'closeId': 'page-close'};
          default:
            return null;
        }
      });
      final bridge = NativeControlPlaneBridge()..attach();
      await start(bridge);
      final page = CapabilityScope.page(pageId: 'home');
      final cap = _RouteCap();
      await bridge.register(BridgeCapability(cap), scope: page);
      final oldBinding = bridge.eventBinding('demo', scope: page);
      await bridge.unregister('demo', scope: page);

      // The closed identity cannot emit events or bind anymore.
      await expectLater(
          bridge.emitEvent(
              'demo', DebugEvent(type: 'late', sequence: 0, payload: {}),
              scope: page,
              registrationId: oldBinding.registrationId,
              engineEpoch: oldBinding.engineEpoch),
          throwsStateError);
      expect(() => bridge.eventBinding('demo', scope: page), throwsStateError);

      // Re-registration rotates the identity; the old one is rejected.
      await bridge.register(BridgeCapability(_RouteCap()), scope: page);
      final freshId = ids.last;
      expect(freshId, isNot(oldBinding.registrationId));
      await pageInvoke(1,
          registrationId: oldBinding.registrationId,
          engineEpoch: 6,
          invocationId: 'inv-1');
      expect((_invokeReply(sent, 1)['error'] as Map)['code'],
          'page_capability_gone');
      await pageInvoke(2,
          registrationId: freshId, engineEpoch: 4, invocationId: 'inv-2');
      expect((_invokeReply(sent, 2)['error'] as Map)['code'],
          'page_capability_gone');
      await pageInvoke(3,
          registrationId: freshId, engineEpoch: 6, invocationId: null);
      expect((_invokeReply(sent, 3)['error'] as Map)['code'],
          'page_capability_gone');
      await pageInvoke(4,
          registrationId: freshId, engineEpoch: 6, invocationId: 'inv-4');
      expect(_invokeReply(sent, 4)['result'], {'ok': true});

      // closeAwait validates the close identity.
      await expectLater(bridge.closeAwait('unknown-close'), throwsStateError);

      await bridge.unregister('demo', scope: page);
      await bridge.stop();
      await bridge.dispose();
      await cap.eventsController.close();
    });

  test(
    'page scope closeBegin stops event forwarding and drains the in-flight invoke before closeAwait',
    () async {
      final sent = <MethodCall>[];
      final closeAwaitReply = Completer<Object?>();
      String? registrationId;
      messenger.setMockMethodCallHandler(channel, (call) async {
        sent.add(call);
        switch (call.method) {
          case kMethodEngineDescribe:
            return {kEngineEpoch: 6};
          case kMethodPlaneStartHub:
            return _starting(6);
          case kMethodCapabilityRegister:
            registrationId =
                (call.arguments as Map)[kRegistrationId] as String;
            return {'status': 'committed', 'eventToken': registrationId};
          case kMethodCapabilityCloseBegin:
            return {'closeId': 'page-close'};
          case kMethodCapabilityCloseAwait:
            return closeAwaitReply.future;
          default:
            return null;
        }
      });
      final bridge = NativeControlPlaneBridge()..attach();
      await start(bridge);
      final page = CapabilityScope.page(pageId: 'home');
      final cap = _GatedCap();
      await bridge.register(BridgeCapability(cap), scope: page);

      // An admitted event is forwarded while the page is open.
      cap.eventsController
          .add(DebugEvent(type: 'before', sequence: 0, payload: {}));
      await Future<void>.delayed(Duration.zero);
      final forwarded =
          sent.where((c) => c.method == kMethodEventsEmit).length;
      expect(forwarded, 1);

      // Hold one reverse invoke in flight, then linearize the close.
      final inFlight = pageInvoke(1,
          registrationId: registrationId,
          engineEpoch: 6,
          invocationId: 'inv-1');
      // One event-loop turn drains the microtask-only dispatch chain up to
      // the parked handler (the lib has no real timers on this path).
      await Future<void>.delayed(Duration.zero);
      expect(cap.started, isTrue);
      final close = await bridge.closeBegin('demo', scope: page);

      // Closing: no binding, and the pump drops new frames.
      expect(() => bridge.eventBinding('demo', scope: page), throwsStateError);
      cap.eventsController
          .add(DebugEvent(type: 'during', sequence: 0, payload: {}));
      await Future<void>.delayed(Duration.zero);
      expect(sent.where((c) => c.method == kMethodEventsEmit).length,
          forwarded);

      // The already-admitted handler finishes (drain); only after that the
      // close confirmation releases the local handler.
      cap.gate.complete();
      await inFlight;
      expect(_invokeReply(sent, 1)['result'], {'drained': true});
      final drained = bridge.closeAwait(close);
      closeAwaitReply.complete(null);
      await drained;

      // After closeAwait the registration identity is gone.
      await pageInvoke(2,
          registrationId: registrationId,
          engineEpoch: 6,
          invocationId: 'inv-2');
      expect((_invokeReply(sent, 2)['error'] as Map)['code'],
          'page_capability_gone');
      await expectLater(
          bridge.emitEvent(
              'demo', DebugEvent(type: 'after', sequence: 0, payload: {}),
              scope: page,
              registrationId: registrationId,
              engineEpoch: 6),
          throwsStateError);
      await bridge.stop();
      await bridge.dispose();
      await cap.eventsController.close();
    });

  test(
    'PageCapabilityScope registerAll publishes page declarations through the commit point and dispose closes them',
    () async {
      final sent = <MethodCall>[];
      final ids = <String>[];
      var closes = 0;
      messenger.setMockMethodCallHandler(channel, (call) async {
        sent.add(call);
        switch (call.method) {
          case kMethodEngineDescribe:
            return {kEngineEpoch: 6};
          case kMethodPlaneStartHub:
            return _starting(6);
          case kMethodCapabilityRegister:
            final id = (call.arguments as Map)[kRegistrationId] as String;
            ids.add(id);
            return {'status': 'committed', 'eventToken': id};
          case kMethodCapabilityCloseBegin:
            return {'closeId': 'close-${++closes}'};
          default:
            return null;
        }
      });
      final bridge = NativeControlPlaneBridge()..attach();
      await start(bridge);
      final scope = PageCapabilityScope(
          bridge: bridge, pageId: 'home', pageName: 'Home');
      final cap = _RouteCap();
      await scope.registerAll(
          [BridgeCapability(cap), BridgeCapability(_Cap('aux'))]);
      expect(scope.registeredCount, 2);
      expect(ids, hasLength(2));

      // Every declaration went through the native commit point with the page
      // identity; page ids never enter the app-only view (KD-2).
      for (final call in sent.where((c) => c.method == kMethodCapabilityRegister)) {
        final args = call.arguments as Map;
        expect(args['scope'], 'page');
        expect(args['pageId'], 'home');
        expect(args['pageName'], 'Home');
        expect(args[kEngineEpoch], 6);
        expect(args[kEventToken], args[kRegistrationId]);
      }
      expect(bridge.registeredIds, isEmpty);

      await scope.dispose();
      expect(scope.isDisposed, isTrue);
      expect(scope.registeredCount, 0);

      // dispose closed each page capability through the two-phase close with
      // the page scope identity.
      final closeCalls =
          sent.where((c) => c.method == kMethodCapabilityCloseBegin).toList();
      expect(closeCalls, hasLength(2));
      for (final call in closeCalls) {
        final args = call.arguments as Map;
        expect(args['scope'], 'page');
        expect(args['pageId'], 'home');
      }

      // The closed identities no longer admit reverse invokes.
      await pageInvoke(1,
          registrationId: ids.first, engineEpoch: 6, invocationId: 'inv-1');
      expect((_invokeReply(sent, 1)['error'] as Map)['code'],
          'page_capability_gone');
      await bridge.stop();
      await bridge.dispose();
      await cap.eventsController.close();
    });
}
