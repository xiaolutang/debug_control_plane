# 原生平台 WebSocket 候选接口核对

状态：调研记录，不是依赖选型批准、实现完成或平台验收证据。用户要求中心连接由原生端发起，不考虑 Web；Flutter Dart 保留页面能力与平台通道。R008 Android/Kotlin 和 R009 动态能力实现及验收仍在进行，R010 其他平台规划不能复制其已承担的工作。

| 平台 | 候选接口 | 已核对的事实 | 尚待实现和验证 |
|---|---|---|---|
| iOS / macOS | Foundation `URLSessionWebSocketTask` | [Apple 文档](https://developer.apple.com/documentation/foundation/urlsessionwebsockettask)将其定义为基于 TCP/TLS 的消息式 WebSocket 传输。 | 与项目最低系统版本、Flutter plugin 生命周期、消息大小/关闭语义及真实设备的兼容性；不可仅据 API 存在称已支持。 |
| Windows | WinHTTP WebSocket | [Microsoft 文档](https://learn.microsoft.com/en-us/windows/win32/api/winhttp/nf-winhttp-winhttpwebsocketcompleteupgrade)说明在 HTTP upgrade 后使用 `WinHttpWebSocketCompleteUpgrade` 建立 WebSocket，列出的最低桌面客户端为 Windows 8。 | Flutter Windows 支持版本、异步取消及线程、句柄归属、断线重连与 CI 实测。 |
| Linux | libsoup 3 | [libsoup 文档](https://libsoup.gnome.org/libsoup-3.0/method.Session.websocket_connect_async.html)提供异步 WebSocket 客户端握手；[线程安全说明](https://libsoup.gnome.org/libsoup-3.0/client-thread-safety.html)建议在单线程使用异步 API。 | 系统包与构建依赖、支持的 Linux 发行版、GLib 主上下文与生命周期、真实主机的构建和运行。 |

上表只是可行候选。任何最终选择须在 R010 正式设计与任务中明确依赖、最低平台、取消和资源所有权、v2 协议正反例及对应平台的真实验收，不能以未验证的依赖或 mock 冒充可交付。Android 设备若被其他终端使用或无法安全确认空闲，等待并保留未执行的验收状态，不中断其他终端。
