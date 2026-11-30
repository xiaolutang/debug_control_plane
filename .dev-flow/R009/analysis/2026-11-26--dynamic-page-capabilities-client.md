---
module: dynamic-page-capabilities-app
version: 1.0
date: 2026-11-26
tags: [app, registry, notification]
type: design_frontend
status: designed
requirement_cycle: R009
source_analysis: .dev-flow/R009/analysis/manifest.json
architecture_md_updates: false
---

# App 页面变化信号设计

> 关联设计：[中心同步](2026-11-26--dynamic-page-capabilities-backend.md)

## 1. 目标

BF205、BF207：原生 App 的 capability registry 在页面进入、退出、声明/schema 变更时经原生连接向中心主动发 revision 失效信号；Flutter Dart 仅经平台通道提交页面声明与 handler，不建立中心连接；BF206 保持 R008 页面执行租约与 selector 的最终检查，并把动态工具身份传递完整。

## 2. 现状

Dart 与 Kotlin 现有 scopeRevision 和 scope changed 事件；R008 原生中心连接和原子 snapshot 的工作区实现尚未通过完整验收。Flutter Android 的注册通过 MethodChannel 在 Kotlin registry 提交；R008 设计了 registrationId prepare/commit、resolveOrAbort tombstone 和 invocationId 传递，不能以 Dart 侧开始注册作为 native 的生效点。

## 3. 方案总览

🟢 capability 变化待发队列；🔵 原生 registry、原生 HubClient 及 Flutter 页面通道；⚪ 框架 capability 声明类型。registry 变更成功时在同一序列化边界递增 revision 并加入队列；网络写入在锁外执行。队列仅含实例当前已提交 revision，允许按最大值合并；重连时丢弃旧 generation 队列并先完成完整 snapshot，再发送该代次的新变化。

```mermaid
graph TD
 B["«type» CapabilityDeclaration<br/>selector<br/>schema<br/>handler"]
 R["«service» Registry<br/>revision ← 新增<br/>scopes<br/>commit"] --> B
 R --> Q["«type» RevisionOutbox<br/>generation ← 新增<br/>maxRevision ← 新增<br/>dirty ← 新增"]
 H["«service» HubClient<br/>socket<br/>generation<br/>snapshot"] --> R
 H --> Q
 F["«service» FlutterBridge<br/>registrationId<br/>state<br/>invocationId"] --> R
 style B fill:#9E9E9E,color:#fff
 style R fill:#2196F3,color:#fff
 style Q fill:#4CAF50,color:#fff
 style H fill:#2196F3,color:#fff
 style F fill:#2196F3,color:#fff
```

```mermaid
graph TD
 subgraph L1[传输和桥接]
 H[HubClient 🔵]
 F[FlutterBridge 🔵]
 end
 subgraph L2[注册表]
 R[Registry 🔵]
 Q[RevisionOutbox 🟢]
 end
 subgraph L3[框架契约]
 B[框架声明类型 ⚪]
 end
 H --> R
 H --> Q
 F --> R
 R --> Q
 R --> B
 style B fill:#9E9E9E,color:#fff
 style R fill:#2196F3,color:#fff
 style Q fill:#4CAF50,color:#fff
 style H fill:#2196F3,color:#fff
 style F fill:#2196F3,color:#fff
```

图例：🟢 新增、🔵 改造、⚪ 不变；省略框架工具与配置，箭头由调用方指向依赖方。

## 4. 数据和接口

`capabilitiesChanged` 字段与中心设计同构：`hubProtocol=2`, `type`, `instanceId`, `generation`, `registryRevision`。App hello 使用版本 2；只支持版本 1 的旧 Hub 必须在握手拒绝，禁止循环重试已知不兼容版本并报告不兼容。revision 和 `snapshotResult.registryRevision` 由同一 registry 产生；Flutter Android 以 Kotlin native registry commit 为准，Dart PREPARED 或失败/ABORTED 不得发送“已提交变化”。App 不需先经 AI 请求即可发信号。单个 engine 显式 stop 只撤销其使用权，不得取消其他 engine 共用的连接、outbox 或重连；owner 的最后一个连接引用释放或 service 明确停止连接后，本连接才停止发送与重连。

| 接口 | 实现端编号 | 消费端编号 | 约束 |
|---|---|---|---|
| registry commit/revision | BF205、BF207 | BF205、BF207 | 同锁推进安全整数；耗尽时关闭中心连接、拒绝新增及旧调用、允许销毁且不回绕，进程重启生成新实例后恢复 |
| capabilitiesChanged | BF205 | BF205、BF207 | 当前 socket、instance、generation；写失败关闭连接 |
| snapshotResult | BF207（沿用 R008） | BF205、BF207 | 声明和 revision 同锁原子读取 |
| 页面 selector 与 lease | BF206（沿用 R008） | BF206 | 最终执行检查与过期错误不变 |

