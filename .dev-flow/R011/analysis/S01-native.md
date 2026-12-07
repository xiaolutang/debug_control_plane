---
type: analysis
status: analyzed
requirement_cycle: R011
topic: ohos-native-hub
date: 2026-12-07
---

# S01-native 鸿蒙插件与原生中心连接

**SC-PLUGIN** 的使用者是显式开启调试的鸿蒙 Flutter 宿主和选择该实例的中心用户。本片拥有 BF001、BF002。设备安装、网络回程和实机取证由 SC-HOST 消费以下契约。

## 一、交互链

作为宿主开发者，我想按需启停鸿蒙实例的原生中心连接，以便在调试结束时释放资源，让同进程其他 engine 继续工作。作为中心用户，我想在选定实例上发现当前页面、执行一次回显并看到结果，以便确认操作抵达我正在查看的页面。

开发者在宿主声明插件，用现有 Flutter API 配置中心地址和设备、应用身份。启动前中心看不到该进程；连接成功后开发者可在中心选择实例，打开宿主的测试页面，发现并调用其显式注册的回显能力。退出页面后，原选择应显示已失效。关闭调试后，该使用者停止接收回调。中心暂时不可达时宿主能查看状态；配置修正或网络恢复后重新验证实例。

~~~mermaid
flowchart LR
 A[显式启用] --> B[查看实例] --> C[打开测试页] --> D[选择并调用回显] --> E[退出页面] --> F[验证旧选择失效] --> G[停止调试]
 A -->|连接失败| H[查看错误与重试状态]
 H -->|恢复连接| B
~~~

## 二、逻辑树与状态

### 事件流

| 入口事件 | 原生判断与处理 | 可观察结果 |
|---|---|---|
| engine attach / 显式 start | 为该 engine 绑定 messenger、分配正整数 epoch；校验地址为 ws/wss 的 /app、四项非空身份、共享 owner 配置和 operation 身份；仅宿主显式 start 后创建连接 | attach 后无网络活动；start 返回含 engineEpoch、operationId、phase 的状态；非法配置返回 invalid_arguments |
| 原生 socket 打开 | 发送 v2 hello；确认 welcome 匹配 instanceId 后绑定当前 socket 和中心 generation | stopped → connecting → awaiting_welcome → online/connected；同一进程共用安全随机的 32 位小写十六进制 instanceId |
| 断线、重连或中心重启 | 使旧连接的等待与订阅失效；可恢复故障退避重连，当前连接对象参与匹配，覆盖中心重启后代次数字可能重复的情形；已送达而未确认的调用报告结果未知 | offline/retrying → 新握手；旧回调丢弃，已派发操作不自动重放。版本不符进入 incompatible 并停止自动重试 |
| 打开页面、注册或发现 | 按 engine/registration 识别 owner，按 scope、pageId、capId 区分条目。原生 commit 时发布声明并递增 registryRevision；对当前连接通知变化，收到 snapshot 时在同一序列化边界取出声明与 revision | prepared → committed / aborted；确认丢失保留待定，由原 registrationId 对账；中心发现当前页 |
| 中心请求 | 绑定当前连接、实例与代次，匹配已注册 method、路径与页面 selector；同一作用域内校验 scopeRevision 并取得执行租约，随后向所属 engine 回调 | 仅对应 Dart handler 执行一次，response 与中心原 requestId 一致；过期页面返回 page_capability_gone 或约定的 scope 过期错误 |
| 退出页面、显式 stop 或 detach | closeBegin 隐藏条目、发变化，closeAwait 等待已准入调用排空；停止时释放该使用者引用，移除其回调、订阅、延迟重试，撤销最后一个引用才关闭共享连接 | active → closing → drained；尚待清理须明确反馈；engine A 退出后 engine B 的租约继续有效，旧 engine 结果不能命中新实例 |

### 字段级状态流

