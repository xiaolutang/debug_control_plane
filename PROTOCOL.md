# debug_control_plane — 协议契约（语言无关真理源）

> 本文档是 `debug_control_plane` 框架线上协议的**语言无关契约**，是 Kotlin / Dart / Python / 未来 Swift 三端对齐的共同真理源。各端按黄金样本进行字节级或语义级对齐。
>
> 配套产物：`fixtures/` 目录（仓库根目录）承载黄金 fixture，供 BF003 跨语言一致性测试做断言输入。fixture 是协议的可执行投影，比任何描述性 schema 都硬。

---

## §0 契约边界与真理源声明

- **框架边界**：本契约覆盖 `ControlPlane` 框架拥有的 baseline 系统路由（`GET /hello`、`GET /state`、`GET /events`）、capability 声明/分发规则、SSE 编码、错误体格式和客户端发现握手。**不**覆盖任何业务 capability 的具体端点语义（如 `/input`、`/profiles/{id}` 的 body 字段）——那些是 capability 自己的 sub-contract，框架只负责路由到 handler。历史上存在的 `POST /auth/*` 授权 bootstrap 路由、Bearer 校验与 `/hello` 授权字段已按 R008 迁移整体移除，当前契约**无任何鉴权面**；移除语义与旧调用方兼容矩阵见 §2。
- **代码真理源**（Kotlin/native 实现必须对齐这些文件的线线行为）：
  - Dart HTTP/SSE 实现位于 `flutter_debug_control_plane/example/lib/src/legacy_http/`。能力、事件和路由错误类型位于 `flutter_debug_control_plane/lib/src/`。
  - 早期 HTTP/SSE 契约中的 Dart 行号引用协议初版提交 `ab34347`。在当前实现中，系统路由见 `ControlPlane.dispatch` 和 `_matchSystemRoute`，握手字段见 `_fullHello`，状态和能力清单见 `_aggregateState` 与 `_aggregateCapabilities`，事件分发见 `_onCapabilityEvent`。
  - Python：`python/debug_control_plane/device_discovery/protocol.py`、`endpoint.py`、`discovery/lan_scan.py`、`discovery/cross_identify.py`、`device_pool.py`
- **传输基线**：REST + SSE（`HttpSseTransport`）。`Transport` 抽象接口预留 WS/MCP，但**当前线上只有一个实现**，本契约以 REST+SSE 为准。WS/MCP 是未来扩展，不进入当前契约硬约束。

---

## §1 系统路由

baseline 系统路由由 `ControlPlane` 自身处理，**优先级高于 capability 路由**（`control_plane.dart:129` `_matchSystemRoute` 先判，命中即返回，capability 分发不再跑）。baseline 系统路由是 `GET /hello`、`GET /state`、`GET /events`，三者全部仅 GET，且**没有任何鉴权前置**——历史授权门已随 R008 迁移移除（见 §2）。

### 1.1 路由匹配总规则（先决约束）

| 约束 | 来源 | 说明 |
|---|---|---|
| 路径分段 | `transport.dart:63` `segments` | 请求路径按 `/` 切成段数组，如 `/profiles/abc` → `['profiles','abc']`。空尾段、重复斜杠的处理依赖各 HTTP 服务器的 `pathSegments`（Dart `Uri.pathSegments` 会去空段）。**native 实现必须复现"去空尾段"语义**，否则 `/hello/` 与 `/hello` 不等价会破坏契约。 |
| 方法大写 | `transport.dart:61` | method 统一大写比较（`GET`/`POST`）。 |
| 系统路由精确匹配 | `control_plane.dart:190-198` | 系统路由用 `_listEquals` 做**整段精确匹配**（长度 + 逐段字符串相等），不支持 `{id}` 占位符。`/hello` 必须恰好 `['hello']`。 |
| 系统优先 | `control_plane.dart:129-132` | 系统路由先判；命中后 capability 路由不再执行。即业务 capability 不得声明 `GET /hello`、`GET /state`、`GET /events`（会被框架截胡，声明了也不生效）。`/auth/*` 已不是系统路由（§2），未声明同名 capability 路由时按普通 404 兜底。 |
| baseline 系统路由仅 GET | `control_plane.dart:190-198` | baseline 三条系统路由全部 `method == 'GET'`。POST `/hello`、POST `/state` 等系统路径会落到 capability POST 分发，找不到则 404。 |

### 1.2 `GET /hello` — 发现握手 + 元数据聚合

**契约定位**：客户端（Python `device_discovery`）发现服务端的首要握手端点；也是 MCP bridge 拉取 runtime capability schema 的镜像源。

| 项 | 值 | 来源 |
|---|---|---|
| Method | `GET` | `control_plane.dart:190` |
| Path | `/hello`（段 `['hello']`） | `control_plane.dart:190` |
| Request body | 无（GET 不读 body；`http_sse_transport.dart:89-91` 仅 POST 调 `readObject`） | |
| Request headers | 无强制（Python 客户端发 `Accept: application/json`，服务端不校验） | |
| Response status | `200`（成功路径 `RouteResult.ok`） | `transport.dart:18` |
| Response Content-Type | `application/json`（`http_codec.dart:78` `ContentType.json`） | |
| Response body | JSON object，字段见下表 | `control_plane.dart:206-219` `_handleHello` |

**`/hello` 响应字段完整清单**（合并顺序见 `control_plane.dart:208-219`，后者 spread 覆盖前者同名字段）：

| key | 类型 | 来源/合并层 | 必含 | 说明 |
|---|---|---|---|---|
| `protocolVersion` | int (固定 `1`) | 框架常量 `control_plane.dart:10,209` | 是 | 协议版本，框架拥有（见 §7） |
| `app` | string | appMeta 注入（业务） | 否* | app 标识 |
| `deviceId` | string | appMeta 注入（业务） | 否* | app 内设备标识（**不稳定**，多设备撞同值，见 §6） |
| `deviceName` | string | appMeta 注入（业务） | 否* | 人类可读设备名 |
| `platform` | string | appMeta 注入（业务） | 否* | 如 `"ios"`/`"android"` |
| `capabilities` | string[] | appMeta 注入（业务） | 否* | 业务能力标签数组（语义由业务定义，框架透传） |
| `hardwareName` | string? | appMeta 注入（业务，FF001） | 否 | 真实设备名 |
| `machineId` | string? | appMeta 注入（业务，FF001） | 否 | 机型标识 |
| *(其他 appMeta 键)* | any | appMeta 注入 | 否 | 业务可自由扩展，框架只 spread |
| `serverHost` | string | `transport.serverInfo`（`http_sse_transport.dart:154`） | 是 | 客户端到达用的 host，来自 `Host` 头解析；无 Host 头时 `"0.0.0.0"` |
| `serverPort` | int | `transport.serverInfo`（`http_sse_transport.dart:155`） | 是 | 绑定端口；无 server 时 0 |
| `localIps` | string[] | `transport.serverInfo`（`http_sse_transport.dart:156`） | 是 | 本机非 loopback/非 link-local 的 IPv4 地址，升序 |
| `eventsEndpoint` | string (固定 `"/events"`) | 框架硬编码 `control_plane.dart:212` | 是 | SSE 端点路径常量 |
| `profileRevision` | int (固定 `1`) | 框架硬编码 `control_plane.dart:213` | 是 | 当前恒为 1（遗留字段，框架不维护递增） |
| *(state 聚合键)* | any | `_aggregateState()` spread `control_plane.dart:214,245-256` | 视 capability | 各 capability `state()` 返回的键值被**扁平 spread** 进 `/hello` 顶层（不嵌套）。后注册 capability 的同键覆盖先注册者（`control_plane.dart:251-253`） |
| `registeredCapabilities` | object[] | `_aggregateCapabilities()` spread `control_plane.dart:218,266-288` | 是 | runtime capability 镜像，schema 见 §3.2 |

