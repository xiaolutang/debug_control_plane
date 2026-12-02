import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:debug_control_plane/debug_control_plane.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart' show MethodChannel, PlatformException;
import 'package:flutter/widgets.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';

// R008-BF025 跨 MethodChannel 注册/注销竞态（真实 Android 宿主，BF027
// helper 临时 example 工作区执行；本地 Dart core + 本地 Kotlin composite
// 由 helper 的 pubspec_overrides 与 settings.gradle.kts includeBuild 提供）。
//
// 与 BF024 driver 模式的区别：本文件是被 `fvm flutter test
// integration_test/hub_channel_test.dart -d <serial>` 驱动的自包含用例，
// 不依赖外部协调器与中心 hub —— startHub 的连接建立归原生且不等待连接
// 成功（架构语义），url 选择属实现细节，验收以场景断言为准。
//
// 场景映射（合同 Verification Baseline）：
//   组 1（hub 模式，BF013 公开入口 + 真实通道时序）：
//     - 先注册后启动（场景 9 前半）
//     - 提交后/响应前并发查询与生效门槛、commit 为唯一生效点（场景 3
//       前半；native registryRevision 快照的跨端验证归 BF016，Dart 侧以
//       eventBinding/emit 生效门槛 + hubState 可用性为提交点观察）
//     - 丢响应后幂等恢复 resolveRegistration → committed（场景 3 中段）
//     - 迟到 register 撞 tombstone 被拒、同 key 新注册成功 = 无孤儿
//       native 注册（场景 3 后半，raw 协议常量为 BF013 公开导出）
//     - 同 key 重注册旧 eventToken 被拒、新 token 可投递（场景 8）
//     - closing 期间 emit 被拒 = 通道取消不提前释放（场景 4 部分）
//     - 旧 epoch / 旧 operationId 迟到消息被拒（场景 9 后半）
//   组 2（legacy HTTP 模式，真实 HTTP 请求驱动 reverse invoke）：
//     - 真实调用链穿透 MethodChannel：HTTP → plane.dispatch →
//       capability.invoke 反向到达 Dart handler（场景 4 前半的真实触发）
//     - unregister 两阶段清理 + 注销后调用 410/404（场景 4 后半）
//     - dispose 清理
//
// handler 内 closeAwait 自注销（scope_close_reentrant）与 engine detach
// 的物理 detach 清理在路径 B（TwoEngineLifecycleTest instrumentation）
// 以真实双 engine 覆盖 —— 无中心 hub 时 hub 注册的 reverse invoke 缺少
// dispatch 源（hub 侧外部验证归 BF016），core 层同屏障语义由路径 B 触发。
//
// 组 3（R009-BF009 'only native commit emits revision'，提交边界信号面）：
// 与组 1 的差异化（evidence 记录的裁决映射）——组 1 是 register-before-start
// 的竞态/交错叙事；组 3 是 start-before-register 的信号发射叙事：对每类
// 变更（abort / native commit / 页面关闭 / 过期调用）锚定「哪个观察面推进、
// 哪个观察面恒静默」，错误码逐字锚定（registration_aborted /
// invalid_request / stale_operation / registration_closed）。
//   - prepare/abort 不产生信号：tombstone 只以拒绝形态可观察（迟到同 id
//     register 被拒 + 绑定身份不开放），key 不被占用；
//   - snapshot/commit barrier：不 await 的 registerHub 在提交前窗口内
//     eventBinding 不可用，真实通道交错（hubState 往返）不改判；commit
//     确认后绑定身份开放、resolveRegistration=committed、新 token 可投递；
//   - 页面关闭亦是一次真实提交：closeBegin/closeAwait 后绑定身份关闭、
//     旧 registrationId 进入终态 registration_closed、同 key 新 id 可再提交；
//   - 过期调用可观察：旧 epoch register 被 plugin epoch 门拒
//     （invalid_request），stopHub 后旧 operationId 查询被拒
//     （stale_operation）。

const String _hubUrl = String.fromEnvironment('HUB_URL',
    defaultValue: 'ws://127.0.0.1:9/app');
const String _appId =
    String.fromEnvironment('DRIVER_APP_ID', defaultValue: 'flutter.channel-test');
const String _appName = String.fromEnvironment('DRIVER_APP_NAME',
    defaultValue: 'R008 channel test');
