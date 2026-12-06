import 'dart:async';
import 'dart:convert';
import 'dart:developer' as developer;
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:r010_host/main.dart' as host;
import 'package:vm_service/vm_service.dart';
import 'package:vm_service/vm_service_io.dart';

@pragma('vm:entry-point')
Future<void> engineA() => host.runSharedEngine('A');

@pragma('vm:entry-point')
Future<void> engineB() => host.runSharedEngine('B');

Future<void> sharedEngineScenario() async {
  WidgetsFlutterBinding.ensureInitialized();
  host.verifyHostPlatform('shared-engine');
  const channel = MethodChannel('r010/host');
  const port = int.fromEnvironment('R010_CONTROL_PORT');
  final socket = await WebSocket.connect('ws://127.0.0.1:$port/shared-engine');
  final messages = StreamIterator(socket);
  final info = await developer.Service.getInfo();
  final service = await vmServiceConnectUri(
    info.serverWebSocketUri!.toString(),
  );
  final exits = <String, Completer<void>>{};
  final subscription = service.onIsolateEvent.listen((event) {
    if (event.kind == EventKind.kIsolateExit) {
      final id = event.isolate?.id;
      final exit = exits[id];
      if (exit != null && !exit.isCompleted) {
        print('VM event=${event.kind} isolate=$id');
        exit.complete();
      }
    }
  });
  try {
    await service.streamListen(EventStreams.kIsolate);
    final attachments = <String, Map<String, dynamic>>{};
    Future<Map<String, dynamic>> create(String label) async {
      final identity = (await channel.invokeMapMethod<String, dynamic>(
        'create',
        {'label': label},
      ))!;
      final id = identity['isolate'] as String;
      if (exits.containsKey(id) || (await service.getIsolate(id)).id != id) {
        throw StateError('Invalid root isolate $identity');
      }
      exits[id] = Completer<void>();
      return identity;
    }

    Future<void> exchange(String stage, String expected) async {
      socket.add(
        jsonEncode({'stage': stage, 'pid': pid, 'attachments': attachments}),
      );
      if (!await messages.moveNext() || messages.current != expected) {
        throw StateError('Missing $expected at $stage');
      }
    }

    Future<void> detach(Map<String, dynamic> identity) async {
      final exit = exits[identity['isolate']]!;
      if (exit.isCompleted)
        throw StateError('Root exited before detach: $identity');
      await channel.invokeMethod<void>('detach', identity);
      await exit.future.timeout(const Duration(seconds: 15));
      print(
        'VM IsolateExit observed by surviving test isolate: $identity pid=$pid',
      );
    }

    Future<void> confirm(Map<String, dynamic> identity) =>
        channel.invokeMethod<void>('confirmTerminated', identity);

    final first = attachments['A'] = await create('A');
    final b = attachments['B'] = await create('B');
    await exchange('registered', 'detach-A');
    await detach(first);
    final second = attachments['A2'] = await create('A');
    if (second['attachment'] == first['attachment']) {
      throw StateError('Reused attachment: $second');
    }
    for (final mixed in [
      {...second, 'attachment': first['attachment']},
      {...first, 'attachment': second['attachment']},
    ]) {
      try {
        await confirm(mixed);
        throw StateError('Accepted mixed exit proof: $mixed');
      } on PlatformException catch (error) {
        if (error.code != 'wrong_exit_observation') rethrow;
        print('Rejected mixed exit proof: $mixed');
      }
    }
    await confirm(first);
    await exchange('confirmed-A', 'detach-A2');
    await detach(second);
    await confirm(second);
    await exchange('confirmed-A2', 'detach-B');
    await detach(b);
    await confirm(b);
    await exchange('confirmed-B', 'finish');
  } finally {
    await subscription.cancel();
    await service.dispose();
    await messages.cancel();
    await socket.close();
  }
}

Future<void> main() async {
  try {
    await sharedEngineScenario().timeout(const Duration(seconds: 75));
    exit(0);
  } catch (error, trace) {
    stderr.writeln('$error\n$trace');
    exit(1);
  }
}
