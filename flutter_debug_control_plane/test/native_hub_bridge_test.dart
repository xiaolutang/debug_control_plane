import 'dart:async';

import 'package:debug_control_plane/debug_control_plane.dart';
import 'package:flutter/services.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';
import 'package:flutter_test/flutter_test.dart';

class _Cap implements Capability {
  final eventsController = StreamController<DebugEvent>.broadcast(sync: true);
  @override
  String get id => 'demo';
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

  test('start uses native channel and rejects concurrent start', () async {
    final pending = Completer<Object?>();
    messenger.setMockMethodCallHandler(
        channel,
        (call) async =>
            call.method == kMethodPlaneStartHub ? pending.future : null);
    final bridge = NativeControlPlaneBridge();
    final first = start(bridge);
    await expectLater(start(bridge), throwsStateError);
    pending.complete(_starting(7));
    expect(await first, 7);
    await bridge.stop();
    await bridge.dispose();
  });

  test('hub stop and restart preserve engine identity and registrations',
      () async {
    final sent = <String>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      sent.add(call.method);
      switch (call.method) {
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

  test('stop invalidates a late hub start response', () async {
    final pending = Completer<Object?>();
    final sent = <String>[];
    messenger.setMockMethodCallHandler(channel, (call) async {
      sent.add(call.method);
      return call.method == kMethodPlaneStartHub ? pending.future : null;
    });
    final bridge = NativeControlPlaneBridge();
    final startResult = start(bridge);
    final error = expectLater(startResult, throwsStateError);
    await bridge.stop();
    expect(sent, contains('plane.stopHub'));
    pending.complete(_starting(7));
    await error;
    await bridge.dispose();
  });

  test('queued event retains original registration across re-registration',
      () async {
    final sent = <Map>[];
    final pendingEvent = Completer<Object?>();
    var closes = 0;
    messenger.setMockMethodCallHandler(channel, (call) async {
      switch (call.method) {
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
}