\* `否*`：框架层不强制，但实际线上 app 的 appMeta 都会注入。Python 客户端 `NetworkTarget.from_hello` 对这些键有默认值兜底（缺 `deviceId` 时回退 `"{host}:{port}"`）。

**合并优先级**（同键后者覆盖前者）：`protocolVersion` → appMeta → serverInfo → `eventsEndpoint`/`profileRevision` → aggregateState → `registeredCapabilities`。`registeredCapabilities` 最后 spread，保证不被业务键冲掉。

`/hello` **恒返回上表完整字段**：授权移除后（§2）不再有"未授权最小 bootstrap"形态，响应中也不会出现 `authRequired`、`authStatus`、`authEndpoints` 等授权字段。

### 1.3 `GET /state` — 实时状态快照

| 项 | 值 | 来源 |
|---|---|---|
| Method | `GET` | `control_plane.dart:193` |
| Path | `/state` | `control_plane.dart:193` |
| Request body | 无 | |
| Response status | `200` | |
| Response Content-Type | `application/json` | |
| Response body | **扁平聚合状态 object**（**无 `ok` 包裹**） | `control_plane.dart:222-229` |

**关键契约细节**：
- **无顶层 `ok` 字段**。`control_plane.dart:225-227` 明确注释：遗留 `/state` 返回扁平 aggregate state，加 `ok` 会偏离 TEST01 golden snapshot 契约。这是**字节级硬约束**——native 实现的 `/state` 响应必须**不**含 `ok:true`。
- body = `_aggregateState()`（`control_plane.dart:245-256`）：遍历所有已注册 capability，把每个 `cap.state()` 的 entries 扁平 spread 进顶层 object。后注册覆盖先注册（同键）。
- 空载（无 capability）时返回 `{}`（空 object，非空数组、非 null）。

### 1.4 `GET /events` — SSE 长连接（传输层劫持）

**特殊地位**：`/events` 在 `HttpSseTransport` 中**不经过 `dispatch` 路由**，而是被传输层**劫持**为长连接 SSE 流（`http_sse_transport.dart:73-79` 在进 handler 前就 hijack）。`control_plane.dart:231-243` 的 `_handleEvents` 是"非劫持传输"的内省兜底（返回 `{ok:true, note:'event_bus_is_stream', eventsEndpoint:'/events'}`），生产 HTTP 传输永远不会走到这里。

| 项 | 值 | 来源 |
|---|---|---|
| Method | `GET`（仅 GET 劫持） | `http_sse_transport.dart:74` |
| Path | `/events`（段 `['events']`，长度恰好 1） | `http_sse_transport.dart:73-76` |
| Response status | `200` | `http_sse_transport.dart:120` |
| Response Content-Type | `text/event-stream; charset=utf-8` | `http_sse_transport.dart:122` |
| Response headers | `Cache-Control: no-cache`、`Connection: keep-alive` | `http_sse_transport.dart:123-124` |
| Response body | SSE 流，帧格式见 §4 | |
| 连接生命周期 | 长连接，直到客户端断开（write 失败检测）或 `transport.close()` | `http_sse_transport.dart:131-133,166-170` |

**第一帧硬约束**：连接建立后**立即**写 `: connected\n\n`（SSE 注释行，`http_sse_transport.dart:128`）。这是客户端判定"连上了"的信号。TEST01 golden 要求第一行是 `: connected` 而非 JSON body——**native 实现必须复现此首帧**。

`/events` 无任何 token 校验（历史 preflight 已随 §2 授权移除删除）：连接即订阅，SSE 状态码、headers、首帧和事件帧格式对一切客户端保持不变。

---

## §2 已移除的授权面（R008 迁移说明与兼容矩阵）

> 本节取代历史上（0.1.x–0.5.x）的 "Debug Plane Auth" 授权契约。R008 将调试面授权在
> Dart core / Kotlin core / Android plugin / Flutter Dart 面 / Python 适配层**整体移除**：
> 中心 hub 通道（附录 H）与保留下来的 legacy HTTP 模式均**无鉴权**——无配对、无审批、
> 无 claim、无 token。历史授权契约的逐字段描述见对应版本的 git 历史（`fixtures/` 下
> 6 个授权 golden fixtures 已一并删除）。

### 2.1 线上行为（现行契约）

- **`/auth/*` 路由已移除（404）**：`POST /auth/request`、`POST /auth/status`、
  `POST /auth/claim` 不再是系统路由，也不存在同名的框架路由。请求它们落入 §3.4 的
  兜底分支，返回标准错误体 `404 not_found`（§5.1）。
- **Bearer 解析已删除**：服务端不读取、不校验 `Authorization` header。旧客户端携带
  `Authorization: Bearer <token>` 头调用任何端点，效果与不携带完全一致——正常返回，
  不报错、不告警。
- **legacy HTTP 无 token 直接可用**：`GET /hello` 恒返回完整字段（无
  `authRequired`/`authStatus`/`authEndpoints`）；`GET /state`、capability GET/POST、
  `GET /events`（首帧 `: connected`）全部无凭证直连可用。
- **框架错误码枚举收缩**（§5.1）：`authorization_required`、`invalid_token`、
  `token_expired`、`token_revoked`、`authorization_denied`、`forbidden` 从框架枚举
  移除；业务 capability 仍可按 §5.1 自定义自己的 code。

### 2.2 新旧组合兼容矩阵

| 调用方（旧） | 服务端/宿主（新，授权移除后） | 结果 |
|---|---|---|
| 旧授权依赖方（实现过 claim/Bearer 重试的 Python 客户端、带审批接线的宿主） | 新平面（Dart/Kotlin/plugin） | **无需任何凭证**：所有端点直连可用；仍发送 Bearer 头也会被忽略。调用方删除 claim/token 代码即完成迁移 |
| 任意客户端 → `POST /auth/request` / `/auth/status` / `/auth/claim` | 新平面 | `404 not_found`（标准错误体，§5.1） |
| 旧宿主二进制/旧脚本向 Flutter 插件 `plane.start` 传**非空** `authPolicy`（`"default"`/`"auto"`/`"none"`/未知串） | 新 Android 插件 | `PlatformException(unsupported_auth_policy)` **fail-fast**，plane 不挂载、端口不绑定——明确失败而非静默降级；显式 `null` 值等同缺省，正常启动 |
| 新客户端（不带 token） | 旧（≤0.5.x、授权启用）平面 | 旧平面可能返回 `401 authorization_required`：升级服务端到授权移除版本，或整体留在旧版本线 |
| Python 旧 adapter（`McpServer` 直连 HTTP 形态） | 新 Python 包 | 构造时抛 `RuntimeError` 明确不兼容；迁移到 hub 装配（`create_hub(...)`，见 `python/README.md` 迁移节） |
| 任意客户端 | 新中心 hub（附录 H） | 无鉴权通道：宿主显式启用、配置中心地址，无 token/配对/审批 |

