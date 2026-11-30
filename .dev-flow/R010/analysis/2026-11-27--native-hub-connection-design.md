---
module: native-hub-connection
version: 1.0
date: 2026-11-27
tags: [native, flutter, hub, mcp]
type: design_backend
status: designed
requirement_cycle: R010
source_analysis: [S01-native, S02-bridge, integration]
architecture_md_updates: true
---

# 原生中心连接与动态能力设计

> 关联设计：[测试设计](2026-11-27--native-hub-connection-test.md)

## 1. 目标

- BF401–BF406：宿主显式启停原生连接，区分设备、应用、进程实例和连接代次；故障可恢复，不重放结果未知的操作。
- FF401–FF403：Flutter 通过平台通道传递配置和页面能力，注册与关闭使用可验证的身份和租约；Dart 不建立中心连接。
- BF407–BF409：原生能力提交产生版本；中心按实例同步快照并仅通知绑定该实例的 MCP 会话。
- 无鉴权；本方案同时保留 R008 的多项目、多模拟器与 R009 的页面动态发现。Web 不纳入；目前 Flutter 插件仅有 Android，iOS 与桌面不能标记为已实现。

## 2. 现状分析

Kotlin core 已有 ControlPlane，Flutter Android 插件已有 MethodChannel 和 Dart capability bridge；Python 已有 MCP adapter。工作区中 hub、原生客户端及桥有未完成实现，不能视作通过验收。现有 Dart HTTP 能力与页面 handler 不是中心 socket，可按迁移规划保留；旧鉴权及纯 Dart hub 直连须按 R008/R009 重审后的迁移顺序删除。现有双 engine 共享 plane 时 owner 提前 detach 的风险见 `../evidence/multi-engine-plane-lifecycle-risk.md`，不能以单 engine 测试代替验收。

## 3. 方案总览

目录标记：🔵 `kotlin/` 原生 registry 与 hub client；🔵 `flutter_debug_control_plane/` 启停与页面桥；🔵 `python/debug_control_plane/hub/` 实例镜像与 MCP 会话；🔵 `PROTOCOL.md` 和 `fixtures/` 协议；🔴 纯 Dart hub 直连目标；⚪ 业务 App 只消费公开接口。

```mermaid
graph TD
 Bridge[«Component» Flutter 桥<br/>engine / registration / handler]
 Native[«service» 原生控制面<br/>registry / revision / lease]
 Bridge --> Native
 Native --> Link[«service» 原生连接<br/>instance / generation / requests]
 Link --> Hub[«service» 中心<br/>instance / snapshot / revision]
 Hub --> Session[«service» MCP 会话<br/>binding / epoch / notifications]
 style Bridge fill:#2196F3,color:#fff
 style Native fill:#2196F3,color:#fff
 style Link fill:#2196F3,color:#fff
 style Hub fill:#2196F3,color:#fff
 style Session fill:#2196F3,color:#fff
```

```mermaid
graph TD
 subgraph L2[接入与执行]
 Bridge[Flutter 平台桥]
 Native[原生控制面]
 Link[原生连接]
 end
 subgraph L3[中心与客户端]
 Hub[中心实例同步]
 Session[MCP 会话]
 end
 Bridge --> Native
 Native --> Link
 Link --> Hub
 Session --> Hub
 style Bridge fill:#2196F3,color:#fff
 style Native fill:#2196F3,color:#fff
 style Link fill:#2196F3,color:#fff
 style Hub fill:#2196F3,color:#fff
 style Session fill:#2196F3,color:#fff
```

图例：灰色不变、蓝色改造、绿色新增、红色删除；图中省略外部业务宿主、协议 fixture、构建与测试代码。箭头指向依赖；上图描述运行时关系，下图描述模块调用方向。业务宿主通过公开接口调用 SDK，本包不修改其业务代码。

