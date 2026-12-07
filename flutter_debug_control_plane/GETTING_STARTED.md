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

### 鸿蒙设备上的 Hub 与页面验收

在 Mac 上准备可执行的 HDC、DevEco Studio 的 Hvigor/SDK、FVM
`ohos/3.41.10-ohos-1.0.1`，以及已安装本仓库 Python 测试依赖的 Python 3.11+
环境。开发目标需支持 HDC 安装 unsigned debug HAP。默认目标为
`127.0.0.1:5555`。从仓库根目录运行以下命令。

```bash
bash .dev-flow/R011/test-overrides/R011-BF003/integration-backend.sh
```

入口先运行故障测试，再在指定设备上两次构建临时 Flutter 工程，连接动态
loopback Hub 和协调服务。每轮使用唯一包名，按目标清理本轮的安装包及两条
回程映射，并与运行前的清单核对。指定其他 HDC 目标可运行
`python3 tools/r011/run_ohos.py --scenario all --target <目标标识>`。

#### 接入自己的鸿蒙宿主

在应用的 `ohos/entry/src/main/module.json5` 的 `module.requestPermissions` 数组中加入
`{"name": "ohos.permission.INTERNET"}`。Mac 启动中心后，在另一个终端为自己的
HDC 目标创建回程。以下示例假设主机端口 18080 和设备端口 38080 可用。

```bash
debug-control-plane-hub --host 127.0.0.1 --port 18080
```

```bash
hdc -t 127.0.0.1:5555 rport tcp:38080 tcp:18080
```

Flutter 宿主初始化后，每个引擎持有一个桥接实例。将下面的 `myCapability` 换成
页面已有的 Dart `Capability`。页面进入时注册，关闭页面的回调等待撤销完成后再退出路由。

```dart
final bridge = NativeControlPlaneBridge()..attach();
await bridge.startHub(
  hubUrl: Uri.parse('ws://127.0.0.1:38080/app'),
  deviceId: 'ohos-dev-01',
  deviceName: 'OHOS development target',
  appId: 'com.example.app',
  appName: 'Example',
);

final scope = PageCapabilityScope(bridge: bridge, pageId: 'details');
await scope.registerAll([BridgeCapability(myCapability)]);

// 页面退出时
await scope.dispose();

// 宿主结束这次 Hub 连接时
await bridge.stopHub();
await bridge.dispose();
```

本次回程使用完毕后，运行
`hdc -t 127.0.0.1:5555 fport rm tcp:38080 tcp:18080` 释放该映射。
