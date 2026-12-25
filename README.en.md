# Debug Control Plane

**English** · [简体中文](README.md) · [Quick start](#quick-start) · [Architecture](docs/architecture/overview.md) · [Flutter plugin](flutter_debug_control_plane/README.md)

**Give an MCP client access to the parts of a running Flutter app you choose to expose.** A coding agent or test script can read application state, call a business operation and check the result. Each session can target a different app instance.

> “Cancel order A. Back out of the confirmation dialog first and check that the order is still pending. Then confirm the cancellation and check whether it can be cancelled again.”

![An MCP client keeps order A on the first attempt and cancels it on the second in the iOS simulator](docs/assets/order-demo.gif)

The [MCP verification script](flutter_debug_control_plane/example/tool/verify_order_cancel.py) drives the iOS simulator on the right. The captions summarize the calls, with pauses added for readability. The script checks the order state and the removal of the dialog actions. No AI account required.

## Quick start

Use a Mac with Git, uv, Python 3.11, Flutter stable, Xcode, CocoaPods and a running iPhone simulator. Clone the repository in terminal one. Start terminals two and three in the cloned repository root.

> [!WARNING]
> **Debug connections are unauthenticated.** The commands below keep the Hub on loopback and disable automatic startup. Default Hub settings can accept app connections from your network. Use a trusted development environment and disable debugging in release builds. [Security guidance](SECURITY.md)

**1. Install the Python package and keep the local Hub running.** A fixed port can start silently.

```sh
git clone https://github.com/xiaolutang/debug_control_plane.git
cd debug_control_plane
uv venv --python 3.11
uv pip install --python .venv/bin/python -e ./python
.venv/bin/debug-control-plane-hub --host 127.0.0.1 --port 38081
```

**2. Launch the order demo in another terminal.** Replace `<simulator-id>` with the ID from `flutter devices`.

```sh
cd flutter_debug_control_plane/example
flutter pub get
flutter devices
flutter run -d <simulator-id> -t lib/order_demo.dart --dart-define=HUB_URL=ws://127.0.0.1:38081/app
```

Tap **打开订单 A** (Open order A). Leave it pending with no dialog open. Connect only one copy of `order.demo`.

**3. Verify the cancellation in a third terminal.** This cancels an in-memory demo order.

```sh
.venv/bin/python flutter_debug_control_plane/example/tool/verify_order_cancel.py --no-auto-start --hub-uri ws://127.0.0.1:38081/mcp
```

Look for `keep` with `待发货` (awaiting shipment), then `confirm` with `已取消` (cancelled). Close the A tab and reopen it to reset the data. When finished, press `q` in Flutter and `Ctrl+C` in the Hub terminal.

If the Hub port is busy, change it in every command and in the client configuration. If no app appears, check the debug build and `HUB_URL`. On the iOS simulator, a Flutter hot restart can leave the native connection running. If you see `hub_already_started`, quit with `q` and rerun step 2.

## Connect a coding agent

Keep the Hub and app running. Configure a client that supports MCP over stdio. For example, in Codex TOML, replace the path below with the absolute path to the executable in your checkout.

```toml
[mcp_servers.debug-control-plane]
command = "/absolute/path/to/debug_control_plane/.venv/bin/debug-control-plane-server"
args = ["--no-auto-start", "--hub-uri", "ws://127.0.0.1:38081/mcp"]
```

Open A and B, then ask your agent to try this.

> Select order.demo. Read both order summaries, refresh only B, then read both again. How did each refresh count change?

B should increment by one. A should stay unchanged. Both pages register `order.detail` with distinct page IDs.

## How a call reaches the app

```mermaid
flowchart LR
  AI["Agent or script"] <-->|stdio| MCP["Python MCP bridge"]
  MCP <-->|"/mcp"| Hub["Shared Hub"]
  Hub <-->|"/app"| Native["Native plugin"]
  Native <-->|MethodChannel| Dart["Dart capability"]
  Dart --> Controller["Controller"]
  UI["UI button"] --> Controller
```

1. **The app connects.** The host calls `startHub`. The native plugin on Android, iOS, macOS or HarmonyOS maintains the WebSocket connection.
2. **The Hub routes the call.** Projects can share one Hub. Each MCP session selects its own app instance and discovers its registered capabilities.
3. **The app executes the handler.** The refresh button and the command both call `order.refresh()`. The host withdraws page and dialog actions on close. Switching tabs keeps both pages registered.

[Follow a request through the source and see the page lifecycle](docs/architecture/overview.md)

## Connect your own app

Implement `Capability` to declare state, readable resources, commands and events. Here is the refresh command from the [order example](flutter_debug_control_plane/example/lib/debug/order_capability.dart).

```dart
Command(
  method: 'POST',
  path: const ['order', 'refresh'],
  handler: (_) async {
    order.refresh();
    return state();
  },
)
```

See the [Flutter setup and lifecycle example](flutter_debug_control_plane/GETTING_STARTED.md) and [Python Hub configuration](python/README.md).

| Component | Repository version | Responsibility |
| --- | --- | --- |
| [Flutter plugin](https://pub.dev/packages/flutter_debug_control_plane) | 0.6.0 | Dart API and native platform connections |
| [Python package](https://pypi.org/project/debug-control-plane/) | 0.6.1 | Hub, MCP sessions and CLI |

[Protocol](PROTOCOL.md) · [Releases and migration](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE)
