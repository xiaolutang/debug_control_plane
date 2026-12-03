import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:debug_control_plane/debug_control_plane.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart' show PlatformException;
import 'package:flutter/widgets.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

// R008-BF024 真实 Flutter Android 测试宿主 driver（协议族对齐 BF023
// HubTestDriver：单行 ready JSON、同 id 回复、诊断与数据分离）。
//
// 页面与连接全部走 BF013 生产 Dart 入口：
//   registerHub(page cap)（prepare→register 路径，先于 startHub 提交声明）
//   → plane.startHub(config)（原生 HubClient 建立中心 WebSocket，Dart 不建
//   任何到中心的 socket）→ hubStateChanged 到 connected 且取得 generation
//   后输出单行 ready JSON {"type","appId","instanceId","controlPort"}。
//
// test-only 控制通道：dart:io HttpServer 只绑 127.0.0.1（loopbackIPv4）的
// 临时端口，POST JSON {id,op,args}，按同 id 回 {id,result} 或 {id,error}
// （恰一个非空）；控制通道自身不连接中心。八 op：
//   setPage / snapshot / emit / pause / resume / disconnect / restartHub / exit
//（restartHub 为 R009-BF010 重连扩展：disconnect 后再次接入）。
//
// 双模式（--dart-define=DRIVER_MODE=external|selftest）：
//   external —— 等待外部 exit（有界，超时显式失败），由协调器经
//               adb forward 驱动；
//   selftest —— ready 后经自身 loopback HTTP 客户端自驱全部 op 并断言，
//               不依赖外部协调器。
//
// 运行（经 BF027 helper，见 .dev-flow/R008/test-overrides/R008-BF024/）：
//   ci/r008-local-flutter-test.sh integration SERIAL \
//     integration_test/hub_native_driver_test.dart --flavor hubalpha \
//     --dart-define=DRIVER_MODE=external \
//     --dart-define=HUB_URL=ws://127.0.0.1:<reverse端口>/app

const String _mode = String.fromEnvironment('DRIVER_MODE',
    defaultValue: 'external');
const String _hubUrl = String.fromEnvironment('HUB_URL');
const String _appId =
    String.fromEnvironment('DRIVER_APP_ID', defaultValue: 'flutter.driver');
const String _appName = String.fromEnvironment('DRIVER_APP_NAME',
    defaultValue: 'R008 Flutter driver');
const String _deviceId =
    String.fromEnvironment('DRIVER_DEVICE_ID', defaultValue: 'r008-flutter');
const String _deviceName = String.fromEnvironment('DRIVER_DEVICE_NAME',
    defaultValue: 'R008 Flutter host');
const int _externalTimeoutSeconds =
    int.fromEnvironment('DRIVER_EXTERNAL_TIMEOUT_SECONDS', defaultValue: 600);
const int _connectTimeoutSeconds =
    int.fromEnvironment('DRIVER_CONNECT_TIMEOUT_SECONDS', defaultValue: 60);

const String _capId = 'driver-page';

Future<void> main() async {
  final IntegrationTestWidgetsFlutterBinding binding =
      IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  binding.framePolicy = LiveTestWidgetsFlutterBindingFramePolicy.fullyLive;

  testWidgets('native hub driver hosts pages and test control',
      timeout: const Timeout(Duration(minutes: 30)), (tester) async {
    await tester.pumpWidget(const SizedBox.shrink());
    final Map<String, Object?>? summary =
        await tester.runAsync(() => _DriverHost().run());
    // run() 只在收到 exit 并完成有序清理后返回。
    expect(summary?['exited'], isTrue);
  });
}

class _DriverHost {
  final NativeControlPlaneBridge _bridge = NativeControlPlaneBridge();
  final List<Map<String, Object?>> _states = <Map<String, Object?>>[];
  final Completer<void> _exitRequested = Completer<void>();

