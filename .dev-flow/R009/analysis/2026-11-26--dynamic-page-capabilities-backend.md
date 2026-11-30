---
module: dynamic-page-capabilities-hub
version: 1.0
date: 2026-11-26
tags: [hub, mcp, notification]
type: design_backend
status: designed
requirement_cycle: R009
source_analysis: .dev-flow/R009/analysis/manifest.json
architecture_md_updates: false
---

# 中心能力变化与会话通知设计

## 1. 目标

承接 BF205–207：页面能力变化主动送达中心，中心维护实例视图并向受影响 MCP 会话发送工具列表变化通知；在重复、缺口、重连或不支持通知时提供一致性与手动查询兜底。R008 中心、实例及执行租约尚未交付，本设计以其已审查契约为依赖，不假定实现已验证。

## 2. 现状

现有 Python `CapabilityMirror` 根据 App `/hello` 和 `device_id` 缓存 capability；`McpServer` 在部分请求上下文发列表通知，不主动接收任意页面变化。R008 规划改成实例/连接代次、按会话 binding epoch 和实时 `snapshot`；R009 在此基础上补变化信号、合并及通知，不重新引入设备扫描或授权。

## 3. 方案总览

```text
App registry 提交 revision
        | capabilitiesChanged(instance, generation, revision)
        v
Hub 实例同步器 --- snapshot ---> App
        |
        +-- 绑定实例的 MCP 会话 A -- tools/list_changed --> AI A
        +-- 绑定实例的 MCP 会话 B -- tools/list_changed --> AI B
```

🟢 实例能力同步器（revision 与在途刷新）；🔵 hub App 通道及 MCP 会话；🔵 原生 registry、原生连接与 Flutter 页面桥；⚪ 框架 capability 声明类型。无业务依赖，App 不直接实现 MCP。

### 结构与依赖

```mermaid
graph TD
 H["«service» HubAppChannel<br/>instanceId<br/>generation<br/>transport"] --> S["«service» CapabilitySync<br/>observedRevision ← 新增<br/>committedRevision ← 新增<br/>valid ← 新增"]
 S --> A["«interface» AppRegistry<br/>revision<br/>snapshot<br/>declarations"]
 S --> M["«service» McpSession<br/>instanceId<br/>bindingEpoch<br/>notificationQueue"]
 A --> B["«type» CapabilityDeclaration<br/>selector<br/>schema<br/>handler"]
 style H fill:#2196F3,color:#fff
 style S fill:#4CAF50,color:#fff
 style A fill:#2196F3,color:#fff
 style M fill:#2196F3,color:#fff
 style B fill:#9E9E9E,color:#fff
```

```mermaid
graph TD
 subgraph L1[会话层]
 M["MCP 会话 🔵"]
 end
 subgraph L2[中心层]
 H["App 通道 🔵"] --> S["能力同步 🟢"]
 M --> S
 end
 subgraph L3[应用层]
 S --> A["应用注册表 🔵"]
 A --> B["框架声明类型 ⚪"]
 end
 style H fill:#2196F3,color:#fff
 style S fill:#4CAF50,color:#fff
 style A fill:#2196F3,color:#fff
 style M fill:#2196F3,color:#fff
 style B fill:#9E9E9E,color:#fff
```

图例：🟢 新增、🔵 改造、⚪ 不变；省略传输工具与配置，从会话向下阅读依赖。业务声明不依赖调试基础设施。

## 4. 数据模型与接口

| 项 | 字段/行为 | 功能 |
|---|---|---|
| `capabilitiesChanged` | `hubProtocol`, `instanceId`, `generation`, `registryRevision`；是失效信号，不承载增量 schema | BF205、BF207 |
| 实例同步状态 | `(instanceId,generation,committedRevision,observedRevision,view,valid)` | BF205、BF207 |
| 会话 | R008 的 `sessionId`, `instanceId`, `bindingEpoch`；通知排队附 epoch | BF205、BF206 |
| snapshot | R008 的 `snapshot`/`snapshotResult`，返回注册声明及 revision | BF205、BF207 |
| MCP | `notifications/tools/list_changed` 无工具列表；客户端另行 `tools/list` | BF205 |
| 工具调用 | R008 binding_epoch + 页面 selector/revision + 执行租约 | BF206 |

