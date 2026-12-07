---
module: ohos-native-hub
version: 1.0
date: 2026-12-07
tags: [flutter, ohos, hub]
status: designed
requirement_cycle: R011
source_analysis: [S01-native, S02-host, integration]
architecture_md_updates: true
source_manifest_revision: 4
source_manifest_digest: cb8701dab7a9bedff75f4a5d60cdcbe58b756b0136a64edae0bf8dce2229c219
type: design_backend
---

# 鸿蒙原生中心连接设计

## 1. 目标

BF001 让鸿蒙宿主显式建立一条原生中心连接。BF002 将 Dart 已声明的页面能力发布到中心，回显结果必须来自原引擎。BF003 在指定 HDC 目标上通过两个会话验证页面进入、调用与退出。

## 2. 现状分析

Darwin 和 Android 已有原生生命周期参照，通道常量、中心 v2 路由和 MCP 实例选择已提供。鸿蒙 Flutter 3.41.10-ohos-1.0.1 模板提供 ArkTS FlutterPlugin 和 MethodChannel，工程需在 pubspec 增加 ohos 注册并生成 HAR 模块。临时 arm64 Flutter 宿主已经安装启动并回收。开发目标接受未签名 HAP，通用分发仍须签名。参考同目录 S01、S02 及 ../evidence/toolchain-probe.md。

## 3. 方案总览

🟢 ohos 插件目录实现模块入口、WebSocket 和注册表；🔵 pubspec 增加鸿蒙入口；⚪ Dart bridge、中心及现有 Apple/Android 原生插件保持原 API。🟢 tools/r011 提供仅在测试目标运行的隔离宿主与驱动。

```mermaid
graph TD
Page[Flutter PageCapabilityScope] --> Bridge[NativeControlPlaneBridge]
Bridge --> Channel[每个 engine 的 ArkTS 插件和 MethodChannel]
Channel --> Owner[进程中的连接所有者]
Owner --> Registry[登记、页面版本与在途调用表]
Owner --> Link[NetworkKit 原生 WebSocket]
Link --> Hub[Python hub]
MCP[两个 MCP 会话] --> Hub
```

原生插件在 attach 时仅建立通道并领取 epoch；应用声明 INTERNET 权限，业务不会因加载插件而被自动发现。连接、定时器和 dispatcher 在同一个 ArkTS 运行上下文内串行处理；独立引擎的发布对象各自持有 messenger。同一 UIAbility 的 ArkTS 主线程持有唯一 HubOwner，两个实际 FlutterEngine 的插件经相同模块取得它；每个 engine 注册自己的 messenger/epoch，向对应 Dart isolate 投递。跨独立进程的实例分别建立连接。测试在同一 Ability 用同一 FlutterEngineGroup 两次调用 createAndRunEngineByOptions，分别传入各自 Dart entrypoint，两个返回的 engine 各调用一次 GeneratedPluginRegistrant.registerWith；夹具限时重试 engine.describe 直至拿到本 engine 的 epoch，才启动 hub，超时记失败，销毁 A 后通过中心验证 B，再释放 B。记录实际进程、isolate 和 epoch。

插件文件由 ohos/index.ets 导出，src/main/ets/components/plugin/DebugControlPlaneFlutterPlugin.ets 处理生命周期；同模块 HubOwner.ets 管理 WebSocket，HubRegistry.ets 管理声明与调用。tools/r011/run_ohos.py 编排构建、HDC 与 MCP，测试专用 Dart/ArkTS 宿主仅登记回显。图中箭头为调用方向；🟢 为新模块，🔵 为已修改模块，⚪ 为现有依赖。

```mermaid
classDiagram
 DebugControlPlaneFlutterPlugin --> HubOwner
 HubOwner --> HubRegistry
 HubOwner --> WebSocket
 HubRegistry --> DebugControlPlaneFlutterPlugin : 仅按 epoch 回调
```

## 4. 数据模型与接口

