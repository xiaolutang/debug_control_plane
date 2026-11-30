---
module: central-hub-basic-server
version: 1.0
date: 2026-11-26
tags: [hub, mcp, routing]
type: design_backend
status: designed
requirement_cycle: R008
source_analysis: .dev-flow/R008/analysis/manifest.json
architecture_md_updates: true
---

# 中心服务与 MCP 薄入口方案

> 关联设计：[App 接入](2026-11-26--central-hub-basic-client.md) · [测试设计](2026-11-26--central-hub-basic-test.md)

## 1. 目标

承接 BF101–106、BF201–204、BF301–305：提供电脑常驻中心、实例目录、会话隔离、定向调用和实时能力查询；新链路无鉴权；记录旧链路迁移边界。页面变化自动通知属于后续阶段。

## 2. 现状分析

Python 的 `McpServer` 当前每个 stdio 进程持有 DevicePool、BridgeClient 和 CapabilityMirror，HTTP/SSE 访问设备；`/hello` 返回能力；认证由 App 和 Python 双侧处理。新中心须拥有连接、实例与能力快照权威状态，入口按会话透传。现有 Kotlin/Dart control plane 仍负责资源/命令执行及页面 selector 校验。

## 3. 方案总览

以 Python 进程实现中心服务：设备经 WebSocket 入站；MCP stdio 入口通过本机 WebSocket 连接中心，中心为每个入口维护独立 MCP 会话。MCP SDK 双独立会话及消息流已做预验证；WebSocket 实际透明透传由集成测试覆盖。

```text
AI --stdio--> 薄入口 --本机 WebSocket--> 中心 MCP 会话
                                       |
                         实例目录 / 请求路由 / 快照查询
                                       |
                              App 主动 WebSocket 接入
```

🔵 `python/debug_control_plane/mcp_plane/`：从设备 HTTP 直连迁移会话功能；🟢 `python/debug_control_plane/hub/`：实例注册、连接、路由与监听；🔵 App 的传输和宿主装配；⚪ 业务 capability 定义；🔴 授权编排。

类图（颜色：绿新增、蓝改造、灰不变、红删除）：

```mermaid
graph TD
  H["«service» HubServer<br/>listenAddress ← 新增<br/>instances ← 新增<br/>sessions ← 新增"]
  R["«service» HubRouter<br/>instanceId ← 新增<br/>generation ← 新增<br/>pending ← 新增"]
  M["«service» McpSession<br/>sessionId ← 新增<br/>binding ← 新增<br/>tools ← 新增"]
  T["«service» ThinBridge<br/>stdio ← 改造<br/>hubSocket ← 新增<br/>session ← 新增"]
  A["«service» AppHubClient<br/>identity ← 新增<br/>generation ← 新增<br/>connection ← 新增"]
  C["«interface» Capability<br/>resources<br/>commands<br/>events"]
  X["«service» AuthCoordinator<br/>token<br/>approval<br/>claim"]
  T --> M
  M --> R
  H --> R
  R --> A
  A --> C
  style H fill:#4CAF50,color:#fff
  style R fill:#4CAF50,color:#fff
  style M fill:#2196F3,color:#fff
  style T fill:#2196F3,color:#fff
  style A fill:#2196F3,color:#fff
  style C fill:#9E9E9E,color:#fff
  style X fill:#F44336,color:#fff
```

模块依赖图（上层调用下层；业务能力的实现细节省略，删除节点不参与运行时调用）：

```mermaid
graph TD
  subgraph L1[AI 会话]
    T[薄入口]
  end
  subgraph L2[电脑中心]
    M[MCP 会话]
    H[中心注册与路由]
  end
  subgraph L3[应用侧]
    A[App 长连接及宿主装配]
    C[Capability]
  end
  T --> M --> H --> A --> C
  style T fill:#2196F3,color:#fff
  style M fill:#2196F3,color:#fff
  style H fill:#4CAF50,color:#fff
  style A fill:#2196F3,color:#fff
  style C fill:#9E9E9E,color:#fff
```

