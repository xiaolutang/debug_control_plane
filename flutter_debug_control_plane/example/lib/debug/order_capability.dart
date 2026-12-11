import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';

import '../orders/order_detail.dart';

class OrderCapability implements Capability {
  OrderCapability(this.order);
  final OrderController order;

  @override
  String get id => 'order.detail';

  @override
  Map<String, Object?> state() => {
        'orderId': order.orderId,
        'status': order.status,
        'canCancel': order.canCancel,
        'refreshCount': order.refreshCount,
      };

  @override
  List<Resource> get resources => [
        Resource(
            method: 'GET',
            path: const ['order', 'summary'],
            handler: (_) async => state()),
      ];

  @override
  List<Command> get commands => [
        Command(
            method: 'POST',
            path: const ['order', 'refresh'],
            handler: (_) async {
              order.refresh();
              return state();
            }),
      ];

  @override
  Stream<DebugEvent> get events => const Stream.empty();
}

class OrderActions implements Capability {
  OrderActions(this.id, this.commands);
  @override
  final String id;
  @override
  final List<Command> commands;
  @override
  List<Resource> get resources => const [];
  @override
  Map<String, Object?> state() => const {};
  @override
  Stream<DebugEvent> get events => const Stream.empty();
}

Command orderAction(String action, bool Function() perform) => Command(
      method: 'POST',
      path: ['order', 'cancel', action],
      handler: (_) async {
        if (!perform()) {
          throw const RouteFailure(
              409, 'order_action_unavailable', '当前不能执行这个操作');
        }
        return {'accepted': true};
      },
    );