  /// pause 故障注入门：非 null 时新到的原生调用处理与事件发射被挂起。
  Completer<void>? _gate;
  int _waiting = 0;

  /// 驱动侧声明代次：每次页面注册 / 关闭递增（文件边界内无原生
  /// registryRevision 通道；hub 侧 revision 帧的跨端验证归 BF016）。
  int _revision = 0;
  _OpenPage? _page;
  HttpServer? _server;
  String _instanceId = '';
  bool _hubStarted = false;

  Future<Map<String, Object?>> run() async {
    if (_hubUrl.isEmpty || !_hubUrl.startsWith('ws://')) {
      throw StateError('HUB_URL dart-define required (ws://host:port/app)');
    }
    if (_mode != 'external' && _mode != 'selftest') {
      throw StateError('DRIVER_MODE must be external or selftest');
    }
    _bridge.attach();
    final StreamSubscription<void> sub = _bridge.hubStates.listen(_states.add);
    try {
      // 1) 页面能力 prepare→register（BF013 路径）：先于 startHub 提交声明，
      //    startHub 成功后由桥接发布为活跃注册。
      await _openPage('driver-initial');
      // 2) 原生 HubClient 建立中心连接（真实 MethodChannel → 原生
      //    OkHttp WebSocket，经 adb reverse 抵达宿主 hub）。
      await _bridge.startHub(
        hubUrl: Uri.parse(_hubUrl),
        deviceId: _deviceId,
        deviceName: _deviceName,
        appId: _appId,
        appName: _appName,
      );
      // 3) ready 仅在原生握手完成（connected 且取得 generation）后输出。
      //    R009-BF010 混版 Q2' 断言面：有界等待失败时区分「版本不兼容
      //    终态」与一般超时——hubState() 的 error 面（native 终态
      //    incompatible/exhausted 超出 Dart 桥生产层支持的 phase 集合时
      //    parse 拒绝；仍在可重试态则正常返回），分类随 connect_failed
      //    单行 JSON 输出后按原错误失败，不虚构等待时长。
      _hubStarted = true;
      try {
        await _waitConnected(Duration(seconds: _connectTimeoutSeconds));
      } on StateError catch (error) {
        final Map<String, Object?> probe = await _probeNativeTerminal();
        debugPrint(jsonEncode(<String, Object?>{
          'type': 'connect_failed',
          'nativeTerminal': probe['terminal'],
          if (probe['phase'] != null) 'probePhase': probe['phase'],
          'message': error.message,
        }));
        rethrow;
      }
      // 4) instanceId：driver 在设备上以安全随机源生成的进程标识（16 字节
      //    → 32 位小写十六进制，每进程一次、重连稳定），与原生格式逐字
      //    一致——合同修订记录 1：既有通道不暴露原生进程级
      //    HubProcessIdentity（statePayload 仅
      //    engineEpoch/operationId/phase/generation/error），hub 注册身份
      //    仍由原生生成；握手真实性由 connected+generation 保证。
      _instanceId = _newInstanceId();
      // 5) test-only 控制服务器：仅绑定设备 loopback。
      _server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      _server!.listen(_handleControlRequest, onError: (Object e) {
        debugPrint('dcp-driver: control server error: $e');
      });
      debugPrint(jsonEncode(<String, Object?>{
        'type': 'ready',
        'appId': _appId,
        'instanceId': _instanceId,
        'controlPort': _server!.port,
      }));
      // 6) external 等待外部 exit（有界）；selftest 自驱全部 op。
      if (_mode == 'selftest') {
        await _selfTest();
      } else {
        await _exitRequested.future.timeout(
          Duration(seconds: _externalTimeoutSeconds),
          onTimeout: () => throw StateError(
              'external exit not received within $_externalTimeoutSeconds s'),
        );
      }
      return <String, Object?>{'exited': true, 'instanceId': _instanceId};
    } finally {
      await _teardown(sub);
    }
  }