现有 MCP SDK 的独立会话流已做本地预验证，边界和结果见 [预验证记录](mcp-session-spike.md)；WebSocket 适配仍须联调。

实现位置与所有权（路径为任务规划的文件边界，新增目录中的文件名可以在计划里细化，但不得遗漏契约）：

| 文件/目录 | 归属 | 改动 |
|---|---|---|
| 🟢 `python/debug_control_plane/hub/server.py`, `registry.py`, `protocol.py` | HubServer / HubRouter | 新增 WebSocket 生命周期、实例与在途请求、帧校验 |
| 🟢 `python/debug_control_plane/hub/mcp_session.py`, `stdio_bridge.py` | McpSession / ThinBridge | 每连接独立 MCP session、JSON-RPC 会话流和 stdio 桥 |
| 🔵 `python/debug_control_plane/mcp_plane/server.py`, `capability_mirror.py`, `bridge_client.py` | McpSession | 能力视图和调用改用 hub，会话绑定替换设备全局聚合；旧 HTTP 调用明确降级 |
| 🔵 `dart/lib/src/control_plane.dart`, `kotlin/src/main/kotlin/com/pantas/debug/controlplane/ControlPlane.kt` | AppHubClient / ControlPlane | 注册表快照、页面租约及授权删除 |
| 🟢 `kotlin/src/main/kotlin/com/pantas/debug/controlplane/HubClient.kt` 和其他目标原生平台对应实现 | AppHubClient | 原生主动连接、帧转换、事件、心跳、恢复；Flutter Dart 不建立中心连接 |
| 🔴 `dart/lib/src/hub_client.dart` | 旧 Dart 直连 WIP | 迁移并删除，保留 Dart 页面能力及平台通道 |
| 🔵 `flutter_debug_control_plane/lib/src/native_control_plane_bridge.dart`, Android `DebugControlPlaneFlutterPlugin.kt`, 两端 `ChannelProtocol` | AppHubClient / Flutter bridge | 显式 startHub/stop、身份字段及租约跨 channel |
| ⚪ `Capability` / `BridgeCapability` 业务接口与业务实现 | Capability | 已有业务 capability 对象无需引入中心业务依赖；注销生命周期 API 的调用方需迁移 |
| 🔴 Python `authorization.py`/`token_provider.py`、Dart `debug_auth*.dart`、Kotlin `DebugAuth.kt`、Android `PluginDebugAuth.kt`、Flutter `auth_policy.dart` | AuthCoordinator / AuthManager | 移除授权流程和公开 API；引用清理由迁移清单覆盖 |
| 🔵 `PROTOCOL.md`, `fixtures/`, `ci/`, 各包 README/example | 跨端契约与迁移 | 更新协议、测试守卫及示例，验证下游兼容矩阵 |

## 4. 数据模型与接口

| 实体/操作 | 内容及不变量 | 功能编号 |
|---|---|---|
| Device | device_id、device_name；同设备可有多 app | BF102 |
| App | app_id、app_name；同 app 可跨设备 | BF102 |
| Instance | instance_id、device、app、online、generation；进程启动生成，重连保持 | BF102–105 |
| Session | session_id、bound_instance、binding_epoch；各 MCP 会话独立 | BF201–202 |
| Request | request_id、instance_id、generation、operation、payload、deadline | BF203、BF106 |
| 连接握手 | App 上报协议版本、身份及实例；中心分配代次后主动请求当前能力快照 | BF101–102、BF204 |
| 查询快照 | 按绑定实例和代次向 App 实时发送 `snapshot`；响应不匹配、超时或失联返回错误 | BF204 |
| 调用能力 | 中心转发带页面 selector 的请求；App 在 registry 锁内获取页面执行租约，见客户端设计 | BF203 |