| 实体 | 触发 | 前状态 | 后状态与匹配条件 | 派生事件 |
|---|---|---|---|---|
| engine 使用者 | attach 后显式 start | stopped，operationId=null | engineEpoch=E，operationId=O，phase=connecting | 建立或取得相容的共享连接 |
| 进程连接 | 当前 socket 收到 welcome | instanceId=I，socket=A，phase=awaiting_welcome | welcome.instanceId=I，generation=G，phase=online/connected | 通知等待中的使用者 |
| 旧连接与新连接 | A 失效后 B 握手 | 当前为 (A,I,G)，A 上有未确认 requestId | A 的请求结束或结果未知；当前变为 (B,I,G2)，中心重启时 G2 可等于 G | 旧 socket A 的关闭、响应和延迟重试均不能改写 B |
| 注册项 | 原生提交或确认丢失 | (E,registrationId=R) prepared，全表版本 N | 提交后可见，版本 N+1；回执丢失时 Dart 保留 R，按 R 查询 committed/aborted | commit 广播 capabilitiesChanged，重复对账不再次增版 |
| 页面与执行租约 | closeBegin 后相同 pageId 重开 | 旧选择 (capId,pageId,scopeRevision=S)，已准入调用可在途 | 撤销旧登记、拒绝新准入，closeId 跟踪在途排空；新登记使用新的 scopeRevision | 旧 selector 调用失败；closeAwait 确认后删除旧 handler |
| engine 使用者 | stop、detach 或重复清理 | E 持有 O，共享连接仍有 K 个使用者 | 释放 E 后剩余 K−1；其余使用者保留自身 epoch/operation。K=1 时关闭连接并取消重试；未排空单列 pendingCleanup | stop 完成或报告 outcomeUnknown；旧 O 的通知失效 |

## 三、功能编号与边界

| 编号 | 触发、责任与结果 | 直接前置 | 独立缺席与验收 |
|---|---|---|---|
| BF001 鸿蒙插件接入与原生连接生命周期 | 自动注册到 engine 后，响应显式启停、状态查询与重连；原生端登记实例并管理共享连接 | 本地 FVM 鸿蒙插件模板、既有 Dart 通道与中心 v2 | 无页面能力仍可握手、列出实例并停止；观察中心记录和鸿蒙原生状态可交叉核对 |
| BF002 鸿蒙页面能力发布与分发 | 页面声明提交后允许中心发现、调用；退出时撤销，等待已接纳调用后释放 | BF001、既有 Dart 声明/handler、R009 selector 与变化通知 | 缺席时已连接实例仍可在线；同名页面的旧 selector 不得触发新 handler，可用回显值及调用次数验证 |

| 边界、定义方 → 消费方 | 字段、结果与异常 |
|---|---|
| FVM 鸿蒙插件 API → 插件/宿主 | 当前 pubspec.platforms 缺 ohos，包内缺 ohos 实现。本地 3.41.10-ohos-1.0.1 的 flutter_tools/templates/plugin/ohos.tmpl 提供 index.ets、HAR 描述及 FlutterPlugin 生命周期；目标为宿主生成的注册器可解析插件类。插件仅在对应 engine 的 messenger 绑定 debug_control_plane/method。未实现的方法遵循 notImplemented。 |
| Dart bridge ↔ BF001 | engine.describe 返回 engineEpoch；plane.startHub 携带 engineEpoch、operationId、hubUrl、deviceId、deviceName、appId、appName。plane.hubState 与反向 plane.hubStateChanged 对齐 epoch/operationId/phase，generation、error 按状态可选。plane.stopHub 完成返回 null，未排空按既有 bridge 返回 pendingCleanup=true、outcomeUnknown=true。重复 start、错误配置和缺插件可区分。 |
| BF001 ↔ Python hub /app | PROTOCOL.md 附录 H/I 与 fixtures/hub-v2 定义严格帧。hello 含四项身份及 instanceId，welcome 含 instanceId、generation；每帧含整数 hubProtocol=2 和 type。配置、标识及选择遵循项目既有调试协议。非法帧与混版分别按 invalid_frame、protocol_incompatible 处理。 |
| Dart bridge ↔ BF002 | capability.register 携带声明、engineEpoch、registrationId、eventToken，成功回 committed 并回显 eventToken；capability.resolveOrAbort 对账。capability.closeBegin 返回 closeId；capability.closeAwait 排空后返回 null；回调内等待自身关闭按 scope_close_reentrant 处理。capability.invoke 按整数 reqId、capId、routeKind、routeIndex、scope/pageId、engineEpoch、registrationId 与页面 invocationId 回调，capability.invoke.result 以相同关联身份返回 result 或 error。中心字符串 requestId 与整数 reqId 显式关联。状态拉取/回填及事件发送遵循 channel_protocol.dart 既有方法与归属校验。 |
| BF002 ↔ 中心实时发现 | capabilitiesChanged 只携 instanceId、generation、registryRevision 及公共帧字段；snapshotResult 包含 requestId、instanceId、generation、registryRevision、capabilities。声明路径为数组。request 的四个 X-DCP selector header 使用字符串；scopeRevision 锁定具体页面登记，registryRevision 表示全表版本。subscribe/subscribed、event、unsubscribe/subscriptionEnd 依协议归属当前连接并在退出时回收。 |