  // ---------------------------------------------------------------------------
  // 控制协议
  // ---------------------------------------------------------------------------

  Future<void> _handleControlRequest(HttpRequest request) async {
    final HttpResponse response = request.response;
    try {
      if (request.method != 'POST') {
        response.statusCode = HttpStatus.methodNotAllowed;
        await response.close();
        return;
      }
      final String body = await utf8.decoder.bind(request).join();
      Object? decoded;
      try {
        decoded = jsonDecode(body);
      } catch (_) {
        decoded = null;
      }
      final Object? id = decoded is Map ? decoded['id'] : null;
      if (id == null || id is! String && id is! int) {
        await _reply(response, <String, Object?>{
          'error': 'invalid_request',
        });
        return;
      }
      final Map frame = decoded as Map;
      final Object? op = frame['op'];
      final Object? argsRaw = frame['args'];
      if (op is! String || (argsRaw != null && argsRaw is! Map)) {
        await _reply(response, <String, Object?>{'id': id, 'error': 'invalid_request'});
        return;
      }
      final Map<String, Object?> args = (argsRaw as Map?)?.cast<String, Object?>() ??
          const <String, Object?>{};
      bool exitArmed = false;
      try {
        if (op == 'exit') exitArmed = true;
        final Map<String, Object?> result = await _dispatch(op, args);
        await _reply(response, <String, Object?>{'id': id, 'result': result});
      } catch (error) {
        debugPrint('dcp-driver: rejected control $op: $error');
        await _reply(response, <String, Object?>{
          'id': id,
          'error': _errorCode(error),
        });
      }
      // exit 的收尾在回包落盘后才触发，协调器先拿到同 id 回复。
      if (exitArmed && !_exitRequested.isCompleted) {
        _exitRequested.complete();
      }
    } catch (error) {
      debugPrint('dcp-driver: control transport failure: $error');
      try {
        await response.close();
      } catch (_) {}
    }
  }

  Future<void> _reply(HttpResponse response, Map<String, Object?> frame) async {
    response.headers.contentType = ContentType.json;
    response.add(utf8.encode(jsonEncode(frame)));
    await response.close();
  }

  Future<Map<String, Object?>> _dispatch(
      String op, Map<String, Object?> args) async {
    switch (op) {
      case 'setPage':
        return _setPage(args['pageId']);
      case 'snapshot':
        return _snapshot();
      case 'emit':
        return _emit(args['eventType']);
      case 'pause':
        if (_gate != null && !_gate!.isCompleted) {
          return <String, Object?>{'paused': true, 'alreadyPaused': true};
        }
        _gate = Completer<void>();
        return <String, Object?>{'paused': true};
      case 'resume':
        _gate?.complete();
        _gate = null;
        return <String, Object?>{'paused': false};
      case 'disconnect':
        return _disconnect();
      case 'restartHub':
        return _restartHub();
      case 'exit':
        // 收尾由 _handleControlRequest 在回包完成后触发。
        return <String, Object?>{'exiting': true};
      default:
        throw StateError('unsupported_op');
    }
  }

  String _errorCode(Object error) {
    if (error is StateError) return error.message;
    if (error is ArgumentError) return "${error.message ?? 'invalid_argument'}";
    if (error is PlatformException) return error.code;
    return 'internal_error';
  }

  /// setPage：对旧页面走两阶段关闭（closeBegin 隐藏 → closeAwait 排空），
  /// 再注册新声明；pageId 为 null 表示只关闭不开新页。
  Future<Map<String, Object?>> _setPage(Object? pageId) async {
    if (pageId != null &&
        (pageId is! String ||
            pageId.trim().isEmpty ||
            pageId.length > 128 ||
            pageId.contains(RegExp(r'[\x00-\x1f\x7f]')))) {
      throw ArgumentError('invalid_page_id');
    }
    await _closePage();
    final String? next = pageId as String?;
    if (next != null) {
      await _openPage(next);
    }
    return <String, Object?>{'pageId': next, 'revision': _revision};
  }

