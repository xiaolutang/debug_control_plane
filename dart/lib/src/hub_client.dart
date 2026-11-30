import 'dart:async';
import 'dart:collection';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'control_plane.dart';
import 'debug_event.dart';
import 'transport.dart';

/// Explicit center configuration; no network activity occurs at construction.
class HubConfig {
  HubConfig(
      {required this.url,
      required this.deviceId,
      required this.deviceName,
      required this.appId,
      required this.appName}) {
    if (!['ws', 'wss'].contains(url.scheme) ||
        url.host.isEmpty ||
        url.path != '/app' ||
        url.userInfo.isNotEmpty ||
        url.hasQuery ||
        url.hasFragment ||
        [deviceId, deviceName, appId, appName].any((s) => s.trim().isEmpty)) {
      throw ArgumentError('invalid hub configuration');
    }
  }
  final Uri url;
  final String deviceId, deviceName, appId, appName;
}

String _newInstanceId() {
  final random = Random.secure();
  return List.generate(
      16, (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
}

// Dart static state is isolate-local; applications using multiple isolates need
// an explicit shared process identity before relying on cross-isolate reuse.
final String _isolateInstanceId = _newInstanceId();

String _validatedInstanceId(String value) {
  if (!RegExp(r'^[0-9a-f]{32}$').hasMatch(value)) throw ArgumentError('invalid instanceId');
  return value;
}

String _encodeFrame(Object value) {
  _validateUnicode(value);
  final raw = jsonEncode(value);
  if (utf8.encode(raw).length > 1024 * 1024) throw const FormatException('frame too large');
  return raw;
}

void _validateUnicode(Object? value) {
  if (value is String) {
    final units=value.codeUnits;
    for (var i=0;i<units.length;i++) {
      final unit=units[i];
      if (unit>=0xd800 && unit<=0xdbff) {
        if (i+1>=units.length || units[i+1]<0xdc00 || units[i+1]>0xdfff) {
          throw const FormatException('unpaired surrogate');
        }
        i++;
      } else if (unit>=0xdc00 && unit<=0xdfff) {
        throw const FormatException('unpaired surrogate');
      }
    }
  } else if (value is List) {
    for (final item in value) { _validateUnicode(item); }
  } else if (value is Map) {
    for (final entry in value.entries) { _validateUnicode(entry.key); _validateUnicode(entry.value); }
  }
}

// jsonDecode keeps only the last duplicate key; reject duplicates before use.
void _rejectDuplicateKeys(String raw) {
  var offset = 0;
  void space() { while (offset < raw.length && ' \t\r\n'.contains(raw[offset])) { offset++; } }
  String stringToken() {
    final start = offset++;
    while (offset < raw.length) {
      final c = raw[offset++];
      if (c == '\\') { offset++; continue; }
      if (c == '"') return jsonDecode(raw.substring(start, offset)) as String;
    }
    throw const FormatException('unterminated string');
  }
  late void Function() value;
  value = () {
    space();
    final c = raw[offset];
    if (c == '{') {
      offset++; space();
      final keys = <String>{};
      if (raw[offset] == '}') { offset++; return; }
      while (true) {
        space(); final key = stringToken();
        if (!keys.add(key)) throw const FormatException('duplicate JSON key');
        space(); offset++; // ':' was already validated by jsonDecode.
        value(); space();
        if (raw[offset++] == '}') return;
      }
    } else if (c == '[') {
      offset++; space();
      if (raw[offset] == ']') { offset++; return; }
      while (true) {
        value(); space();
        if (raw[offset++] == ']') return;
      }
    } else if (c == '"') {
      stringToken();
    } else {
      while (offset < raw.length && !' \t\r\n,]}'.contains(raw[offset])) { offset++; }
    }
  };
  value();
}

void _validateKeys(Map<String, dynamic> frame) {
  const fields = <String, List<String>>{
    'welcome': ['instanceId','generation'],
    'request': ['requestId','instanceId','generation','method','segments','headers','body'],
    'snapshot': ['requestId','instanceId','generation'],
    'subscribe': ['subscriptionId','instanceId','generation','eventTypes'],
    'unsubscribe': ['subscriptionId','instanceId','generation'],
  };
  final kind=frame['type'];
  final expected=fields[kind];
  if (expected == null || frame.length != expected.length + 2 || !frame.keys.toSet().containsAll(['type','hubProtocol',...expected])) {
    throw const FormatException('invalid frame fields');
  }
}

abstract interface class HubSocket {
  Stream<Object?> get messages;
  Future<void> send(String data);
  Future<void> close();
}

class _IoSocket implements HubSocket {
  _IoSocket(this.socket);
  final WebSocket socket;
  @override
  Stream<Object?> get messages => socket;
  @override
  // addStream exposes sink completion, not acknowledgement by the peer or an
  // operating-system-level bound on dart:io's internal WebSocket buffering.
  Future<void> send(String data) => socket.addStream(Stream<String>.value(data));
  @override
  Future<void> close() async {
    await socket.close();
  }
}

class _OutboundFrame {
  _OutboundFrame(this.data, this.subscriptionId);
  final String data;
  final String? subscriptionId;
}

/// Bounded application-side admission. WebSocket sink completion does not
/// prove peer delivery or impose a bound on dart:io's private buffers.
class _OrderedWriter {
  _OrderedWriter(this.socket, this.onFailure, this.timeout);
  final HubSocket socket;
  final void Function(Object) onFailure;
  final Duration timeout;
  final Queue<_OutboundFrame> _queue = Queue<_OutboundFrame>();
  bool _sending = false;
  bool _closed = false;
  static const int maxPending = 64;

  bool enqueue(Map<String, Object?> frame, {String? subscriptionId}) {
    if (_closed || _queue.length + (_sending ? 1 : 0) >= maxPending) return false;
    _queue.add(_OutboundFrame(_encodeFrame(frame), subscriptionId));
    if (!_sending) unawaited(_pump());
    return true;
  }

  void discardQueuedEvents(String id) => _queue.removeWhere((frame) => frame.subscriptionId == id);

  Future<void> _pump() async {
    if (_sending || _closed) return;
    _sending = true;
    try {
      while (!_closed && _queue.isNotEmpty) {
        final frame = _queue.removeFirst();
        await socket.send(frame.data).timeout(timeout);
      }
    } catch (error) {
      fail(error);
    } finally {
      _sending = false;
    }
  }

  void fail(Object error) {
    if (_closed) return;
    _closed = true;
    _queue.clear();
    onFailure(error);
  }

  void close() { _closed = true; _queue.clear(); }
}

typedef HubConnector = Future<HubSocket> Function(Uri uri);
Future<HubSocket> _connect(Uri uri) async =>
    _IoSocket(await WebSocket.connect(uri.toString()));

enum HubStatus {
  stopped,
  connecting,
  awaitingWelcome,
  connected,
  retrying,
  stopping
}

/// R008 client work in progress; full protocol and native integration remain.
class HubClient {
  HubClient(
      {required this.plane,
      required this.config,
      HubConnector? connector,
      String? instanceId,
      this.retryDelay = const Duration(seconds: 1),
      this.welcomeTimeout = const Duration(seconds: 5),
      this.sendTimeout = const Duration(seconds: 2)})
      : _connector = connector ?? _connect,
        instanceId = _validatedInstanceId(instanceId ?? _isolateInstanceId);
  final ControlPlane plane;
  final HubConfig config;
  final HubConnector _connector;
  final Duration retryDelay;
  final Duration welcomeTimeout;
  final Duration sendTimeout;
  /// Host-supplied shared ID, or a securely generated isolate-local default.
  final String instanceId;
  HubStatus status = HubStatus.stopped;
  Object? lastError;
  int? generation;
  HubSocket? _socket;
  Future<void>? _loop;
  Completer<void>? _stopSignal;
  int _epoch = 0;

  void start() {
    if (_loop != null) throw StateError('already started or stopping');
    final epoch = ++_epoch;
    final stop = Completer<void>();
    _stopSignal = stop;
    status = HubStatus.connecting;
    _loop = _run(epoch, stop);
  }

  bool _current(int epoch, HubSocket socket, int gen) =>
      epoch == _epoch &&
      identical(_socket, socket) &&
      generation == gen &&
      _stopSignal?.isCompleted == false;

  Future<void> _dispatch(
      Map<String, dynamic> f, int epoch, HubSocket socket, int gen, _OrderedWriter writer) async {
    final body = f['body'];
    final result = f['method'] == 'POST' && body is! Map
        ? RouteResult.error(400, 'invalid_request', 'Request body must be valid JSON object.')
        : await plane.dispatch(RouteRequest(
            method: f['method'] as String,
            segments: List<String>.from(f['segments'] as List),
            headers: Map<String, String>.from(f['headers'] as Map),
            body: body is Map ? Map<String, Object?>.from(body) : <String, Object?>{},
            request: null,
          ));
    if (_current(epoch, socket, gen)) {
      if (!writer.enqueue({
        'type': 'response',
        'hubProtocol': 1,
        'requestId': f['requestId'],
        'instanceId': instanceId,
        'generation': gen,
        'status': result.statusCode,
        'body': result.body
      })) writer.fail(StateError('outbound queue full'));
    }
  }

  Future<void> _run(int epoch, Completer<void> stop) async {
    while (!stop.isCompleted && epoch == _epoch) {
      HubSocket? socket;
      Timer? welcomeTimer;
      _OrderedWriter? writer;
      final subscriptions = <String, StreamSubscription<DebugEvent>>{};
      try {
        status = HubStatus.connecting;
        final pending = _connector(config.url);
        pending.then((s) {
          if (stop.isCompleted || epoch != _epoch) unawaited(s.close());
        }, onError: (Object _) {});
        socket = await Future.any<HubSocket?>(
            [pending, stop.future.then((_) => null)]);
        if (socket == null || stop.isCompleted || epoch != _epoch) {
          await socket?.close();
          break;
        }
        _socket = socket;
        final connectedSocket = socket;
        writer = _OrderedWriter(connectedSocket, (error) {
          if (!stop.isCompleted && identical(_socket, connectedSocket)) {
            lastError = error;
            unawaited(connectedSocket.close());
          }
        }, sendTimeout);
        final sender = writer;
        if (!sender.enqueue({
          'type': 'hello',
          'hubProtocol': 1,
          'deviceId': config.deviceId,
          'deviceName': config.deviceName,
          'appId': config.appId,
          'appName': config.appName,
          'instanceId': instanceId
        })) throw StateError('outbound queue full');
        status = HubStatus.awaitingWelcome;
        final welcomeSocket = socket;
        welcomeTimer = Timer(welcomeTimeout, () {
          if (!stop.isCompleted && epoch == _epoch && identical(_socket, welcomeSocket) && generation == null) {
            lastError = TimeoutException('welcome timeout');
            unawaited(welcomeSocket.close());
          }
        });
        await for (final raw in socket.messages) {
          if (stop.isCompleted || epoch != _epoch) break;
          if (raw is! String || utf8.encode(raw).length > 1024 * 1024) throw const FormatException('invalid frame size');
          final decoded = jsonDecode(raw);
          _rejectDuplicateKeys(raw);
          _validateUnicode(decoded);
          if (decoded is! Map<String, dynamic> ||
              decoded['hubProtocol'] is! int || decoded['hubProtocol'] != 1 ||
              decoded['instanceId'] != instanceId)
            throw const FormatException('invalid frame identity');
          _validateKeys(decoded);
          if (generation == null) {
            if (decoded['type'] != 'welcome' ||
                decoded['generation'] is! int ||
                (decoded['generation'] as int) < 1)
              throw const FormatException('invalid welcome');
            welcomeTimer.cancel();
            generation = decoded['generation'] as int;
            status = HubStatus.connected;
            continue;
          }
          final gen = generation!;
          if (decoded['generation'] is! int || decoded['generation'] != gen) {
            throw const FormatException('stale generation');
          }
          final type = decoded['type'];
          if (type == 'snapshot') {
            if (decoded['requestId'] is! String || (decoded['requestId'] as String).isEmpty) throw const FormatException('invalid snapshot');
            final snapshot = plane.capabilitySnapshot();
            if (!sender.enqueue({'type':'snapshotResult','hubProtocol':1,'requestId':decoded['requestId'],'instanceId':instanceId,'generation':gen,...snapshot})) sender.fail(StateError('outbound queue full'));
            continue;
          }
          if (type == 'subscribe') {
            final id = decoded['subscriptionId'];
            final types = decoded['eventTypes'];
            if (id is! String || id.isEmpty || subscriptions.containsKey(id) || types is! List || types.any((e) => e is! String)) throw const FormatException('invalid subscription');
            final accepted = types.cast<String>().toSet();
            final activeSocket = socket;
            subscriptions[id] = plane.eventBus.listen((event) {
              if (!_current(epoch, activeSocket, gen) || (accepted.isNotEmpty && !accepted.contains(event.type))) return;
              try {
                final acceptedEvent = sender.enqueue({'type':'event','hubProtocol':1,'subscriptionId':id,'instanceId':instanceId,'generation':gen,'payload':event.toJson()}, subscriptionId:id);
                if (!acceptedEvent) {
                  final subscription = subscriptions.remove(id);
                  if (subscription != null) unawaited(subscription.cancel());
                  sender.discardQueuedEvents(id);
                  if (!sender.enqueue({'type':'subscriptionEnd','hubProtocol':1,'subscriptionId':id,'instanceId':instanceId,'generation':gen,'reason':'subscription_overflow'})) {
                    sender.fail(StateError('subscription_overflow'));
                  }
                }
              } catch (error) {
                sender.fail(error);
              }
            });
            if (!sender.enqueue({'type':'subscribed','hubProtocol':1,'subscriptionId':id,'instanceId':instanceId,'generation':gen})) sender.fail(StateError('outbound queue full'));
            continue;
          }
          if (type == 'unsubscribe') {
            final id = decoded['subscriptionId'];
            if (id is! String || id.isEmpty) throw const FormatException('invalid subscription');
            final subscription = subscriptions.remove(id);
            if (subscription != null) {
              await subscription.cancel();
              if (_current(epoch, socket, gen) && !sender.enqueue({'type':'subscriptionEnd','hubProtocol':1,'subscriptionId':id,'instanceId':instanceId,'generation':gen,'reason':'cancelled'})) sender.fail(StateError('outbound queue full'));
            }
            continue;
          }
          if (type != 'request' ||
              decoded['requestId'] is! String || (decoded['requestId'] as String).isEmpty ||
              !['GET', 'POST'].contains(decoded['method']) ||
              decoded['segments'] is! List ||
              (decoded['segments'] as List).any((p) =>
                  p is! String ||
                  p.isEmpty ||
                  p == '.' ||
                  p == '..' ||
                  p.contains('/')) ||
              decoded['headers'] is! Map ||
              (decoded['headers'] as Map)
                  .entries
                  .any((e) => e.key is! String || e.value is! String))
            throw const FormatException('unsupported request');
          unawaited(
              _dispatch(decoded, epoch, socket, gen, sender).catchError((Object e) {
            sender.fail(e);
          }));
        }
      } catch (error) {
        if (!stop.isCompleted) lastError = error;
      } finally {
        welcomeTimer?.cancel();
        writer?.close();
        for (final subscription in subscriptions.values) {
          await subscription.cancel();
        }
        subscriptions.clear();
        if (identical(_socket, socket)) {
          _socket = null;
          generation = null;
        }
        await socket?.close();
      }
      if (!stop.isCompleted && epoch == _epoch) {
        status = HubStatus.retrying;
        await Future.any([Future<void>.delayed(retryDelay), stop.future]);
      }
    }
  }

  Future<void> stop() async {
    final loop = _loop;
    if (loop == null) return;
    status = HubStatus.stopping;
    final stop = _stopSignal!;
    if (!stop.isCompleted) stop.complete();
    await _socket?.close();
    await loop;
    if (identical(_loop, loop)) {
      _loop = null;
      _stopSignal = null;
      generation = null;
      status = HubStatus.stopped;
    }
  }
}
