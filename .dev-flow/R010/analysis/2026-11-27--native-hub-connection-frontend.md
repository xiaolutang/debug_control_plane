---
module: native-hub-connection-flutter
version: 1.0
date: 2026-11-27
tags: [flutter, native, channel]
type: design_frontend
status: designed
requirement_cycle: R010
source_analysis: [S01-native, S02-bridge, integration]
architecture_md_updates: true
---

# Flutter 原生接入客户端设计草稿

> 关联设计：[中心与原生设计](2026-11-27--native-hub-connection-design.md)；[测试设计](2026-11-27--native-hub-connection-test.md)

本设计须随 manifest 登记并经独立设计审查；文档状态不表示审查或交付已通过。

## 1. 目标

FF401–FF403：Flutter Dart 显式请求对应原生宿主连接中心，并以平台通道提供页面声明和 handler；连接、实例身份、revision 与执行租约由原生端拥有。Dart 不创建中心 socket。页面变更最终由原生 registry 通知中心，失败时不可声称当前工具列表有效。

## 2. 现状分析

当前 plugin 仅声明 Android，已存在 bridge 的工作区代码和传统 HTTP API；其他原生平台实现与验证仍缺失。既有页面 handler 可以复用，纯 Dart hub 直连不是目标。新的公开接口属于目标契约，须在跨 RC 规划中对齐实际 API、兼容策略和代码，而不是把草稿视作已实现。

## 3. 方案总览

🔵 Dart bridge：页面 handler、准备态、channel；🔵 Android plugin：engine 生命周期、原生 registry；🟢 iOS/macOS/Windows/Linux plugin：对应平台原生连接与 channel；⚪ 业务页面通过公开 API 使用 bridge；🔴 Dart 中心 WebSocket。协议和中心职责见关联设计。

```mermaid
graph TD
 Dart[«Component» Dart bridge<br/>engine epoch / handler / 状态]
 Removed[«Module» Dart 中心 WebSocket<br/>删除]
 Dart --> Android[«Module» Android plugin<br/>channel / ownership / registry]
 Dart --> NewPlugin[«Module» 新原生 plugin<br/>channel / ownership / registry]
 Android --> Native[«service» 原生 hub client<br/>instance / generation / 请求]
 NewPlugin --> Native
 style Removed fill:#F44336,color:#fff
 style Dart fill:#2196F3,color:#fff
 style Android fill:#2196F3,color:#fff
 style NewPlugin fill:#4CAF50,color:#fff
 style Native fill:#2196F3,color:#fff
```

```mermaid
graph TD
 subgraph L2[桥接]
 Dart[Dart bridge]
 Android[Android plugin]
 NewPlugin[新原生平台 plugin]
 Removed[Dart 中心 WebSocket 删除]
 end
 subgraph L3[连接与执行]
 Native[原生控制面及连接]
 end
 Dart --> Android
 Dart --> NewPlugin
 Android --> Native
 NewPlugin --> Native
 style Removed fill:#F44336,color:#fff
 style Dart fill:#2196F3,color:#fff
 style Android fill:#2196F3,color:#fff
 style NewPlugin fill:#4CAF50,color:#fff
 style Native fill:#2196F3,color:#fff
```

图例：灰色不变、蓝色改造、绿色新增、红色删除；新增平台 plugin 以实现时各平台目录为准，删除节点不参与运行时调用。图省略外部业务页面、构建与测试；箭头是调用方向。engine、registration 和 invocation 均具不复用身份，detach 后旧消息不可投递到新 engine。

## 4. 数据模型与接口