  Map<String, Object?> _snapshot() => <String, Object?>{
        'revision': _revision,
        'capabilities': _declarations(),
        'waitingHandlers': _waiting,
        'appId': _appId,
        'instanceId': _instanceId,
      };

  List<Map<String, Object?>> _declarations() => _page == null
      ? const <Map<String, Object?>>[]
      : <Map<String, Object?>>[
          <String, Object?>{
            'capId': _capId,
            'scope': 'page',
            'pageId': _page!.scope.pageId,
            'resources': <String>['GET /driver/page'],
            'commands': <String>['POST /driver/page'],
          }
        ];

  /// emit：携本次注册 eventToken 发射事件 —— 经页面能力的事件流上行，
  /// 桥接 pump 以当前 registrationId 作为 eventToken 转发（生产路径）。
  Future<Map<String, Object?>> _emit(Object? eventType) async {
    final _OpenPage? page = _page;
    if (page == null || !_page!.active) {
      throw StateError('no_active_page');
    }
    final String type = eventType is String && eventType.isNotEmpty
        ? eventType
        : 'driver_event';
    await _awaitGate();
    page.events.add(DebugEvent(
      type: type,
      sequence: 0,
      payload: <String, Object?>{'appId': _appId, 'pageId': page.scope.pageId},
    ));
    return <String, Object?>{'emitted': true, 'eventType': type};
  }

  /// disconnect：经公开 stopHub 断开并观察停止态通知。
  Future<Map<String, Object?>> _disconnect() async {
    final Map<String, Object?>? report = await _bridge.stopHub();
    final bool observed = await _waitPhase('stopped', const Duration(seconds: 5));
    // stopHub 已隐藏注册：驱动本地声明保留（重启语义），事件发射不再可用。
    _page?.active = false;
    _hubStarted = false;
    return <String, Object?>{
      'phase': 'stopped',
      'observed': observed,
      if (report != null) 'pendingCleanup': true,
    };
  }

  /// restartHub（R009-BF010 重连 op）：disconnect 之后的再次接入——同一
  /// bridge、同一本地声明（stopHub 保留），经生产 startHub 的 restoring
  /// 路径重发布注册。承载「App 同实例重连保留会话绑定并全量同步」的
  /// 设备腿主动重连路径；重连后 outbox 新代次信号跟随首个 snapshotResult
  ///（HubClient 既有语义）由协调器经真实 MCP 会话断言。
  Future<Map<String, Object?>> _restartHub() async {
    if (_hubStarted) {
      throw StateError('hub_running');
    }
    await _bridge.startHub(
      hubUrl: Uri.parse(_hubUrl),
      deviceId: _deviceId,
      deviceName: _deviceName,
      appId: _appId,
      appName: _appName,
    );
    await _waitConnected(Duration(seconds: _connectTimeoutSeconds));
    // 声明经 startHub restoring 重发布：页面恢复活跃（emit/关闭路径可用）。
    _page?.active = true;
    _hubStarted = true;
    final int generation = _states
        .lastWhere((s) => s['phase'] == 'connected' && s['generation'] != null,
            orElse: () => throw StateError('connected generation missing'))
        ['generation']! as int;
    return <String, Object?>{
      'phase': 'connected',
      'generation': generation,
      'instanceId': _instanceId,
    };
  }

  // ---------------------------------------------------------------------------
  // 页面生命周期（BF013 生产入口）
  // ---------------------------------------------------------------------------

  Future<void> _openPage(String pageId) async {
    final _OpenPage page = _OpenPage(pageId, this);
    await _bridge.registerHub(page.capability,
        scope: CapabilityScope.page(pageId: pageId));
    _page = page;
    _revision++;
  }

