import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';

import 'debug/order_capability.dart';
import 'orders/order_detail.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  const hubUrl = String.fromEnvironment('HUB_URL');
  NativeControlPlaneBridge? bridge;
  if (kDebugMode && hubUrl.isNotEmpty) {
    final candidate = NativeControlPlaneBridge();
    try {
      await candidate.startHub(
          hubUrl: Uri.parse(hubUrl),
          deviceId: defaultTargetPlatform.name,
          deviceName: defaultTargetPlatform.name,
          appId: 'order.demo',
          appName: '订单示例');
      bridge = candidate;
    } catch (error) {
      debugPrint('订单示例启动 Hub 失败: $error');
      await candidate.dispose();
    }
  }
  runApp(MaterialApp(
      home: OrderWorkspace(bridge: bridge, ownsHub: bridge != null)));
}

class OrderWorkspace extends StatefulWidget {
  const OrderWorkspace({super.key, this.bridge, this.ownsHub = false})
      : assert(!ownsHub || bridge != null);
  final bool ownsHub;
  final NativeControlPlaneBridge? bridge;

  @override
  State<OrderWorkspace> createState() => _OrderWorkspaceState();
}

class _OrderWorkspaceState extends State<OrderWorkspace> {
  final _cleanupZone = Zone.current;
  final _pending = <Future<void>>{};
  final _pages = <String, _OrderPage>{};
  String? _selected;
  int _nextPage = 0;
  int _nextDialog = 0;
  DialogRoute<void>? _dialog;
  _ScopeBinding? _dialogActions;

  void _open(String id) {
    setState(() {
      _pages.putIfAbsent(
          id, () => _OrderPage(id, ++_nextPage, widget.bridge, _requestCancel));
      _selected = id;
    });
  }

  bool _requestCancel(_OrderPage page) {
    if (!mounted ||
        _dialog != null ||
        _pages[page.order.orderId] != page ||
        !page.order.canCancel) {
      return false;
    }

    setState(() => _selected = page.order.orderId);
    final navigator = Navigator.of(context);
    late final DialogRoute<void> route;
    var decided = false;
    bool decide(bool confirm) {
      if (!mounted || decided || !route.isCurrent || !page.order.canCancel) {
        return false;
      }
      decided = true;
      if (confirm) {
        page.order.cancel();
        _closeInBackground(page.cancelRequest!.close);
      }
      navigator.pop();
      return true;
    }

    route = DialogRoute<void>(
      context: context,
      builder: (_) =>
          CancelOrderDialog(orderId: page.order.orderId, onDecision: decide),
    );
    _dialog = route;
    final popped = navigator.push(route);
    final actions = _ScopeBinding(
        widget.bridge,
        '${page.pageId}-dialog-${++_nextDialog}',
        '取消订单 ${page.order.orderId}',
        OrderActions('order.cancel.dialog', [
          orderAction('keep', () => decide(false)),
          orderAction('confirm', () => decide(true)),
        ]));
    _dialogActions = actions;
    unawaited(popped.whenComplete(() {
      _dialog = null;
      _dialogActions = null;
      _closeInBackground(actions.close);
    }));
    return true;
  }

  void _close(String id) {
    final page = _pages.remove(id)!;
    setState(() {
      if (_selected == id) _selected = _pages.keys.lastOrNull;
    });
    _closeInBackground(page.close);
  }

  void _closeInBackground(Future<void> Function() close) {
    final pending = _cleanupZone.run(close);
    if (_pending.add(pending)) {
      unawaited(pending.whenComplete(() => _pending.remove(pending)));
    }
  }

  Future<void> _shutdown(NativeControlPlaneBridge bridge) async {
    await Future.wait(_pending.toList());
    await _retryNative(() async {
      if (await bridge.stopHub() != null) throw StateError('Hub 仍在清理');
    });
    await bridge.dispose();
  }

