---
module: central-hub-app-client
version: 1.0
date: 2026-11-26
tags: [app, transport, instance]
type: design_frontend
status: designed
requirement_cycle: R008
source_analysis: .dev-flow/R008/analysis/manifest.json
architecture_md_updates: true
---

# App 主动接入方案

> 关联设计：[中心服务](2026-11-26--central-hub-basic-backend.md)

## 1. 目标

BF101–106 与 BF301–305：原生宿主可显式启动中心接入，Flutter 通过平台通道交由原生启动，无需 App 监听固定端口；设备、应用、进程实例、连接代次分开；无授权流程。Flutter Dart 保留页面能力和通道，不建立中心 socket。BF203–204：按请求采集当前能力并在执行点拒绝过期页面；页面变化主动通知由 R009 交付。

## 2. 现状

Dart `Transport.bind` 返回可空 URI；Kotlin 同名接口返回非空 URI，`ControlPlane.start(port)` 使用其结果；Flutter MethodChannel 的 `plane.start` 返回解析后的 URI，当前原生插件按 authPolicy 组装。Dart 和 Kotlin 均有路由处理、scopeRevision 与最终页面 selector 校验。两个实现的连接式接口不能被当作现有长连接入口直接使用；保持 API/生命周期语义需要明确改造与迁移。

## 3. 方案总览

App 新增中心接入适配：启动配置提供中心地址、设备标识及名称、应用标识及名称；SDK 在进程级生成 instance_id，连接可反复重建；中心分配 generation。WebSocket 将请求映射至现有 RouteRequest/RouteResult；能力查询在 App 端当场采集，执行端保留 selector 校验。

🟢 原生 `HubClient`；🔵 原生 ControlPlane 启停及 eventBus 接入、Flutter bridge 参数；⚪ capability 实现；🔴 Dart 中心直连和授权装配。HubClient 为独立适配器，不把远端地址伪装成本地监听 URI。

```mermaid
graph TD
  H["«service» HubClient<br/>config ← 新增<br/>instanceId ← 新增<br/>generation ← 新增"]
  P["«service» ControlPlane<br/>dispatch<br/>eventBus<br/>lifecycle ← 改造"]
  B["«service» FlutterBridge<br/>startHub ← 新增<br/>stop<br/>channel"]
  C["«interface» Capability<br/>resources<br/>commands<br/>events"]
  A["«service» AuthManager<br/>authorize<br/>token<br/>approval"]
  D["«Module» Dart 中心直连<br/>删除"]
  B --> H
  H --> P
  P --> C
  style H fill:#4CAF50,color:#fff
  style P fill:#2196F3,color:#fff
  style B fill:#2196F3,color:#fff
  style C fill:#9E9E9E,color:#fff
  style A fill:#F44336,color:#fff
  style D fill:#F44336,color:#fff
```

```mermaid
graph TD
  subgraph L1[宿主]
    B[Flutter bridge]
  end
  subgraph L2[连接]
    H[HubClient]
    D[Dart 中心直连 删除]
    A[授权装配 删除]
  end
  subgraph L3[能力执行]
    P[ControlPlane]
    C[Capability]
  end
  B --> H --> P --> C
  style B fill:#2196F3,color:#fff
  style H fill:#4CAF50,color:#fff
  style D fill:#F44336,color:#fff
  style A fill:#F44336,color:#fff
  style P fill:#2196F3,color:#fff
  style C fill:#9E9E9E,color:#fff
```

图例：绿新增、蓝改造、灰不变、红删除；依赖方向从上到下，省略各宿主具体业务和传输库。原生 Kotlin/JVM 宿主直接调用 HubClient；Flutter 宿主经对应原生 plugin 接入，Dart 不创建中心连接。Web 暂不考虑。

## 4. 数据模型与接口

