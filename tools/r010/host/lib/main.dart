import 'package:debug_control_plane/debug_control_plane.dart';
import 'package:flutter/material.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';

const hubPort = int.fromEnvironment('R010_HUB_PORT');

class PageEcho implements Capability {
  @override
  String get id => 'r010.echo';
  @override
  List<Resource> get resources => [
    Resource(
      method: 'GET',
      path: ['echo', '{ticket}'],
      handler: (context) async => {
        'ticket': context.pathParams['ticket'],
        'page': 'fixture',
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

Future<NativeControlPlaneBridge> startHost() async {
  WidgetsFlutterBinding.ensureInitialized();
  final bridge = NativeControlPlaneBridge()..attach();
  await bridge.startHub(
    hubUrl: Uri.parse('ws://127.0.0.1:$hubPort/app'),
    deviceId: 'r010-macos',
    deviceName: 'R010 test host',
    appId: 'r010.host',
    appName: 'R010 test',
  );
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
