import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter/widgets.dart' show ValueKey;
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart'
    show kMethodChannel, NativeControlPlaneBridge;
import 'package:debug_control_plane_acceptance_example/main.dart';
import 'package:debug_control_plane_acceptance_example/src/acceptance_controller.dart';
import 'package:debug_control_plane_acceptance_example/src/android_native_plane.dart';

/// Headless fake messenger owning the single test channel: records
/// Dart->native method calls (with canned answers) and lets tests deliver
/// native->Dart calls into the handler installed by the bridge.
///
/// `setMockMethodCallHandler` is not usable here — [NativeControlPlaneBridge]
/// installs its own handler on the same channel via `attach()`; routing the
/// fake through `setMockMessageHandler` would clobber or be clobbered by it.
class _FakeMessenger implements BinaryMessenger {
  final List<MethodCall> calls = <MethodCall>[];
  MessageHandler? _handler;

  /// Canned answers for Dart->native calls by method name.
  final Map<String, Object?> answers = <String, Object?>{};

  @override
  Future<ByteData?>? send(String channel, ByteData? message) async {
    final call = const StandardMethodCodec().decodeMethodCall(message);
    calls.add(call);
    // Unanswered methods reply with an empty success envelope (null payload)
    // — replying with a raw null would decode as MissingPluginException.
    return const StandardMethodCodec()
        .encodeSuccessEnvelope(answers[call.method]);
  }

  @override
  void setMessageHandler(String channel, MessageHandler? handler) {
    _handler = handler;
  }

  @override
  Future<void> handlePlatformMessage(
    String channel,
    ByteData? data,
    PlatformMessageResponseCallback? callback,
  ) async {}

  List<MethodCall> callsWhere(String method) =>
      calls.where((c) => c.method == method).toList();

  bool get hasHandler => _handler != null;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late _FakeMessenger messenger;
  late AndroidNativePlane host;
  late AcceptanceController controller;

  setUp(() {
    messenger = _FakeMessenger();
    final channel = MethodChannel(
      kMethodChannel,
      const StandardMethodCodec(),
      messenger,
    );
    host =
        AndroidNativePlane(bridge: NativeControlPlaneBridge(channel: channel));
    messenger.answers['plane.start'] = <String, Object?>{
      'uri': 'http://192.168.1.23:45678'
    };
    controller = AcceptanceController.withHost(host);
  });

  tearDown(() async {
    if (controller.planeStatus == AcceptancePlaneStatus.running) {
      await controller.stop();
    }
    controller.dispose();
  });

  test('1. start() attaches, starts plane and registers 4 capabilities',
      () async {
    await controller.start();

    expect(controller.planeRunning, isTrue);
    expect(controller.endpoint, Uri.parse('http://192.168.1.23:45678'));
    expect(controller.capabilityCount, 4);

    expect(messenger.callsWhere('plane.start'), hasLength(1));
    final startArgs =
        messenger.callsWhere('plane.start').first.arguments as Map;
    expect(startArgs['port'], 0);
    // R008-BF021: the bridge start payload never carries an authorization
    // policy key (byte-compatible absent param).
    expect(startArgs.keys.toSet(), <String>{'address', 'port', 'appMeta'});
    final registers = messenger.callsWhere('capability.register');
    expect(registers, hasLength(4));
    expect(
      registers.map((c) => c.arguments['capId']),
      unorderedEquals(<String>[
        'debug.echo',
        'debug.deviceInfo',
        'debug.secureAction',
        'debug.errorCase',
      ]),
    );
  });

  test('2. attach idempotency: second attach throws StateError', () async {
    await controller.start();
    // Attaching a second bridge over the same fake channel would silently
    // replace the first handler — the bridge must surface StateError
    // instead (transparency contract).
    expect(messenger.hasHandler, isTrue);
    expect(() => host.attachAgain(), throwsStateError);
  });

  test('8. channel handler is uninstalled after stop (late calls dropped)',
      () async {
    await controller.start();
    await controller.stop();

    // After stop() the bridge handler is disposed: a late native callback
    // has no route into the app (the auth pending callback wiring was
    // removed with the authorization surface in R008-BF021).
    expect(messenger.hasHandler, isFalse);
    expect(
      controller.requestLog
          .any((e) => e.route.startsWith('/auth/') && e.statusCode == 202),
      isFalse,
    );
  });

  test('9. stop() emits plane.stop and disposes the channel handler', () async {
    await controller.start();
    await controller.stop();

    final unregisters = messenger.callsWhere('capability.unregister');
    expect(unregisters, hasLength(4));
    expect(
      unregisters.map((c) => c.arguments['capId']),
      unorderedEquals(<String>[
        'debug.echo',
        'debug.deviceInfo',
        'debug.secureAction',
        'debug.errorCase',
      ]),
    );
    expect(messenger.callsWhere('plane.stop'), hasLength(1));
    expect(controller.planeStatus, AcceptancePlaneStatus.stopped);
    expect(controller.endpoint, isNull);
  });

  testWidgets('10. stable identifiers render in native mode widget tree',
      (tester) async {
    await tester.pumpWidget(AcceptanceApp(controller: controller));
    await tester.runAsync(controller.start);
    await tester.pump();

    for (final identifier in acceptanceStableIdentifiers) {
      expect(
        find.byKey(ValueKey<String>(identifier)),
        findsOneWidget,
        reason: 'Missing stable identifier (native mode): $identifier',
      );
    }
    // R008-BF021: no authorization UI in native mode either.
    expect(
      find.byKey(const ValueKey<String>('acceptance.auth_dialog.root')),
      findsNothing,
    );
    expect(tester.takeException(), isNull);
  });

  test('12. Dart mode regression: default controller keeps 4 capabilities',
      () {
    final dartController = AcceptanceController();
    expect(dartController.capabilityCount, 4);
    dartController.dispose();
  });
}
