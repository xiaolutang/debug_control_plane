import 'dart:async';
import 'dart:convert';
import 'dart:developer' as developer;
import 'dart:io';
import 'dart:isolate';

import 'package:debug_control_plane/debug_control_plane.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';

const hubPort = int.fromEnvironment('HUB_PORT');
const controlPort = int.fromEnvironment('CONTROL_PORT');
const workers = MethodChannel('r011/temp-host');
final navigator = GlobalKey<NavigatorState>();
final page = GlobalKey<_EchoPageState>();
final pageEcho = Echo();
final bridge = NativeControlPlaneBridge();

Future<WebSocket> control(String name) =>
    WebSocket.connect('ws://127.0.0.1:$controlPort/$name');

Future<int> connect(NativeControlPlaneBridge owner) => owner.startHub(
  hubUrl: Uri.parse('ws://127.0.0.1:$hubPort/app'),
  appId: const String.fromEnvironment('APP_ID'),
  appName: 'OHOS acceptance',
  deviceId: const String.fromEnvironment('DEVICE_ID'),
  deviceName: 'OHOS target',
);

void openPage() {
  navigator.currentState!.push(
    MaterialPageRoute<void>(builder: (_) => EchoPage(key: page)),
  );
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  bridge.attach();
  await connect(bridge);
  runApp(
    MaterialApp(
      navigatorKey: navigator,
      home: Scaffold(
        body: TextButton(onPressed: openPage, child: const Text('Open page')),
      ),
    ),
  );
  await WidgetsBinding.instance.endOfFrame;
  final socket = await control('host');
  socket.add('ready');
  await for (final cmd in socket) {
    switch (cmd) {
      case 'open':
        openPage();
        await WidgetsBinding.instance.endOfFrame;
        await page.currentState!.registration;
        socket.add('entered');
        break;
      case 'close':
        await page.currentState!.closePage();
        socket.add('exited');
        break;
      case 'count':
        socket.add('${pageEcho.count}');
        break;
      case 'finish':
        await bridge.stopHub();
        socket.add('released');
        break;
      case 'pid':
        socket.add('$pid');
        break;
      default:
        await workers.invokeMethod<void>(cmd as String);
        socket.add('done $cmd');
    }
  }
}

class EchoPage extends StatefulWidget {
  const EchoPage({super.key});
  @override
  State<EchoPage> createState() => _EchoPageState();
}

class _EchoPageState extends State<EchoPage> {
  late final scope = PageCapabilityScope(bridge: bridge, pageId: 'fixture');
  late final Future<void> registration;
  @override
  void initState() {
    super.initState();
    registration = scope.registerAll([BridgeCapability(pageEcho)]);
  }

  Future<void> closePage() async {
    await registration;
    await scope.dispose();
    if (mounted) Navigator.pop(context);
  }

  @override
  void dispose() {
    unawaited(scope.dispose());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: TextButton(onPressed: closePage, child: const Text('Close page')),
  );
}

Future<void> worker(String label) async {
  WidgetsFlutterBinding.ensureInitialized();
  final owner = NativeControlPlaneBridge()..attach();
  // ArkTS registers the production plugin just after starting the isolate.
  for (var attempt = 0; ; attempt++) {
    try {
      await const MethodChannel(
        'debug_control_plane/method',
      ).invokeMethod<Object>('engine.describe');
      break;
    } on MissingPluginException {
      if (attempt >= 50) rethrow;
      await Future<void>.delayed(const Duration(milliseconds: 60));
    }
  }
  final epoch = await connect(owner);
  final echo = Echo(engine: label, epoch: epoch);
  await owner.registerHub(BridgeCapability(echo));
  final socket = await control(label);
  socket.add(
    jsonEncode({
      'pid': pid,
      'epoch': epoch,
      'engine': label,
      'isolate': developer.Service.getIsolateId(Isolate.current),
    }),
  );
  await for (final cmd in socket) {
    if (cmd == 'count') socket.add('${echo.count}');
  }
}

@pragma('vm:entry-point')
Future<void> engineA() => worker('A');
@pragma('vm:entry-point')
Future<void> engineB() => worker('B');

class Echo implements Capability {
  Echo({this.engine, this.epoch});
  final String? engine;
  final int? epoch;
  int count = 0;

  @override
  String get id => engine == null ? 'r010.echo' : 'r011.echo.$engine';
  @override
  List<Resource> get resources => [
    Resource(
      method: 'GET',
      path: ['echo', '{ticket}'],
      handler: (context) async => {
        'ticket': context.pathParams['ticket'],
        'count': ++count,
        if (engine == null) 'page': 'fixture',
        if (engine != null) 'engine': engine,
        if (engine != null) 'epoch': epoch,
      },
    ),
  ];
  @override
  List<Command> get commands => [];
  @override
  Stream<DebugEvent> get events => const Stream.empty();
  @override
  Map<String, Object?> state() => {};
}