### 2.3 迁移步骤（按栈）

- **Dart core 宿主**：删除 `DebugAuthManager`/`DebugAuthStore`（含 in-memory、
  file-backed 实现）、`debugAuthTokenHash` 及一切 `auth.*` 调用；
  `ControlPlane(transport:, appMeta:)` 与 `start(address:, port:)` 签名不变，装配代码
  去掉 auth 接线即可。
- **Flutter 插件宿主**：删除 `AuthPolicy` 枚举与 `start(authPolicy:)` 参数——`start()`
  的通道参数是封闭集合 `{address, port, appMeta}`；`auth.approve/deny/revoke/status`
  方法已删除（旧 Dart 代码调用得到 notImplemented/`MissingPluginException`）。
- **Kotlin 宿主**：`ControlPlaneServer.create`/`PlaneCarrier.mount` 不再接受 auth
  manager；`DebugAuth*`、`PluginDebugAuth*` 全部符号已删除。
- **Python**：`mcp_plane.authorization` 与 `mcp_plane.token_provider` 已删除；
  `BridgeClient` 无 `token_provider` 参数与 `auth_*` 方法；MCP 服务改为 hub 装配
  （`create_hub(providers=..., tool_handlers=...)`）。
- **历史 token 文件**（`~/.debug-control-plane/tokens.json`、宿主
  `debug_auth_tokens.json`）：新版本**不读取、不要求、不自动删除**；可手动清理，
  其存在或损坏均不影响新路径。

### 2.4 protocolVersion 影响

授权面的增删发生在包版本层（破坏性变更，见根 CHANGELOG 的 Unreleased 条目），但
`protocolVersion` 保持 `1`（§7）：被移除的 `/hello` 授权字段本是可选扩展字段，被移除
的路由按 404 兜底，SSE 帧格式与 `/hello` 基线 schema 未变。

---

## §3 Capability 声明 + 路由分发

### 3.1 Capability 接口契约（`capability.dart:95-111`）

```
Capability {
  id: String                          // 唯一标识，注册表 key，重复抛 StateError（control_plane.dart:70-74）
  resources: List<Resource>           // GET 端点声明
  commands: List<Command>             // POST 端点声明
  events: Stream<DebugEvent>          // 事件流，框架订阅一次并加 sequence 后广播
  state(): Map<String,Object?>        // 状态快照，聚合进 /state 和 /hello
}
```

`Resource` / `Command` 声明（`capability.dart:32-60,64-88`）：

| 字段 | Resource (GET) | Command (POST) | 来源 |
|---|---|---|---|
| `method` | string（惯例 `"GET"`） | string（惯例 `"POST"`） | `capability.dart:48,76` |
| `path` | `List<String>` 段数组，支持 `{name}` 占位符 | 同左 | `capability.dart:50,77` |
| `handler` | `Future<Map<String,Object?>> Function(RouteContext)` | 同左 | `capability.dart:54,84` |
| `description` | string?（可选，`/hello.registeredCapabilities` 镜像用，null 时省略该键） | string? 同左 | `capability.dart:59,87` |

`RouteContext`（`capability.dart:8-24`）：`{pathParams: Map<String,String>, body: Map<String,Object?>, request: Object?}`。`request` 是不透明协议句柄（HTTP 传输下是 `HttpRequest`），框架从不自检，capability 需要时向下转型。

### 3.2 `/hello.registeredCapabilities` 镜像 schema（`control_plane.dart:266-288`）

runtime capability 注册表的动态镜像，供 MCP 工具层自动发现可调用端点。**这是跨语言对齐的关键 schema**——native 实现的 `/hello` 必须输出结构一致的 `registeredCapabilities`。

```jsonc
{
  "registeredCapabilities": [
    {
      "id": "<capability id>",
      "scope": "app",
      "scopeRevision": 1,
      "resources": [
        { "method": "GET", "path": ["profiles", "{id}"], "description": "..." }
      ],
      "commands": [
        { "method": "POST", "path": ["input"], "description": "..." }
      ]
    }
  ]
}
```

**字段级契约**：
- 顶层 key 固定 `registeredCapabilities`，值是数组（`control_plane.dart:267`）。
- 数组元素顺序 = 注册顺序（`_capabilities` 是 LinkedHashMap，`control_plane.dart:262` docstring 明确"Insertion order is preserved"；`aggregate_capabilities_test.dart:233-234` 实证注册序输出）。
- 每元素必有 `id`（string）、`resources`（array）、`commands`（array）三键。
- `resources`/`commands` 每元素必有 `method`（string）、`path`（array）；`description` 在非 null 时才出现（`control_plane.dart:275,282` 的 `if (r.description != null)`）。
- 每元素可选 `scope`（string，取值 `app` 或 `page`）。缺省等价 `app`，因此旧 capability 和旧 `fixtures/hello.json` 不需要补该字段；旧客户端忽略未知字段仍可解析既有 `id/resources/commands/description`。
- 每元素可选 `pageId`（string）。当 `scope == "page"` 时，`pageId` 必须存在且非空；缺 `pageId` 或空字符串是无效 page capability schema。`scope == "app"` 或缺省 app scope 时不得依赖 `pageId` 做唯一性。
- 每元素可选 `pageName`（string）。该字段仅用于展示 metadata，不参与 capability 唯一性，不要求全局唯一，也不得被拼入 capability id、MCP tool id 或 route path。
- 每元素可选 `scopeRevision`（int）。该值代表 capability scope 镜像修订号，可用于客户端判断本地 mirror 是否过期；具体递增策略由 runtime 后续实现决定。缺省 app scope 与旧 schema 不强制输出该字段。
- 同一 `id` 可以在不同 `pageId` 下作为多个 active page scope 同时出现在镜像中；协议唯一性由后续 selector/mirror 层结合 `id + scope + pageId` 处理，不能依赖单一 current page 或 `pageName`。
- Scope metadata 只描述 capability 可见范围，不是 route path 前缀。`resources[].path` 与 `commands[].path` 必须继续是 JSON 数组。

新增 scope 字段属于向后兼容扩展，`protocolVersion` 仍保持 `1`（见 §7）。

### 3.3 ⚠️ `path` 是 JSON 数组（跨语言坑，关键约束）

**`path` 字段在 `/hello.registeredCapabilities[].resources[].path` 和 `.commands[].path` 中序列化为 JSON 数组**，**不是** `/`-joined 字符串。

- 内存表示：`Resource.path` / `Command.path` 是 `List<String>`（`capability.dart:50,77`）。
- 序列化：`control_plane.dart:274` 直接 `'path': r.path` 放进 map，Dart `jsonEncode` 输出 `["profiles","{id}"]`（带方括号的 JSON 数组）。
- Dart 现状测试验证：`aggregate_capabilities_test.dart:160` 断言 `expect(res['path'], <String>['profiles']);`——确认线上输出是数组。
- **跨语言对齐**：Kotlin 用 `List<String>`，Python 端 `_opt_json_list`（`protocol.py:43-60`）当 opaque list 存。三端（Dart/Kotlin/fixture）必须一致——fixture 的 `path` 也是 JSON 数组。