接口取证按下表保留用于判定状态的字段。涉及实例或请求的标识可在同一次测试中用一致别名关联。

| 接口 | 敏感度与可记录字段 | 应隐藏的载荷 |
|---|---|---|
| 插件加载、启停与查询 | 中；插件类名、方法、epoch、phase、operation 别名及稳定错误码 | 完整 hubUrl、设备显示名和宿主路径 |
| hello/welcome 与连接失效 | 中；hubProtocol、帧类型、instance 别名、generation、关闭原因码 | 原始设备与应用标识、完整握手 JSON |
| 登记、发现及通知 | 高；结果状态、测试能力别名、条目数、registryRevision、scopeRevision、close 阶段 | eventToken、业务页面标识、完整声明与快照内容 |
| 调用、状态与事件 | 高；requestId/reqId 关联别名、routeKind、状态码、错误码、handler 计数与预设回显比对结果 | 任意请求 headers/body、Dart 状态/返回值、事件 payload 与业务错误原文 |

无新增 UI 控件。稳定标识沿用 SC-PLUGIN、BF001、BF002 和既有通道方法。架构涉及 Flutter 插件的平台范围描述；零业务依赖、宿主显式启停、原生持有连接及共享控制面生命周期约束适用。

## 四、验收条件

1. 在指定鸿蒙 SDK 生成的宿主运行，自动注册后 engine.describe 返回有效 epoch；仅 attach 不上线。显式启动后中心观察一条 v2 hello/welcome，与通道状态的实例代次相符。暂时不可达可恢复；混版报告不兼容并停止自动重试。
2. 本地中心选择该实例，先列空页面、再打开页面并注册唯一回显值；真实 snapshot 出现 pageId、scopeRevision 与路由，中心按 selector 调用一次，核对返回值与页面计数。关闭后重新列举看不到该项；同 pageId 再次登记时旧 selector 调用被拒、计数不增加，新 selector 成功。
3. 丢失注册回执后对同一 registrationId 对账，commit 只发生一次。延迟回调与 close 并发，关闭开始后拒绝新请求；已准入调用有确定结果后完成 drain。断线过程中迟到结果不进入新连接，已派发调用不重放。
4. 同进程两 engine 使用相容配置时共用连接；A 退出后 B 的回显仍成功，A 的 handler 无新增调用；最后一个使用者退出后中心离线且无后续重连。保留通道状态、中心帧摘要与 handler 计数用于定位。
5. 本片依据本地模板、通道源码和协议正文确定目标；设备注册、HAR 装载、原生 socket 和真实页面调用由后续运行证据判定。

## 五、结论与暂缓范围

BF001 先提供自动注册、显式启停和可观察的原生连接，BF002 再发布页面能力。优先验证重连和两阶段关闭期间的旧身份隔离。正式设备端证据由 SC-HOST 汇集，依赖 HAP 能够安装启动并从设备访问本地中心。

Windows/Linux 适配留待 R010 后续工作，其构建链与本次鸿蒙宿主验收独立；鸿蒙 legacy HTTP 服务暂缓，本次用户路径使用中心 v2。业务页面接入由各宿主自行配置，正式验证只需显式登记的测试回显能力。

## SliceSummary

- owner 为 SC-PLUGIN，节点 BF001、BF002。BF001 先建立可观察连接；BF002 消费其连接、代次与 engine 归属。
- 对外提供 engine epoch、连接状态、中心实例、快照版本、页面 selector、带身份的回调与清理结果；SC-HOST 可凭这些输出追踪一次完整回显及过期拒绝。
- 高风险分支为握手不兼容、旧连接回调、注册确认丢失、同名页面重开和双 engine 释放。现有材料仅证明 SDK 模板与已有通道契约，OHOS 运行结果待验。
