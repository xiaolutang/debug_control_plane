import 'dart:async';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:r010_host/main.dart' as host;

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  testWidgets('page', (tester) async {
    host.verifyHostPlatform('page');
    const port = int.fromEnvironment('R010_CONTROL_PORT');
    final bridge = await host.startHost();
    addTearDown(() async {
      await bridge.stopHub();
      await bridge.dispose();
    });
    final socket = await WebSocket.connect('ws://127.0.0.1:$port/page');
    addTearDown(socket.close);
    final messages = StreamIterator(socket);
    Future<void> exchange(String stage, String command) async {
      socket.add(stage);
      expect(
        await messages.moveNext().timeout(const Duration(seconds: 60)),
        isTrue,
      );
      expect(messages.current, command);
    }

    await tester.pumpAndSettle();
    await exchange('ready', 'open');
    await tester.tap(find.text('Open page'));
    await tester.pumpAndSettle();
    expect(find.text('Close page'), findsOneWidget);
    await exchange('entered', 'close');
    await tester.tap(find.text('Close page'));
    await tester.pumpAndSettle();
    expect(find.text('Open page'), findsOneWidget);
    await exchange('exited', 'finish');
  });
}