  Future<void> _closePage() async {
    final _OpenPage? page = _page;
    if (page == null) return;
    _page = null;
    try {
      if (page.active) {
        // 两阶段关闭：begin 后声明即隐藏，await 排空原 handler。
        final String closeId =
            await _bridge.closeBegin(_capId, scope: page.scope);
        await _bridge.closeAwait(closeId);
        _revision++;
      } else {
        // stopHub 已隐藏注册（disconnect 之后）：仅本地释放。
        await _bridge.unregister(_capId, scope: page.scope);
        _revision++;
      }
    } finally {
      page.active = false;
      await page.close();
    }
  }

  // ---------------------------------------------------------------------------
  // selftest：经自身 loopback HTTP 客户端自驱全部 op 并断言
  // ---------------------------------------------------------------------------

  Future<void> _selfTest() async {
    final HttpClient client = HttpClient();
    int seq = 0;
    Future<Map<String, Object?>> post(Map<String, Object?> frame) async {
      final int id = ++seq;
      final HttpClientRequest request = await client.postUrl(
          Uri.parse('http://127.0.0.1:${_server!.port}'));
      request.add(utf8.encode(jsonEncode(<String, Object?>{'id': id, ...frame})));
      final HttpClientResponse response = await request.close();
      final String body = await utf8.decoder.bind(response).join();
      return (jsonDecode(body) as Map).cast<String, Object?>();
    }

    void assertResult(Map<String, Object?> reply, Object id, String op) {
      if (reply['id'] != id) {
        throw StateError('selftest $op: id mismatch ${reply['id']} != $id');
      }
      final bool hasResult = reply.containsKey('result');
      final bool hasError = reply.containsKey('error');
      if (hasResult == hasError) {
        throw StateError('selftest $op: exactly one of result/error required');
      }
      if (hasError) {
        throw StateError('selftest $op failed: ${reply['error']}');
      }
    }

    try {
      // snapshot：初始页面声明出现，revision ≥ 1。
      final Map<String, Object?> first = await post(
          <String, Object?>{'op': 'snapshot', 'args': const <String, Object?>{}});
      assertResult(first, 1, 'snapshot');
      final Map<String, Object?> firstResult =
          (first['result'] as Map).cast<String, Object?>();
      final int revisionBefore = firstResult['revision']! as int;
      if (revisionBefore < 1 ||
          (firstResult['capabilities'] as List).isEmpty) {
        throw StateError('selftest snapshot: initial declaration missing');
      }

      // setPage：声明前进（关闭旧页 + 注册新页 → revision +2）。
      final Map<String, Object?> page2 = await post(<String, Object?>{
        'op': 'setPage',
        'args': <String, Object?>{'pageId': 'driver-page-2'},
      });
      assertResult(page2, 2, 'setPage');
      final Map<String, Object?> second = await post(
          <String, Object?>{'op': 'snapshot', 'args': const <String, Object?>{}});
      assertResult(second, 3, 'snapshot');
      final Map<String, Object?> secondResult =
          (second['result'] as Map).cast<String, Object?>();
      final int revisionAfter = secondResult['revision']! as int;
      final bool newPageVisible = (secondResult['capabilities'] as List)
          .cast<Map>()
          .any((m) => m['pageId'] == 'driver-page-2');
      if (!newPageVisible || revisionAfter <= revisionBefore) {
        throw StateError(
            'selftest: setPage did not advance declarations/revision');
      }

      // emit（携本次注册 token 经生产事件路径上行）。
      final Map<String, Object?> emit = await post(<String, Object?>{
        'op': 'emit',
        'args': const <String, Object?>{},
      });
      assertResult(emit, 4, 'emit');

      // pause / resume 故障注入。
      final Map<String, Object?> pause = await post(
          <String, Object?>{'op': 'pause', 'args': const <String, Object?>{}});
      assertResult(pause, 5, 'pause');
      final Map<String, Object?> resume = await post(
          <String, Object?>{'op': 'resume', 'args': const <String, Object?>{}});
      assertResult(resume, 6, 'resume');

      // 未知 op 必须回 error（同 id）。
      final Map<String, Object?> bogus = await post(
          <String, Object?>{'op': 'nope', 'args': const <String, Object?>{}});
      if (bogus['id'] != 7 || !bogus.containsKey('error')) {
        throw StateError('selftest: unknown op must reply same-id error');
      }

      // disconnect：stopHub 后观察 hubStateChanged 停止态。
      final Map<String, Object?> disconnect = await post(<String, Object?>{
        'op': 'disconnect',
        'args': const <String, Object?>{},
      });
      assertResult(disconnect, 8, 'disconnect');
      if ((disconnect['result'] as Map)['observed'] != true) {
        throw StateError('selftest: stopped notification not observed');
      }

      // 断开后 snapshot 仍可用（驱动本地声明）。
      final Map<String, Object?> after = await post(
          <String, Object?>{'op': 'snapshot', 'args': const <String, Object?>{}});
      assertResult(after, 9, 'snapshot');

      // restartHub：disconnect 后再次接入（R009-BF010 重连 op）——同一
      // bridge、同一本地声明经 startHub 的 restoring 路径重发布，重新
      // connected 且取得新 generation，页面声明恢复可观察。
      final Map<String, Object?> restart = await post(
          <String, Object?>{'op': 'restartHub', 'args': const <String, Object?>{}});
      assertResult(restart, 10, 'restartHub');
      final Map<String, Object?> restartResult =
          (restart['result'] as Map).cast<String, Object?>();
      if (restartResult['phase'] != 'connected' ||
          restartResult['generation'] is! int ||
          restartResult['generation']! as int <= 0) {
        throw StateError(
            'selftest restartHub: not reconnected: $restartResult');
      }
      final Map<String, Object?> revived = await post(
          <String, Object?>{'op': 'snapshot', 'args': const <String, Object?>{}});
      assertResult(revived, 11, 'snapshot');
      if ((revived['result'] as Map)['capabilities'] == null ||
          ((revived['result'] as Map)['capabilities'] as List).isEmpty) {
        throw StateError('selftest: page declaration missing after restartHub');
      }

      // exit → 有序清理后测试成功结束。
      final Map<String, Object?> exit = await post(
          <String, Object?>{'op': 'exit', 'args': const <String, Object?>{}});
      assertResult(exit, 12, 'exit');
    } finally {
      client.close(force: true);
    }
  }