`registryRevision` 为当前 App 进程注册表单调非负整数，注册、注销以及通过关闭再注册改变 schema 时在同一个注册表序列化边界递增；不引入原地修改 API。新进程新实例从零起。编码为 JSON 安全整数 0..9007199254740991，达到上界后注册表进入 fail-closed、拒绝新增注册并关闭中心连接，仍允许本地页面关闭和销毁，旧调用不可再获准；不回绕，须重启 App 产生新实例后恢复；字段缺失、非整数、越界或错误类型作为协议错误关闭该连接。中心不跨 instance 或 generation 比较 revision；单帧只声明已提交的 revision，不带增量；字段和非法帧通过跨语言 fixtures 固化。事件绑定当前 socket 与中心分配 generation；未知消息类型按 R008 协议错误规则处理，握手机制沿用 R008 而版本号升为 2，不静默降级。

## 5. 核心流程

中心收到当前 generation 的变化，将 `observedRevision=max(old,event)`；事件通知水位独立于快照水位，主动快照先到也不能让同 revision 的首次事件被忽略。新信号立即使当前绑定会话 dirty 并安排有界通知，同时触发同实例单飞 snapshot；通知不等待快照稳定，避免连续变化使刷新一直落后而饿死通知。重复或不大于已处理事件水位的信号幂等。结果如 revision 小于最新 observedRevision 则丢弃并重新请求；snapshot 返回后在实例锁内再次验证连接代次与 observedRevision，只有足够新才能提交；刷新失败标记不可验证并停止无限重试，下一次信号、重连或主动查询触发恢复。查询 R008 `tools/list` 仍实时向目标 App 取快照；通知不是调用成功前提。

后台刷新和主动列表共用实例锁下的 generation/revision 提交规则，低 revision 结果不可覆盖高 revision；主动列表返回前还须重检 session 的 binding epoch 和连接 generation。同步失败时列表与页面调用均明确不可用，成功重取完整快照后恢复。工具比较包含页面身份、selector、声明和 schema，稳定排序并排除会话专有 binding epoch；同名同 schema 的页面重建也属于变化。

中心在观察到可能影响可见工具的提交后向当前绑定该实例的每个会话标记 dirty 并发送 list_changed；允许对最终内容相同的变化发冗余失效提示，避免快速 A→B→A 漏通知。每个待发送项捕获 `bindingEpoch`，发送前在该会话串行消息队列内校验实例和 epoch，不匹配丢弃。成功切换绑定在同一会话队列排序：先前已发送的通知可能先于切换响应到达，但只提示重列；切换后未发送的旧项不得发送。多个会话独立，不向其他实例会话发送其变化通知。

从 Hub 收到有效事件起，在连接正常、调度及时且会话发送队列可用时，固定 200ms 合并窗口，不因后续变化无限延后，最迟 3 秒内发送一次变化通知；持续变化按有界窗口再次通知，最终状态须收敛。每个会话保留 dirty 和通知水位，不能只比较两个中心快照：即使短暂 A→B→A 或绑定变化也不能漏掉已观察变化。队列有界，每会话合并为至多一个待发失效项；写失败或队列无法保证投递时保留 dirty 并关闭该 MCP 会话，客户端重连后重新选择，绝不静默丢弃。绑定切换自身通知沿用 R008；同实例重连后全量同步并通知仍绑定的会话，中心重启则不继承通知水位。客户端不处理通知时下一次主动列表实时查询。断线终止旧 generation 的刷新及待发通知，同实例新连接重取完整快照；中心重启断开 MCP，客户端重连须重新选目标。

```mermaid
sequenceDiagram
 participant A as App registry
 participant H as Hub 同步器
 participant M as MCP 会话
 A->>H: capabilitiesChanged(generation, revision)
 H->>M: 有界合并 list_changed（不等待快照）
 H->>A: snapshot
 A-->>H: snapshot(revision, declarations)
 alt 当前代次且快照不落后于已观察 revision
 H->>H: 提交视图并比较工具内容
 H->>H: 刷新可验证视图
 else 代次已变或结果落后
 H->>H: 丢弃并按当前代次恢复或重取
 end
 M->>H: tools/list
 H->>A: 实时 snapshot
 A-->>H: 当前声明或明确失败
 H-->>M: 当前工具或不可用错误
```

变化事件丢失无法仅凭 revision 检出；主动 `tools/list` 必须全量取当前快照。首次建立或重建连接时的快照与并发信号以同一提交序衔接，快照之后的提交不可被清队列抹掉。快照超时或不一致时不返回旧内容；失败恢复由下一信号、重连或主动查询驱动。