const String _deviceId =
    String.fromEnvironment('DRIVER_DEVICE_ID', defaultValue: 'r008-channel');
const String _deviceName = String.fromEnvironment('DRIVER_DEVICE_NAME',
    defaultValue: 'R008 channel host');
const int _stepTimeoutSeconds =
    int.fromEnvironment('CHANNEL_STEP_TIMEOUT_SECONDS', defaultValue: 30);

const String _capId = 'channel.page.cap';
const String _signalCapId = 'channel.signal.cap';

void main() {
  final IntegrationTestWidgetsFlutterBinding binding =
      IntegrationTestWidgetsFlutterBinding.ensureInitialized();
  binding.framePolicy = LiveTestWidgetsFlutterBindingFramePolicy.fullyLive;

  testWidgets('hub registrations race: prepare/commit, tombstone, token epoch',
      timeout: const Timeout(Duration(minutes: 10)), (tester) async {
    await tester.pumpWidget(const SizedBox.shrink());
    await tester
        .runAsync(() => _hubModeScenarios());
  });

  testWidgets('legacy plane self-close over real HTTP reverse invoke',
      timeout: const Timeout(Duration(minutes: 10)), (tester) async {
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.runAsync(() => _legacyModeScenarios());
  });

  testWidgets('only native commit emits revision',
      timeout: const Timeout(Duration(minutes: 10)), (tester) async {
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.runAsync(() => _commitSignalScenarios());
  });
}

// ---------------------------------------------------------------------------
// 组 1：hub 模式
// ---------------------------------------------------------------------------