  // ---------------------------------------------------------------------------
  // 收尾：关闭页面 → 排空 stopHub → 停控制服务器 → dispose
  // ---------------------------------------------------------------------------

  Future<void> _teardown(StreamSubscription<void> sub) async {
    try {
      await _closePage();
    } catch (error) {
      debugPrint('dcp-driver: page close during teardown failed: $error');
    }
    try {
      // 排空 stopHub：pendingCleanup 时重试，直至确认清理完成（有界）。
      final Deadline deadline =
          Deadline(Duration(seconds: _connectTimeoutSeconds));
      while (await _bridge.stopHub() != null) {
        if (deadline.expired) {
          throw StateError('stopHub cleanup did not drain in time');
        }
        await Future<void>.delayed(const Duration(milliseconds: 200));
      }
    } catch (error) {
      debugPrint('dcp-driver: stopHub during teardown failed: $error');
    }
    try {
      await _server?.close(force: true);
    } catch (error) {
      debugPrint('dcp-driver: control server close failed: $error');
    }
    await sub.cancel();
    try {
      await _bridge.dispose();
    } catch (error) {
      debugPrint('dcp-driver: bridge dispose failed: $error');
    }
    debugPrint('dcp-driver: teardown complete');
  }

  // ---------------------------------------------------------------------------
  // 工具
  // ---------------------------------------------------------------------------