事件发送失败必须关闭 App 连接并触发重连；无后续事件的静默丢失不可检测，仅能在主动刷新时恢复。会话队列须将 epoch 校验与实际发送、成功切换的排序作为同一串行操作；不能检查后释放队列并允许切换插入。

## 6. 决策

仅发送失效 revision 而非复杂增量，降低乱序、合并、快照恢复的复杂度；保留 R008 既有 `binding_epoch` 和 App 端租约，不因通知延迟重复执行操作。不支持客户端通知时退化到主动查询。具体队列上限、超时与实现库需与 R008 最终实施保持一致。

| 决策 | 理由 | 必须进入规划 |
|---|---|---|
| DEC-R009-01 全量 snapshot 与 revision 失效信号 | 乱序和缺口统一恢复 | 是，协议、同步器与 fixtures |
| DEC-R009-02 发送前校验会话 epoch | 切换目标后旧事件不能串扰 | 是，会话队列及并发测试 |
| DEC-R009-03 有界合并，失败显式不可用 | 保证正常路径及时且不伪造结果 | 是，时钟和失败注入测试 |

Decision Items：

| ID | Type | Must Plan | Source | Blast Radius |
|---|---|---|---|---|
| DEC-R009-01 | protocol | yes | BF205/BF207 | `PROTOCOL.md` 真相源、App、Hub、跨语言 fixtures 和版本兼容规则 |
| DEC-R009-02 | concurrency | yes | BF205/BF206 | Hub 会话队列、MCP 通知 |
| DEC-R009-03 | reliability | yes | BF205/BF207 | Hub 同步器、通知与错误恢复 |

第三方依赖沿用 R008 已确定的 MCP 和 WebSocket 栈，不新增必须依赖。

协议修改以仓库 `PROTOCOL.md` 为真相源，和原生客户端/Python 的编解码、正反例 fixtures 同一交付原子更新。R009 使用 `hubProtocol=2`，R009 Hub 只接受版本 2：v2 App 与 v2 Hub 成功；v2 App 与 R008 v1 Hub 在 hello 处明确拒绝；v1 App 与 v2 Hub 亦在 hello 处明确拒绝。v2 App 知道版本不兼容时停止自动重连并给出可识别错误，升级匹配两端或显式重启后恢复；既有 v1 App 的重连行为由其实际实现决定，v2 Hub 稳定拒绝且不注册并限流、记录；拒绝的 wire 帧与 close code 以 R008 实际握手契约为准，使用真实两版本实现验证；不静默降级。测试必须覆盖两个混版方向和同版连接；未知消息类型按协议错误关闭。

影响范围：仓库 `PROTOCOL.md`、跨语言协议 fixtures、Python Hub 的同步与 MCP 会话、原生 registry/HubClient、Flutter Android 页面桥 及其真实宿主测试；CI 与 `scripts/run-tests.sh` 的跨栈入口须能执行新增联测。具体文件位置依 R008 实际交付核对，不能把未实现的 R008 目标路径当作已存在。

未绑定会话的 `tools/list` 返回 `list_instances`、`select_instance`、`list_capabilities` 三个静态工具；`list_capabilities` 返回 `target_not_selected`。已绑定目标断线或完整快照失败时列表及调用返回明确不可用而不返回旧值；恢复后保留同实例绑定并重同步，App 进程或中心重启按前述规则重新选择。

## 7. 验收

连续页面进入/退出/schema 变化、两个会话同实例及另一个不同实例；快照在刷新期间又变化、迟到结果、重复/乱序/版本缺口；切换目标并发旧通知；断线重连和中心重启；客户端不处理通知；旧工具调用终端拒绝，均有可观察结果和故障注入测试。

| 条件 | 可执行验证 |
|---|---|
| 同实例多会话、不同实例隔离 | Python 集成测试分别断言通知接收集合及重列内容 |
| revision 竞态及连接重建 | barrier 控制快照、事件、generation，断言不回退且故障显式不可用 |
| 正常延迟和客户端不处理通知 | 受控时钟测 200ms 合并与 3 秒上界；真实客户端主动重列 |

## 8. 暂不实现

断线时通知必达、不同实例自动切换、对副作用操作自动重试不属于范围。本设计须通过独立审查后方可规划。