Flutter 与原生宿主共享同一原生 registry 和连接；Flutter 通过 channel 注册 handler，不开网络连接。fallback plane 的 owner 必须独立于 engine，按 engine 原子 acquire/release：某 engine detach 只撤销其注册与订阅，最后一个使用者退出后才按序停止自有 plane。service-owned plane 由 service 管理，plugin 不得停止；并发创建、失败回滚及 engine 重建有明确状态。中心路径不依赖旧 auth channel；legacy HTTP 迁移前若仍依赖 engine channel，detach 必须明确失效或转移，不得使用失效 channel。每个 engine 的注册与回调必须以 engine epoch 和 registration ID 隔离，旧二进制不带事件 token 的行为属于迁移限制，不能声称已具备隔离。

## 4. 数据模型与接口

| 模型/接口 | 实现端编号 | 消费端 | 契约 |
|---|---|---|---|
| 连接配置与 start/stop | BF401、BF405 | FF401 / 原生宿主 | 中心地址和设备、应用信息；显式启停；停止后旧异步结果不能复活连接 |
| 实例登记/hello | BF402、BF403 | 中心 | deviceId、appId、进程稳定随机 instanceId；中心每次连接赋新 generation；标识用于路由而非鉴权 |
| 请求/响应 | BF406 | 中心会话 | requestId 关联当前 generation；断线拒绝旧响应；副作用结果未知不自动重放 |
| 页面注册/注销 channel | FF402、FF403 | 原生 registry | engineEpoch、registrationId、scope/page、invocationId；注册不确定时保留 handler，幂等解析或安全中止 |
| 快照及变化提示 | BF407、BF408 | 中心 | registry 内容与单调 revision 同一提交序；信号携实例、generation、revision；断线重连全量同步 |
| tools/list 与 list_changed | BF409 | MCP 客户端 | 会话绑定实例与 binding epoch；只通知绑定目标；通知为重新查询提示，不含快照 |

registry 在同一锁内提交内容、递增 revision 并捕获一致快照；关闭先隐藏能力、拒绝新租约，再等待在途调用，handler 内自等待返回可识别重入错误。声明不可原地修改，通过关闭和重新注册产生新版本；revision 必须是协议安全整数，溢出时拒绝新提交但允许销毁。中心按实例和 generation 串行合并刷新，记录最大目标 revision，单次刷新在途；刷新期间新变化置 dirty。在实例锁内提交前核验 generation，且 `snapshotRevision >= observedRevision`（收到事件的最大 revision）与 `snapshotRevision >= committedRevision` 均成立，否则丢弃并重新获取，失败标不可用。例如已提交 5、观察到 7、快照返回 6 时必须丢弃 6，不能把它标为当前。实例快照与单个会话绑定独立：主动查询返回前还须复核会话 binding epoch 与 generation，旧异步结果丢弃。客户端不处理通知时，每次 tools/list 主动取当前一致快照，超时或不一致明确失败，不返回过期缓存；过期工具明确失败并提示刷新。

收到有效变化事件即对当时绑定目标实例的每个会话独立标记 dirty，不等待快照完成；事件通知水位与快照水位分离。每会话固定 200 ms 合并窗口，后续事件不得延后窗口；正常连接、调度及时且发送队列可用时，收到事件最迟 3 秒发出提示，持续变化按有界窗口再次发送。每会话最多一个待发送失效项且串行发送；队列无法保证投递或写失败时保留 dirty 并关闭该 MCP 会话，不静默丢弃。切换绑定、校验 epoch 和实际发送均进入同一个会话串行队列，顺序决定通知所属绑定，避免校验后切换再发送的竞态；切换递增 epoch 并丢弃旧绑定的异步结果和通知。同实例重连以新 generation 重取快照并通知仍绑定会话，中心重启断开 MCP，会话重连后重新选择目标。若某会话先主动查询，也不得清除其他会话尚未发送的变化提示。

注册确定性协议：原生在 engine attach 时生成不复用的 engineEpoch，Dart 经 `engine.describe` 取得，Dart 为每次注册生成不复用的 registrationId 并先安装 PREPARED handler；原生在 engine-scoped 锁内检查 tombstone、声明和 scoped key，并以 registry 插入作为提交点。注册可先于中心连接启动，后续 `startHub` 返回相同 epoch；engine 重建产生新 epoch，旧 epoch 一律拒绝。相同 ID 相同声明重试返回原结果，参数不同或同 key 不同 ID 不覆盖；提交后、响应前的调用已可到达 PREPARED handler。响应丢失时 Dart 保留 handler 并调用 `resolveOrAbort`：同锁内已提交返回 committed，未提交先持久保留 ABORTED tombstone 再返回 aborted；迟到注册在相同锁内拒绝。tombstone 到 engine detach 才清理，每 engine 有界；无法保存时返回 indeterminate，handler 保留至终态或 detach。关闭调用先隐藏并阻止新租约，等待已获租约完成后才释放 handler，异步自关闭返回重入错误供外层稍后等待。

