# flutter_debug_control_plane 接入指南

> Android Flutter 宿主接入 debug_control_plane 的快速上手。
> 通道层细节见 [README.md](README.md)，HTTP/SSE 真理源见 [../PROTOCOL.md](../PROTOCOL.md)。

## 快速开始

```dart
import 'package:flutter_debug_control_plane/flutter_debug_control_plane.dart';

final bridge = NativeControlPlaneBridge();
await bridge.attach();
final uri = await bridge.start(address: '127.0.0.1', port: 18080);
await bridge.register(BridgeCapability(myCapability));
```

## 迁移：授权已移除（R008）

调试面授权已整体删除，插件挂载的是**无鉴权纯平面**：

- `start()` 只收 `address` / `port`（`appMeta` 可选），通道参数是封闭集合
  `{address, port, appMeta}`。旧代码里的 `AuthPolicy` 枚举与
  `start(authPolicy:)` 参数直接删除即可。
- 仍向 `plane.start` 传**非空** `authPolicy`（`default`/`auto`/`none` 或未知串）
  的旧宿主会得到 `PlatformException(unsupported_auth_policy)`——明确失败、
  plane 不挂载，而非静默降级；显式传 `null` 等同缺省，正常启动。
- `auth.approve/deny/revoke/status` 方法已删除；历史 token 文件
  （`debug_auth_tokens.json`）不会被读取或删除，可手动清理。

### 与 python 客户端

平面无鉴权后**客户端零 token 直连**：`/hello` 恒为完整响应、`POST /auth/*`
返回 `404 not_found`、`Authorization` 头被忽略、`/events` 直连首帧
`: connected`。旧的 claim/token 客户端代码删除即可。完整新旧组合兼容矩阵见
[../PROTOCOL.md](../PROTOCOL.md) §2。