  @override
  void dispose() {
    final actions = _dialogActions;
    if (actions != null) _closeInBackground(actions.close);
    for (final page in _pages.values) {
      _closeInBackground(page.close);
    }
    if (widget.ownsHub) unawaited(_shutdown(widget.bridge!));
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: const Text('订单工作台')),
      body: ListView(padding: const EdgeInsets.all(20), children: [
        Row(children: [
          for (final id in ['A', 'B'])
            Padding(
                padding: const EdgeInsets.only(right: 8),
                child: OutlinedButton(
                    onPressed: () => _open(id), child: Text('打开订单 $id'))),
        ]),
        if (_pages.isEmpty) const Text('选择订单以查看详情'),
        Wrap(spacing: 8, children: [
          for (final id in _pages.keys)
            InputChip(
                label: Text('订单 $id'),
                selected: id == _selected,
                onPressed: () => _open(id),
                deleteButtonTooltipMessage: '关闭订单 $id',
                onDeleted: () => _close(id)),
        ]),
        if (_selected != null) ...[
          const Divider(height: 32),
          OrderDetail(
              order: _pages[_selected]!.order,
              onRequestCancel: _pages[_selected]!.requestCancel),
        ],
      ]),
    );
  }
}

class _OrderPage {
  _OrderPage(String id, int instance, NativeControlPlaneBridge? bridge,
      bool Function(_OrderPage) openDialog)
      : order = OrderController(id),
        pageId = 'order-$id-$instance' {
    requestCancel = () => openDialog(this);
    detail = _ScopeBinding(bridge, pageId, '订单 $id', OrderCapability(order));
    if (order.canCancel) {
      cancelRequest = _ScopeBinding(
          bridge,
          pageId,
          '订单 $id',
          OrderActions(
              'order.cancel.request', [orderAction('request', requestCancel)]));
    }
  }

  final String pageId;
  final OrderController order;
  late final bool Function() requestCancel;
  late final _ScopeBinding detail;
  _ScopeBinding? cancelRequest;

  Future<void> close() async {
    final request = cancelRequest;
    await Future.wait([detail.close(), if (request != null) request.close()]);
    order.dispose();
  }
}

class _ScopeBinding {
  _ScopeBinding(this.bridge, String pageId, String name, Capability capability)
      : scope = CapabilityScope.page(pageId: pageId, pageName: name),
        id = capability.id {
    registered = _register(capability);
  }

  final NativeControlPlaneBridge? bridge;
  final CapabilityScope scope;
  final String id;
  late final Future<bool> registered;
  Future<void>? _closing;

  Future<bool> _register(Capability capability) async {
    final native = bridge;
    if (native == null) return false;
    try {
      await native.register(BridgeCapability(capability), scope: scope);
      return true;
    } on RegistrationIndeterminate catch (error) {
      return _retryNative(() async {
        final status = await native.resolveRegistration(error.registrationId);
        if (status == kRegistrationCommitted) return true;
        if (status == kRegistrationAborted) return false;
        throw StateError('注册 ${error.registrationId} 等待确认: $status');
      });
    } catch (error) {
      debugPrint('订单能力 $id 注册失败: $error');
      return false;
    }
  }

  Future<void> close() => _closing ??= _close();

  Future<void> _close() async {
    if (!await registered) return;
    final native = bridge!;
    final closeId =
        await _retryNative(() => native.closeBegin(id, scope: scope));
    await _retryNative(() => native.closeAwait(closeId));
  }
}

Future<T> _retryNative<T>(Future<T> Function() operation) async {
  var delay = const Duration(milliseconds: 100);
  while (true) {
    try {
      return await operation();
    } catch (error) {
      if (delay.inMilliseconds == 100) debugPrint('等待原生确认: $error');
      await Future<void>.delayed(delay);
      delay =
          Duration(milliseconds: (delay.inMilliseconds * 2).clamp(100, 5000));
    }
  }
}
