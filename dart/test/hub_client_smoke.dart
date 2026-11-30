import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:isolate';
import '../lib/src/control_plane.dart';
import '../lib/src/capability.dart';
import '../lib/src/debug_event.dart';
import '../lib/src/hub_client.dart';
import '../lib/src/transport.dart';

class FakeTransport implements Transport {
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

class TestCapability implements Capability {
  final controller = StreamController<DebugEvent>.broadcast(sync: true);
  @override String get id => 'smoke';
  @override List<Resource> get resources => [];
  @override List<Command> get commands => [];
  @override Stream<DebugEvent> get events => controller.stream;
  int stateCalls = 0;
  @override Map<String, Object?> state() { stateCalls++; return {}; }
}

class Socket implements HubSocket {
  final input = StreamController<Object?>();
  final sent = <Map<String, dynamic>>[];
  @override
  Stream<Object?> get messages => input.stream;
  @override
  Future<void> send(String data) async {
    sent.add(jsonDecode(data) as Map<String, dynamic>);
  }

  @override
  Future<void> close() async {
    if (!input.isClosed) await input.close();
  }
}

class ControlledSocket extends Socket {
  Completer<void>? blockEvent;
  bool failEvent = false;
  @override Future<void> send(String data) async {
    final frame = jsonDecode(data) as Map<String, dynamic>;
    if (frame['type'] == 'event') {
      if (failEvent) throw StateError('injected send failure');
      if (blockEvent != null) await blockEvent!.future;
    }
    await super.send(data);
  }
}

Future<void> until(bool Function() condition) async {
  for (var i = 0; i < 200; i++) {
    if (condition()) return;
    await Future<void>.delayed(const Duration(milliseconds: 5));
  }
  throw StateError('timeout');
}

void check(bool condition, String why) {
  if (!condition) throw StateError(why);
}

void identityProbe(List<Object?> args) {
  final port=args[0] as SendPort;
  final provided=args[1] as String?;
  final config=HubConfig(url:Uri.parse('ws://localhost/app'),deviceId:'d',deviceName:'D',appId:'a',appName:'A');
  port.send(HubClient(plane:ControlPlane(transport:FakeTransport()),config:config,instanceId:provided).instanceId);
}
Future<String> isolateIdentity(String? shared) async {
  final port=ReceivePort();
  await Isolate.spawn(identityProbe,[port.sendPort,shared]);
  final value=await port.first as String;
  port.close();
  return value;
}
Future<void> main(List<String> args) async {
  if (args.contains('--identity-probe')) {
    final config=HubConfig(url:Uri.parse('ws://localhost/app'),deviceId:'d',deviceName:'D',appId:'a',appName:'A');
    print(HubClient(plane:ControlPlane(transport:FakeTransport()),config:config).instanceId);
    return;
  }

  final sockets = <Socket>[];
  final config = HubConfig(
      url: Uri.parse('ws://localhost:18080/app'),
      deviceId: 'device',
      deviceName: 'Device',
      appId: 'app',
      appName: 'App');
  final plane = ControlPlane(transport: FakeTransport());
  final capability = TestCapability();
  plane.register(capability);
  final client = HubClient(
      plane: plane,
      config: config,
      retryDelay: const Duration(milliseconds: 10),
      connector: (_) async {
        final s = Socket();
        sockets.add(s);
        return s;
      });
  final other =
      HubClient(plane: plane, config: config, connector: (_) async => Socket());
  check(
      client.instanceId == other.instanceId &&
          RegExp(r'^[0-9a-f]{32}$').hasMatch(client.instanceId),
      'isolate identity');
  final shared=client.instanceId;
  check(await isolateIdentity(shared)==shared,'shared identity did not cross isolate');
  check(await isolateIdentity(null)!=shared,'default identity unexpectedly shared across isolate');
  for (final invalid in ['', 'a'*31, 'G'*32, 'A'*32]) {
    try { HubClient(plane:plane,config:config,instanceId:invalid); throw StateError('invalid instance accepted'); }
    on ArgumentError { /* expected */ }
  }
  final child1=await Process.run(Platform.resolvedExecutable,[Platform.script.toFilePath(),'--identity-probe']);
  final child2=await Process.run(Platform.resolvedExecutable,[Platform.script.toFilePath(),'--identity-probe']);
  check(child1.exitCode==0 && child2.exitCode==0,'identity process failed');
  final process1=(child1.stdout as String).trim(), process2=(child2.stdout as String).trim();
  check(RegExp(r'^[0-9a-f]{32}$').hasMatch(process1) && process1!=process2,'different process identity');
  client.start();
  await until(() => sockets.isNotEmpty && sockets[0].sent.isNotEmpty);
  final first = sockets[0], hello = first.sent.single;
  check(
      hello['type'] == 'hello' &&
          hello['instanceId'] == client.instanceId &&
          hello['appId'] == 'app',
      'hello');
  first.input.add(jsonEncode({
    'type': 'welcome',
    'hubProtocol': 1,
    'instanceId': client.instanceId,
    'generation': 1
  }));
  await until(() => client.status == HubStatus.connected);
  first.input.add(jsonEncode({
    'type': 'request',
    'hubProtocol': 1,
    'instanceId': client.instanceId,
    'generation': 1,
    'requestId': 'r1',
    'method': 'GET',
    'segments': ['state'],
    'headers': {},
    'body': null
  }));
  await until(() => first.sent.length == 2);
  check(
      first.sent.last['type'] == 'response' &&
          first.sent.last['requestId'] == 'r1' &&
          first.sent.last['status'] == 200,
      'dispatch response');
  first.input.add(jsonEncode({'type':'request','hubProtocol':1,'instanceId':client.instanceId,'generation':1,'requestId':'unicode','method':'GET','segments':['state'],'headers':{},'body':{'text':'🙂'}}));
  await until(() => first.sent.any((f)=>f['requestId']=='unicode'));
  check(first.sent.firstWhere((f)=>f['requestId']=='unicode')['status']==200,'valid supplementary Unicode rejected');
  for (final value in [null, true, 3, 'text', <Object?>[]]) {
    final requestId='bad-${first.sent.length}';
    first.input.add(jsonEncode({'type':'request','hubProtocol':1,'instanceId':client.instanceId,'generation':1,'requestId':requestId,'method':'POST','segments':['state'],'headers':{},'body':value}));
    await until(() => first.sent.any((f) => f['requestId']==requestId));
    final result=first.sent.firstWhere((f) => f['requestId']==requestId);
    check(result['status']==400 && result['body']['code']=='invalid_request','non-object POST not rejected');
    check(client.status==HubStatus.connected,'non-object POST disconnected');
  }
  first.input.add(jsonEncode({'type':'request','hubProtocol':1,'instanceId':client.instanceId,'generation':1,'requestId':'after-bad','method':'GET','segments':['state'],'headers':{},'body':['ignored']}));
  await until(() => first.sent.any((f) => f['requestId']=='after-bad'));
  check(first.sent.firstWhere((f) => f['requestId']=='after-bad')['status']==200,'subsequent GET failed');
  final stateCallsBeforeSnapshot=capability.stateCalls;
  first.input.add(jsonEncode({'type':'snapshot','hubProtocol':1,'instanceId':client.instanceId,'generation':1,'requestId':'snap'}));
  await until(() => first.sent.any((f) => f['type']=='snapshotResult'));
  final snapshot=first.sent.last;
  check(snapshot['requestId']=='snap' && (snapshot['capabilities'] as List).single['id']=='smoke' && snapshot['registryRevision']==1 && capability.stateCalls==stateCallsBeforeSnapshot,'snapshot');
  first.input.add(jsonEncode({'type':'subscribe','hubProtocol':1,'instanceId':client.instanceId,'generation':1,'subscriptionId':'s1','eventTypes':['wanted','']}));
  await until(() => first.sent.last['type']=='subscribed');
  capability.controller.add(const DebugEvent(type:'other',sequence:0,payload:{}));
  capability.controller.add(const DebugEvent(type:'wanted',sequence:0,payload:{}));
  await until(() => first.sent.last['type']=='event');
  check(first.sent.last['subscriptionId']=='s1' && first.sent.last['payload']['type']=='wanted','event filter or ordering');
  first.input.add(jsonEncode({'type':'unsubscribe','hubProtocol':1,'instanceId':client.instanceId,'generation':1,'subscriptionId':'s1'}));
  await until(() => first.sent.last['type']=='subscriptionEnd');
  final afterUnsubscribe=first.sent.length;
  capability.controller.add(const DebugEvent(type:'wanted',sequence:0,payload:{}));
  await Future<void>.delayed(Duration.zero);
  check(first.sent.length==afterUnsubscribe,'event after unsubscribe');
  await first.close();
  await until(() => sockets.length >= 2 && sockets[1].sent.isNotEmpty);
  check(sockets[1].sent.first['instanceId'] == client.instanceId,
      'reconnect identity');
  sockets[1].input.add(jsonEncode({'type':'welcome','hubProtocol':1,'instanceId':client.instanceId,'generation':2}));
  await until(() => client.generation==2);
  final beforeStale=sockets[1].sent.length;
  sockets[1].input.add(jsonEncode({'type':'snapshot','hubProtocol':1,'instanceId':client.instanceId,'generation':1,'requestId':'old'}));
  await until(() => client.lastError is FormatException);
  check(sockets[1].sent.length==beforeStale,'stale generation processed');
  await client.stop();
  final count = sockets.length;
  await Future<void>.delayed(const Duration(milliseconds: 40));
  check(client.status == HubStatus.stopped && sockets.length == count,
      'stop prevents reconnect');
  await capability.controller.close();
  final timedSockets=<Socket>[];
  final timed=HubClient(plane:plane,config:config,welcomeTimeout:const Duration(milliseconds:20),retryDelay:const Duration(seconds:1),connector:(_) async { final socket=Socket(); timedSockets.add(socket); return socket; });
  timed.start(); await until(() => timed.lastError is TimeoutException);
  check(timed.status!=HubStatus.connected,'welcome timeout accepted');
  await timed.stop();
  final pending = Completer<HubSocket>();
  final waiting =
      HubClient(plane: plane, config: config, connector: (_) => pending.future);
  waiting.start();
  await waiting.stop().timeout(const Duration(seconds: 1));
  final late = Socket();
  pending.complete(late);
  await until(() => late.input.isClosed);
  final rejectSockets = <Socket>[];
  final rejecting = HubClient(
      plane: plane,
      config: config,
      retryDelay: const Duration(seconds: 1),
      connector: (_) async {
        final s = Socket();
        rejectSockets.add(s);
        return s;
      });
  rejecting.start();
  await until(
      () => rejectSockets.isNotEmpty && rejectSockets[0].sent.isNotEmpty);
  rejectSockets[0].input.add(jsonEncode({
        'type': 'welcome',
        'hubProtocol': 1,
        'instanceId': 'wrong',
        'generation': 1
      }));
  await until(() => rejecting.lastError != null);
  check(rejecting.status != HubStatus.connected, 'invalid welcome accepted');
  await rejecting.stop();
  Future<void> rejectFrame(Map<String,Object?> Function(String) build, {bool welcomeFirst = true}) async {
    final sockets=<Socket>[];
    final c=HubClient(plane:plane,config:config,retryDelay:const Duration(seconds:1),connector:(_) async { final socket=Socket(); sockets.add(socket); return socket; });
    c.start(); await until(() => sockets.isNotEmpty && sockets[0].sent.isNotEmpty);
    if (welcomeFirst) {
      sockets[0].input.add(jsonEncode({'type':'welcome','hubProtocol':1,'instanceId':c.instanceId,'generation':1}));
      await until(() => c.status==HubStatus.connected);
    }
    final sent=sockets[0].sent.length;
    sockets[0].input.add(jsonEncode(build(c.instanceId)));
    await until(() => c.lastError is FormatException);
    check(sockets[0].sent.length==sent,'invalid frame had a response');
    await c.stop();
  }
  await rejectFrame((id) => {'type':'welcome','hubProtocol':1,'instanceId':id,'generation':1,'extra':true},welcomeFirst:false);
  await rejectFrame((id) => {'type':'request','hubProtocol':1,'instanceId':id,'generation':1,'requestId':'','method':'GET','segments':['state'],'headers':{},'body':null});
  await rejectFrame((id) => {'type':'snapshot','hubProtocol':1,'instanceId':id,'generation':1,'requestId':'s','extra':true});
  await rejectFrame((id) => {'type':'subscribe','hubProtocol':1,'instanceId':id,'generation':1,'subscriptionId':'s','eventTypes':[],'extra':true});
  await rejectFrame((id) => {'type':'snapshot','hubProtocol':1,'instanceId':id,'generation':1,'requestId':'x'*(1024*1024)});
  final loneHigh=String.fromCharCode(0xd800), loneLow=String.fromCharCode(0xdfff);
  await rejectFrame((id) => {'type':'request','hubProtocol':1,'instanceId':id,'generation':1,'requestId':'r','method':'GET','segments':['state'],'headers':{},'body':{'nested':[loneHigh]}});
  await rejectFrame((id) => {'type':'request','hubProtocol':1,'instanceId':id,'generation':1,'requestId':'r','method':'GET','segments':['state'],'headers':{},'body':{loneLow:'x'}});
  final duplicateSockets=<Socket>[];
  final duplicates=HubClient(plane:plane,config:config,retryDelay:const Duration(seconds:1),connector:(_) async { final socket=Socket(); duplicateSockets.add(socket); return socket; });
  duplicates.start(); await until(() => duplicateSockets.isNotEmpty && duplicateSockets[0].sent.isNotEmpty);
  duplicateSockets[0].input.add('{"type":"welcome","hubProtocol":1,"instanceId":"${duplicates.instanceId}","generation":1,"generation":2}');
  await until(() => duplicates.lastError is FormatException);
  check(duplicates.status!=HubStatus.connected,'duplicate key accepted'); await duplicates.stop();
  final overflowSockets=<ControlledSocket>[];
  final overflowCapability=TestCapability();
  final overflowPlane=ControlPlane(transport:FakeTransport())..register(overflowCapability);
  final overflowClient=HubClient(plane:overflowPlane,config:config,sendTimeout:const Duration(seconds:2),retryDelay:const Duration(milliseconds:10),connector:(_) async { final socket=ControlledSocket(); overflowSockets.add(socket); return socket; });
  overflowClient.start(); await until(() => overflowSockets.isNotEmpty && overflowSockets[0].sent.isNotEmpty);
  final limited=overflowSockets[0];
  limited.input.add(jsonEncode({'type':'welcome','hubProtocol':1,'instanceId':overflowClient.instanceId,'generation':1}));
  await until(() => overflowClient.status==HubStatus.connected);
  limited.input.add(jsonEncode({'type':'subscribe','hubProtocol':1,'instanceId':overflowClient.instanceId,'generation':1,'subscriptionId':'limited','eventTypes':[]}));
  await until(() => limited.sent.any((f)=>f['type']=='subscribed'));
  limited.blockEvent=Completer<void>();
  for(var i=0;i<100;i++) { overflowCapability.controller.add(DebugEvent(type:'burst',sequence:i,payload:{})); }
  limited.blockEvent!.complete();
  await until(() => limited.sent.any((f)=>f['reason']=='subscription_overflow'));
  final frames=limited.sent.where((f)=>f['subscriptionId']=='limited').toList();
  check(frames.first['type']=='subscribed' && frames.last['reason']=='subscription_overflow','ack/overflow ordering');
  final beforeOverflowEnd=limited.sent.length;
  overflowCapability.controller.add(const DebugEvent(type:'burst',sequence:0,payload:{}));
  await Future<void>.delayed(const Duration(milliseconds:20));
  check(limited.sent.length==beforeOverflowEnd,'events after overflow');
  await overflowClient.stop(); await overflowCapability.controller.close();

  final failureSockets=<ControlledSocket>[];
  final failureCapability=TestCapability();
  final failurePlane=ControlPlane(transport:FakeTransport())..register(failureCapability);
  final failureClient=HubClient(plane:failurePlane,config:config,retryDelay:const Duration(milliseconds:10),connector:(_) async { final socket=ControlledSocket(); failureSockets.add(socket); return socket; });
  failureClient.start(); await until(() => failureSockets.isNotEmpty && failureSockets[0].sent.isNotEmpty);
  final broken=failureSockets[0];
  broken.input.add(jsonEncode({'type':'welcome','hubProtocol':1,'instanceId':failureClient.instanceId,'generation':1}));
  await until(() => failureClient.status==HubStatus.connected);
  broken.input.add(jsonEncode({'type':'subscribe','hubProtocol':1,'instanceId':failureClient.instanceId,'generation':1,'subscriptionId':'failure','eventTypes':[]}));
  await until(() => broken.sent.any((f)=>f['type']=='subscribed'));
  broken.failEvent=true;
  failureCapability.controller.add(const DebugEvent(type:'boom',sequence:0,payload:{}));
  await until(() => failureClient.lastError != null && failureSockets.length>=2);
  check(broken.input.isClosed,'failed output did not close old connection');
  check(failureSockets[1].sent.first['instanceId']==failureClient.instanceId,'failure reconnect identity');
  await failureClient.stop(); await failureCapability.controller.close();
  final timeoutSockets=<ControlledSocket>[];
  final timeoutCapability=TestCapability();
  final timeoutPlane=ControlPlane(transport:FakeTransport())..register(timeoutCapability);
  final timeoutClient=HubClient(plane:timeoutPlane,config:config,sendTimeout:const Duration(milliseconds:30),retryDelay:const Duration(milliseconds:10),connector:(_) async { final socket=ControlledSocket(); timeoutSockets.add(socket); return socket; });
  timeoutClient.start(); await until(() => timeoutSockets.isNotEmpty && timeoutSockets[0].sent.isNotEmpty);
  final blocked=timeoutSockets[0];
  blocked.input.add(jsonEncode({'type':'welcome','hubProtocol':1,'instanceId':timeoutClient.instanceId,'generation':1}));
  await until(() => timeoutClient.status==HubStatus.connected);
  blocked.input.add(jsonEncode({'type':'subscribe','hubProtocol':1,'instanceId':timeoutClient.instanceId,'generation':1,'subscriptionId':'blocked','eventTypes':[]}));
  await until(() => blocked.sent.any((f)=>f['type']=='subscribed'));
  blocked.blockEvent=Completer<void>();
  timeoutCapability.controller.add(const DebugEvent(type:'blocked',sequence:0,payload:{}));
  await until(() => timeoutClient.lastError is TimeoutException && timeoutSockets.length>=2);
  check(blocked.input.isClosed,'timed out writer did not close connection');
  await timeoutClient.stop(); blocked.blockEvent!.complete(); await timeoutCapability.controller.close();
  print('PASS: lifecycle, identity, snapshot, subscriptions and invalid frames');
}