| 接口 | 实现端 / 消费端编号 | 请求 | 成功 / 失败 |
|---|---|---|---|
| `engine.describe` | BF405 / FF401 | 无 | 返回原生 attach 时分配的正整数 `engineEpoch`；在任何注册前取得，支持先注册后 start；重建后 epoch 改变，旧消息拒绝 |
| `startHub(config)` / `plane.startHub` | BF401 / FF401 | `hubUrl`（ws/wss 且路径 `/app`）、`deviceId`、`deviceName`、`appId`、`appName`、不复用的 `operationId` | 接受启动返回与 describe 一致的 `engineEpoch` 和 operationId，不意味着已连接；同 engine 重复或并发 start 返回 `hub_already_started` 且不加引用；共享 plane 同配置加入，不同配置返回 `hub_config_conflict`；非法配置、平台无实现返回稳定错误；不启动 Dart socket |
| `stopHub()` / `plane.stopHub` | BF405 / FF401 | 当前 engine 身份 | 幂等停止此接入，旧连接回调不可复活；其他 engine 资源遵循共享 owner 契约 |
| `hubState()` / `plane.hubState` 与 `hubStateChanges` / `plane.hubStateChanged` | BF401、BF403 / FF401 | 查询当前 engineEpoch；结果与事件携 epoch、operationId、连接状态及已分配时的 generation | 状态为 stopped、connecting、online、offline、incompatible；过滤旧 epoch/operationId/generation，包括无 generation 的握手前事件；stop 后仅 stopped；不兼容停止自动重连 |
| `register(capability)` / `capability.register` | FF402 / BF407 | engineEpoch、registrationId、scope/page、声明 | 先安装 PREPARED handler；原生原子提交后返回 committed；同 ID 幂等，不同声明拒绝 |
| `capability.resolveOrAbort` | FF402 | engineEpoch、registrationId | committed / aborted / indeterminate；仅 aborted 或 detach 可释放未提交 handler；迟到注册受 tombstone 阻止 |
| `closeBegin` / `capability.closeBegin` | FF403 | engineEpoch、capId、scope/pageId、可选 invocationId（原生查所属 registration） | 隐藏新调用并返回 closeId；失效身份返回明确错误 |
| `closeAwait` / `capability.closeAwait` | FF403 | engineEpoch、closeId、可选 invocationId | 在途租约确认完成后成功释放；自等待返回 `scope_close_reentrant`；engine 销毁但执行未确认时返回待清理/结果未知，不伪称释放 |
| 原生调用 Dart handler | BF406 / FF402 | engineEpoch、registrationId、invocationId、selector、参数 | 返回结果或结构化失败；旧 epoch/registration/invocation 拒绝，结果未知不重放 |
| `events.emit` | FF402 / BF407 | engineEpoch、registrationId 或 per-registration eventToken、scope、事件 | 新版双端必须按注册代次原子匹配；同 key 重注册后的旧 token 拒绝，不投递给新 handler；旧二进制无 token 时明确兼容限制 |

平台无插件时公开 API 返回稳定 `unsupported_platform`，不捕获错误后退回 Dart socket；原生通道结果编码、实际方法参数和跨端错误 fixture 在计划及实现中冻结并验证。设备标识与实例标识用于路由，不是凭证。

## 5. 核心流程

```mermaid
sequenceDiagram
 participant D as Dart bridge
 participant P as 原生 plugin
 participant R as 原生 registry
 D->>D: 安装 PREPARED handler
 D->>P: register(engineEpoch, registrationId, declaration)
 P->>R: 同锁检查 tombstone 并提交
 R-->>D: 调用已提交 handler（可先于回复）
 P-->>D: committed
 alt 回复丢失
 D->>P: resolveOrAbort(registrationId)
 P-->>D: committed / aborted / indeterminate
 else 页面关闭
 D->>P: closeBegin / closeAwait
 P-->>D: 所有在途租约终态后释放
 end
```

## 6. 技术决策

| ID | Type | Must Plan | Source | Blast Radius | 决策 |
|---|---|---|---|---|---|
| DEC-R010-01 | architecture | yes | 用户原生连接决定 | Dart API、各原生 plugin、协议、文档 | 网络只由原生端发起 |
| DEC-R010-02 | lifecycle | yes | 双 engine 共享 plane 风险 | Android owner、各平台 engine 清理、测试 | 与 engine 解耦的 owner、逐 engine 身份及租约 |
| DEC-R010-03 | compatibility | yes | 用户平台范围及 R008/R009 | pubspec、旧客户端、CI、平台构建 | 未实现平台明确失败；逐平台实现与验收，不伪装支持 |

依赖各平台 Flutter plugin API 与原生网络实现，Flutter MethodChannel 双端字段和错误码必须有契约测试。现有 Kotlin core 可供 Android/JVM 使用；其他平台不得假定可直接运行 JVM，需各自原生适配。

## 7. 验收标准

Android 真机真实 engine 与中心互通；双 engine 交错 detach、注册响应丢失、旧 handler/selector、在途关闭及重入均通过。桌面原生宿主与模拟器并存且可选择；iOS、macOS、Windows、Linux 对应原生 plugin 分别构建并在相应环境验证连接、页面桥及动态更新；无环境时对应验收和整体目标保持未完成。更多故障场景及协议时限见测试设计。

## 8. 暂不实现

Web 本轮不纳入；不提供 Dart 中心直连。已声明原生平台的未实现适配不是完成项，不以 unsupported 错误替代实际交付。
