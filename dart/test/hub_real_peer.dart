import 'dart:async';
import 'dart:convert';
import 'dart:io';
import '../lib/src/capability.dart';
import '../lib/src/control_plane.dart';
import '../lib/src/debug_event.dart';
import '../lib/src/hub_client.dart';
import '../lib/src/transport.dart';

class TestTransport implements Transport {
  @override
  Future<Uri?> bind({required Object address, required int port}) async => null;
  @override
  void listen(Future<RouteResult> Function(RouteRequest) handler) {}
  @override
  void broadcast(DebugEvent event) {}
  @override
  Future<Map<String, Object?>> serverInfo(Object? request) async => {};
  @override
  Future<void> close() async {}
}

class IdentityCapability implements Capability {
  IdentityCapability(this.name);
  final String name;
  final StreamController<DebugEvent> controller = StreamController<DebugEvent>.broadcast();
  @override
  String get id => name;
  @override
  List<Resource> get resources => [];
  @override
  List<Command> get commands => [];
  @override
  Stream<DebugEvent> get events => controller.stream;
  @override
  Map<String, Object?> state() => {'target': name};
}

class PageCapability implements ScopedCapability {
  PageCapability(this.label);
  final String label;
  @override String get id => 'profile';
  @override CapabilityScope get scope => CapabilityScope.page(pageId: 'page-1');
  @override List<Resource> get resources => [Resource(method:'GET', path:['page'], handler: (_) async => {'target':label})];
  @override List<Command> get commands => [];
  @override Stream<DebugEvent> get events => const Stream.empty();
  @override Map<String,Object?> state() => throw StateError('snapshot must not call page state');
}

void check(bool value, String message) {
  if (!value) throw StateError(message);
}

Future<void> until(bool Function() check) async {
  for (var i = 0; i < 500; i++) {
    if (check()) return;
    await Future<void>.delayed(const Duration(milliseconds: 10));
  }
  throw StateError('timeout');
}