Future<void> _hubModeScenarios() async {
  final NativeControlPlaneBridge bridge = NativeControlPlaneBridge();
  bridge.attach();
  final StreamSubscription<void> sub =
      bridge.hubStates.listen((_) {}); // 保持广播流活跃
  const MethodChannel raw = MethodChannel(kMethodChannel);
  try {
    // ---- 1) 先注册后启动 + 提交后/响应前并发 ------------------------------

    final CapabilityScope scope =
        CapabilityScope.page(pageId: 'channel-page-1', pageName: 'Channel page 1');
    final _PageCapability cap1 = _PageCapability('channel-page-1');

    // registerHub 不 await：进入 engine.describe → capability.register 的
    // 真实通道窗口（提交后、响应前）。
    final Future<void> registering =
        bridge.registerHub(BridgeCapability(cap1), scope: scope);

    // 提交窗口内（describe 在途，同步紧随调用让出点）：绑定身份不可用，
    // 提交点尚未到达。
    expect(() => bridge.eventBinding(_capId, scope: scope), throwsStateError);

    // 未 await 的注册与并发状态查询真实交错：hubState 不受注册影响。
    final Map<String, Object?> concurrentState = await bridge.hubState();
    expect(concurrentState['phase'], anyOf('stopped', 'connecting'));

    // hubState 的往返即真实通道交错窗口；注册完成（commit 确认）后绑定
    // 身份开放 —— commit 是唯一生效点。
    await registering;
    // 注册完成（commit 已确认）：绑定身份可用，提交点语义闭合。
    final CapabilityEventBinding binding1 =
        bridge.eventBinding(_capId, scope: scope);
    expect(binding1.registrationId.length, 32);
    expect(binding1.engineEpoch, greaterThan(0));

    // ---- 2) startHub（先注册后启动的“启动”半段）----------------------------

    final int epoch = await bridge.startHub(
      hubUrl: Uri.parse(_hubUrl),
      deviceId: _deviceId,
      deviceName: _deviceName,
      appId: _appId,
      appName: _appName,
    );
    expect(epoch, binding1.engineEpoch);
    final Map<String, Object?>? started = bridge.lastHubState;
    expect(started?['operationId'], isA<String>());

    // 注册声明在启动前已提交：事件携 token 投递成功（新 token 可投递的
    // 基线，与下方重注册对照）。
    await bridge.emitEvent(
      _capId,
      DebugEvent(
        type: 'channel_event',
        sequence: 0,
        payload: const <String, Object?>{'phase': 'started'},
      ),
      scope: scope,
      registrationId: binding1.registrationId,
      engineEpoch: binding1.engineEpoch,
    );

    // ---- 3) 丢响应后幂等恢复：resolveRegistration → committed -------------

    final String outcome1 =
        await bridge.resolveRegistration(binding1.registrationId);
    expect(outcome1, kRegistrationCommitted);
    // 幂等：同一 registrationId 重查返回相同终态。
    expect(await bridge.resolveRegistration(binding1.registrationId),
        kRegistrationCommitted);

    // ---- 4) 迟到 register 撞 tombstone（raw 协议编排）---------------------

    const String tombstoneId = 'deadbeefdeadbeefdeadbeefdeadbeef';
    final Object? aborted = await raw.invokeMethod<dynamic>(
        kMethodCapabilityResolveOrAbort, <String, Object?>{
      kRegistrationId: tombstoneId,
      kEngineEpoch: epoch,
    });
    expect((aborted as Map)['status'], kRegistrationAborted);

    // 迟到的 register（同 id）必须被 tombstone 拒绝。
    await expectLater(
      raw.invokeMethod<dynamic>(kMethodCapabilityRegister,
          <String, Object?>{
            ..._declFor('tombstone-probe'),
            kEngineEpoch: epoch,
            kRegistrationId: tombstoneId,
            kEventToken: tombstoneId,
          }),
      throwsA(_platformExceptionWithCode('registration_aborted')),
    );

    // 无孤儿 native 注册：tombstone 不占 key，同 key 以新 registrationId
    // 提交成功，且随后可经两阶段关闭正常注销。
    const String freshId = 'cafebabecafebabecafebabecafebabe';
    final Object? fresh = await raw.invokeMethod<dynamic>(
        kMethodCapabilityRegister,
        <String, Object?>{
          ..._declFor('tombstone-probe'),
          kEngineEpoch: epoch,
          kRegistrationId: freshId,
          kEventToken: freshId,
        });
    expect((fresh as Map)['status'], kRegistrationCommitted);
    final Object? freshClose = await raw.invokeMethod<dynamic>(
        kMethodCapabilityCloseBegin, <String, Object?>{
      'capId': 'tombstone-probe',
      'scope': 'page',
      'pageId': 'tombstone-probe',
      kRegistrationId: freshId,
      kEngineEpoch: epoch,
    });
    await raw.invokeMethod<dynamic>(kMethodCapabilityCloseAwait,
        <String, Object?>{
          kCloseId: (freshClose as Map)[kCloseId],
          kEngineEpoch: epoch,
        });

    // ---- 5) 同 key 重注册的 token 隔离 ------------------------------------

    // 两阶段关闭：begin 后声明隐藏。
    final String closeId = await bridge.closeBegin(_capId, scope: scope);
    // closing 期间：通道侧取消/查询不能提前释放 —— 生效门槛（closing）
    // 拒绝发射（Dart 侧 gate，与 native 屏障同语义）。
    await expectLater(
      bridge.emitEvent(
        _capId,
        DebugEvent(type: 'late', sequence: 0, payload: const {}),
        scope: scope,
        registrationId: binding1.registrationId,
        engineEpoch: binding1.engineEpoch,
      ),
      throwsStateError,
    );
    await bridge.closeAwait(closeId);

    // 同 key 重注册：新 registrationId / 新 eventToken。
    final _PageCapability cap2 = _PageCapability('channel-page-1');
    await bridge.registerHub(BridgeCapability(cap2), scope: scope);
    final CapabilityEventBinding binding2 =
        bridge.eventBinding(_capId, scope: scope);
    expect(binding2.registrationId, isNot(binding1.registrationId));

    // 旧 token 被拒（迟到旧事件不可投递到新注册）——raw 直达 native
    // 注册表锁内核对 scoped key + epoch + 当前注册 token 的原子匹配。
    await expectLater(
      raw.invokeMethod<dynamic>(kMethodEventsEmit, <String, Object?>{
        'capId': _capId,
        'event': const <String, Object?>{'type': 'stale_token'},
        'scope': 'page',
        'pageId': 'channel-page-1',
        kRegistrationId: binding1.registrationId,
        kEventToken: binding1.registrationId,
        kEngineEpoch: binding2.engineEpoch,
      }),
      throwsA(_platformExceptionWithCode()),
    );
    // 新 token 正常投递。
    await bridge.emitEvent(
      _capId,
      DebugEvent(
        type: 'channel_event',
        sequence: 1,
        payload: const <String, Object?>{'phase': 'rekeyed'},
      ),
      scope: scope,
      registrationId: binding2.registrationId,
      engineEpoch: binding2.engineEpoch,
    );

    // ---- 6) 旧 epoch / 旧 operationId 迟到消息被拒 -------------------------

    final String? oldOperationId = bridge.lastHubState?['operationId']
        is String
        ? bridge.lastHubState!['operationId'] as String
        : null;
    expect(oldOperationId, isNotNull);

    // 旧（不存在）epoch 的 register 被拒。
    await expectLater(
      raw.invokeMethod<dynamic>(kMethodCapabilityRegister,
          <String, Object?>{
            ..._declFor('epoch-probe'),
            kEngineEpoch: epoch + 1000000,
            kRegistrationId: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
            kEventToken: 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
          }),
      throwsA(_platformExceptionWithCode()),
    );
    // 旧 epoch 的 emit 被拒。
    await expectLater(
      raw.invokeMethod<dynamic>(kMethodEventsEmit, <String, Object?>{
        'capId': _capId,
        'event': const <String, Object?>{'type': 'stale_epoch'},
        'scope': 'page',
        'pageId': 'channel-page-1',
        kRegistrationId: binding2.registrationId,
        kEventToken: binding2.registrationId,
        kEngineEpoch: epoch + 1000000,
      }),
      throwsA(_platformExceptionWithCode()),
    );

    // stopHub 使当前 operationId 失效；旧 operationId 的迟到查询被拒。
    final Map<String, Object?>? stopReport = await bridge.stopHub();
    // 无未确认调用：清理确认完成（report 为 null）。
    expect(stopReport, isNull);
    await expectLater(
      raw.invokeMethod<dynamic>(kMethodPlaneHubState, <String, Object?>{
        kOperationId: oldOperationId,
      }),
      throwsA(_platformExceptionWithCode('stale_operation')),
    );

    // ---- 7) 收尾：stopHub 已隐藏注册（registrationId 已回收），经
    // unregister 的本地释放分支清空后 dispose。 ------------------------------

    await bridge.unregister(_capId, scope: scope);
  } finally {
    try {
      // 排空 stopHub（若有挂起清理则有界重试）。
      final Deadline deadline = Deadline(Duration(seconds: _stepTimeoutSeconds));
      while (await bridge.stopHub() != null) {
        if (deadline.expired) {
          throw StateError('stopHub cleanup did not drain in time');
        }
        await Future<void>.delayed(const Duration(milliseconds: 200));
      }
    } catch (error) {
      debugPrint('dcp-channel: stopHub drain failed: $error');
    }
    await sub.cancel();
    try {
      await bridge.dispose();
    } catch (error) {
      debugPrint('dcp-channel: dispose failed: $error');
    }
  }
}