> 历史注记：slice-1 §8 U1 曾标记此点存疑（"是数组还是斜杠字符串"），现已由 Dart 现状测试 (`aggregate_capabilities_test.dart:160`) + Python 解析端 (`_opt_json_list`) 共同确认是**JSON 数组**。

### 3.4 路由分发规则（`control_plane.dart:136-166`）

**核心：扁平、无前缀匹配**（decision D6，`control_plane.dart:19`）。所有 capability 的 resources/commands 共享一个全局路由表，无 `/capabilities/<id>/...` 前缀。

分发算法（伪码，对应 `control_plane.dart:136-166`）：

```
dispatch(req):
  1. system = matchSystemRoute(req.method, req.segments)   # §1.2-1.4
     if system: return ok(system(req))
  2. if req.method == 'GET':
       for cap in capabilities.values (insertion order):    # 遍历顺序敏感
         for decl in cap.resources:
           if decl.method != req.method: continue
           pathParams = {}
           if matchPath(decl.path, req.segments, pathParams):
             return ok(decl.handler(RouteContext{pathParams, body, request}))
  3. else if req.method == 'POST':
       for cap in capabilities.values:
         for decl in cap.commands:
           if decl.method != req.method: continue
           pathParams = {}
           if matchPath(decl.path, req.segments, pathParams):
             return ok(decl.handler(RouteContext{pathParams, body, request}))
  4. return error(404, 'not_found', 'Endpoint was not found.')
```

**`matchPath` 语义**（`control_plane.dart:294-311`）：
- 声明段数 ≠ 实际段数 → 不匹配。
- 逐段比较：声明段形如 `{name}`（以 `{` 开头且以 `}` 结尾）→ 捕获为 `pathParams[name] = 实际段值`（任意非空段都匹配）。
- 否则逐字符精确相等。
- **首匹配胜出**：按 capability 注册顺序、再按 resources/commands 声明顺序遍历，第一个 matchPath 成功的声明处理请求。后续声明不再尝试。→ 业务声明路径不得冲突（冲突时静默被先注册者吃掉，框架不报错）。

**POST body 解析**（`http_sse_transport.dart:88-91` + `http_codec.dart:27-39`）：
- POST 请求必须带 JSON body 且顶层是 object。非 JSON / 非 object → `RouteFailure(400, 'invalid_request', 'Request body must be valid JSON object.')`。
- GET 请求 body 恒为 `{}`（`http_sse_transport.dart:89-91`）。

**handler 返回值**：`Future<Map<String,Object?>>`，直接作为 `RouteResult.ok` 的 body（`control_plane.dart:147,162`），**不**自动包 `ok:true`。handler 想加 `ok` 得自己加。handler 抛 `RouteFailure` → 走错误契约（§5）；抛其他异常 → 500 `internal_error`（`control_plane.dart:179-185`）。

---

## §4 SSE / 事件编码

### 4.1 事件总线与 sequence 分配（`control_plane.dart:86-94`）

- 每个 capability 的 `events` stream 在注册时被框架订阅一次（`control_plane.dart:76`）。
- 事件流入时，框架**重新构造**一个 `DebugEvent`，**分配全局递增 sequence**（`control_plane.dart:88-91`，`_nextSequence++` 从 0 开始，`control_plane.dart:52`）。capability 原始的 sequence **被丢弃**。
- 同一事件被两路广播：(a) 加进内部 `_eventBus` stream（供非 HTTP 传输消费）；(b) 调 `transport.broadcast(event)`（HTTP 下写到所有 SSE 订阅者，`http_sse_transport.dart:137-145`）。
- **sequence 是进程级单调递增**，跨 capability 共享一个计数器，从 0 起。重启归零。

### 4.2 `DebugEvent` 序列化 schema（`debug_event.dart:33-35`）

```jsonc
{ "type": "<event type>", "sequence": <int>, ...payload }
```

- 顶层必有 `type`（string）、`sequence`（int）。
- `payload`（`Map<String,Object?>`）被**展开**进顶层（`debug_event.dart:34` `{type, sequence, ...payload}`），**不嵌套**在 `payload` key 下。
- payload 键名是业务定义的 camelCase。框架不规定 payload 内容，只保证 `type`/`sequence` 前置 + payload 扁平展开。

### 4.3 SSE 事件帧编码（`http_sse_transport.dart:139-140`）

每一事件帧（SSE spec 兼容）：

```
event: <event.type>\n
data: <jsonEncode(event.toJson())>\n
\n
```

即：
- `event:` 行 = 事件的 `type` 字段（如 `event: controller_state_changed`）。
- `data:` 行 = 整个 `toJson()` 结果的**单行** JSON 字符串（`jsonEncode` 不换行）。注意是整个事件（含 type/sequence/payload）作为 data，不是只 payload。
- 帧以 `\n\n` 结束（一个空行）。
- **无 `id:` 字段**、**无 `retry:` 字段**。SSE Last-Event-ID 重连机制**未实现**（客户端断连重连后 sequence 不续传，从当前 `_nextSequence` 继续，丢中间事件）。

### 4.4 连接建立首帧（`http_sse_transport.dart:128`）

```
: connected\n
\n
```

SSE 注释行（以 `:` 开头），客户端忽略内容但可用于探测连接已建立。**这是首帧硬约束**——必须在写响应头后、flush 前**立即**写。

### 4.5 心跳 / keepalive

**当前框架不发心跳**。`broadcast` 仅在有事件时触发（`control_plane.dart:93`）。长时间无事件时 SSE 连接静默——靠 TCP keepalive 和客户端 write 失败检测断连。

### 4.6 Content-Type 与响应头（`http_sse_transport.dart:120-124`）

```
HTTP/1.1 200 OK
Content-Type: text/event-stream; charset=utf-8
Cache-Control: no-cache
Connection: keep-alive
```

`bufferOutput = false`（`http_sse_transport.dart:119`）——禁用缓冲，每帧立即 flush（`http_sse_transport.dart:129,186`）。

### 4.7 连接生命周期

- **建连**：客户端 GET `/events` → 服务端写头 + `: connected` + flush → 加入 `_sseSubscribers` 集合（`http_sse_transport.dart:126-129`）。
- **广播**：`broadcast` 遍历订阅者集合的**拷贝**（防止迭代中增删，`http_sse_transport.dart:142`），每订阅者 best-effort write；write 抛异常被吞（`http_sse_transport.dart:190-192`），靠 `response.done` 的 `whenComplete` 移除死订阅者（`http_sse_transport.dart:131-133`）。
- **断连**：客户端断开 → `response.done` 完成 → 从集合移除。或 `transport.close()` 主动关所有订阅者（`http_sse_transport.dart:166-169`）。

---

## §5 错误契约

### 5.1 错误响应体 schema（`transport.dart:22-37` `RouteResult.error` + `http_codec.dart:85-96` `writeError`）

```jsonc
{ "ok": false, "code": "<machine-readable code>", "message": "<human-readable>" }
```

