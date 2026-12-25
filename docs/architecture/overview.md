# How an order refresh reaches Flutter

[Project home](../../README.en.md) · [简体中文](overview.zh-CN.md)

Open orders A and B in the [demo](../../flutter_debug_control_plane/example/lib/order_demo.dart). Both register `order.detail`. How can two AI sessions share one Hub and still refresh the right order?

**The session selects the app. The page identity selects the controller.** This works even when both orders live in the same process on the same device.

## Who owns each part?

| Location | Responsibilities and source |
| --- | --- |
| Developer machine | The [stdio bridge](../../python/debug_control_plane/hub/stdio_bridge.py) connects an MCP client to `/mcp`. The [session](../../python/debug_control_plane/hub/mcp_session.py) owns that client's selection and tools. |
| Shared Python Hub | The [server](../../python/debug_control_plane/hub/server.py) accepts WebSocket connections and routes requests. The [registry](../../python/debug_control_plane/hub/registry.py) tracks online instances. Disconnecting a client leaves app connections intact. |
| App process | The host starts the [Flutter bridge](../../flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart). Native code owns the outbound connection to `/app`. Dart and native code exchange declarations and calls over MethodChannel. |
| App code | An [order capability](../../flutter_debug_control_plane/example/lib/debug/order_capability.dart) exposes selected operations on the [same controller](../../flutter_debug_control_plane/example/lib/orders/order_detail.dart) used by the UI. The plugin imports no business code. |

## From selection to verification

```mermaid
sequenceDiagram
    participant C as MCP client
    participant H as Hub
    participant P as Native plugin
    participant D as Dart
    P->>H: Connect to /app
    D->>P: Register order.detail for A and B
    P->>H: Update capabilities
    C->>H: list_instances
    H-->>C: order.demo, instance_id, device_id
    C->>H: select_instance(instance_id)
    H-->>C: binding_epoch
    C->>H: list_capabilities(binding_epoch)
    H-->>C: pageId, scopeRevision
    C->>H: invoke_command (B, order/refresh)
    H->>P: Route to selected instance
    P->>D: Invoke handler for B
    D->>D: order.refresh()
    D-->>P: Updated state
    P-->>H: Result
    H-->>C: B refreshCount + 1
```

The diagram combines the Hub server and its session. Use `read_resource` with `resource_path: ["order", "summary"]` to identify each order and verify the result. For the command, send `command_path: ["order", "refresh"]` and `args: {}`. Paths are arrays of segments.

- **Target an app.** Keep `device_id` and `binding_epoch` from the current selection. Selecting another instance invalidates the previous epoch.
- **Target a page.** Supply `capability_id`, `scope: page`, `page_id` and `scope_revision` from the live entry. The last two correspond to `pageId` and `scopeRevision` in the snapshot. Refresh the list when a page disappears. Avoid blindly retrying commands with side effects.

## A dialog has its own lifetime

```mermaid
stateDiagram-v2
    [*] --> Pending: Open A
    Pending --> Dialog: Request cancellation
    Dialog --> Pending: Keep order
    Dialog --> Cancelled: Confirm
    Pending --> [*]: Close tab
    Cancelled --> [*]: Close tab
```

App-scoped capabilities can outlive a screen. A page-scoped capability belongs to one page instance. The host explicitly manages both. Switching to B leaves A registered.

| State | What the client can discover |
| --- | --- |
| Pending | `order.detail` and `order.cancel.request` |
| Dialog | The host adds `order.cancel.dialog` with `keep` and `confirm`. The app rejects a second open request. |
| Cancelled | Only `order.detail` remains for A. Closing the tab removes it too. |

The [verification script](../../flutter_debug_control_plane/example/tool/verify_order_cancel.py) waits for a tool-list change and reads another snapshot. It checks the returned business state and available actions. Visual rendering needs a separate UI check.

## Lifecycle and protocol

Use one bridge per Flutter engine. Clean up registrations when their owner closes. A shared native connection can still serve other engines. The host controls when to stop its Hub connection. A legacy HTTP/SSE listener is a separate opt-in mode. The two modes never start each other.

[Android](../../flutter_debug_control_plane/android/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt) · [iOS / macOS](../../flutter_debug_control_plane/darwin/Classes/HubTransport.swift) · [HarmonyOS](../../flutter_debug_control_plane/ohos/src/main/ets/components/plugin/HubOwner.ets) · [PROTOCOL.md](../../PROTOCOL.md) · [fixtures](../../fixtures/)