R008 的执行租约语义不改变：在 `OPEN` 下取得租约视为执行获准；关闭使后续旧 selector 拒绝，已获准 handler 完成或失败后才完成关闭，不把已执行操作自动重试。

## 5. 核心流程

```text
页面创建/关闭
  -> registry 提交变更及 revision
  -> HubClient 接收变更并排队
  -> 中心收到失效，安排通知对应会话
  -> 同时重新请求当前 snapshot
```

断线时不把旧连接代次的待发数据交给新连接；重连先响应完整 snapshot，再处理并发变化，任何发生在 snapshot 之后的 revision 都须保持可观察，不能因清理队列被丢弃。注册与响应丢失、tombstone、自注销跨 channel 同 R008，须新增变化通知 barrier 测试。

先安装提交观察者，在 registry 同一锁内记录基线 revision、复制快照；普通或重连快照的响应绝不清除当前代次的待发信号，只有相应事件已成功写入当前 socket 后才能确认该发送水位，期间更高水位仍保留。允许重复事件：即使某会话主动快照先于信号到达，其他同实例会话仍须收到失效提示。观察者安装、快照复制、发送及确认各间隙发生提交都必须可观察；网络写入失败则关闭当前连接触发重连。单 engine stop 不影响仍有使用者的共享 outbox；最后引用 stop 或 service 停止连接时取消该连接的队列与重连，旧 socket 的异步工作和迟到确认不可写入新 socket 或更改新 generation 水位。

```mermaid
sequenceDiagram
 participant P as 页面
 participant R as Registry
 participant Q as Outbox
 participant H as Hub
 P->>R: commit 注册或关闭
 R->>R: 同锁更新声明与 revision
 R->>Q: 同锁记录最大待发 revision
 Q->>H: capabilitiesChanged
 H-->>Q: 当前 socket 写入成功
 Q->>Q: 仅确认已成功发送的水位
 alt 网络发送失败
 Q->>H: 关闭连接；重连后完整快照
 else 同时有快照
 H->>R: snapshot
 R-->>H: 同锁复制声明和 revision
 Q->>Q: 快照不清待发信号
 end
```

## 6. 技术决策

修改通知只携带 revision，完整声明始终按 R008 snapshot 取得；无须序列化并维护多种差分操作。各原生实现复用各自的事件流/协程，Flutter Dart 只提供页面 handler，但必须证明回调与 snapshot 同一提交序，避免错序或锁内 await 网络。

| 决策 | 理由 | 必须进入规划 |
|---|---|---|
| DEC-R009-04 同锁记录水位、锁外发送 | 防止 snapshot 与提交交错丢变化 | 是，原生 registry 与真实 Flutter 通道 barrier 测试 |
| DEC-R009-05 Native commit 为 Flutter 生效点 | 避免 prepare/abort 产生虚假通知 | 是，真实 MethodChannel 联测 |

Decision Items：

| ID | Type | Must Plan | Source | Blast Radius |
|---|---|---|---|---|
| DEC-R009-04 | concurrency | yes | BF205/BF207 | 原生 registry 与原生连接、Flutter 页面通道 |
| DEC-R009-05 | protocol | yes | BF205/BF206 | Flutter MethodChannel 与 native registry |

不新增第三方依赖，继续使用 R008 确定的连接和桥接库。

## 7. 验收

Flutter Android 页面和 Kotlin 原生页面进入/退出及 schema 变更后由原生连接主动发当前 revision；预注册失败、channel 返回丢失和 tombstone 拒绝不产生虚假提交；重连、snapshot 并发变化、旧代次消息及用户 stop 均符合中心约束。真机设备不在场时需明确 deferred，不用模拟器结果冒充。

| 条件 | 可执行验证 |
|---|---|
| 原生 commit 与 snapshot 一致 | Kotlin registry 测试比较 revision、声明及信号；Flutter 使用真实平台通道 |
| 快照与事件确认竞态 | barrier 分别插入提交，验证快照不清信号、更高 revision 保留并最终发送；两会话中一个先主动查询不影响另一会话通知 |
| Flutter 原生提交和失败 | example 宿主真实 MethodChannel 测试，失败与 abort 无虚假通知 |
| 共享连接与耗尽 | 真实双 engine 中 A stop 后 B 注册页面仍向 B 绑定会话发通知；最后引用 stop 才停止连接；revision 耗尽后断线拒绝旧调用、允许销毁且不回绕 |

## 8. 暂不实现

后台自动恢复不支持 MCP list_changed 的客户端 UI、应用退出跨进程自动绑定和授权流程均不在范围。本设计须通过独立审查后方可规划。