- 顶层必有 `ok`（固定 `false`）、`code`（string）、`message`（string）。
- 可选 `extra` 键（`RouteResult.error` 的 `extra` 参数，`transport.dart:25-27`）被 spread 进顶层。当前框架自身错误不带 extra；业务 capability 可自带。
- Content-Type `application/json`，status code 由错误类型决定。

### 5.2 RouteFailure → HTTP 状态码映射

错误来源两类（`control_plane.dart:173-185`）：

| 来源 | 触发 | statusCode | code | message | 来源行号 |
|---|---|---|---|---|---|
| `RouteFailure` 抛出 | capability handler 或框架主动抛 | 由 `RouteFailure.statusCode` 决定 | 由 `RouteFailure.code` 决定 | 由 `RouteFailure.message` 决定 | `control_plane.dart:173-178` |
| 其他异常 | handler 抛非 RouteFailure | `500` | `"internal_error"` | `error.toString()` | `control_plane.dart:179-185` |
| 404 路由未命中 | 系统路由 + capability 都不匹配 | `404` | `"not_found"` | `"Endpoint was not found."` | `control_plane.dart:168-172` |
| POST body 非法 | JSON 解析失败 / 非 object | `400` | `"invalid_request"` | `"Request body must be valid JSON object."` 或 `"Expected object."` 或 `"Expected non-empty string."` | `http_codec.dart:33-61` |
| page capability 已离开 | 客户端调用本地 mirror 中已不存在的 page capability | `410` | `"page_capability_gone"` | `"Page capability is no longer available. Refresh /hello before invoking tools."` | R003-BF001 协议扩展 |
| capability scope mirror 过期 | 客户端携带的 scope revision 落后于 runtime 当前镜像 | `409` | `"capability_scope_expired"` | `"Capability scope mirror expired. Refresh /hello before invoking tools."` | R003-BF001 协议扩展 |
| capability 重复注册 | `register` 同 id | —（抛 `StateError`，**不**走 HTTP，是启动期错误） | — | `"Capability already registered: <id>"` | `control_plane.dart:70-74` |

**框架内置的错误 code 枚举**（跨语言对齐用，native 必须用相同字符串）：
- `not_found`（404）
- `invalid_request`（400）
- `internal_error`（500）
- `page_capability_gone`（410）
- `capability_scope_expired`（409）

业务 capability 可自定义 code（如 `real_controller_active`、`profile_not_found`），但框架层只保证上表列出的框架 code。

历史上的鉴权 code（`authorization_required`/`invalid_token`/`token_expired`/`token_revoked`/`authorization_denied`/`forbidden`）已随 §2 授权面移除而退出框架枚举；新代码不得再生成它们。

page scope 相关错误同样使用 §5.1 的错误体 schema：

```json
{ "ok": false, "code": "page_capability_gone", "message": "Page capability is no longer available. Refresh /hello before invoking tools." }
```

客户端收到 `page_capability_gone` 或 `capability_scope_expired` 后，必须把本地 capability mirror 标记为 stale，重新拉取 `GET /hello`，并基于新镜像重新选择工具。客户端不得对旧工具、旧 `pageId` 或旧 `scopeRevision` 做盲目重试。

### 5.3 HTTP 层错误捕获（`http_sse_transport.dart:100-114`）

传输层在 `_handleRoute` 里 catch 两类：`RouteFailure` → `writeError`；其他 → 500 `internal_error`。这与 `dispatch` 内部的 catch（`control_plane.dart:173-185`）**双重兜底**——正常路径 dispatch 已把异常转成 `RouteResult.error`，传输层只在 dispatch 本身抛出时兜底。native 实现需保证 handler 异常不泄漏成传输层栈 trace。

---

## §6 客户端发现契约（Python `device_discovery`）

> **边界**：本节是"客户端如何发现并识别服务端"的契约。R025 明确"不动客户端发现层协议"，所以 native 实现的服务端必须让现有 Python 客户端**零改动**就能发现。这约束了 `/hello` 的字段稳定性。

### 6.1 发现机制总览

两条并行发现通道，结果交叉识别（`cross_identify.py`）：

| 通道 | 机制 | 产物 | 来源 |
|---|---|---|---|
| **LAN 扫描** | 并发 HTTP probe `/hello` 整个 /24 网段 | `LanCandidate(host, port, network_target)` | `lan_scan.py`、`endpoint.py` |
| **USB 身份** | 平台命令（adb/ios 相关）拿设备 serial/model | `UsbCandidate(device_id, platform, model, android_lan_ip?)` | `usb_identity.py` |
| **交叉识别** | 纯函数，USB 候选 ⊕ LAN 候选 → `DeviceRecord` | `DeviceRecord` 列表 | `cross_identify.py` |

### 6.2 LAN 扫描握手契约（`endpoint.py` `probe_hello`）

| 项 | 值 | 来源 |
|---|---|---|
| Method | `GET` | `endpoint.py` |
| URL | `http://<host>:<port>/hello` | `endpoint.py` |
| Headers | `Accept: application/json`（客户端发，服务端不强制） | `endpoint.py` |
| Timeout | 默认 1.0s（`probe_hello`），LanScan 用 2.5s（`DEFAULT_PROBE_TIMEOUT`） | |
| 成功判定 | HTTP 响应 body 是 JSON object → `NetworkTarget.from_hello` | `endpoint.py` |
| 失败容忍 | `OSError`/`URLError`/`TimeoutError`/`ValueError`/`JSONDecodeError`/非 dict → 返回 None（吞掉，不抛） | `endpoint.py` |
| 端口 | **固定 18080**（`DEFAULT_PORT`） | `lan_scan.py:49`、`endpoint.py:26` |
| 网段来源 | `VpnImmune.lan_cidr()`（路由表法，绕 VPN TUN 污染），fallback socket 出口法 | `lan_scan.py`、`endpoint.py` |
| 并发 | 64 worker，/24 网段 254 host 约 4 轮，总耗时 < 10s | `lan_scan.py` |

**关键**：服务端**必须**在 18080 端口监听，否则 LAN 扫描发现不到。这是硬编码约定，非协商。

### 6.3 device_id 来源契约（decision D9，跨语言关键）

**`DeviceRecord.device_id` 绝不来自 `/hello.deviceId`**（`device_pool.py:73-75`、`cross_identify.py:14-15`）。

原因：`/hello.deviceId` 是 app 注入的固定字符串（线上 iOS 是 `gmacro-virtual-ios`），**多台同平台设备撞同一个值**，无法区分。

device_id 真实来源（`cross_identify.py` `_merge`）：
- **Android**：USB 的 adb serial（`UsbCandidate.device_id`）。
- **iOS**：usbmuxd id。
- **manual 注册**：`manual-<sha1(host)[:16]>`（`device_pool.py:346-359`）。

→ **对 native 的约束**：native 实现的服务端 `/hello.deviceId` 可以继续输出 app 注入值（框架透传 appMeta），但**跨设备唯一性由 USB 身份保证，不依赖 `/hello.deviceId`**。

### 6.4 交叉识别分层兜底链（`cross_identify.py`）

5 层逐层抽取已匹配对，每层从剩余池移除已配项：

