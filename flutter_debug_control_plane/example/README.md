# Debug Plane Acceptance Example (R002)

Flutter 验收 App：内嵌 Dart debug plane（Android 真机走 native bridge），
暴露 12 个稳定标识（`acceptance.*`）与六态 auth 状态机，作为 R002 验收载体。

## 订单示例：业务页面与调试能力分离

从仓库根目录在 Mac 启动本地 Hub，然后在另一个终端用 iOS 模拟器运行示例：

```sh
debug-control-plane-hub --host 127.0.0.1 --port 18080
```

```sh
cd flutter_debug_control_plane/example
fvm flutter run -d <iOS模拟器ID> -t lib/order_demo.dart --dart-define=HUB_URL=ws://127.0.0.1:18080/app
```

省略 `HUB_URL` 可以直接体验订单界面。示例只在 debug 构建中开启 Hub 接入。Android 模拟器可通过 `adb reverse tcp:18080 tcp:18080` 使用同一地址。

1. 打开订单 A 和 B。在 MCP 客户端用 `list_instances` 找到 `order.demo`，用 `select_instance` 选中它。
2. 用 `list_capabilities` 读取当前绑定的能力快照。两个页面都有 `order.detail`，各有自己的 `pageId` 和 `scopeRevision`。
3. 用 `read_resource` 读取路径 `["order", "summary"]`，或用 `invoke_command` 调用 `["order", "refresh"]`。传入选中实例的 `device_id`、当前 `binding_epoch`、`capability_id: order.detail`、`scope: page`，以及目标条目对应的 `page_id` 和 `scope_revision`。刷新 B 时，界面上 B 的刷新次数会增加。
4. 点击 A 标签上的关闭按钮。重新获取能力快照，只剩 B；重新打开 A，会得到新的页面实例 ID。

订单 A 待发货，允许请求取消；订单 B 已在运输中。点击 A 的“取消订单”和调用 `order.cancel.request` 共用一个入口，都打开同一个确认框。确认框打开时登记 `order.cancel.dialog`，提供“确认取消”和“暂不取消”；关闭时撤销。“确认取消”还会撤销订单 A 的取消入口，订单详情仍可读取。

打开 A 后，在安装了 Python 包 `debug-control-plane==0.6.0` 的环境中，从仓库根目录运行：

```sh
python flutter_debug_control_plane/example/tool/verify_order_cancel.py
```

脚本通过真实 MCP 会话先选“暂不取消”，再选“确认取消”。每一步等待工具清单变化通知，重新读取能力快照，并读取订单摘要核对业务结果。需要再次演示时，关闭 A 标签再重新打开；订单数据仅在这个示例页面的生命周期内保存。

业务页面与 controller 在 [orders/order_detail.dart](lib/orders/order_detail.dart)。对外可见的字段和操作定义在 [debug/order_capability.dart](lib/debug/order_capability.dart)。[order_demo.dart](lib/order_demo.dart) 在打开标签时将同一个 controller 交给两者，关闭标签时撤销对应实例的能力。

## 测试

### 单元 / widget 测试（headless，普通 CI）

```bash
cd flutter_debug_control_plane/example
fvm flutter test
```

全部为 headless 用例，无需设备；真实 plane I/O 通过 `tester.runAsync` 驱动。

### iOS 模拟器手动验收入口（R002-FF004）

`integration_test/auth_acceptance_test.dart` 是完整验收链路的**手动入口**
（app 启动 → plane 运行 → 真实 HTTP `/auth/request` → pending 弹窗 →
approve → token → 敏感请求 → expire/clear → 截图）：

```bash
cd flutter_debug_control_plane/example
fvm flutter test integration_test/auth_acceptance_test.dart \
  -d DAA2A14D-9BF2-4E3B-9EF2-A7E1136C631F
```

- 截图输出到宿主机 `/tmp/ff004_acceptance/`（`ff004_*.png`）。
- **必须显式传 `-d <simulator-udid>`**；该入口不属于普通 CI 单测集
  （`fvm flutter test` 不会运行 `integration_test/` 下的用例）。
- 无模拟器 / 非 iOS 平台误跑时，首个用例显式 fail 并提示
  `setup_required`（不会静默通过、不会误报 pass）。

### 锚点扫描集成测试（FF002/FB001/FF003）

`integration_test/acceptance_integration_test.dart`：12 稳定标识定位 +
三区域滚动截图；Android 分组含 native bridge 真实 HTTP 用例。

`integration_test/acceptance_pytest_driver_test.dart`：BF005 驱动夹具。