共享 plane 的所有者持独立 scope 和串行生命周期锁，acquire 在锁内先登记 engine 引用，再对尚无 plane 的状态创建或加入同一创建结果；创建失败回滚此次登记并通知所有等待者。同一 plane、同一进程最多一个中心连接：首个 start 确定配置并持有连接引用；同配置的其他 engine 加入现有连接，不同配置返回 `hub_config_conflict` 且不改变现有连接。同一 engine 重复或并发 start 返回 `hub_already_started`，不额外增加引用。每次成功发起 start 使用不复用的 operationId，stop 使当前 operationId 失效；握手前尚无 generation 的状态事件也携带 operationId，Dart 只接受当前 engineEpoch 和 operationId 的状态，握手后再核对 generation。单个 engine stop 仅撤销其连接引用；还有引用时保持连接及其他 engine 注册，最后引用退出才停止 owner 持有的连接。service-owned plane/连接由 service 明确提供并控制，plugin 不得关闭；未提供连接且 service 不授予管理权时明确失败。并发 start 和失败均回滚各自引用，不让相同 instanceId 的多个连接争抢 generation。

detach 在线性化点标记 engine 不可再登记并隐藏其 registry entries，拒绝新租约。已经执行的 handler 若能确认完成则释放对应租约；channel 断开或 Future 取消不证明副作用停止，无法确认时调用向中心返回 `result_unknown`、不重放，租约与该 handler 关联资源进入隔离的未确认状态，禁止把其结果投给新 engine，也不得声称已安全释放。只有 handler 完成确认或宿主确认对应执行环境确已终止后才能释放；若无法确认，关闭返回可观察的未完成状态，不能因超时伪造完成。其余 engine 不受影响。最后一个 engine 引用退出时标记 closing 阻止新加入，按上述屏障清理后才停止 owner 持有的 plane 和独立 scope；不能确认时保持不可用与待清理状态。engine 重建使用新 epoch，旧 epoch 消息拒绝；并发 acquire/release、创建失败和最终关闭须通过状态机测试，旧 auth channel 的处置随 legacy 迁移验证。

原生连接在 registry 同一锁内安装观察者并记录基线 revision；注册/注销提交同时更新该连接当前 generation 的最大待发送 revision，网络写入在锁外。初始与重连 snapshot 同锁复制声明和 revision，但绝不清除待发送信号；仅当前 socket 成功写入后确认对应发送水位，发送期间更高的 revision 保留并继续发送。重连丢弃旧 generation 的发送任务并重新安装观察者与获取全量快照，stop 使旧任务失效，旧 socket 的迟到结果不可操作新连接；写失败关闭连接。测试在观察者安装、snapshot 复制、信号发送及确认之间分别插入并发提交，证明最终变化可被中心和全部绑定会话观察。

revision 达协议安全整数上界时进入不可恢复的耗尽状态：关闭中心连接、拒绝新增注册及旧能力调用、允许清理销毁，绝不回绕；重启应用以新实例恢复。非法字段或未知帧按协议错误关闭连接；变化信号写失败关闭该 App 连接并由连接生命周期触发恢复，不能保持旧视图在线。

静默失活检测由中心对每连接发送 WebSocket ping，间隔不大于 10 秒，并以收到对应 pong 更新最后存活确认；从最后确认起到 30 秒时仍未确认则撤销路由、终止该 generation 的在途请求并关闭连接。收到关闭或传输错误时立即撤销资格，不等定时器；以单调时钟实现并用可控时钟验证边界。心跳不将 instanceId 当凭证。

## 5. 核心流程