| 层 | 匹配键 | 适用 | reason 标签 |
|---|---|---|---|
| 2（先判） | `UsbCandidate.android_lan_ip == LanCandidate.host`（精确 IP） | Android 独有 | `android_ip` |
| 1 | 单 USB + 单 LAN 1对1 直接合并（退化兜底） | 两侧各剩一个 | `single_device` |
| 3 | `(hardwareName, machineId)` 桥梁字段联合键，要求 lan_pool 内唯一 | 多设备、有 FF001 字段 | `bridge_field` |
| 4/5 | 无法消歧 → `[ambiguous]` 标记，不强行猜 | iOS 同型号同名 | `ambiguous` |

→ **对 native 的约束**：若 native 实现要支持多设备发现，`/hello` 必须输出 `hardwareName` + `machineId`（FF001），否则只能走层 1/2。单设备场景可省。

---

## §7 protocolVersion（跨语言硬常量）

- **`protocolVersion = 1`** 是跨语言硬常量（`control_plane.dart:10` `kDebugControlPlaneProtocolVersion`）。
- **独立于包版本**：Dart pubspec 当前 `0.1.2`、Python `0.1.1`、Kotlin 未来 `0.2.0`——包版本各自演进，但 `protocolVersion` 三端必须同值 `1`。只有协议发生不兼容破坏性变更时才递增（如 SSE 帧格式改、`/hello` schema 删字段），向后兼容的字段新增**不**递增。R008 移除授权面（§2）不递增 `protocolVersion`：被移除的 `/hello` 授权字段本是可选扩展、被移除的路由按 404 兜底，`/hello` 基线 schema 与 SSE 帧格式未变。
- **fixture 守卫**：`fixtures/hello.json` 的 `protocolVersion` 字段固定 `1`，BF004-3 的 `ci/protocol-version-guard.sh` 会校验三端（Dart 常量 / Kotlin 常量 / fixture 值）同值。

---

## §8 不确定点 / 已知历史包袱

以下点是 Dart 现状的已知行为，native 实现照搬即可，但标注以待未来决策：

- **U1（已消解）**：`registeredCapabilities[].resources[].path` 序列化格式——slice-1 曾存疑，现由 `aggregate_capabilities_test.dart:160` + Python `_opt_json_list` 确认是 **JSON 数组**（§3.3）。
- **U2**：SSE 心跳策略缺失。当前无应用层心跳，长时间无事件时连接静默。native（尤其 Android 的 NetworkCallback 网络切换）是否补 `: ping\n\n` 心跳待决策。
- **U3**：sequence 重连不续传。SSE 无 `id:` 字段，客户端断连重连无法用 `Last-Event-ID` 续传。
- **U4**：`/events` 内省兜底（`{ok:true, note:'event_bus_is_stream'}`）在生产 HTTP 传输下永远不可达（被 hijack）。native 若用不同传输实现，建议保留兜底（契约完整性），标注"仅非 SSE 传输可达"。
- **U5**：`profileRevision` 恒为 1（`control_plane.dart:213`）。遗留字段，框架不维护递增。Python 端解析它但无递增触发逻辑。native 照搬 `1`。
- **U6**：POST body 强制 object。空 body 会触发 JSON 解析失败 → 400 `invalid_request`。某些 capability command 语义上可能不需 body（如 `/reset`）——当前契约下也得发 `{}`。
- **U7**：path 段空尾处理依赖 HTTP 服务器实现。Dart `Uri.pathSegments` 去尾部空段（`/hello/` → `['hello']`）。native 必须复现"去空尾段"语义（spike-a 的 `RoutePath.segments()` 已对齐）。

---

## 附：契约字段速查表（跨语言对齐用）

| 契约点 | 确切值 | native 必须对齐 | fixture 参考 |
|---|---|---|---|
| 协议版本 | `protocolVersion = 1` | 是 | `fixtures/hello.json` |
| 系统路由 | `GET /hello`、`GET /state`、`GET /events` | 是 | `fixtures/hello.json` / `state-*.json` / `sse-*.bin` |
| 授权面 | 已移除：`POST /auth/*` → `404 not_found`；`Authorization` header 不解析 | 是（语义级） | 见 §2（授权 fixtures 已删除） |
| `/events` 首帧 | `: connected\n\n` | 是（字节级） | `fixtures/sse-connected.bin` |
| SSE 事件帧 | `event: <type>\ndata: <json>\n\n` | 是（字节级） | `fixtures/sse-event-frame.bin` |
| `/state` 无 `ok` 包裹 | 扁平 object | 是 | `fixtures/state-empty.json` / `state-with-cap.json` |
| 错误体 | `{ok:false, code, message}` | 是 | `fixtures/error-*.json` |
| 错误 code 枚举 | `not_found`/`invalid_request`/`internal_error` | 是（字符串级） | `fixtures/error-404.json` / `error-400.json` / `error-500.json` |
| 端口 | 18080 | 是 | `fixtures/discovery-python.json` |
| `/hello.registeredCapabilities` schema | `[{id, resources:[{method,path,description?}], commands:[...]}]` | 是（结构级） | `fixtures/hello.json` |
| **`path` 是 JSON 数组** | `["profiles","{id}"]` 而非 `"/profiles/{id}"` | 是（跨语言坑） | `fixtures/route-decl.json` / `hello.json` |
| Content-Type (JSON) | `application/json` | 是 | — |
| Content-Type (SSE) | `text/event-stream; charset=utf-8` | 是 | — |
| SSE headers | `Cache-Control: no-cache`, `Connection: keep-alive` | 是 | — |
| 路由匹配 | 扁平、无前缀、首匹配胜出、`{name}` 占位符 | 是（语义级） | `fixtures/route-decl.json` |
| POST body 强制 object | 非 object → 400 | 是 | `fixtures/error-400.json` |
| `DebugEvent.toJson` | `{type, sequence, ...payload}` | 是 | `fixtures/sse-event-frame.bin` |

---

## 附录 H：hub v1 中心通道（R008 目标契约）

本附录描述中心接入目标。新中心和新接入不提供连接或操作鉴权；宿主显式启用、配置中心地址并管理生命周期。上文 HTTP/SSE 的授权面已按 §2 迁移整体删除（legacy HTTP 同样无鉴权）；历史 token 文件不读取、不自动删除。旧 App 的 HTTP 服务不等于 hub 接入；旧 adapter 不兼容中心通道时明确报错。

### H.1 通道、标识与帧

中心在配置端口提供 WebSocket `/app` 与 `/mcp`。App 主动连接 `/app`；stdio 薄入口连接本机 `/mcp`，每条连接对应独立 MCP session，每条 JSON-RPC 消息以单个文本帧透传；通知没有 request id。端口被占用时明确失败，不隐式换端口；只有显式配置端口 0 时才由系统分配。AI 会话绑定的目标不因重连或同名应用静默切换。