MCP 会话始终提供 `list_instances`、`select_instance`、`list_capabilities`；选择请求采用明确 `instance_id`，`list_instances` 展示 device/app/instance 与 online。其他通用调用、状态与事件工具在有绑定后出现，保留或迁移现有命名以避免业务破坏；`tools/list` 按会话当前绑定构建，不跨实例合并。**已绑定时每次 `tools/list` 和 `list_capabilities` 都向目标 App 实时请求完整 snapshot，验证实例和连接代次后再构建视图**；请求失败、超时或断线返回 MCP 可识别错误，不能用旧缓存冒充当前列表，空能力集合与查询失败明确区分。未绑定时 `tools/list` 仅返回三个静态工具，`list_capabilities` 返回 `target_not_selected`。会话绑定断线后保留但不可路由，同进程 instance 重连可恢复；新进程 instance 不自动接管。`select_instance` 验证在线后原子替换绑定，失败保留旧绑定；切换后使会话能力视图失效并向该会话发送 MCP 工具列表变化通知。主动 `list_capabilities` 后若工具视图变化，同样通知该会话；这不承诺 App 页面变化时自动推送（属于下一阶段）。

每个会话有受该会话锁保护的 `binding_epoch`（会话创建时 0）；每次成功 `select_instance`，包括重新选择同一实例，都原子递增 epoch、提交 instance 并使旧视图失效。`tools/list`/`list_capabilities` 发起查询时捕获 `(session_id, instance_id, binding_epoch, generation)`，收到响应后在会话锁内重检当前绑定、epoch 和连接代次，只有全相等才能提交并返回视图；不相等返回 `binding_changed`，丢弃迟到结果，不能自动应用于新目标。

为防 AI 用 A 的旧同名工具视图误操作新选中的 B，每个针对实例的 MCP 工具 inputSchema 必需包含 `binding_epoch` 整数（动态工具 schema 以 `const` 指定生成视图时的值；通用实例操作工具也需显式传入 `select_instance` 返回的值）。工具调用进入会话锁时校验参数 epoch 等于当前 epoch，且目标等于该会话绑定；失配立即返回 `binding_changed`，不转发。校验通过后捕获具体 instance 与 generation 并固定此请求；并发 select 不改写已发出的调用目标。调用结果包含实际 instance_id 和 binding_epoch，若调用发出后会话已切换，仍准确返回已完成或状态未知的原目标结果，不能归属于新目标或自动重放。新会话使用新 session_id，即使 epoch 数字相同也不共享绑定或缓存。

## 5. 核心流程

App 启动→按显式配置连接→注册→中心登记 generation 并请求快照→会话选择实例→实时读取能力或定向调用。连接关闭即撤销路由；静默连接不超过 30 秒判离线；在途请求明确失败且不自动重放。重连重新请求快照，旧代次的迟到消息不得覆盖新代次；进程重启产生新实例，默认不自动切换会话目标。

```mermaid
sequenceDiagram
  participant A as App HubClient
  participant H as Hub
  participant M as MCP 会话
  participant I as AI 入口
  A->>H: hello(device, app, instance)
  H-->>A: welcome(generation)
  I->>M: 选择 instance
  I->>M: 查询能力
  M->>H: 按绑定实时查询
  H->>A: snapshot(requestId, generation)
  alt 连接有效
    A-->>H: snapshotResult(注册表版本, 当前能力)
    H-->>M: 当前快照
    M-->>I: 工具视图
  else 断线或超时
    H-->>M: connection_lost / request_timeout
    M-->>I: 明确失败
  end
```

## 6. 技术决策

| 决策 | 原因与待验证 |
|---|---|
| App 主动长连接 | 避免各 App 固定端口争用；网络地址由配置提供 |
| MCP 会话隔离 | 多个 AI 会话不得互相改选实例 |
| 不做鉴权 | 用户明确决定；须修订当前架构约束 |
| 中心监听地址可配置 | 真机访问需要可达地址；明确端口占用错误 |

