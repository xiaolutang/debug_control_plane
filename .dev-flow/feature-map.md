# 功能地图

## 模块依赖图

```mermaid
flowchart TD
  Business[业务 App] --> FlutterPlugin[flutter_debug_control_plane]
  Business --> KotlinCore[kotlin core]
  FlutterPlugin --> KotlinCore
  Business --> DartCore[dart package]
  PythonMcp[python mcp_plane] --> DeviceDiscovery[python device_discovery]
  PythonMcp --> Hub[python hub 中心]
  Hub <--> KotlinCore
  FlutterPlugin --> OhosPlugin[OHOS ArkTS plugin]
  OhosPlugin <--> Hub
  Hub <--> FlutterPlugin
  Hub --> Protocol
  Protocol[PROTOCOL.md + fixtures]
  DartCore --> Protocol
  PythonMcp --> Protocol
```

## 能力关系

- `ControlPlane`：注册 capability、聚合 state、派发 resource/command、广播 event；scope-aware registry 聚合 app/page 双 scope。
- `Transport`：承载 HTTP/SSE wire contract，屏蔽上层路由逻辑。
- `Capability`：业务侧实现的调试能力声明与处理入口，含 scope/pageId/scopeRevision 元数据。
- `ScopedCapabilityKey`：Kotlin `BridgeCapabilityIdentity` = Dart `_ScopedCapabilityKey` = Python 同构 key，page 级注册互不冲突。
- `SelectorDispatch`：`X-DCP-Capability-*` selector 头转发；page capability gone 后 410 `page_capability_gone` + refresh 提示。
- `BridgeClient`：Python 端 device_id 到 App debug plane HTTP 请求转发。
- `CapabilityMirror`：把 `/hello.registeredCapabilities` 映射成 MCP tool manifest，镜像 scope 元数据并刷新 stale page tool。
- `McpServer`：把 Python adapter 暴露为 MCP stdio server。
- `HubServer`：真实 WebSocket 中心（websockets，`--port 0` 动态地址 + stderr HUB_READY 标记 + 心跳 ping/pong 超时清理）；实例注册表（32 位小写十六进制 instanceId、online/offline 生命周期、registryRevision 修订号经 snapshotResult 透出）。
- `HubMcpSession`：MCP 会话绑定 hub 实例——binding_epoch 原子递增防串扰（旧 epoch 调用 binding_changed、在途结果标注原 epoch 不覆盖新绑定）、动态工具视图按绑定实时构建（binding_epoch const schema，select 后 tools/list 实时刷新）、订阅 ack/收集/安静窗口/burst 上限、同 id 错误路径。
- `HubClient`：Kotlin 原生 WebSocket 客户端（okhttp3）——stdin JSON 协议 driver 模式（ready 单行握手）+ 真实重连重登记；`HubTestDriver`/`HubJson`（gson 严格解析）支撑 JVM 侧驱动。
- `NativeRegistration`：Flutter Android 经原生建连注册（Dart 无中心 socket，MethodChannel 驱动 test-only 控制通道）；双 applicationId 宿主（alpha/beta flavor）同设备并存，controlPort 经 ready JSON 取得后 adb forward。
- `CrossStackE2E`：ci/r008-hub-e2e.sh 跨栈真机 e2e 编排（设备选择唯一在线/DCP_TEST_DEVICE 指定/无设备精确 XLF_DEFERRED:device_required + 77 退出；DCP_HUB_E2E 开门变量防全量套件冒充 pass）。
- `DynamicPageCapability`：页面级动态能力协议 v2——进入注册/离开释放（lease barrier 挂起 handler + page_capability_gone）、变更通知 200ms 合并窗口（首窗不延迟、epoch 切换丢弃旧通知）、静默丢失主动查询恢复、同实例重连全同步（generation 重建 per-generation 基线）；混版象限（old v1 app 拒绝语义）经 git archive 对测验证。
- `DynamicE2E`：ci/r009-dynamic-e2e.sh 真实跨语言动态能力 e2e（4 场景 + 混版象限 19 子场景）——AVD 无头自举（-no-snapshot，sys.boot_completed 等待）/真机/精确 deferred 三形态；watchdog 看门狗；pytest 协调器驱动真实 Kotlin/Flutter driver。
- `CrossStackCoverage`：ci/r009-coverage.sh 四端新增代码行覆盖率检具——隔离工作区 rsync、python pytest-cov/kotlin jacoco/dart+flutter --coverage、changed-lines 对 baseline diff 归因、空端 EMPTY 显式声明。
- `FullCiGuard`：ci/ci-check-all.sh 12 步全量守卫——步骤 [3] plugin 测试经 BF027 隔离 helper（真实工作区 pubspec override/lock 结构性零写入）+ 三包快照守卫分级断言（override 三态最严/lock 按 before 存在性分级，终局比对覆盖全部 12 步）+ 步骤 [10][11] 双 e2e 包装纳入（deferred 字节精确判定 + 三形态 stdout 回放 + E2E_OUTCOMES 数组两腿独立报告）+ 步骤 [12] r009-coverage 四端行覆盖率（0.80 门槛）。