App 通道每帧是一个 JSON 对象，必含 `type` 字符串和整数 `hubProtocol: 1`；下面的字段均为必填。v1 外层帧字段集合严格等于 `type`、`hubProtocol` 和下表该类型的必填字段；缺字段或额外字段均为 `invalid_frame`。未知 type、版本不兼容、非法 JSON、字段类型不符或单帧超限应明确报错并关闭对应连接。标识符 `deviceId`、`deviceName`、`appId`、`appName` 非空；`instanceId` 是每进程实例以安全随机源生成的 16 字节、编码为 32 位小写十六进制。`generation` 是中心在其进程生命周期内为连接分配的递增正整数；它不在中心重启后承诺稳定。中心必须同时校验实际连接对象，不能仅信任对端携带的 generation。同一 instanceId 新连接仅在设备和应用标识一致时替换旧代次，否则拒绝冲突；旧连接迟到消息不得影响新连接。

| type | 方向 | 附加必填字段与约束 |
|---|---|---|
| `hello` | App → 中心 | `deviceId`, `deviceName`, `appId`, `appName`, `instanceId` |
| `welcome` | 中心 → App | `instanceId`, `generation` |
| `request` | 中心 → App | `requestId`, `instanceId`, `generation`, `method`, `segments`, `headers`, `body`；method 为 `GET` 或 `POST`，segments 为路径分段字符串数组，headers 为字符串映射，body 为 JSON 值 |
| `response` | App → 中心 | `requestId`, `instanceId`, `generation`, `status`, `body`；status 为整数，body 为 JSON 值 |
| `snapshot` | 中心 → App | `requestId`, `instanceId`, `generation` |
| `snapshotResult` | App → 中心 | `requestId`, `instanceId`, `generation`, `registryRevision`, `capabilities`；返回同一注册表锁下复制的声明与 revision，不用异步 state 聚合冒充原子快照 |
| `subscribe` | 中心 → App | `subscriptionId`, `instanceId`, `generation`, `eventTypes`；eventTypes 为字符串数组，空数组订阅全部事件类型，非空数组只投递事件 `type` 命中者 |
| `subscribed` | App → 中心 | `subscriptionId`, `instanceId`, `generation`；确认消费端已注册 |
| `event` | App → 中心 | `subscriptionId`, `instanceId`, `generation`, `payload`；payload 为 JSON 值，映射 App eventBus 事件时即 §4.2 的 DebugEvent 序列化（`{type, sequence, ...payload}` 扁平展开） |
| `unsubscribe` | 中心 → App | `subscriptionId`, `instanceId`, `generation` |
| `subscriptionEnd` | App → 中心 | `subscriptionId`, `instanceId`, `generation`, `reason`；reason 为非空字符串（如 `cancelled`、`subscription_overflow`，不构成封闭枚举） |

`requestId` 和 `subscriptionId` 是非空字符串；二者均由中心生成，在该中心进程生命周期内唯一。请求可并发、响应可乱序；中心只接受与实际连接、实例、generation 及在途 requestId 匹配的响应，未知 requestId 和超时后的迟到响应均丢弃。仅允许设计定义的 method/path 组合，不能仅凭 GET/POST 放行任意路径。

`snapshotResult.capabilities` 是 capability 声明数组，沿用 §3.2 的 `id`、`resources`、`commands`、`scope`、`pageId`、`scopeRevision` 等字段及路由 schema；page scope 必须有非空 pageId，`scopeRevision` 与本实例 capability 作用域匹配，`registryRevision` 标识同一锁内快照的注册表版本，二者不能互换。页面 selector 通过 request.headers 映射到现有 `X-DCP-Capability-Id`、`X-DCP-Capability-Scope`、`X-DCP-Page-Id`、`X-DCP-Scope-Revision`，其值为字符串；执行端在作用域锁内校验 `(capabilityId, pageId, scopeRevision)`，失效时拒绝执行。示例同时覆盖 app 与 page scope，不能将静态示例当成运行态快照。

页面能力的调用与注销共用作用域锁：执行前校验 selector 和 `OPEN` 状态并取得在途租约；注销在线性化点将作用域置为 `CLOSING`、从可发现注册表移除并更新 registry revision，此后新调用返回 `page_capability_gone`。此前已取得租约的 handler 可以完成；调用异常或取消时也必须在 finally 释放租约，宿主须等待在途租约释放后再销毁页面资源。`closeBegin` 仅执行关闭标记并返回 closeId，不等待；`closeAwait` 等待对应租约释放。handler 内通过 invocationId 标识持有的租约，自注销等待自身时必须返回 `scope_close_reentrant`，不得死锁；Flutter 跨通道传播 invocationId，engine detach 时清理所属注册与租约。

### H.2 查询、错误与订阅释放

每个针对实例的 MCP 工具 inputSchema 必须包含整数 `binding_epoch`；动态工具以 `const` 固定为该视图生成时的 epoch，通用实例操作也必须显式传入 `select_instance` 返回的 epoch。调用进入会话锁后先校验 epoch 与目标均匹配当前绑定，失配返回 `binding_changed` 且不得转发；通过后固定原 instance 和 generation。调用结果包含实际 `instance_id` 与 `binding_epoch`，即使随后切换也不得归到新目标。

每次显式 `tools/list` 或 `list_capabilities` 对已绑定 App 实时请求 snapshot；结果必须再次核对 session、instance、binding epoch 和 generation。快照失败与空 capability 集合可区分，不能以旧缓存冒充实时结果。页面变化主动通知属于后续阶段；当前操作执行前仍应拒绝已失效 selector。会话切换、断线及迟到响应不得把请求或结果转投其他实例。

以下为调用者可识别的错误语义；具体 MCP 错误封装由后续实现统一，不能把下表理解为新增的 App 帧类型：

| code | 含义 |
|---|---|
| `target_not_selected` | 会话尚未选择实例 |
| `binding_changed` | 操作使用的绑定版本已变化；重新查询，不自动改投 |
| `target_offline` | 调用前目标离线 |
| `connection_lost` | 已发送后断线，执行结果未知，不自动重放 |
| `request_timeout` | 已发送后超时，执行结果未知，不自动重放 |
| `page_capability_gone` | selector 已失效，不执行 |
| `protocol_incompatible` / `invalid_frame` | 版本或帧不兼容，关闭连接 |
| `busy` | 有界并发或队列已满，未转发的请求可由调用者稍后重试 |
| `subscription_timeout` | 订阅确认超过上限；尝试取消并释放中心资源 |

默认单帧上限 1 MiB，每连接最多 64 个在途请求；请求超时默认 10 秒。以 WebSocket ping/pong 每 10 秒探活，连续 30 秒未收到有效 pong 判离线。数值须可配置以便测试，失败不得自动重放可能有副作用的请求。

订阅由会话和目标实例共同限定：App 先注册消费者、发送 `subscribed`，之后才能发送该订阅的 `event`；中心等待确认最多 3 秒，超时尝试发送 `unsubscribe` 并在 finally 释放队列。一次订阅工具调用在确认后最多收集 16 个事件或等待 1 秒；安静时也须返回空数组，结束后发送 `unsubscribe` 并释放队列。App 的注销、连接关闭及宿主 detach 必须释放对应消费者；`subscriptionEnd` 后不得继续接收该订阅事件。队列溢出、断线、取消须显式终止，恢复后由调用方重新订阅，不静默重放。

### H.3 共享示例与验证边界