Future<void> main(List<String> args) async {
  final root = Directory.current.parent.path;
  final python = args.isNotEmpty
      ? args.first
      : (Platform.environment['HUB_TEST_PYTHON'] ??
          '$root/python/.venv/bin/python');
  final process = await Process.start(
      python, ['$root/python/tests/hub_dart_peer.py'],
      workingDirectory: root,
      environment: {...Platform.environment, 'PYTHONPATH': '$root/python'});
  final lines = StreamIterator(
      process.stdout.transform(utf8.decoder).transform(const LineSplitter()));
  Future<Map<String, dynamic>> read() async {
    if (!await lines.moveNext().timeout(const Duration(seconds: 5)))
      throw StateError('peer closed');
    return jsonDecode(lines.current) as Map<String, dynamic>;
  }

  Future<dynamic> command(Map<String, Object?> command) async {
    process.stdin.writeln(jsonEncode(command));
    final response = await read();
    if (response.containsKey('error')) throw StateError('${response['error']}');
    return response['result'];
  }

  final errors = process.stderr.transform(utf8.decoder).listen(stderr.write);
  HubClient? a, b;
  final emitter=IdentityCapability('a');
  try {
    final port = (await read())['port'];
    final configA = HubConfig(
        url: Uri.parse('ws://127.0.0.1:$port/app'),
        deviceId: 'device',
        deviceName: 'Device',
        appId: 'project-a',
        appName: 'App A');
    final configB = HubConfig(url: configA.url,deviceId:'device',deviceName:'Device',appId:'project-b',appName:'App B');
    final pa = ControlPlane(transport: TestTransport())
      ..register(emitter)
      ..register(PageCapability('page-old'));
    final pb = ControlPlane(transport: TestTransport())
      ..register(IdentityCapability('b'));
    a = HubClient(
        plane: pa,
        config: configA,
        instanceId: 'a' * 32,
        retryDelay: const Duration(milliseconds: 20));
    b = HubClient(
        plane: pb,
        config: configB,
        instanceId: 'b' * 32,
        retryDelay: const Duration(milliseconds: 20));
    a.start();
    b.start();
    await until(() =>
        a!.status == HubStatus.connected && b!.status == HubStatus.connected);
    for (final entry in [(a, 'a'), (b, 'b')]) {
      final client = entry.$1;
      final name = entry.$2;
      final snap =
          await command({'op': 'snapshot', 'instance': client.instanceId})
              as Map;
      check((snap['capabilities'] as List).any((cap) => cap['id'] == name),
          'snapshot target mismatch');
      final response =
          await command({'op': 'request', 'instance': client.instanceId})
              as Map;
      check((response['body'] as Map)['target'] == name,
          'response target mismatch');
    }
    final registry = await command({'op':'list'}) as Map;
    check(registry[a.instanceId]['deviceId']=='device' && registry[b.instanceId]['deviceId']=='device' && registry[a.instanceId]['appId']=='project-a' && registry[b.instanceId]['appId']=='project-b', 'project identity mismatch');
    final pageSnapshot = await command({'op':'snapshot','instance':a.instanceId}) as Map;
    final page = (pageSnapshot['capabilities'] as List).singleWhere((cap) => cap['id']=='profile') as Map;
    check(page['scope']=='page' && page['pageId']=='page-1' && page['scopeRevision'] is int, 'page snapshot selector');
    final oldRevision=page['scopeRevision'] as int;
    Map<String,String> selector(int revision) => {'X-DCP-Capability-Id':'profile','X-DCP-Capability-Scope':'page','X-DCP-Page-Id':'page-1','X-DCP-Scope-Revision':'$revision'};
    Future<Map> pageRequest(int revision) async => await command({'op':'request','instance':a!.instanceId,'segments':['page'],'headers':selector(revision)}) as Map;
    final firstPage=await pageRequest(oldRevision);
    check(firstPage['status']==200 && firstPage['body']['target']=='page-old','old page response');
    final close=pa.closeBegin(scope:CapabilityScope.page(pageId:'page-1'),capabilityId:'profile');
    await pa.closeAwait(close);
    final gone=await pageRequest(oldRevision);
    check(gone['status']==410 && gone['body']['code']=='page_capability_gone','closed page was reachable');
    pa.register(PageCapability('page-new'));
    final stale=await pageRequest(oldRevision);
    check(stale['status']==409 && stale['body']['code']=='capability_scope_expired','old selector was not rejected');
    final freshSnapshot=await command({'op':'snapshot','instance':a.instanceId}) as Map;
    final fresh=(freshSnapshot['capabilities'] as List).singleWhere((cap)=>cap['id']=='profile') as Map;
    check((fresh['scopeRevision'] as int)>oldRevision,'page revision did not advance');
    final newPage=await pageRequest(fresh['scopeRevision'] as int);
    check(newPage['status']==200 && newPage['body']['target']=='page-new','new page response');
    await command({'op':'subscribe_start','id':'filter','instance':a.instanceId,'types':['wanted'],'window':0.3});
    Future<Map> subscriptionState(String id) async => await command({'op':'subscribe_state','id':id}) as Map;
    Future<Map> waitSubscription(String id,bool Function(Map) predicate) async {
      for(var i=0;i<200;i++) { final state=await subscriptionState(id); if(predicate(state)) return state; await Future<void>.delayed(const Duration(milliseconds:10)); }
      throw StateError('subscription timeout: $id');
    }
    await waitSubscription('filter',(state)=>state['ack']==true);
    emitter.controller.add(const DebugEvent(type:'ignored',sequence:0,payload:{}));
    emitter.controller.add(const DebugEvent(type:'wanted',sequence:0,payload:{'sample':1}));
    final filtered=await waitSubscription('filter',(state)=>state['done']==true);
    final received=filtered['events'] as List;
    check(received.length==1 && received.single['type']=='wanted' && received.single['sample']==1,'subscription filter/order');
    check(filtered['active']==0,'completed subscription leaked');
    await command({'op':'subscribe_start','id':'disconnect','instance':a.instanceId,'types':['wanted'],'window':5});
    await waitSubscription('disconnect',(state)=>state['ack']==true);
    final old = a.generation!;
    await command({'op': 'disconnect', 'instance': a.instanceId});
    final disconnected=await waitSubscription('disconnect',(state)=>state['done']==true);
    check(disconnected['error']=='connection_lost' && disconnected['active']==0,'disconnect did not release subscription');
    await until(() => a!.status == HubStatus.connected && a!.generation != old);
    check(b.status == HubStatus.connected, 'other instance disconnected');
    final result =
        await command({'op': 'snapshot', 'instance': a.instanceId}) as Map;
    check(
        result['generation'] == a.generation &&
            (result['capabilities'] as List).any((cap) => cap['id'] == 'a'),
        'reconnect snapshot');
  } finally {
    final cleanupErrors=<Object>[];
    Future<void> cleanup(Future<void> Function() action) async {
      try { await action(); } catch (error) { cleanupErrors.add(error); }
    }
    await cleanup(() async { await a?.stop(); });
    await cleanup(() async { await b?.stop(); });
    await cleanup(() => emitter.controller.close());
    await cleanup(() => process.stdin.close());
    try {
      final code=await process.exitCode.timeout(const Duration(seconds: 5));
      if (code!=0) cleanupErrors.add(StateError('peer exited $code'));
    } on TimeoutException {
      process.kill();
      await process.exitCode;
      cleanupErrors.add(StateError('peer did not exit'));
    }
    await cleanup(() => lines.cancel());
    await cleanup(() => errors.cancel());
    if (cleanupErrors.isNotEmpty) throw StateError('cleanup failed: $cleanupErrors');
  }
  print('PASS: real Python hub and Dart clients, selectors and cleanup');
}