// ---------------------------------------------------------------------------
// 组 3：提交边界信号面（R009-BF009，DEC-R009-05）
// ---------------------------------------------------------------------------

Future<void> _commitSignalScenarios() async {
  final NativeControlPlaneBridge bridge = NativeControlPlaneBridge();
  bridge.attach();
  final StreamSubscription<void> sub =
      bridge.hubStates.listen((_) {}); // 保持广播流活跃
  const MethodChannel raw = MethodChannel(kMethodChannel);
  final CapabilityScope scope =
      CapabilityScope.page(pageId: 'commit-signal-page-1');
  try {
    // ---- 1) start 在前：engine epoch 先于任何注册存在（与组 1 的
    // register-before-start 互补的启动序）。占位 URL 下连接在原生侧异步
    // 进行、不被依赖；epoch 是 attach 事实不是连接事实。

    final int epoch = await bridge.startHub(
      hubUrl: Uri.parse(_hubUrl),
      deviceId: _deviceId,
      deviceName: _deviceName,
      appId: _appId,
      appName: _appName,
    );
    expect(epoch, greaterThan(0));
    final String operationId = bridge.lastHubState?['operationId'] as String;
    expect(operationId, isNotEmpty);

    // ---- 2) prepare/abort 不产生信号 --------------------------------------
    // tombstone 只以拒绝形态可观察：绑定身份不开放、迟到同 id register 被
    // 拒（错误码逐字）；key 不被 tombstone 占用的正面证明（同 capId 以新
    // id 再提交成功）由组 1 的 fresh-id 再提交承载。

    const String abortedId = '0ff10ff10ff10ff10ff10ff10ff10ff1';
    final Object? aborted = await raw.invokeMethod<dynamic>(
        kMethodCapabilityResolveOrAbort, <String, Object?>{
      kRegistrationId: abortedId,
      kEngineEpoch: epoch,
    });
    expect((aborted as Map)['status'], kRegistrationAborted);

    // abort 不产生任何生效点：绑定身份依旧不可用（无信号泄漏）。
    expect(() => bridge.eventBinding(_signalCapId, scope: scope),
        throwsStateError);

    // 迟到的同 id register 撞 tombstone：拒绝即 abort 的唯一可观察面。
    await expectLater(
      raw.invokeMethod<dynamic>(kMethodCapabilityRegister,
          <String, Object?>{
            ..._declFor('signal-probe'),
            kEngineEpoch: epoch,
            kRegistrationId: abortedId,
            kEventToken: abortedId,
          }),
      throwsA(_platformExceptionWithCode('registration_aborted')),
    );

    // ---- 3) snapshot/commit barrier：commit 是唯一生效点 -------------------

    final _PageCapability cap =
        _PageCapability('commit-signal-page-1', capId: _signalCapId);
    // registerHub 不 await：进入 engine.describe → capability.register 的
    // 真实通道窗口（提交后、响应前）。
    final Future<void> registering =
        bridge.registerHub(BridgeCapability(cap), scope: scope);

    // 提交前窗口（同步紧随调用，让出点之前）：绑定身份不可用 —— 半提交
    // 状态不可见。
    expect(() => bridge.eventBinding(_signalCapId, scope: scope),
        throwsStateError);

    // 并发状态查询真实交错（hubState 的通道往返即交错窗口）：注册不改变
    // hub 连接相位（占位 URL 无真实中心，相位只可能在 stopped/connecting/
    // retrying 前连接集合内）——commit 之外的「信号」不存在。
    for (int i = 0; i < 3; i++) {
      final Map<String, Object?> concurrent = await bridge.hubState();
      expect(concurrent['phase'], anyOf('stopped', 'connecting', 'retrying'));
    }

    // commit 确认后：绑定身份开放、终态 committed、新 token 可投递 ——
    // 这三面共同构成「native commit 发射了 revision」的 Dart 侧观察。
    await registering;
    final CapabilityEventBinding binding =
        bridge.eventBinding(_signalCapId, scope: scope);
    expect(binding.registrationId.length, 32);
    expect(binding.engineEpoch, epoch);
    expect(
        await bridge.resolveRegistration(binding.registrationId),
        kRegistrationCommitted);
    await bridge.emitEvent(
      _signalCapId,
      DebugEvent(
        type: 'signal_committed',
        sequence: 0,
        payload: const <String, Object?>{'page': 'commit-signal-page-1'},
      ),
      scope: scope,
      registrationId: binding.registrationId,
      engineEpoch: binding.engineEpoch,
    );

    // ---- 4) 页面关闭亦是一次真实提交、可观察 -------------------------------

    final String closedId = binding.registrationId;
    final String closeId = await bridge.closeBegin(_signalCapId, scope: scope);
    await bridge.closeAwait(closeId);

    // 关闭后的观察面：绑定身份关闭（无残留生效点）。
    expect(() => bridge.eventBinding(_signalCapId, scope: scope),
        throwsStateError);
    // 关闭进入终态：旧 registrationId 的 resolve 是 registration_closed
    // （而非可再投递的 committed/aborted）—— 关闭可观察、不可逆。
    await expectLater(
      raw.invokeMethod<dynamic>(kMethodCapabilityResolveOrAbort,
          <String, Object?>{
        kRegistrationId: closedId,
        kEngineEpoch: epoch,
      }),
      throwsA(_platformExceptionWithCode('registration_closed')),
    );

    // 关闭释放了 key：同 key 以新 registrationId 再提交成功（无孤儿）。
    final _PageCapability capAgain =
        _PageCapability('commit-signal-page-1', capId: _signalCapId);
    await bridge.registerHub(BridgeCapability(capAgain), scope: scope);
    final CapabilityEventBinding binding2 =
        bridge.eventBinding(_signalCapId, scope: scope);
    expect(binding2.registrationId, isNot(closedId));
    expect(
        await bridge.resolveRegistration(binding2.registrationId),
        kRegistrationCommitted);

    // ---- 5) 过期调用可观察（错误码逐字锚定） -------------------------------

    // 旧（不存在）epoch 的 register：plugin epoch 门拒 invalid_request。
    await expectLater(
      raw.invokeMethod<dynamic>(kMethodCapabilityRegister,
          <String, Object?>{
            ..._declFor('signal-epoch-probe'),
            kEngineEpoch: epoch + 1000000,
            kRegistrationId: 'dddddddddddddddddddddddddddddddd',
            kEventToken: 'dddddddddddddddddddddddddddddddd',
          }),
      throwsA(_platformExceptionWithCode('invalid_request')),
    );
    // 旧 epoch 的 emit 同门拒绝。
    await expectLater(
      raw.invokeMethod<dynamic>(kMethodEventsEmit, <String, Object?>{
        'capId': _signalCapId,
        'event': const <String, Object?>{'type': 'stale_epoch'},
        'scope': 'page',
        'pageId': 'commit-signal-page-1',
        kRegistrationId: binding2.registrationId,
        kEventToken: binding2.registrationId,
        kEngineEpoch: epoch + 1000000,
      }),
      throwsA(_platformExceptionWithCode('invalid_request')),
    );

    // stopHub 使当前 operationId 失效：旧 operationId 的迟到查询被拒。
    final Map<String, Object?>? stopReport = await bridge.stopHub();
    expect(stopReport, isNull);
    await expectLater(
      raw.invokeMethod<dynamic>(kMethodPlaneHubState, <String, Object?>{
        kOperationId: operationId,
      }),
      throwsA(_platformExceptionWithCode('stale_operation')),
    );

    // ---- 6) 收尾：stopHub 已隐藏注册，经 unregister 的本地释放分支清空。

    await bridge.unregister(_signalCapId, scope: scope);
  } finally {
    try {
      final Deadline deadline = Deadline(Duration(seconds: _stepTimeoutSeconds));
      while (await bridge.stopHub() != null) {
        if (deadline.expired) {
          throw StateError('stopHub cleanup did not drain in time');
        }
        await Future<void>.delayed(const Duration(milliseconds: 200));
      }
    } catch (error) {
      debugPrint('dcp-channel: signal stopHub drain failed: $error');
    }
    await sub.cancel();
    try {
      await bridge.dispose();
    } catch (error) {
      debugPrint('dcp-channel: signal dispose failed: $error');
    }
  }
}