| 接口 | 语义 | 编号 |
|---|---|---|
| 显式开启中心接入 | 缺省不接入；中心地址无效可观察且不阻塞宿主 | BF101、BF301 |
| Identity 配置 | `device_id`, `device_name`, `app_id`, `app_name`；设备标识获取和平台能力待确定 | BF102 |
| 进程实例 | 单进程运行生成一次 `instance_id`，重连复用，重启变化 | BF102、BF104 |
| 传入请求 | instance_id、generation、request_id、method、path segments、body、selector | BF203、BF106 |
| 当前能力查询 | 每次从 App 现场读取一致时点快照；断线结果失败，不返回旧值 | BF204 |
| 最终执行 | 检查页面身份与 revision；失效明确错误，不执行 | BF203 |

### 页面生命周期线性化（BF203）

当前两端仅在查表时加锁，之后可能异步执行；不能视为竞态已解决。新增 page scope 执行租约：选中调用在 scope 状态锁内检查 `(capabilityId, pageId, revision)` 及 `OPEN`，通过时原子增加 in-flight 数；此时即为调用获准的线性化点。注销同锁内先将 scope 从 `OPEN` 标为 `CLOSING`、从可发现注册表移除并增加 registry revision，此后新请求一律返回 `page_capability_gone`。之前已获准的 handler 可完成，宿主需等待注销返回的 Future/Deferred 后再释放 handler 所需页面资源；最后一个租约在 `finally` 中释放后注销完成。非 page scope 不受此约束。

为避免 handler 内自注销死锁，关闭分两阶段：`closeBegin(scope, invocationId?)` 在 native 注册表锁内完成 `OPEN → CLOSING` 并立即返回 `closeId`，绝不等待租约；`closeAwait(closeId, invocationId?)` 单独等待完成。native 在执行租约分配时创建唯一 `invocationId`，通过 native→Dart 的 handler 回调参数传入，Dart 使用 Zone 在该回调及其异步链路内传播；Dart→native `closeBegin/closeAwait` 必须携带当前 invocationId。native 按 `closeId → scope` 和 `invocationId → scope` 校验：若该 invocation 仍持有该 scope 租约，`closeAwait` 立即返回 `scope_close_reentrant`，不会阻塞 MethodChannel 或等待自身；handler 返回后外层生命周期可不带该 invocationId 调用 `closeAwait` 等待真正完成。独立原生/Kotlin/Dart handler 在自身调用上下文使用等价 coroutine context/Zone 传播；无法证明非重入时不得阻塞等待而是返回可识别错误。仅当 handler 实际终止时在 `finally` 释放租约；连接断开或 Future 取消本身不证明 handler 已停止；传输超时不表示已获准 handler 被取消或未执行，中心返回状态未知且不重试。宿主在 closeAwait 成功前不得释放在途 handler 使用的资源。

### 能力快照一致性（BF204）

新增与状态查询分开的 `capabilitySnapshot()`：两端在同一 registry 锁下复制不可变声明、scope/pageId 与 revision，记录 `registryRevision` 后立即释放锁；不调用任何 `cap.state()`，所以不把异步聚合的状态混进能力快照。发送可序列化副本即可；该快照的线性化点是持锁复制时刻，之后页面退出由执行租约判过期。中心把它作为专用 `snapshot` 请求的响应，而不是把现有 `/hello` 整体当作原子快照。保存和读取此 revision 必须与注册/注销变更在同一个锁/串行执行器内。

Flutter Android 跨 MethodChannel 注册采用幂等 prepare/commit：Dart 为每次注册创建不复用的 `registrationId`，先把可执行 handler 安装到本地 `PREPARED` 表，随后调用 native `register(registrationId, declaration)`。native 在持锁校验 key 和 registrationId 后原子提交 registry，携带该 registrationId 的调用从提交点开始可直接命中 Dart 已准备的 handler；成功响应后 Dart 标记 `ACTIVE`。native 同 registrationId 重试返回原提交结果，参数不一致拒绝；同 key 不同 registrationId 不覆盖已有条目。commit 是 snapshot 可见的唯一生效点，所以成功返回前的并发调用也能运行。

