import 'package:flutter/material.dart';

class OrderController extends ChangeNotifier {
  OrderController(this.orderId);

  final String orderId;
  int refreshCount = 0;
  bool _cancelled = false;
  bool get canCancel => orderId == 'A' && !_cancelled;
  String get status => _cancelled ? '已取消' : (orderId == 'A' ? '待发货' : '运输中');

  void refresh() {
    refreshCount++;
    notifyListeners();
  }

  void cancel() {
    if (!canCancel) throw StateError('该订单不可取消');
    _cancelled = true;
    notifyListeners();
  }
}

class OrderDetail extends StatelessWidget {
  const OrderDetail(
      {super.key, required this.order, required this.onRequestCancel});
  final OrderController order;
  final VoidCallback onRequestCancel;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: order,
      builder: (_, __) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('订单 ${order.orderId}',
              style: Theme.of(context).textTheme.headlineMedium),
          Text(order.status),
          Text('刷新次数 ${order.refreshCount}'),
          OutlinedButton(onPressed: order.refresh, child: const Text('刷新订单')),
          TextButton(
              onPressed: order.canCancel ? onRequestCancel : null,
              child: const Text('取消订单')),
        ],
      ),
    );
  }
}

class CancelOrderDialog extends StatelessWidget {
  const CancelOrderDialog(
      {super.key, required this.orderId, required this.onDecision});
  final String orderId;
  final void Function(bool confirm) onDecision;

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text('取消订单 $orderId？'),
        actions: [
          TextButton(
              onPressed: () => onDecision(false), child: const Text('暂不取消')),
          FilledButton(
              onPressed: () => onDecision(true), child: const Text('确认取消')),
        ],
      );
}