```mermaid
sequenceDiagram
 participant F as Flutter Dart
 participant N as 原生 registry/连接
 participant H as 中心
 participant M as 已绑定 MCP 会话
 F->>N: 准备 handler 并注册（engine/registration）
 N->>N: 原子提交声明与 revision
 N-->>F: 注册结果
 N-->>H: 当前 generation 的变化提示
 H-->>M: 按固定窗口发送 tools/list_changed
 H->>N: 请求一致快照（可并发进行）
 N-->>H: 快照与 revision
 H->>H: 校验代次并提交实例视图
 M->>H: tools/list
 alt 断线或旧代次结果
 H-->>M: 目标不可用或保持待刷新
 else 关闭页面
 F->>N: 隐藏并等待在途租约
 N-->>H: 新 revision
 end
```

事件水位与快照水位独立；图中通知和快照可并行，绝不让持续变更阻塞通知。tools/list 自行请求当前快照。

## 6. 技术决策

| 决策 | 原因 |
|---|---|
| 原生维护到中心的长连接 | 应用不监听固定端口，Flutter 与原生能力共用身份和执行控制 |
| 原生 registry 是 revision 真相源 | 页面通道与原生能力共享一致提交顺序 |
| 会话收到变化提示后重新查询 | MCP 客户端能力不同，避免通知负载变成另一份真相源 |
| 保留 adapter 为会话入口 | 中心统一维护多实例和会话绑定，不要求 App 自身实现 MCP server |
| 无鉴权 | 按用户确认的开发网络模型；设备/实例标识仅用于路由 |

依赖使用项目现有 Kotlin coroutine/OkHttp、Flutter MethodChannel、Python MCP/WebSocket；具体版本和线格式以实现及 `PROTOCOL.md`、fixtures 同步确定。工作区架构宪法已写入 Flutter 原生连接与共享 owner 约束，BF018 的正式提交门禁尚未完成；迁移完成时须移除旧鉴权实现及公开接口。

| Decision ID | Type | Must Plan | Source | Blast Radius |
|---|---|---|---|---|
| DEC-R010-01 | architecture | yes | 用户原生连接决定、BF401、FF401 | 架构宪法、各平台 plugin、公开 API、协议与接入文档 |
| DEC-R010-02 | lifecycle | yes | FF402–403、多 engine 风险证据 | 控制面 owner、engine 注册、handler 和通道清理、测试 |
| DEC-R010-03 | protocol | yes | BF407–409、R009 | registry、原生连接、中心、MCP、fixtures 和 CI |
| DEC-R010-04 | platform-dependency | yes | 其他原生平台交付与官方 API 文档 | Darwin Foundation、Windows WinHTTP、Linux libsoup 3、各平台构建与 CI |

平台连接实现按以下原生接口规划：iOS/macOS 采用 Foundation `URLSessionWebSocketTask`，Windows 采用 WinHTTP WebSocket，Linux 采用 libsoup 3 异步 WebSocket；这些是连接实现的选择，不新增 Dart 中心 socket。平台构建任务必须声明并检查实际 SDK/部署版本，不能满足时返回可识别不支持错误；Linux 构建显式检查 `libsoup-3.0` 和 `pkg-config`，Windows 链接 `Winhttp.lib`，Darwin 检查 Foundation 接口可用性（iOS 13、macOS 10.15 起）。Linux 所有 libsoup 对象及回调使用明确的单一 GLib main context。接口依据及未验证事项见 `../evidence/native-transport-options.md`。这些选择仍需按各平台原生构建、真实中心互通、断线与资源释放测试验证，不能以 API 文档当作运行证据。

Windows stop 必须有界：状态转换和发起操作串行化，但不能等待静默对端的 pending receive 自然完成。正常关闭仅在满足 WinHTTP 并发约束时执行；有未完成操作时停止发起新操作，并通过关闭句柄取消挂起 I/O，协调 pending send 与 receive 的终止。异步句柄关闭后仍可能收到回调，连接上下文保持有效直至最终关闭通知和所有在途回调完成，再释放资源；重复 stop 幂等，迟到回调不得重启连接或访问已释放对象。以实际平台测试验证停止完成、回调屏障与资源释放。