## 已归档能力

- R001：App debug plane 授权门，Python BridgeClient token 透传和授权错误处理。
- R002：Flutter 真实宿主验收 App、App 侧授权弹窗/请求日志、Python acceptance runner、Android native bridge 真机验收路径。
- `0.3.0`：Kotlin/Dart/Flutter/Python 四端对齐发布，协议版本仍为 `protocolVersion=1`。
- R003：app/page 双 scope capability 模型、三方同构 scoped key、scoped selector dispatch（gone→410+refresh）、Page Scope Demo 验收页、ci-check-all `[9]` 跨语言守卫、Android 真机三阶段验收（含 410 gone 直证）。
- R004：token 跨进程持久化（app FileBacked store + python FileTokenProvider 0600）、TTL 默认 7 天、install -r 验收脚本（uninstall 仅逃生门）；授权弹窗只弹首次。
- R005：Dart plane 持久化补齐（dart core DebugAuthStore 三件套 + sha256 手写 + example 接线 + main() 装配层挂载）、iOS 模拟器 I1-I5 集成验证（冷重启旧 token 200 零弹窗）；Kotlin/Dart 两端 store 同构但文件相互独立。
- R006：插件装配授权策略维度（授权=装配时决策非实现细节）——authPolicy 三值装配 API（default/auto/none）+ 宪法授权门分层修订（core 门不变量 / 宿主策略决策权缺省 secured）；两宿主行为完全同构（none 下 /hello 均无 authRequired）。
- R008：中心 hub 基础设施（28 项 verified）——真实 WebSocket 中心 + MCP 会话绑定（binding_epoch 竞态防护/动态工具视图）+ 三端原生注册（Kotlin driver/Flutter plugin 双 flavor 宿主）+ 授权体系原子删除（BF015/BF019/BF021：R004-R006 的 token 持久化与 authPolicy 装配能力整体移除，过渡期保留通道常量并显式拒绝非空 authPolicy 为 unsupported_auth_policy）+ 跨栈真机 e2e 与全量 CI 纳入（ci-check-all 10 步形态 + 快照守卫）。
- R009：动态页面能力（14 项 verified）——页面级动态 capability 协议 v2 全链（注册/合并窗口/epoch/重连全同步/静默丢失恢复）+ 中心动态工具视图 + 三端 SDK + 真实互通 e2e（19 子场景三形态）+ 四端覆盖率检具 + 12 步全量 CI 接入。
- R011 `ohos-native-hub`。BF001 管理鸿蒙插件装配、引擎引用和中心连接，BF002 管理注册、状态、订阅及按引擎分发，BF003 在 arm64 鸿蒙模拟器上验证页面双会话和同进程双引擎。
