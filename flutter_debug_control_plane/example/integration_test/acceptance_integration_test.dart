import 'dart:convert' show utf8;
import 'dart:io';
import 'dart:ui' as ui;

import 'package:debug_control_plane_acceptance_example/main.dart';
import 'package:debug_control_plane_acceptance_example/src/acceptance_controller.dart';
import 'package:debug_control_plane_acceptance_example/src/android_native_plane.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

// R002 集成测试（验收夹具，随 example 提交；R008-BF021 起无授权面）：
// 在真实 iOS simulator / Android 设备上验证 AcceptanceApp 的三区域渲染、
// 常驻 stable identifiers 可定位、占位控件可点击，并把滚动视口真实引擎渲染
// 截图写到宿主机 /tmp/ff002_integration/（iOS）或 app code_cache（Android）。
Future<void> main() async {
  final IntegrationTestWidgetsFlutterBinding binding =
      IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  final String platform = Platform.isIOS ? 'ios' : 'android';
  final String model = Platform.environment.containsKey('SIMULATOR_MODEL_NAME')
      ? 'simulator'
      : 'device';
  // iOS simulator lets tests write /tmp; Android sandboxes the app — fall
  // back to the app documents dir and pull files via adb afterwards.
  final Directory outputRoot = Platform.isIOS
      ? Directory('/tmp/ff002_integration')
      : Directory.systemTemp;
  final String prefix =
      '${outputRoot.path}/ff002_integration/${platform}_$model';
  Directory('${outputRoot.path}/ff002_integration').createSync(recursive: true);

  testWidgets('top viewport renders status section', (tester) async {
    await _pumpDartAcceptanceApp(tester);

    expect(find.text('Status'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('acceptance.status.endpoint_text')),
      findsOneWidget,
    );
    await _capture(tester, binding, '${prefix}_01_top.png');
  });

  // 常驻标识（R008-BF021 起授权标识已随授权面删除）。
  testWidgets('page stable identifiers present on device', (tester) async {
    await _pumpDartAcceptanceApp(tester);

    for (final identifier in acceptanceStableIdentifiers) {
      await _scrollUntilBuilt(tester, ValueKey<String>(identifier));
      expect(
        find.byKey(ValueKey<String>(identifier)),
        findsOneWidget,
        reason: 'Missing stable identifier: $identifier',
      );
    }
  });

  testWidgets('scroll reveals requests section', (tester) async {
    await _pumpDartAcceptanceApp(tester);

    await tester.drag(find.byType(ListView), const Offset(0, -320));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('acceptance.requests.list')),
      findsOneWidget,
    );
    await _capture(tester, binding, '${prefix}_02_requests.png');
  });

  testWidgets('scroll reveals controls section', (tester) async {
    await _pumpDartAcceptanceApp(tester);

    await tester.drag(find.byType(ListView), const Offset(0, -1200));
    await tester.pumpAndSettle();
    // R008-BF021: the token controls were removed with the authorization
    // surface — the section renders as an (empty) anchor.
    expect(find.text('Controls'), findsOneWidget);
    await _capture(tester, binding, '${prefix}_03_controls.png');
  });

  testWidgets('controls section reachable without exceptions', (tester) async {
    await _pumpDartAcceptanceApp(tester);

    await tester.drag(find.byType(ListView), const Offset(0, -1200));
    await tester.pumpAndSettle();
    expect(find.text('Controls'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  // ---------------------------------------------------------------------
  // R002-FF003: Android native plane group (skipped elsewhere — the native
  // bridge only exists on Android). Uses the same UI, same 12 identifiers;
  // drives the plane over real HTTP from the test process.
  // ---------------------------------------------------------------------
  group('android native plane (R002-FF003)', () {
    testWidgets('native plane starts with reachable endpoint', (tester) async {
      if (!Platform.isAndroid) {
        throw StateError('android-only native plane test');
      }
      final controller = AcceptanceController.withHost(AndroidNativePlane());
      addTearDown(() async {
        await controller.stop();
        controller.dispose();
      });
      // autoStart=false: start is driven by the test's runAsync below —
      // the auto-start would park in the fake-async zone while the native
      // bridge is already attached, and a second start used to trip the
      // one-shot attach (R002-FF003 fix).
      await tester
          .pumpWidget(AcceptanceApp(controller: controller, autoStart: false));
      await tester.pump();

      Uri? endpoint;
      await tester.runAsync(() async {
        await controller.start();
        endpoint = controller.endpoint;
      });
      await tester.pumpAndSettle();

      final startLog = controller.requestLog
          .where((entry) => entry.route == '/plane/start')
          .map((entry) => '${entry.result}: ${entry.message}')
          .join('; ');
      expect(controller.planeRunning, isTrue,
          reason: 'native plane running; startLog=$startLog');
      expect(endpoint, isNotNull, reason: 'native endpoint bound');
      expect(controller.capabilityCount, 4);

      // Real HTTP probe against the native endpoint: /hello works without
      // any token (R008-BF021: no authorization surface).
      await tester.runAsync(() async {
        final client = HttpClient();
        addTearDown(client.close);
        final uri = endpoint!;
        final hello = await client.getUrl(uri.replace(path: '/hello'));
        final response = await hello.close();
        final body = await response
            .transform(utf8.decoder)
            .fold<String>('', (a, b) => a + b);
        expect(response.statusCode, 200, reason: 'hello reachable');
        debugPrint('ff003-integration: hello status=${response.statusCode}');
        expect(body.contains('protocolVersion'), isTrue,
            reason: 'hello payload has protocolVersion');
      });
      await _capture(tester, binding, '${prefix}_ff003_01_status.png');
    });
  });
}

Future<AcceptanceController> _pumpDartAcceptanceApp(
  WidgetTester tester, {
  bool autoStart = false,
}) async {
  final controller = AcceptanceController();
  addTearDown(() async {
    await controller.stop();
    controller.dispose();
  });
  await tester
      .pumpWidget(AcceptanceApp(controller: controller, autoStart: autoStart));
  await tester.pumpAndSettle();
  return controller;
}

Future<void> _scrollUntilBuilt(WidgetTester tester, Key key) async {
  final finder = find.byKey(key);
  for (var attempt = 0; attempt < 8 && finder.evaluate().isEmpty; attempt++) {
    await tester.drag(find.byType(ListView), const Offset(0, -360));
    await tester.pumpAndSettle();
  }
}

Future<void> _capture(
  WidgetTester tester,
  IntegrationTestWidgetsFlutterBinding binding,
  String path,
) async {
  final RenderView view = tester.binding.renderViews.first;
  final OffsetLayer layer = view.debugLayer! as OffsetLayer;
  final ui.Image image = layer.toImageSync(Offset.zero & view.paintBounds.size);
  final ByteData? bytes =
      await image.toByteData(format: ui.ImageByteFormat.png);
  File(path).writeAsBytesSync(bytes!.buffer.asUint8List());
  debugPrint('ff002-integration: wrote $path');
}