工作区宪法已声明 Flutter 中心连接由原生实现创建维护、Dart 经通道提供配置与页面能力，以及共享 owner 独立于单个 engine、service 所有权归 service；BF018 正式门禁尚未完成。此变更不改变宿主显式启停与零业务依赖约束；按 R008 迁移步骤完成后，legacy HTTP 模式亦移除鉴权与对应公开接口。

### 迁移与能力归属

| 归属 | 与 R008/R009 的关系及顺序 |
|---|---|
| BF401–406 / R008 | R008 原生 HubClient、实例及会话路由保留；Dart HubClient 和双直连验收替换为原生路径，受影响分析、设计和计划已独立重审，实际实现与验收仍未完成。 |
| FF401–403 / R008 | R008 自身实施并验收 Flutter 注册、执行租约与共享 engine 生命周期；连接只由原生端发起。 |
| BF407–409 / R009 | R009 Kotlin registry 信号、中心刷新和 MCP 通知保留；受影响产物已按原生路径独立重审，实际动态通知尚未实现。 |
| wire 版本 | R008 v1 基础链路完成后，R009 切至 `hubProtocol=2`；v2 Hub 拒绝 v1 App，v2 App 对 v1 Hub 的版本不兼容明确报错并停止自动重连，不静默降级；协议字段及正反例 fixtures 原子更新并测试两方向混版。 |
| 旧接口/鉴权 | 先迁移所有调用方及测试，再删除旧 HTTP 鉴权实现、公开 auth API、适配器和文档；新路径不读取或发送凭证，历史 token 文件不自动删除。最终无鉴权包括保留的 legacy HTTP 模式，迁移前须标明旧代码仍在。 |

平台矩阵：Android Kotlin 宿主及 Flutter Android 是现有实现和本次真实设备验收路径；电脑端 Kotlin/JVM 原生宿主必须支持连接并与模拟器并存。Flutter iOS、macOS、Windows、Linux 原生插件当前未实现，不得以 Dart socket 替代，也不得标记已完成；在对应平台启动须返回可识别的原生实现不可用错误。各平台原生适配、构建和对应实际环境验收需列入交付任务，具体可运行证据不足时保持未完成；Web 不纳入。

影响范围还包括 Flutter plugin 的 `pubspec.yaml` 平台注册、README 与接入指南、公开 Dart/Kotlin API、Python MCP 入口、协议 fixture、跨语言 CI、旧 auth 调用方及发布构建。架构 DEC-R010-01：Flutter 中心 socket 的所有权属于对应原生宿主，Dart 仅通过平台通道提供配置和页面能力；DEC-R010-02：同进程共享 plane 的生命周期与 engine 解耦，service-owned plane 不由 plugin 销毁。架构工作区声明已写入且须完成 BF018 正式门禁；后续更新 feature-map 和调用方文档。

## 7. 验收标准

| 条件 | 验证 |
|---|---|
| 多设备/项目/模拟器正确区分 | 两个真实原生实例与两个会话互通，分别选择并调用；一个退出不影响另一个 |
| 原生连接与生命周期 | Flutter Android 真通道连接中心、停止和重连；断线后旧响应被拒且副作用不重放 |
| 页面动态更新 | 页面进入/退出/声明变化后，绑定会话在正常条件下固定 200 ms 合并、最多 3 秒获提示；持续变化及提前主动查询不丢其他会话通知 |
| 租约与 engine | 在途关闭、重入、注册丢回复及双 engine detach 通过真实通道和故障测试 |
| 可恢复性 | 重复/乱序/并发快照、断线重连及不处理通知客户端均收敛或明确不可用 |
| 无鉴权与迁移 | 新路径无鉴权；旧授权代码及 API 按经审查迁移计划移除并验证 |
| 静默失活和混版 | 可控时钟验证最后 pong 起最多 30 秒离线及关闭立即撤销；真实 v1/v2 双向混版拒绝且 v2 已知不兼容停止重连 |

## 8. 暂不实现

Web 暂不考虑。iOS 与桌面原生适配当前未实现，须进入本目标的实现及逐平台验收，环境缺失时保持目标未完成；不以 Dart 中心直连或 mock 单测替代。R008/R009 已完成受影响产物的独立重审，但尚未完成实际实现和验收；不能继承不匹配的旧 PASS。