`fixtures/hub-v1/` 是本附录的共享示例：每个 JSON 文件是一个对象数组；`snapshot.json` 覆盖请求和结果，`event.json` 覆盖 subscribe/subscribed/event/unsubscribe/subscriptionEnd，`invalid.json` 为 `{case, frame}` 数组，其文件本身也是合法 JSON，但 `frame` 按本契约非法。`hello.json`、`welcome.json`、`request.json`、`response.json` 分别提供合法帧。示例不代表实现已存在；Python 严格编解码在 BF002 实现，Python/Dart/Kotlin 真实消费一致性与跨栈联调在 BF016 验收。

---

## 附录 I：hub v2 中心通道（R009 目标契约）

本附录是 R009 动态页面能力的 hub 通道协议目标契约。除本附录明确修改处外，hub 通道其余语义——通道与标识、会话与 generation 隔离、订阅释放、限流与超时——全部沿用附录 H。实施过渡期仓库处于 v1 默认 + v2 声明共存状态，过渡状态不可发布；全部默认路径原子切换到 v2-only 及其回归归 BF013。本附录与 `fixtures/hub-v2/` 同任务原子交付，是 v2 的协议真相源；它与 §7 的 `protocolVersion`（HTTP 通道常量 `1`）是两个不同的版本字段，不得混淆或联动修改。

### I.1 版本 2 握手与双向混版拒绝

App 通道每帧必含 `type` 字符串与整数 `hubProtocol: 2`。hello/welcome 握手机制沿用附录 H.1：hello 携带 `deviceId`、`deviceName`、`appId`、`appName`、`instanceId`，welcome 返回 `instanceId`、`generation`，标识与冲突规则不变；版本号升为 2，不静默降级，v2 Hub 只接受版本 2。

v2 帧类型集合：附录 H.1 的全部 v1 帧类型（hello/welcome/request/response/snapshot/snapshotResult/subscribe/subscribed/event/unsubscribe/subscriptionEnd）在 v2 全部沿用，外层帧字段严格集合规则同 v1——每帧字段严格等于 `type`、`hubProtocol` 与该类型必填字段，缺字段或额外字段均为 `invalid_frame`——并新增 App → 中心方向的 `capabilitiesChanged`。

双向混版拒绝矩阵：两个方向的混版都在 hello 握手处明确拒绝，错误码 `protocol_incompatible`，关闭连接，不注册实例，不静默降级。

| 组合 | 行为 |
|---|---|
| v2 App + v2 Hub | 正常握手（整数 `hubProtocol: 2`） |
| v1 App（`hubProtocol: 1`）+ v2 Hub | v2 Hub 在握手处明确拒绝：`protocol_incompatible`，关闭连接，不注册；v2 侧稳定拒绝并限流、记录 |
| v2 App + v1 Hub | v1 视角下 `hubProtocol: 2` 非法（附录 H 版本不兼容规则），v1 Hub 拒绝；v2 App 识别版本不兼容后停止自动重连并给出可识别错误，升级匹配两端或显式重启后恢复 |
| v1 App + v1 Hub | 附录 H 既有行为，不变 |

对既有 v1 客户端连接 v2 Hub 被拒后的重连行为不作虚构承诺（由 v1 实际实现决定），本附录只承诺 v2 侧稳定拒绝。同一混版事实在两版各为反例：`fixtures/hub-v1/invalid.json` 的 `unsupported_version`（hello 携带 `hubProtocol: 2`，v1 视角非法）与 `fixtures/hub-v2/invalid.json` 的 `unsupported_version`（hello 携带 `hubProtocol: 1`，v2 视角非法）互为对偶，构成上述矩阵的静态证据；真实两版本握手与 wire 帧拒绝行为以 R008 实际握手契约为准并在 BF010 用真实实现验证。

### I.2 capabilitiesChanged 变化帧与 registryRevision 合同

`capabilitiesChanged` 是失效信号帧，方向 App → 中心，字段恰为 `hubProtocol: 2`、`type: "capabilitiesChanged"`、`instanceId`、`generation`、`registryRevision`，缺一或多余均为 `invalid_frame`。它是失效信号，不承载增量 schema：消费端收到信号后另行通过 snapshot 全量获取当前声明（DEC-R009-01）。帧绑定当前 socket 与中心分配的 generation，instanceId 与 generation 的格式约束沿用附录 H.1；未知消息类型按附录 H 协议错误规则处理。

`registryRevision` 是当前 App 进程注册表的单调非负整数，编码为 JSON 安全整数 `0..9007199254740991`；注册、注销以及通过关闭再注册改变 schema 时在同一注册表序列化边界递增（DEC-R009-04），不引入原地修改 API，新进程新实例从零起，不跨 instance 或 generation 比较 revision。达到上界后注册表进入 fail-closed：拒绝新增注册、拒绝旧调用获准、关闭中心连接，仍允许本地页面关闭和销毁，不回绕，须重启 App 产生新实例后恢复。字段缺失、非整数（含小数）、负数、越界（大于 9007199254740991）或错误类型按协议错误关闭该连接。

### I.3 沿用 R008 的页面 selector 与错误合同

v2 不另造第二套 selector 或错误码。页面 selector 沿用附录 H.1：`request.headers` 的 `X-DCP-Capability-Id`、`X-DCP-Capability-Scope`、`X-DCP-Page-Id`、`X-DCP-Scope-Revision`（值为字符串），执行端在作用域锁内校验 `(capabilityId, pageId, scopeRevision)`。错误合同按实际出处分别锚定沿用：hub 通道错误语义沿用附录 H.2（含 `page_capability_gone`、`protocol_incompatible` / `invalid_frame`、`binding_changed`、`target_not_selected` 等），`capability_scope_expired` 沿用 §5.2（HTTP 通道 RouteFailure → 409 映射）。页面能力的执行租约、注销线性化点与过期拒绝语义均不变（DEC-R009-05：Native commit 为 Flutter 生效点）。

### I.4 共享示例与验证边界

`fixtures/hub-v2/` 是本附录的共享示例，形态沿用 H.3 惯例：每个 JSON 文件是对象数组；`invalid.json` 为 `{case, frame}` 数组，其文件本身也是合法 JSON，但 `frame` 按本契约非法。`hello.json` 提供合法 v2 hello 帧；`capabilities-changed.json` 提供合法 `capabilitiesChanged` 帧，并含 `registryRevision` 上下界正例（`0` 与 `9007199254740991`）。示例不代表实现已存在：Python 严格编解码在 R009-BF002 实现，Kotlin HubClient 消费自 R009-BF005 起，真实混版握手验证在 R009-BF010，跨栈一致性与 v2-only 原子切换及回归在 R009-BF013；过渡状态不可发布。静态守卫 `ci/r009-protocol-static-check.py` 校验 `fixtures/hub-v1/` 与 `fixtures/hub-v2/` 全部文件及本附录的双向混版拒绝与 revision 边界声明。

### 本机 MCP 的 Hub 兼容性发现

MCP `initialize` 返回的 `serverInfo.name` 为 `debug-control-plane-hub`。支持自动发现的 Hub 在 `capabilities.experimental["debug-control-plane"].hubProtocols` 声明当前接受的 App 协议整数版本列表。本机入口校验 MCP 协议与 App 协议兼容性。0.6.0 Hub 缺省该扩展，沿用原有 MCP 协商及 App hello 握手。
