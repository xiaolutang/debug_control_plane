import 'dart:developer' as developer;
import 'dart:isolate';
import 'dart:io';

import 'package:debug_control_plane/debug_control_plane.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';

const hubPort = int.fromEnvironment('R010_HUB_PORT');

void verifyHostPlatform(String scenario) {
  const expected = String.fromEnvironment('R010_APPLE_TARGET');
  if (expected.isNotEmpty && Platform.operatingSystem != expected) {
    throw StateError('Expected $expected, running on ${Platform.operatingSystem}');
  }
  print('$scenario runtime=${Platform.operatingSystem} pid=$pid');
}

class PageEcho implements Capability {
  PageEcho({this.engine, this.epoch});
  final String? engine;
  final int? epoch;

  @override
  String get id => engine == null ? 'r010.echo' : 'r010.echo.$engine';
  @override
  List<Resource> get resources => [
    Resource(
      method: 'GET',
      path: ['echo', '{ticket}'],
      handler: (context) async => {
        'ticket': context.pathParams['ticket'],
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

Future<int> startFixtureHub(NativeControlPlaneBridge bridge) => bridge.startHub(
  hubUrl: Uri.parse('ws://127.0.0.1:$hubPort/app'),
  deviceId: 'r010-macos',
  deviceName: 'R010 test host',
  appId: 'r010.host',
  appName: 'R010 test',
);

Future<void> runSharedEngine(String label) async {
  WidgetsFlutterBinding.ensureInitialized();
  final bridge = NativeControlPlaneBridge()..attach();
  final epoch = await startFixtureHub(bridge);
  await bridge.registerHub(
    BridgeCapability(PageEcho(engine: label, epoch: epoch)),
  );
  await const MethodChannel('r010/worker').invokeMethod<void>('ready', {
    'label': label,
    'epoch': epoch,
    'isolate': developer.Service.getIsolateId(Isolate.current),
  });
}

Future<NativeControlPlaneBridge> startHost() async {
  WidgetsFlutterBinding.ensureInitialized();
  final bridge = NativeControlPlaneBridge()..attach();
  await startFixtureHub(bridge);
  runApp(
    MaterialApp(
      home: Builder(
        builder: (context) {
          return Scaffold(
            body: TextButton(
              onPressed: () => Navigator.of(context).push(
                MaterialPageRoute<void>(
                  builder: (_) => FixturePage(bridge: bridge),
                ),
              ),
              child: const Text('Open page'),
            ),
          );
        },
      ),
    ),
  );
  return bridge;
}

Future<void> main() async {
  await startHost();
}

class FixturePage extends StatefulWidget {
  const FixturePage({super.key, required this.bridge});
  final NativeControlPlaneBridge bridge;
  @override
  State<FixturePage> createState() => _FixturePageState();
}

class _FixturePageState extends State<FixturePage> {
  late final scope = PageCapabilityScope(
    bridge: widget.bridge,
    pageId: 'fixture',
  );
  late final registration = scope.registerAll([BridgeCapability(PageEcho())]);

  @override
  Widget build(BuildContext context) => Scaffold(
    body: FutureBuilder<void>(
      future: registration,
      builder: (context, snapshot) {
        if (snapshot.hasError)
          throw StateError('Registration failed: ${snapshot.error}');
        if (snapshot.connectionState != ConnectionState.done)
          return const Text('Opening');
        return TextButton(
          onPressed: () async {
            await scope.dispose();
            if (context.mounted) Navigator.pop(context);
          },
          child: const Text('Close page'),
        );
      },
    ),
  );

  @override
  void dispose() {
    scope.dispose();
    super.dispose();
  }
}
