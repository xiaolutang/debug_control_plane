import 'dart:async';

import 'package:debug_control_plane_acceptance_example/order_demo.dart';
import 'package:debug_control_plane_acceptance_example/orders/order_detail.dart';
import 'package:flutter/material.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';
import 'package:flutter_test/flutter_test.dart';

class RecordingBridge extends NativeControlPlaneBridge {
  final pages = <String, BridgeCapability>{};
  final gate = Completer<void>();

  @override
  Future<void> register(BridgeCapability cap,
      {CapabilityScope scope = const CapabilityScope.app()}) async {
    if (cap.id == 'order.cancel.request') await gate.future;
    pages['${scope.pageId}/${cap.id}'] = cap;
  }

  @override
  Future<String> closeBegin(String id, {CapabilityScope? scope}) async =>
      '${scope!.pageId}/$id';

  @override
  Future<void> closeAwait(String closeId) async {
    pages.remove(closeId);
  }
}

class FaultBridge extends RecordingBridge {
  FaultBridge({this.outcome = kRegistrationCommitted});
  final String outcome;
  final calls = <String>[];
  final drain = Completer<void>();
  int polls = 0;
  int begins = 0;
  int waits = 0;
  int stops = 0;

  @override
  Future<void> register(BridgeCapability cap,
      {CapabilityScope scope = const CapabilityScope.app()}) async {
    calls.add('register');
    if (outcome == kRegistrationCommitted) {
      await super.register(cap, scope: scope);
    }
    throw const RegistrationIndeterminate('original-registration');
  }

  @override
  Future<String> resolveRegistration(String id) async {
    calls.add('resolve $id');
    return ++polls == 1 ? kRegistrationIndeterminate : outcome;
  }

  @override
  Future<String> closeBegin(String id, {CapabilityScope? scope}) async {
    calls.add('begin $id');
    if (++begins == 1) throw StateError('lost begin reply');
    return 'original-close';
  }

  @override
  Future<void> closeAwait(String id) async {
    calls.add('await $id');
    if (++waits == 1) throw StateError('lost await reply');
    await drain.future;
    pages.clear();
  }

  @override
  Future<Map<String, Object?>?> stopHub() async {
    calls.add('stop');
    return ++stops == 1
        ? {'pendingCleanup': true, 'outcomeUnknown': true}
        : null;
  }

  @override
  Future<void> dispose() async => calls.add('dispose');
}