Dart→native 的 `events.emit` 必须携带 engineEpoch 和该次注册专属、不可复用的 eventToken（或等价 registrationId）；native 在同一注册表锁内同时核对 scoped key、epoch 和当前注册 token，再投递事件。同 key 注销后重新注册产生新 token，迟到旧事件明确拒绝，不可投递到新注册。旧二进制没有 token 时仅保留迁移兼容行为，不能声称具备此隔离；新版本双端原子迁移及真实 MethodChannel barrier 测试是交付条件。

若 channel 返回或超时不能证明 commit 未发生，Dart **保留 handler** 并调用 `resolveOrAbort(registrationId)`，或幂等重试同一 register；不得仅凭普通查询结果 `absent` 删除 handler。`resolveOrAbort` 与 register 必须在 native 同一 engine-scoped 锁内序列化：若已经提交则返回 `committed`；若尚未提交，则原子写入该 registrationId 的 `ABORTED` tombstone 后返回 `aborted`。迟到的 register 必须在相同锁内先检查 tombstone 并拒绝提交，因此 `aborted` 才是 Dart 可以安全移除 PREPARED handler 的终态。请求重试同一 id 获得相同结果；同 key 的其他 registrationId 不受该 tombstone 影响。tombstone 保存到该 engine detach，不在运行期自行淘汰；每 engine 设有界登记总量，触顶拒绝新注册并返回 `registration_limit`。若无法保存新 tombstone，resolveOrAbort 返回 `indeterminate` 而非 `aborted`，Dart 保留 PREPARED handler 直至确认终态；detach 可以结束注册解析，但不能证明已提交注册的在途 handler 终止，仍须遵循调用确认屏障；不能提前淘汰仍可能收到迟到消息的 ID。

引擎 detach 时 native 按 engine ID 隐藏其注册并拒绝新租约；已获租约的 handler 须确认完成或对应执行环境确已终止后才释放，channel 关闭或 Future 取消不能证明副作用停止。无法确认时向调用方返回结果未知、不重放，并隔离待清理资源；新 engine 带新 epoch，旧 epoch 的迟到 channel 消息被拒绝。查询在引擎断线或结果不可确定时返回明确不可用，不能拼接缓存。注销通过上述 `closeBegin` 标记并从 registry 隐藏；`closeAwait` 完成后才删除对应 Dart handler。native 调用通过 registrationId 路由而不是只按 capability 名称查表，过期/未知 id 返回可识别失效错误。注册声明提交后不可原地改变；变化通过关闭/注册产生新 revision。`/state` 和传统 `/hello` 不保证原子 capability 快照。

设备标识由宿主显式提供；SDK 不获取系统硬件标识，不把各应用独立生成的 ID 冒充同一设备 ID。宿主可选择把开发设备标识写入自己的配置，未提供时启用失败并反馈缺失字段；应用标识亦由宿主提供。这样不同项目运行于同一设备时是否分组由宿主配置决定，避免系统权限与跨应用沙箱差异带来的虚假归并。

### 启动和关闭决策

SDK 构造自身不启动任何调试服务。保留 `ControlPlane.start(port)`/Dart HTTP start 表示宿主显式选择 legacy HTTP 监听，新版本 HTTP 路由无鉴权；原生 `HubClient.start(config)` 表示显式选择中心模式，持有原生 ControlPlane 并调用其 dispatch 和 eventBus，不借用 `Transport.bind` 伪造本地 URI。两种模式不相互隐式启动。`HubClient.start` 表示后台连接循环已建立，不等待连接成功；状态通过原生通道事件/只读状态暴露。Flutter 的 `plane.startHub` 创建或取得原生 ControlPlane 并启动原生 HubClient，不调用 HTTP `plane.start`；未实现平台明确失败，不回退 Dart socket。实例 ID 由原生安全随机源生成 16 字节、编码为 32 位小写十六进制；同一进程重连复用，重启重新生成，随机源失败显式报错。