// ---------------------------------------------------------------------------
// 组 2：legacy HTTP 模式（真实请求驱动 reverse invoke）
// ---------------------------------------------------------------------------

Future<void> _legacyModeScenarios() async {
  final NativeControlPlaneBridge bridge = NativeControlPlaneBridge();
  bridge.attach();
  try {
    // 1) legacy plane：native HTTP 监听（真实 dispatch 源）。
    final Uri? uri = await bridge.start(
      address: '127.0.0.1',
      port: 0,
      appMeta: () => const <String, Object?>{
        'app': _appId,
        'deviceId': _deviceId,
        'deviceName': _deviceName,
        'platform': 'android',
      },
    );
    expect(uri, isNotNull);
    expect(uri!.port, greaterThan(0));

    // 2) page 能力注册（handler 留在 Dart，经真实通道反向调用）。
    const CapabilityScope scope = CapabilityScope.app();
    final _PageCapability cap = _PageCapability('legacy-page');
    await bridge.register(BridgeCapability(cap), scope: scope);
    expect(bridge.registeredIds, contains(_capId));

    final HttpClient client = HttpClient();
    try {
      // 3) 真实调用链：HTTP → native dispatch → capability.invoke 反向 →
      //    Dart handler → capability.invoke.result 回填 → HTTP 200。
      final Map<String, Object?> invoked =
          await _postJson(client, uri, const <String>['pages', 'legacy-page'],
              const <String, Object?>{'op': 'invoke'});
      expect(invoked['handled'], isTrue);
      expect(invoked['pageId'], 'legacy-page');
      expect(cap.invocations, 1);

      // 4) 并发回调与事件（legacy 事件流上行经 events.emit）。
      cap.emit('legacy_event', const <String, Object?>{'n': 1});
      await Future<void>.delayed(const Duration(milliseconds: 100));

      // 5) 两阶段清理：unregister 后调用返回 410 page_capability_gone（或
      //    404 not_registered —— 注册表已移除，路由不再命中）。
      await bridge.unregister(_capId, scope: scope);
      expect(bridge.registeredIds, isNot(contains(_capId)));
      final HttpClientResponse gone = await _post(
          client, uri, const <String>['pages', 'legacy-page'],
          const <String, Object?>{'op': 'gone'});
      expect(gone.statusCode, anyOf(404, 410));
      final String goneBody = await utf8.decoder.bind(gone).join();
      expect(goneBody, anyOf(contains('not_registered'),
          contains('page_capability_gone'), contains('not_found')));
    } finally {
      client.close(force: true);
    }

    // 6) 停止并释放（dispose 前必须清空注册）。
    await bridge.stop();
  } finally {
    try {
      await bridge.dispose();
    } catch (error) {
      debugPrint('dcp-channel: legacy dispose failed: $error');
    }
  }
}