| 能力 | 所有者及身份 | 输入、成功或失败输出 |
| --- | --- | --- |
| BF001 | HubOwner 管理实例 ID、当前连接序号、generation 和每个 epoch 的引用 | engine.describe、plane.startHub/stopHub 及 operationId 状态回查使用现有 Dart wire 类型；相同配置共享连接，配置冲突返回稳定错误。只接受显式配置的 ws/wss /app。握手完成才公布 online，临时断线有界退避，明确版本不兼容停止重试。旧连接回调按对象身份丢弃。 |
| BF002 | 注册表按 scope/pageId/capId 与 epoch/registrationId 区分，revision 单调；调用表记录连接、reqId、invocationId 和归属 | register/resolveOrAbort、closeBegin/closeAwait 去重并保留完成结果；回传错误沿用 channel_protocol.dart。snapshot 与 capabilitiesChanged 引用同一 registryRevision。请求沿既有 selector、方法和路径匹配声明后调用对应 Dart handler。过期返回既有 HTTP 风格协议码；不重放不确定调用。订阅、事件、状态读写及结束按现有 hub 协议。 |
| BF003 | 每次测试唯一 bundleName、两个 TCP 回程、两份独立会话与随机 ticket | 通过 FVM spawn、Hvigor/HDC 运行临时宿主，采集工具版本、包摘要、目标标识、预期与实测。设置实际测试 deviceId，双会话只能选择该实例。失败也在 finally 中移除本轮独占的资源。 |

所有字段以 PROTOCOL.md、现有 Flutter channel_protocol.dart 及 v2 fixtures 为准。日志仅输出脱敏身份、计数和错误码。调试页面仅登记无副作用的固定回显能力。

## 5. 核心流程

```mermaid
sequenceDiagram
 participant App as 鸿蒙页面
 participant P as 原生插件
 participant H as 中心
 participant C as MCP 会话
 App->>P: 显式启用及登记页面
 P->>H: hello 与快照版本通知
 C->>H: 选择实例、获取能力并调用
 H->>P: 带版本的 selector 和 requestId
 P->>App: 关联 reqId 的 handler 调用
 App-->>C: 经插件和中心返回本次 ticket
 App->>P: closeBegin 后等待已准入调用结束
 P->>H: 发布新版本
 alt 旧 selector 或旧连接
 H-->>C: 过期结果或连接失败
 else 页面重新进入
 C->>H: 重新发现并调用新版本
 end
```

先禁用新准入，再处理已有调用回执；引擎退出只撤销该 attachment，最后引用释放时关闭连接和定时器。设备不可达时中止；遇到端口争用保留既有映射，有限次更换端口，耗尽后退出并清理本次资源。

## 6. 技术决策

使用本机选定 FVM 分支和该 SDK 自带的 HAR、鸿蒙系统 WebSocket API 与标准工具，不新增生产三方库。测试夹具通过 HDC rport 与本地动态端口互通，保留预先存在的映射与安装。通过正常构建、签名及安装入口验证；对允许未签名应用的开发目标，用 Hvigor 成功退出和实际安装运行共同取证，不能忽略 Flutter 构建错误当成功。依赖 API 以安装 SDK 的声明为准。

| Decision ID | 选择与来源 | 影响范围 | must_plan |
| --- | --- | --- | --- |
| DEC-R011-01 | S01 沿用 v2 与 Flutter 通道，主线程 HubOwner 按 engine epoch 管理 | 插件的 BF001、BF002 | true |
| DEC-R011-02 | S02 使用指定 FVM、隔离包名与两条 loopback 回程 | BF003 宿主和清理 | true |
| DEC-R011-03 | 当前测试目标使用标准 HDC 准许的开发包，要求签名的设备需提供有效配置 | BF003 构建与运行记录 | true |

归档时在 architecture.md 的「项目定位」「模块边界」补充 OHOS 插件归属；「验证入口」登记实际通过的命令。更新由归档 writer 负责。

## 7. 验收标准

原生插件在真实鸿蒙宿主自动注册、显式连接；多引擎分离不互相污染。页面进入后双方观测更新，两个独立请求获各自 ticket；关闭后双方重查确认本页 echo 缺席、旧选择失效。失败和正常退出只清理本轮资源。具体矩阵参见 ohos-native-hub-test.md。

## 8. 暂不实现

本包聚焦鸿蒙原生中心接入与开发设备端到端验收。商店签名发布、迁移系统其他平台的 CI 和旧 HTTP 服务不属于本包。R010 保留原执行检查点。
