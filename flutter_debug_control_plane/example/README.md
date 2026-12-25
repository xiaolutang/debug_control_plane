# 用 MCP 操作 Flutter 订单示例

[English quick start](../../README.en.md#quick-start) · [中文首页](../../README.md) · [架构与调用链](../../docs/architecture/overview.zh-CN.md)

用一个测试订单观察页面、弹窗和调试能力如何一起变化。示例数据只存在于内存中。验证脚本会实际取消**示例订单 A**，无需 AI 账号或 API 密钥。

## 在 Mac 上运行

准备好 Git、uv、Python 3.11、Flutter stable、Xcode、CocoaPods 和一个已启动的 iPhone 模拟器。先用 `flutter devices` 确认能看到模拟器。以下三个终端都从克隆后的仓库根目录开始。

**终端一 · 安装仓库里的 Python 包，启动本机 Hub**

```sh
uv venv --python 3.11
uv pip install --python .venv/bin/python -e ./python
.venv/bin/debug-control-plane-hub --host 127.0.0.1 --port 38081
```

请在新克隆的仓库中操作，避免覆盖已有的 `.venv`。Hub 使用固定端口时正常启动可以没有输出，保持进程运行。这里选用独立端口 38081，避免误连常用的 18080。调试通道没有身份验证，详见[安全边界](../../SECURITY.md)。

**终端二 · 运行订单入口**

```sh
cd flutter_debug_control_plane/example
flutter pub get
flutter devices
flutter run -d <模拟器ID> -t lib/order_demo.dart --dart-define=HUB_URL=ws://127.0.0.1:38081/app
```

将 `<模拟器ID>` 连同尖括号替换为上一步列出的 ID。请点 **打开订单 A**，确认状态为“待发货”，暂时不要点“取消订单”。只有 debug 构建且指定 `HUB_URL` 时，这个示例才会尝试连接 Hub。

**终端三 · 用真实 MCP 会话验证两次选择**

```sh
.venv/bin/python flutter_debug_control_plane/example/tool/verify_order_cancel.py --no-auto-start --hub-uri ws://127.0.0.1:38081/mcp
```

验证脚本读取订单摘要，先请求取消并选择“暂不取消”，再请求取消并选择“确认取消”。每次都等待能力变更通知，核对弹窗能力已撤销，再检查订单状态和 `canCancel`。弹窗可能一闪而过。成功时应看到以下两行结果。

```text
keep: 确认框能力已撤销，订单 A 为待发货
confirm: 确认框能力已撤销，订单 A 为已取消
```

要重跑，点订单 A 标签上的关闭图标，再打开 A。完成后在终端二按 `q`，在终端一按 `Ctrl+C`。脚本的 `--no-auto-start` 需要 Python 包 0.6.1 或更高版本，确保手动 Hub 停止后不会意外启动对外监听的 Hub。

## 换成 AI 客户端

保持前两个终端运行，按[中文首页](../../README.md#连接-ai-客户端)配置 MCP。打开 A 和 B，在客户端输入下面的请求。

> 选择 order.demo。读出 A 和 B 的订单摘要，只刷新 B，然后再读两份摘要。告诉我两个刷新计数分别变了多少。

预期 B 增加 1，A 不变。再关掉 A 标签，要求客户端重新列出能力。此时只剩 B 的详情，重新打开 A 会获得新的页面 ID。

## 遇到问题

| 现象 | 排查方法 |
| --- | --- |
| `hub listen failed` | 选一个空闲端口，同步更新 Hub、`/app`、`/mcp` 和客户端配置。 |
| 看不到订单工作台 | 检查 `-t lib/order_demo.dart`。默认的 `lib/main.dart` 是另一套测试界面。 |
| `list_instances` 为空 | 检查调试构建、`HUB_URL`、端口和终端二的连接日志。改了 `--dart-define` 后退出并重新启动。 |
| iOS 模拟器按 `R` 后报 `hub_already_started` | Flutter 热重启后原生层可能仍持有连接。终端二按 `q` 完整退出，再执行原来的 `flutter run` 命令。 |
| 脚本要求连接一个实例 | 只保留一个在线的 `order.demo`。在执行前打开待发货的 A，关闭任何确认框。 |
| `page_capability_gone` | 重新读取能力清单，使用当前页面的 ID 和修订号。不要重放可能已生效的命令。 |

Android 调试设备可先执行 `adb reverse tcp:38081 tcp:38081`，再用 Android 设备 ID 运行同一个 Flutter 命令。结束后执行 `adb reverse --remove tcp:38081`。鸿蒙接入见[插件指南](../GETTING_STARTED.md)。

## 阅读与测试

- [页面和控制器](lib/orders/order_detail.dart)管理订单数据，页面按钮和调试操作共用同一个控制器。
- [调试能力](lib/debug/order_capability.dart)列出允许读取的字段和可调用的操作。
- [示例入口](lib/order_demo.dart)管理连接、标签和弹窗的注册与撤销。
- [验证脚本](tool/verify_order_cancel.py)演示 MCP 调用参数和变更通知。

在 `flutter_debug_control_plane/example` 下运行 `flutter test test/order_demo_test.dart` 可单独测试订单流程，`flutter test` 运行全部单元和组件测试。[集成测试目录](integration_test/)另含设备端测试。