void main() {
  const ctx = RouteContext(pathParams: {}, body: {}, request: null);

  testWidgets(
      'owned hub waits for a previously closed tab to drain before stopping',
      (tester) async {
    final bridge = FaultBridge();
    await tester.pumpWidget(
        MaterialApp(home: OrderWorkspace(bridge: bridge, ownsHub: true)));
    await tester.tap(find.text('打开订单 B'));
    await tester.pump();
    final order = tester.widget<OrderDetail>(find.byType(OrderDetail)).order;
    await tester.tap(find.byTooltip('关闭订单 B'));
    await tester.pumpWidget(const SizedBox.shrink());
    for (var i = 0; i < 3; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(bridge.calls, [
      'register',
      'resolve original-registration',
      'resolve original-registration',
      'begin order.detail',
      'begin order.detail',
      'await original-close',
      'await original-close'
    ]);
    expect(order.refresh, returnsNormally);
    bridge.drain.complete();
    await tester.pump();
    expect(order.refresh, throwsFlutterError);
    expect(bridge.calls.last, 'stop');
    await tester.pump(const Duration(milliseconds: 100));
    expect(bridge.calls.reversed.take(3), ['dispose', 'stop', 'stop']);
    expect(bridge.pages, isEmpty);
  });

  testWidgets(
      'aborted registration needs no close and borrowed hub stays running',
      (tester) async {
    final bridge = FaultBridge(outcome: kRegistrationAborted);
    await tester.pumpWidget(MaterialApp(home: OrderWorkspace(bridge: bridge)));
    await tester.tap(find.text('打开订单 B'));
    await tester.pump();
    final order = tester.widget<OrderDetail>(find.byType(OrderDetail)).order;
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump(const Duration(milliseconds: 100));
    expect(bridge.calls, [
      'register',
      'resolve original-registration',
      'resolve original-registration'
    ]);
    expect(order.refresh, throwsFlutterError);
  });

  testWidgets(
      'screen and debug handlers share the instance; closing A leaves B callable',
      (tester) async {
    final bridge = RecordingBridge()..gate.complete();
    await tester.pumpWidget(MaterialApp(home: OrderWorkspace(bridge: bridge)));
    for (final id in ['A', 'B']) {
      await tester.tap(find.text('打开订单 $id'));
      await tester.pumpAndSettle();
    }
    final a = bridge.pages['order-A-1/order.detail']!;
    final b = bridge.pages['order-B-2/order.detail']!;
    expect((await a.resources.single.handler(ctx))['orderId'], 'A');
    expect((await b.resources.single.handler(ctx))['orderId'], 'B');
    await b.commands.single.handler(ctx);
    await tester.pump();
    expect(find.text('刷新次数 1'), findsOneWidget);
    await tester.tap(find.text('刷新订单'));
    await tester.pump();
    expect((await b.resources.single.handler(ctx))['refreshCount'], 2);
    expect(a.state()['refreshCount'], 0);
    await tester.tap(find.byTooltip('关闭订单 A'));
    await tester.pumpAndSettle();
    expect(bridge.pages.keys, ['order-B-2/order.detail']);
    expect((await b.commands.single.handler(ctx))['refreshCount'], 3);
    await tester.pump();
  });

  testWidgets(
      'closing and reopening during registration releases only the original instance',
      (tester) async {
    final bridge = RecordingBridge();
    await tester.pumpWidget(MaterialApp(home: OrderWorkspace(bridge: bridge)));
    await tester.tap(find.text('打开订单 A'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('关闭订单 A'));
    await tester.pumpAndSettle();
    expect(bridge.pages, isEmpty);
    await tester.tap(find.text('打开订单 A'));
    await tester.pumpAndSettle();
    bridge.gate.complete();
    await tester.pump();
    expect(
        bridge.pages.keys,
        unorderedEquals(
            ['order-A-2/order.detail', 'order-A-2/order.cancel.request']));
  });

  testWidgets(
      'UI and MCP share cancel flow and remove dialog actions on every exit',
      (tester) async {
    final bridge = RecordingBridge()..gate.complete();
    await tester.pumpWidget(MaterialApp(home: OrderWorkspace(bridge: bridge)));
    await tester.tap(find.text('打开订单 A'));
    await tester.pumpAndSettle();
    final request =
        bridge.pages['order-A-1/order.cancel.request']!.commands.single;
    await tester.tap(find.text('取消订单'));
    await tester.pumpAndSettle();
    final first = bridge.pages['order-A-1-dialog-1/order.cancel.dialog']!;
    await expectLater(request.handler(ctx), throwsA(isA<RouteFailure>()));
    await first.commands.firstWhere((c) => c.path.last == 'keep').handler(ctx);
    await tester.pumpAndSettle();
    expect(find.text('待发货'), findsOneWidget);
    expect(
        bridge.pages.values.any((c) => c.id == 'order.cancel.dialog'), isFalse);
    await request.handler(ctx);
    await tester.pumpAndSettle();
    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(find.byType(AlertDialog), findsNothing);
    expect(find.text('待发货'), findsOneWidget);
    expect(
        bridge.pages.values.any((c) => c.id == 'order.cancel.dialog'), isFalse);
    await request.handler(ctx);
    await tester.pumpAndSettle();
    final staleConfirm =
        first.commands.singleWhere((c) => c.path.last == 'confirm');
    await expectLater(
        staleConfirm.handler(ctx),
        throwsA(isA<RouteFailure>()
            .having((e) => e.statusCode, 'statusCode', 409)
            .having((e) => e.code, 'code', 'order_action_unavailable')));
    await tester.tap(find.text('确认取消'));
    await tester.pumpAndSettle();
    expect(find.text('已取消'), findsOneWidget);
    expect(bridge.pages.keys, ['order-A-1/order.detail']);
    expect(
        tester
            .widget<TextButton>(find.widgetWithText(TextButton, '取消订单'))
            .onPressed,
        isNull);
    await expectLater(request.handler(ctx), throwsA(isA<RouteFailure>()));
  });
}