共享 plane 的 owner 独立于 engine，拥有独立 scope 和串行生命周期锁。acquire 在锁内登记 engine 引用并创建或加入唯一 plane；创建失败回滚引用并告知等待者。同进程同 plane 最多一条中心连接；首个 start 确定配置，同配置的其他 engine 加入，不同配置返回 `hub_config_conflict` 且不改变现有连接。单个 engine stop 仅释放其连接引用，不影响其他引用；最后引用退出时锁内标记 closing 阻止新加入，可以关闭网络，但只有全部租约均有 handler 已完成或执行环境确已终止的证据后，才能释放相应资源和 plane。无法确认时保持 closing、隔离未确认资源并返回待清理，不伪称已释放。service-owned plane 与连接由 service 管理，plugin 只清理自己注册和订阅，不可擅自关闭；无管理权时明确失败。同 engine 重复或并发 start 返回 `hub_already_started` 且不重复计数；每次 start 使用不复用 operationId，stop 使其失效，状态查询和事件携带 engineEpoch、operationId 及握手后 generation；未握手状态也以 operationId 拒绝上一轮迟到事件。engine attach 时由原生分配 epoch，启动前注册经 `engine.describe` 获取；重建产生新 epoch。R008 自身必须实施与验收以上契约，R010 作为后续跨平台设计同步而非执行前置。

## 5. 核心流程

显式启动→生成实例 ID→连接中心→握手后响应中心的快照查询→处理查询/调用→断线取消在途及重连→连接恢复重登→显式 stop 时取消退避和连接。迟到旧代次响应不能回写新连接；应用重启实例 ID 改变。初次失败不得卡住业务线程。

```mermaid
sequenceDiagram
  participant S as 宿主
  participant C as HubClient
  participant P as ControlPlane
  participant H as 中心
  S->>C: 显式 start(config)
  C->>H: 建立连接并注册实例
  H-->>C: welcome(generation)
  H->>C: request(selector, generation)
  C->>P: dispatch(request)
  alt 页面仍有效
    P-->>C: 返回调用结果
    C-->>H: response
  else 页面已退出
    P-->>C: page_capability_gone
    C-->>H: 明确失效错误
  end
  S->>C: stop
  C->>H: 关闭连接并停止重连
```

## 6. 技术决策

采用双向通道而非每 App 监听；Kotlin/JVM 和 Android 使用 OkHttp 4.12.0 WebSocket（Apache-2.0，见 [OkHttp 4.12.0 README](https://github.com/square/okhttp/tree/parent-4.12.0)），其他原生平台使用各自原生实现；Flutter Dart 不使用 `dart:io` WebSocket 连接中心。依赖解析和实际构建仍须验证。原生 HubClient 消费公开 dispatch 和 eventBus，不用更改 HTTP transport 的 URI 合约。SSE 事件使用中心订阅帧映射 eventBus；App 主动上报能力变化属于后续 R009，第一阶段仅响应实时查询。

| Decision ID | Type | Must Plan | Source | Blast Radius |
|---|---|---|---|---|
| DEC-R008-02 | protocol | yes | BF101、BF203、BF204 | 原生 HubClient、Flutter bridge、中心帧及 fixtures；移除 Dart 中心直连 |
| DEC-R008-03 | lifecycle | yes | BF102–105、用户身份规则 | 显式配置、实例 ID、连接代次、宿主生命周期 |
| DEC-R008-04 | consistency | yes | BF203–204、设计审查 D2/D4 | registry 同锁快照、页面执行租约、注销 API、Flutter channel |
| DEC-R008-01 | architecture | yes | BF302、用户删除鉴权 | App core、plugin 授权装配及旧公开 API/fixtures |

## 7. 验收标准

同设备多个项目、同 app 多实例可区分；Flutter Android 与电脑原生宿主可同时连接并分别选择；网络重连实例不变且旧代次失效；进程重启实例改变；未启用零连接；无鉴权；查询快照实际来自目标 App；页面竞态不得误执行；最后使用者显式 stop 后无重连。真实 Flutter 双 engine 需验证共享连接和 detach 在途屏障；其他目标原生平台的实现及验收由 R010 跟踪，不得虚称已实现。

## 8. 暂不实现

主动页面变化推送留待第二阶段；依赖解析及跨端互通须在实施阶段验证，设计仍须通过独立审查。