架构宪法拟修订（BF305，实施时由指定任务执行，设计阶段不改原文）：将项目定位及 Python 模块边界改为「常驻中心 + MCP stdio 薄入口」；将协议真相源扩为 `PROTOCOL.md` 和跨语言 fixtures 同时覆盖 HTTP/SSE 与 hub WebSocket；将「最终授权、强制授权门、bootstrap、Bearer」各条删除，改为「调试接入由宿主显式启动且不提供接入或操作鉴权」；保留零业务依赖、跨语言一致、根 Gradle 聚合和宿主掌握生命周期。不得保留文字互相冲突的旧授权不变量。

依赖选择：Python `websockets>=14,<17`（与项目 Python >=3.10 约束匹配）；官方变更记录说明 16.1 为最后支持 Python 3.10 的版本：[websockets changelog](https://websockets.readthedocs.io/en/stable/project/changelog.html)。依赖解析及各受支持 Python 次版本须由测试确认。中心默认 `0.0.0.0:18080`、支持配置 `--host/--port`，AI 入口默认 `127.0.0.1:18080/mcp`；开发者在远端设备配置中心电脑 IP。服务重启时已连接 App 自动重新登记；所有 MCP 连接关闭，对应 AI 会话需重连并重新选目标，中心不持久化绑定。端口冲突报告后退出，不强制杀已有进程。

仅当用户或测试显式设置 `--port 0` 时让 OS 分配端口，并在 stderr 输出 `HUB_READY host port`，便于集成测试获得地址；它不是端口占用后的隐式回退。

## 请求边界

本阶段不依赖页面变化通知保证查询正确：中心每次显式请求目标 App 当场采集快照，以请求 ID、instance ID 和连接代次匹配响应；目标断线、代次改变或超时明确报错，旧缓存不能冒充当前快照。快照之后页面仍可变化，App 执行请求时须按 selector 最终拒绝过期操作。

现有 `/events` 被 HTTP transport 劫持，不能视作普通路径转发；本阶段通过下述事件订阅帧实现事件工具。现有 MCP 客户端每个 stdio 进程使用独立 session，中心为每个薄入口维持独立 session 并支持中心向该入口发送协议消息；通知与普通结果不能在入口被吞掉或重排到其他 session。

### 通道和帧

中心在一个可配置端口提供 WebSocket 路径 `/app` 与 `/mcp`。App 仅连接 `/app`；薄入口连接本机 `/mcp`，将每条 MCP JSON-RPC 消息作为独立文本帧透传，中心为每条连接创建一个 SDK server session；入口通过 stdio 与 AI 工具通信。每条连接有独立读取循环和写队列，保证消息边界与同连接顺序；MCP 通知无 request id，不能等待响应。中心仅启动一个实例；端口占用时直接报错，不私自切换端口。

App 通道使用独立版本 `hubProtocol=1`，文本 JSON 帧；字段名与类型在各端 fixture 固化。连接初始化为 `hello {hubProtocol, deviceId, deviceName, appId, appName, instanceId}`、`welcome {instanceId, generation}`；握手超时、非法字段或不支持版本以明确错误终止连接。instanceId 为安全随机源生成的 16 字节编码成 32 位小写十六进制（128 随机位），两端共享格式 fixture；generation 由中心单调分配，属于中心进程寿命，不作为跨中心重启的稳定 ID。已在线同 instanceId 的新连接只在设备/应用标识一致时替换旧代次；身份冲突则拒绝并上报，不自动更换会话目标。

双向请求为 `request {requestId, instanceId, generation, method, segments, headers, body}`、`response {requestId, instanceId, generation, status, body}`；每个在途请求由中心生成唯一 requestId，关联特定连接对象及 generation。`GET /state`、资源及命令通过同一消息映射；BF204 使用 `snapshot` 专用帧获取 App 注册表一致时点声明，不把 `/hello` 的异步 state 聚合误作原子快照。拒绝任意不可识别 method/path 和过大消息。默认调用超时 10 秒，中心超时或连接失效时结束等待但不得自动重发；已发出的操作可能已执行，调用结果必须说明状态未知，不承诺取消副作用。默认心跳 10 秒，超过 30 秒无有效存活确认转 offline。数值为设计默认，可由测试时钟验证。

所有帧固定 `type`、`hubProtocol`，携带以下字段。无效 JSON、未知 type、类型不匹配或超限终止该连接且记录诊断；不信任对端的 generation 作为唯一校验，中心还校验 socket 对象。请求和响应允许并发乱序，requestId 在中心进程内唯一；超时后丢弃该请求的迟到响应。

| type | 发送方向 | 必填字段 | 验收 |
|---|---|---|---|
| hello | App→中心 | `hubProtocol`, `deviceId`, `deviceName`, `appId`, `appName`, `instanceId` | 非空字符串、版本不匹配拒绝 |
| welcome | 中心→App | `instanceId`, `generation` | 绑定新连接代次 |
| request | 中心→App | `requestId`, `instanceId`, `generation`, `method`, `segments`, `headers`, `body` | 仅 GET/POST；selector 对应现有请求头 |
| response | App→中心 | `requestId`, `instanceId`, `generation`, `status`, `body` | JSON 结果，旧代次和未知请求丢弃 |
| snapshot / snapshotResult | 中心→App / App→中心 | `requestId`, `instanceId`, `generation`；result 附 `registryRevision`, `capabilities` | App 同锁复制注册表，不能用缓存或异步 state 拼接冒充原子快照 |
| subscribe / unsubscribe | 中心→App | `subscriptionId`, `instanceId`, `generation`；subscribe 另有 `eventTypes` | 订阅作用域不跨会话 |
| subscribed / event / subscriptionEnd | App→中心 | `subscriptionId`, `instanceId`, `generation`；event 另有 `payload`，end 另有 `reason` | subscribed 确认已注册；结束后不再接受该订阅事件 |

使用 WebSocket 协议 ping/pong 活性探测：每 10 秒发 ping，连续 30 秒未收到有效 pong 即断开并判离线；实际发包、计时和事件循环必须同时测试以保证该上限。上限默认单帧 1 MiB、单连接 64 个在途请求，触顶返回可辨识 `busy` 或关闭超限连接；请求排队不得无限增长。实例列表只保留当前中心运行期内注册记录；中心重启后 App 重连恢复，MCP 入口断开后清除会话绑定；再次连接需明确重新选择目标。

| 错误 code | 触发 | 对调用者含义 |
|---|---|---|
| `target_not_selected` | 会话无绑定 | 选择实例后重试 |
| `binding_changed` | 查询/调用所引用的会话绑定版本已变化 | 丢弃旧工具视图，重新查询，不自动转发到新实例 |
| `target_offline` | 调用前实例离线 | 等待同实例恢复或选择其他实例 |
| `connection_lost` | 请求发出后连接断开 | 执行结果未知，不自动重试 |
| `request_timeout` | 发出请求后未及时响应 | 执行结果未知，不自动重试 |
| `page_capability_gone` | App 执行前发现 selector 失效 | 不执行；重新查询当前能力 |
| `protocol_incompatible` / `invalid_frame` | 版本或帧格式错误 | 显示兼容或协议错误，关闭该连接 |
| `busy` | 达到并发/队列上限 | 请求尚未转发，可稍后手动重试 |

事件流使用独立帧：`subscribe {subscriptionId, instanceId, generation, eventTypes}`、`subscribed {subscriptionId, instanceId, generation}`、`event {subscriptionId, instanceId, generation, payload}`、`unsubscribe {subscriptionId, instanceId, generation}`、`subscriptionEnd {subscriptionId, instanceId, generation, reason}`。App 注册事件消费者后先发送 subscribed、再发送该订阅事件，同连接的发送队列保证顺序；中心等待确认最多 3 秒，超时明确返回 `subscription_timeout`，尝试发送 unsubscribe 并在 `finally` 释放中心队列；App 端通过显式取消或连接失效释放资源。中心收到确认后开始计时，每次 `subscribe_events` 调用收集至多 16 个事件或等待最多 1 秒，返回事件数组后始终发送 unsubscribe 并释放队列；超时即使无事件也必须返回空数组。单会话订阅只由关联入口消费；目标断线、入口关闭或取消时释放订阅并返回错误或终止，恢复后由调用方重新订阅；有界队列溢出返回明确终止，不能静默声称无事件。现有工具目标也是一次调用最多 16 个事件及 1 秒，但旧代码仅在收到事件后检查时间；新实现补齐安静情况下的时间上限并以测试验证。

对旧连接与迁移：安装和构造 SDK 后默认不启用任何连接，宿主显式 start 才接入中心；原 HTTP 模式作为显式 legacy API 兼容入口，若仍保留则必须与用户要求的删除鉴权一致地删除授权相关公开接口和逻辑，并以破坏性版本及迁移文档说明；不能因兼容而保留隐式授权。旧 Python adapter 与新中心协议不兼容，返回明确提示；旧 App 若仅提供 HTTP，不可注册中心服务。历史 token 文件不读取、不自动删除。

### 中心安装与接入迁移

新增 `debug-control-plane-hub` 前台常驻 CLI，显式启动（可由系统服务管理器托管），输入监听地址和端口；`debug-control-plane-server` 保留 AI 客户端配置入口但变为薄桥，仅使用本机中心地址，不自动拉起后台服务；中心未运行时 stderr 提示并以非零状态退出，stdout 只包含 MCP 协议数据。绑定冲突时报告地址与错误退出，不扫描或冒充已有中心。一个本机服务同时服务所有 AI 会话；不同项目通过注册的 app_id 区分。

产品现有 `SemanticProvider` 和自定义 `tool_handlers` 不是内建业务依赖。保留可注入中心装配的扩展接口，扩展在中心启动时加载，处理器应接收其所属 MCP 会话的实例绑定；薄入口不加载产品代码。原自定义 Python 启动入口须迁移到中心装配并重写依赖直接 HTTP BridgeClient 的部分，提供迁移文档和显式版本不兼容，而非默认声称二进制兼容。跨会话工具同名但 schema 不一致时只展示当前绑定实例的 schema；未绑定时展示 `list_instances`、`select_instance` 和 `list_capabilities`，其中 `list_capabilities` 返回 `target_not_selected`；不合并设备的语义工具。

兼容矩阵（BF302–305）：

| App/客户端 | 中心版本 | 结果 |
|---|---|---|
| 新 HubClient | 新中心 | 支持；无授权门 |
| 旧 HTTP-only App | 新中心 | 不支持注册；升级 App 或使用显式 legacy HTTP 客户端 |
| 旧 Python HTTP adapter | 新 HubClient-only App | 不支持；升级客户端和入口 |
| 新 legacy HTTP 调用方 | 新显式 HTTP 模式 | 保留基础路由和事件契约；不再支持 `/auth/*`、Bearer 或授权 API |
| 旧授权依赖方 | 新 SDK | 破坏性不兼容；迁移并删除调用，旧 token 文件不读取也不自动删除 |

版本作为破坏性新主版本发布，具体版本号由发布管理阶段确定；协议变更在 `PROTOCOL.md` 明确双通道契约和 fixtures，并同步 Kotlin、Dart、Flutter 与 Python。删除现有 auth API 与 token 类型而不是默认切到 `none` 假装删除；保留业务 capability 路由与其语义接口，列出公开 API 删除清单并给出替代接入说明。

### 既有授权变更清单与迁移映射（BF302–305）

| 文件/接口 | 动作 | 迁移与验证 |
|---|---|---|
| `kotlin/.../DebugAuth.kt`、`ControlPlane.kt`、`ControlPlaneServer.kt` | 删除 auth manager、Bearer 门与 auth 路由；保留 selector | 构造参数和公开类型属破坏性移除；调用方删除授权装配，测试未配置 token 可调用 |
| `dart/lib/src/debug_auth.dart`、`debug_auth_store.dart`、`control_plane.dart` 与包导出 | 删除 auth/token/store 类型、参数和路由门 | 调用方移除 authManager、store 构造及 imports；保留业务 capability API |
| `flutter_debug_control_plane/lib/src/auth_policy.dart`、`native_control_plane_bridge.dart`、两端 `channel_protocol`、Android `PluginDebugAuth.kt` / `DebugControlPlaneFlutterPlugin.kt` / `NativeControlPlaneBridge.kt` | 移除 policy、manager/store 和 channel 参数；新增 startHub 配置 | 原 `start(authPolicy:)` 为破坏性 API，迁移到 `startHub(config:)`；显式 legacy HTTP start 仍保留且无鉴权 |
| `python/.../mcp_plane/authorization.py`、`token_provider.py`、`bridge_client.py`、`server.py` | 删除授权协调、持久 token 和 Bearer 处理，重构会话分发 | 旧入口迁移到中心装配；不读或删除历史 token 文件 |
| `fixtures/*auth*.json`、`fixtures/*token*.json`、各语言 auth 测试及 Flutter example 授权弹窗 | 删除不再适用的授权专用 fixtures/测试/UI；修改混合路由测试中相关部分 | 用无授权调用、selector 保护和新协议 fixtures 取代；保留无关场景 |
| `PROTOCOL.md`、各包 README / GETTING_STARTED、根 README / CHANGELOG、example 与 `ci/` 授权守卫 | 更新协议、版本、迁移和示例，改写过期守卫 | 用 `rg` 对代码、例子、文档和 CI 搜索 auth/token 引用，逐项确认历史记录或删除；新 CI 覆盖无授权通路 |

### Decision Items

| ID | Type | Must Plan | Source | Blast Radius |
|---|---|---|---|---|
| DEC-R008-01 | architecture | yes | 用户明确删除鉴权、BF302/305 | `architecture.md` 授权不变量、Kotlin/Dart/Flutter/Python auth API、fixtures、文档、CI |
| DEC-R008-02 | protocol | yes | BF101–106、BF203–204 | App WebSocket、hub、多 MCP sessions、request/response、订阅、`PROTOCOL.md`、跨语言 fixtures |
| DEC-R008-03 | lifecycle | yes | BF102–105 与用户实例身份确认 | 设备/应用配置、实例 ID、连接代次、重连、会话绑定、宿主启停 |
| DEC-R008-04 | consistency | yes | BF203–204、review D2/D4 | Kotlin/Dart registry、页面 close API、Flutter MethodChannel、实时 capabilitySnapshot、并发测试 |
| DEC-R008-05 | migration | yes | BF303–305、现有扩展入口 | 旧 HTTP、新 hub、旧 Python semantic providers、版本发布及兼容矩阵 |

## 7. 验收标准

两个设备/同设备多个 app/同 app 多实例可独立连接；两个 AI 会话调用不串投；连接故障、旧代次、30 秒静默离线、中心重启、断线期间在途请求与副作用不重放；实时能力查询不返回旧缓存；失效页面拒绝执行；未启用不连接，无 token/授权调用；迁移组合明确成功或报兼容错误。

## 8. 暂不实现

页面变化主动通知与增强视图恢复留待第二阶段。此设计须通过独立审查和后续规划，不代表代码已实现。