// ---------------------------------------------------------------------------
// 测试能力与工具
// ---------------------------------------------------------------------------

Map<String, Object?> _declFor(String capId) => <String, Object?>{
      'capId': capId,
      'scope': 'page',
      'pageId': capId,
      'resources': <Map<String, Object?>>[
        <String, Object?>{
          'method': 'GET',
          'path': <String>['pages', capId],
        },
      ],
      'commands': <Map<String, Object?>>[
        <String, Object?>{
          'method': 'POST',
          'path': <String>['pages', capId],
        },
      ],
    };

Matcher _platformExceptionWithCode([String? code]) => isA<PlatformException>()
    .having((PlatformException e) => e.code, 'code', code ?? isNotEmpty);

Future<HttpClientResponse> _post(HttpClient client, Uri base, List<String> path,
    Map<String, Object?> body) async {
  final HttpClientRequest request =
      await client.postUrl(base.replace(pathSegments: path));
  request.headers.contentType = ContentType.json;
  // NanoHTTPD 直读固定长 body（无 chunked 解码）：显式 contentLength 让
  // Dart HttpClient 以 identity + Content-Length 发送。
  final List<int> data = utf8.encode(jsonEncode(body));
  request.contentLength = data.length;
  request.add(data);
  return request.close();
}

Future<Map<String, Object?>> _postJson(HttpClient client, Uri base,
    List<String> path, Map<String, Object?> body) async {
  final HttpClientResponse response = await _post(client, base, path, body);
  expect(response.statusCode, 200);
  final String raw = await utf8.decoder.bind(response).join();
  return (jsonDecode(raw) as Map).cast<String, Object?>();
}

