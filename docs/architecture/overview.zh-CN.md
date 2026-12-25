# 一次订单刷新如何到达 Flutter

[项目首页](../../README.md) · [English](overview.md)

在[示例](../../flutter_debug_control_plane/example/lib/order_demo.dart)中同时打开 A 和 B，两张订单登记的能力 ID 都叫 `order.detail`。多个 AI 会话共享一个 Hub 时，怎么确保只刷新 B？

**先用会话选中 App，再用页面身份找到 App 里的控制器。** 即使两张订单在同一个设备、同一个进程里，客户端也能分别调用。

## 每部分由谁负责

| 运行位置 | 职责和源码 |
| --- | --- |
| 开发电脑 | [stdio 入口](../../python/debug_control_plane/hub/stdio_bridge.py)将一个 MCP 客户端接到 `/mcp`。[会话](../../python/debug_control_plane/hub/mcp_session.py)保存该客户端选中的实例，提供可调用工具。 |
| 共享 Python Hub | [服务端](../../python/debug_control_plane/hub/server.py)接收 WebSocket 连接并转发请求，[注册表](../../python/debug_control_plane/hub/registry.py)记录在线实例。退出一个客户端会释放该会话，App 仍可保持连接。 |
| 应用进程 | 宿主显式启动 [Flutter 桥接](../../flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart)。原生代码主动连接 `/app`，通过 MethodChannel 和 Dart 交换能力声明及调用。 |
| 业务代码 | [订单能力](../../flutter_debug_control_plane/example/lib/debug/order_capability.dart)选择可开放的业务操作，与页面共用[同一个控制器](../../flutter_debug_control_plane/example/lib/orders/order_detail.dart)。业务应用依赖插件，插件不导入业务代码。 |

## 从选中实例到验证结果

```mermaid
sequenceDiagram
    participant C as MCP 客户端
    participant H as Hub
    participant P as 原生插件
    participant D as Dart
    P->>H: 连接 /app
    D->>P: 分别注册 A 和 B 的 order.detail
    P->>H: 更新能力清单
    C->>H: list_instances
    H-->>C: order.demo, instance_id, device_id
    C->>H: select_instance(instance_id)
    H-->>C: binding_epoch
    C->>H: list_capabilities(binding_epoch)
    H-->>C: pageId, scopeRevision
    C->>H: invoke_command (B, order/refresh)
    H->>P: 路由到当前实例
    P->>D: 调用 B 的处理函数
    D->>D: order.refresh()
    D-->>P: 最新状态
    P-->>H: 结果
    H-->>C: B refreshCount + 1
```

图中将 Hub 服务端与会话合并展示。客户端可以用 `read_resource` 读取 `resource_path: ["order", "summary"]` 来识别订单和核对结果。执行刷新时传 `command_path: ["order", "refresh"]` 和 `args: {}`。路径由分段数组表示。

- **选中 App。** 保留目标实例的 `device_id` 和选中时返回的 `binding_epoch`。重新选择实例后，旧的会话绑定版本失效。
- **选中页面。** 页面调用还要传 `capability_id`、`scope: page`、`page_id` 和 `scope_revision`。后两项取自最新清单中的 `pageId` 和 `scopeRevision`。页面失效时重新查询，避免直接重试有副作用的命令。

## 弹窗也有自己的生命周期

```mermaid
stateDiagram-v2
    [*] --> Pending: 打开 A
    Pending --> Dialog: 请求取消
    Dialog --> Pending: 暂不取消
    Dialog --> Cancelled: 确认取消
    Pending --> [*]: 关闭标签
    Cancelled --> [*]: 关闭标签
```

App 级能力可以跨页面保留。页面级能力属于具体页面实例。两类能力都由宿主管理，示例中切换到 B 标签仍保留 A 的能力。

| 阶段 | 客户端能发现什么 |
| --- | --- |
| Pending 待发货 | `order.detail` 和 `order.cancel.request` |
| Dialog 确认框 | 宿主新增 `order.cancel.dialog`，提供 `keep` 和 `confirm`。业务代码会拒绝重复打开弹窗。 |
| Cancelled 已取消 | A 只保留 `order.detail`，关闭标签后撤销最后一项。 |

[验证脚本](../../flutter_debug_control_plane/example/tool/verify_order_cancel.py)等待工具清单变更通知，再读取能力快照。脚本验证业务状态和能力变化，界面渲染仍需单独检查。

## 生命周期与协议

每个 Flutter 引擎复用一个桥接对象，页面或组件关闭时负责清理自己注册的能力。共享原生连接可能仍在服务其他引擎。宿主决定何时停止自己的 Hub 连接。旧 HTTP/SSE 监听需要单独开启，两种模式互不隐式启动。

[Android](../../flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt) · [iOS / macOS](../../flutter_debug_control_plane/darwin/Classes/HubTransport.swift) · [HarmonyOS](../../flutter_debug_control_plane/ohos/src/main/ets/components/plugin/HubOwner.ets) · [PROTOCOL.md](../../PROTOCOL.md) · [fixtures](../../fixtures/)
