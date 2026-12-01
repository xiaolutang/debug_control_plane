import 'package:debug_control_plane_acceptance_example/main.dart';
import 'package:debug_control_plane_acceptance_example/src/acceptance_controller.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

/// Real plane I/O must run inside tester.runAsync; afterwards a plain pump
/// rebuilds the widgets bound to the controller.
Future<void> runReal(
  WidgetTester tester,
  Future<void> Function() action,
) async {
  await tester.runAsync(action);
  await tester.pump();
}

void main() {
  group('AcceptanceApp skeleton', () {
    testWidgets('renders Status, Requests and Controls sections',
        (WidgetTester tester) async {
      final controller = AcceptanceController();
      await tester.pumpWidget(AcceptanceApp(controller: controller));
      await tester.pump();

      expect(find.text('Status'), findsOneWidget);
      expect(find.text('Requests'), findsOneWidget);
      expect(find.text('Controls'), findsOneWidget);
      expect(find.byType(ListView), findsOneWidget);

      await runReal(tester, controller.stop);
      controller.dispose();
    });

    testWidgets('all stable identifiers render once the plane starts',
        (WidgetTester tester) async {
      final controller = AcceptanceController();
      await tester.pumpWidget(AcceptanceApp(controller: controller));
      await tester.pump();

      for (final identifier in acceptanceStableIdentifiers) {
        expect(
          find.byKey(ValueKey<String>(identifier)),
          findsOneWidget,
          reason: 'Missing stable identifier: $identifier',
        );
      }

      await runReal(tester, controller.stop);
      controller.dispose();
    });

    testWidgets('no authorization controls or dialog anchors exist',
        (WidgetTester tester) async {
      final controller = AcceptanceController();
      await tester.pumpWidget(AcceptanceApp(controller: controller));
      await tester.pump();

      // R008-BF021: the authorization UI surface is gone. The removed
      // identifiers must stay absent and no auth control may render.
      const removedIdentifiers = <String>[
        'acceptance.status.auth_state_text',
        'acceptance.controls.clear_token_button',
        'acceptance.controls.expire_token_button',
        'acceptance.auth_dialog.root',
        'acceptance.auth_dialog.title',
        'acceptance.auth_dialog.client_label',
        'acceptance.auth_dialog.approve_button',
        'acceptance.auth_dialog.deny_button',
      ];
      for (final identifier in removedIdentifiers) {
        expect(
          find.byKey(ValueKey<String>(identifier)),
          findsNothing,
          reason: 'Removed authorization identifier must not render: '
              '$identifier',
        );
      }
      for (final removed in removedIdentifiers) {
        expect(acceptanceStableIdentifiers, isNot(contains(removed)));
      }
      expect(find.text('Clear token'), findsNothing);
      expect(find.text('Expire token'), findsNothing);
      expect(find.text('Auth'), findsNothing);

      await runReal(tester, controller.stop);
      controller.dispose();
    });

    testWidgets('idle placeholder state text is internally consistent',
        (WidgetTester tester) async {
      final controller = AcceptanceController();
      await tester.pumpWidget(AcceptanceApp(controller: controller));
      await tester.pump();

      // The host starts the plane automatically; the endpoint becomes real
      // and the fixed 4-capability registration renders.
      expect(find.text('4 registered'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('acceptance.status.endpoint_text')),
        findsOneWidget,
      );

      await runReal(tester, controller.stop);
      controller.dispose();
    });
  });

  // ---------------------------------------------------------------------
  // Fixed-capability widget-level rendering (R002-FF004 gap coverage,
  // re-anchored on the no-authorization surface in R008-BF021).
  // ---------------------------------------------------------------------
  group('fixed capability widget coverage', () {
    testWidgets(
        'requests.list renders entries with route, statusCode and result',
        (WidgetTester tester) async {
      final controller = AcceptanceController();
      await tester.pumpWidget(AcceptanceApp(controller: controller));
      await tester.pump();

      await tester.ensureVisible(
        find.byKey(const ValueKey<String>('acceptance.requests.list')),
      );
      await tester.pump();

      // The auto-start plane logged /plane/start (plane_started).
      expect(
        find.descendant(
          of: find.byKey(const ValueKey<String>('acceptance.requests.list')),
          matching: find.textContaining('/plane/start'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(const ValueKey<String>('acceptance.requests.list')),
          matching: find.textContaining('200 plane_started'),
        ),
        findsOneWidget,
      );

      await runReal(tester, controller.stop);
      controller.dispose();
    });

    testWidgets('last_result_text follows the latest result', (
      WidgetTester tester,
    ) async {
      final controller = AcceptanceController();
      await tester.pumpWidget(AcceptanceApp(controller: controller));
      await tester.pump();

      // The plane auto-start logs /plane/start (plane_started) first.
      expect(find.text('plane_started'), findsOneWidget);

      controller.refreshToolList();
      await tester.pump();
      expect(
        find.descendant(
          of: find.byKey(
              const ValueKey<String>('acceptance.requests.last_result_text')),
          matching: find.text('ok'),
        ),
        findsOneWidget,
      );

      await runReal(tester, controller.stop);
      controller.dispose();
    });

    testWidgets(
        'capability_count_text shows the fixed 4-capability registration',
        (WidgetTester tester) async {
      final controller = AcceptanceController();
      await tester.pumpWidget(AcceptanceApp(controller: controller));
      await tester.pump();

      expect(controller.capabilityCount, 4);
      expect(
        find.descendant(
          of: find.byKey(
              const ValueKey<String>('acceptance.status.capability_count_text')),
          matching: find.text('4 registered'),
        ),
        findsOneWidget,
      );

      await runReal(tester, controller.stop);
      controller.dispose();
    });
  });
}