/// 页面能力测试替身：handler 留在 Dart 侧（闭包不过通道），事件流单订阅
/// （D2：每次注册用新实例，注册前的帧由单订阅 controller 缓冲）。
/// [capId] 缺省为组 1/2 的 [_capId]；组 3 以独立 cap id 实例化（同形态复用，
/// 避免 46 行近重复替身类）。
class _PageCapability implements Capability {
  _PageCapability(this.pageId, {String? capId})
      : capId = capId ?? _capId,
        _events = StreamController<DebugEvent>();

  final String pageId;
  final String capId;
  final StreamController<DebugEvent> _events;
  int invocations = 0;

  void emit(String type, Map<String, Object?> payload) {
    _events.add(DebugEvent(type: type, sequence: 0, payload: payload));
  }

  @override
  String get id => capId;

  @override
  List<Resource> get resources => <Resource>[
        Resource(
          method: 'GET',
          path: <String>['pages', pageId],
          description: 'channel test page state',
          handler: _handle,
        ),
      ];

  @override
  List<Command> get commands => <Command>[
        Command(
          method: 'POST',
          path: <String>['pages', pageId],
          description: 'channel test page command',
          handler: _handle,
        ),
      ];

  Future<Map<String, Object?>> _handle(RouteContext ctx) async {
    invocations++;
    return <String, Object?>{
      'handled': true,
      'pageId': pageId,
      'body': ctx.body,
    };
  }

  @override
  Map<String, Object?> state() => <String, Object?>{
        'pageId': pageId,
        'invocations': invocations,
      };

  @override
  Stream<DebugEvent> get events => _events.stream;

  Future<void> close() => _events.close();
}

class Deadline {
  Deadline(Duration fromNow) : _at = DateTime.now().add(fromNow);
  final DateTime _at;
  bool get expired => DateTime.now().isAfter(_at);
}