  Future<void> _waitConnected(Duration timeout) async {
    bool isReady(Map<String, Object?> s) =>
        s['phase'] == 'connected' && s['generation'] != null;
    if (_states.any(isReady)) return;
    final Deadline deadline = Deadline(timeout);
    while (!deadline.expired) {
      await Future<void>.delayed(const Duration(milliseconds: 50));
      if (_states.any(isReady)) return;
    }
    throw StateError(
        'native hub handshake not connected within ${timeout.inSeconds}s '
        '(last=${_states.isEmpty ? "none" : _states.last})');
  }

  Future<bool> _waitPhase(String phase, Duration timeout) async {
    bool seen() => _states.any((s) => s['phase'] == phase);
    if (seen()) return true;
    final Deadline deadline = Deadline(timeout);
    while (!deadline.expired) {
      await Future<void>.delayed(const Duration(milliseconds: 25));
      if (seen()) return true;
    }
    return false;
  }

  /// 连接失败后的 native 终态探针：terminal=true 表示 native 已进入 Dart
  /// 支持集之外的终态（INCOMPATIBLE/EXHAUSTED——hubState() 的 error 面即
  /// 合同预留的可观察形态）；false 表示仍在可重试态（一般超时）。
  Future<Map<String, Object?>> _probeNativeTerminal() async {
    try {
      final Map<String, Object?> state = await _bridge.hubState();
      return <String, Object?>{'terminal': false, 'phase': state['phase']};
    } on StateError catch (error) {
      return <String, Object?>{'terminal': true, 'reason': error.message};
    } on PlatformException catch (error) {
      return <String, Object?>{
        'terminal': false,
        'phase': 'probe_error_${error.code}',
      };
    }
  }

  /// 挂起门：pause 期间挂起对原生调用的处理与事件转发。
  Future<void> _awaitGate() async {
    final Completer<void>? gate = _gate;
    if (gate == null) return;
    _waiting++;
    try {
      await gate.future.timeout(
        Duration(seconds: _externalTimeoutSeconds),
        onTimeout: () =>
            throw StateError('paused longer than $_externalTimeoutSeconds s'),
      );
    } finally {
      _waiting--;
    }
  }
}

class _OpenPage {
  _OpenPage(this.pageId, _DriverHost host)
      : scope = CapabilityScope.page(pageId: pageId),
        events = StreamController<DebugEvent>() {
    capability = BridgeCapability(_DriverPageCapability(this, host));
  }

  final String pageId;
  final CapabilityScope scope;
  final StreamController<DebugEvent> events;
  bool active = true;
  late final BridgeCapability capability;

  Future<void> close() async {
    await events.close();
  }
}

class _DriverPageCapability implements Capability {
  _DriverPageCapability(this._page, this._host);

  final _OpenPage _page;
  final _DriverHost _host;

  @override
  String get id => _capId;

  @override
  List<Resource> get resources => <Resource>[
        Resource(
          method: 'GET',
          path: const <String>['driver', 'page'],
          handler: _handle,
        ),
      ];

  @override
  List<Command> get commands => <Command>[
        Command(
          method: 'POST',
          path: const <String>['driver', 'page'],
          handler: _handle,
        ),
      ];

  /// 原生反向调用处理：pause 期间挂起（故障注入），返回页面状态。
  Future<Map<String, Object?>> _handle(RouteContext ctx) async {
    await _host._awaitGate();
    return state();
  }

  @override
  Map<String, Object?> state() => <String, Object?>{
        'appId': _appId,
        'pageId': _page.pageId,
        'waitingHandlers': _host._waiting,
        'paused': _host._gate != null,
      };

  @override
  Stream<DebugEvent> get events => _page.events.stream;
}

String _newInstanceId() => List.generate(16, (_) => Random.secure().nextInt(256))
    .map((b) => b.toRadixString(16).padLeft(2, '0'))
    .join();

class Deadline {
  Deadline(Duration fromNow) : _at = DateTime.now().add(fromNow);
  final DateTime _at;
  bool get expired => DateTime.now().isAfter(_at);
}
