# Debug Control Plane

**简体中文** · [English](README.en.md) · [运行示例](flutter_debug_control_plane/example/README.md) · [架构图](docs/architecture/overview.zh-CN.md) · [接入 Flutter](flutter_debug_control_plane/GETTING_STARTED.md)

**让 AI 编程助手通过 MCP 读取运行中的 Flutter 应用状态、调用业务操作，再检查结果。** 你在应用中明确注册可用的字段和操作。每个 AI 会话可以独立选择要调试的应用实例。

> “取消订单 A。先在确认框里选暂不取消，看看订单是否还在待发货。再确认取消，检查还能不能重复取消。”

![iOS 模拟器实录，MCP 先保留订单 A，再确认取消，最终状态为已取消](docs/assets/order-demo.gif)

上图用[仓库里的 MCP 脚本](flutter_debug_control_plane/example/tool/verify_order_cancel.py)驱动 iOS 模拟器，放慢了操作节奏。左侧是调用说明。脚本读取订单状态并检查确认框的操作是否已撤销。整个示例无需 AI 账号。

## 快速体验

在 Mac 上准备好 uv、Flutter、Xcode、CocoaPods 和已启动的 iPhone 模拟器。

```sh
git clone https://github.com/xiaolutang/debug_control_plane.git
cd debug_control_plane
```

按[订单示例的三个终端步骤](flutter_debug_control_plane/example/README.md#在-mac-上运行)启动本机 Hub、打开示例订单 A、运行验证脚本。成功时，终端先显示 `keep` 和“待发货”，再显示 `confirm` 和“已取消”。

> [!WARNING]
> 调试通道**没有身份验证**。首跑使用 `127.0.0.1:38081` 并关闭自动启动。默认 Hub 可能接受来自局域网的 App 连接。请仅在受信任的开发环境使用，发布构建中禁用接入。[查看安全边界](SECURITY.md#调试安全)

## 连接 AI 客户端

保持示例的 Hub 和 App 运行。在支持 MCP stdio 的客户端配置以下命令。以 Codex 的 TOML 配置为例，将 `command` 改成仓库中可执行文件的绝对路径。

```toml
[mcp_servers.debug-control-plane]
command = "/absolute/path/to/debug_control_plane/.venv/bin/debug-control-plane-server"
args = ["--no-auto-start", "--hub-uri", "ws://127.0.0.1:38081/mcp"]
```

连接后，在 App 中打开 A 和 B，试试这条指令。

> 选择 order.demo，读取两张订单的摘要。只刷新订单 B，然后重新读取两张订单的刷新次数，告诉我变化。

B 的计数应增加 1，A 的计数应保持不变。两个页面都提供 `order.detail`，每个页面有自己的 ID。

## 一次调用经过哪里

```mermaid
flowchart LR
  AI["AI 助手或脚本"] <-->|stdio| MCP["Python MCP 入口"]
  MCP <-->|"/mcp"| Hub["电脑上的共享 Hub"]
  Hub <-->|"/app"| Native["App 内的原生插件"]
  Native <-->|MethodChannel| Dart["Dart 调试能力"]
  Dart --> Controller["业务控制器"]
  UI["页面按钮"] --> Controller
```

1. **应用主动连接。** 宿主调用 `startHub`，由 Android、iOS、macOS 或鸿蒙的原生插件维护 WebSocket 连接。
2. **Hub 找到目标。** 多个项目可以共享一个 Hub。每个 MCP 会话独立选择在线的 App，再查询它登记的能力。
3. **业务代码执行。** 示例的刷新按钮和调试命令都调用 `order.refresh()`。宿主关闭订单标签或弹窗时，撤销对应能力。单纯切换标签会保留两个页面。

[查看时序图、页面生命周期和源码入口](docs/architecture/overview.zh-CN.md)

## 接入自己的应用

创建一个实现 `Capability` 的 Dart 类，声明允许读取的状态、资源、命令和事件。下面是一条来自[订单示例](flutter_debug_control_plane/example/lib/debug/order_capability.dart)的命令。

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

[Flutter 接入指南](flutter_debug_control_plane/GETTING_STARTED.md)介绍如何启动连接、注册能力和清理页面。[Python 指南](python/README.md)介绍多项目共享 Hub 和真机连接。

| 组件 | 仓库版本 | 用途 |
| --- | --- | --- |
| [Flutter 插件](https://pub.dev/packages/flutter_debug_control_plane) | 0.6.0 | Dart API 和各平台原生连接 |
| [Python 包](https://pypi.org/project/debug-control-plane/) | 0.6.1 | Hub、MCP 会话和命令行入口 |

[通信协议](PROTOCOL.md) · [兼容性与迁移](CHANGELOG.md) · [贡献指南](CONTRIBUTING.md) · [MIT 许可证](LICENSE)
