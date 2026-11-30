---
module: central-hub-basic-test
version: 1.0
date: 2026-11-26
tags: [testing, integration, transport]
type: design_test
status: designed
requirement_cycle: R008
source_analysis: .dev-flow/R008/analysis/manifest.json
architecture_md_updates: true
---

# 测试设计

> 关联设计：[中心服务](2026-11-26--central-hub-basic-backend.md) · [App 接入](2026-11-26--central-hub-basic-client.md)

## 1. 测试策略

对实例目录、连接代次、会话绑定、请求匹配、超时和恢复做 Python 单元测试；对 Kotlin 原生 transport、Dart 页面桥及 Flutter MethodChannel 做单元/组件测试；通过跨语言共享 fixtures 验证握手、请求、响应、错误和页面 selector；跨栈联测使用真实中心与真实原生 App 传输。新增代码 unit 覆盖率目标 ≥80%，关键集成路径全覆盖，至少运行多实例端到端主场景。

## 2. 测试场景矩阵

| 范围 | 正常 | 异常与边界 |
|---|---|---|
| 身份 | 多设备、多 app、同 app 多实例，两个会话隔离 | 名称相同、实例 ID 冲突、进程重启、旧连接迟到 |
| 生命周期 | 首次接入、断线重连、显式 stop、中心重启 | 静默断网 30 秒、启动失败、旧 generation 消息 |
| 请求 | 并发调用与实时查询、正确响应配对 | 超时/断线、乱序重复响应、不重放副作用 |
| 页面 | 主动查询当前快照并调用有效页面 | 查询与页面退出竞态、旧 selector 终端拒绝、旧缓存不可冒充当前 |
| 显式启用 | 正常启动并直接无授权调用 | 未开启无连接、无 token 文件、无授权弹窗 |
| 迁移 | 支持的旧新组合按最终矩阵通过 | 不支持组合明确不兼容、旧凭证不影响新路径 |
| MCP 传输 | 并发入口各自 initialize、列工具与调用 | 通知无 request id、入口断线清理独立 session、stdio 和 WebSocket 消息边界 |
| 事件流 | 订阅、过滤、收取、取消，两个会话互不串扰 | 队列满、中心重启、App 断线时明确结束且释放资源 |
| 副作用超时 | 响应在时限内正确返回 | 操作执行后响应丢失、中心超时：状态未知且不自动重复执行 |
| 注册表一致性 | 锁内复制纯声明和 revision，不调用 state | barrier 暂停复制前后并发注册/注销；快照恰对应某一 registry revision，非混合状态；Flutter channel 应答前后分别验证提交点 |
| 页面执行租约 | 获准 handler 确认完成并释放后注销完成 | barrier 在租约取得后暂停 handler 再注销，注销等待；注销线性化后新调用 410；handler 内重入 close 返回可识别错误；channel/Future 取消不等同 handler 实际终止，无法确认时结果未知、隔离资源、不重放，确认屏障完成后才释放 |
| 订阅确认 | 3 秒内订阅确认，最多 1 秒收取或 16 条 | 不发 subscribed、订阅确认后 App 断线、取消和队列溢出；工具有界返回且两端释放订阅 |
| Flutter 跨通道提交 | Dart 先准备 handler、native 以 registrationId 提交、成功确认 | barrier 停在 native 提交后/响应前同时执行 snapshot 和回调；丢响应后幂等重试/resolveOrAbort 恢复；另以 barrier 让 resolveOrAbort 在迟到 register 之前先写 tombstone，验证迟到 commit 拒绝、无孤儿 native 注册；engine detach 清理及旧 epoch 拒绝 |
| Flutter 跨通道自注销 | invocationId 从 native 回调穿过 Dart Zone，再携带到 closeBegin/closeAwait | 使用真实 MethodChannel 测试 handler 内 closeAwait 不自锁、返回 scope_close_reentrant；handler 实际终止后外层 await 完成；仅通道取消不得提前释放租约 |
| Flutter 事件注册代次 | 新版事件携带 engineEpoch 和注册专属 eventToken，native 与当前 scoped key 原子匹配 | 真实 MethodChannel barrier 暂停旧事件，注销后同 key 重新注册再释放旧事件，旧 token 被拒且新 token 正常；旧 SDK 无 token 限制明确 |
| 双 engine 生命周期 | A、B 同配置加入共享 plane 的同一连接，A detach 后 B 仍可调用与收事件，最后引用退出清理 | 配置冲突、并发 start、先注册后启动、engine 重建、旧 operation 状态迟到；在途 handler 未确认终止时结果未知且资源隔离 |
| 最后引用及未确认注册屏障 | 最后 engine 退出后，全部 handler 完成或执行环境确已终止才释放 plane | barrier 暂停已获租约的 handler 并关闭最后引用，断开 channel 或取消 Future 后仍保持 closing 和资源隔离；真实终止后才释放。对 indeterminate 注册实际提交并开始调用后同样验证 |
| instanceId | 16 字节安全随机源、32 小写十六进制，重连复用 | 多语言共享有效/非法长度/大小写 fixtures；随机源故障显式失败；进程重启重新生成 |
| MCP 实时列表 | 绑定后每次 tools/list 和 list_capabilities 实时请求 App snapshot | 第一次查询后增删页面、第二次 tools/list 获取新快照；App 断线/超时返回 MCP 错误而非空集合或旧缓存；未绑定只列三个静态工具 |
| 会话绑定并发 | `select_instance` 成功原子递增 epoch，查询与工具调用携带当前 epoch | barrier 暂停 A 的 snapshot，切换 B 后再返回 A：丢弃 A 并返回 binding_changed；用 A 的旧同名工具调用 B 必须拒绝；已发往 A 的调用迟到结果标明 A 和旧 epoch，绝不重发 B；另一会话不受影响 |

## 3. 验收标准

覆盖 BF101–106、BF201–204、BF301–305；双会话定向结果和实时快照来源须可验证。命令以项目配置 Python pytest、Dart/Flutter tests、Gradle build 与 `bash ci/ci-check-all.sh` 为基线；跨栈设备测试需明确真实设备与模拟器可用性。

| 域 | 命令 | 通过条件 |
|---|---|---|
| Python unit/integration | `cd python && ${PYTHON_BIN:-python3} -m pytest tests -q --no-header` | hub、MCP 两会话、流控与状态断言通过 |
| Kotlin | `./gradlew build` | transport 与 core 单元测试和构建通过 |
| Dart | `cd dart && fvm flutter test` | 页面能力、dispatch 及过期 selector 测试通过，不作为中心连接对端 |
| Flutter Android bridge | `cd flutter_debug_control_plane && fvm flutter test` | MethodChannel 启停和身份参数测试通过 |
| 跨栈守卫 | `bash ci/ci-check-all.sh` | 全部已有与新增协议检查通过 |

新增真实中心 + 原生 Kotlin/JVM 宿主和 Flutter Android 原生宿主互通测试必须进入 CI：计划新建 `ci/r008-hub-e2e.sh` 并由 `ci/ci-check-all.sh` 调用；脚本使用项目 Python 环境执行 `python -m pytest python/tests/test_r008_hub_e2e.py -q`，测试进程以 subprocess 启动 `python -m debug_control_plane.hub.server --host 127.0.0.1 --port 0`，从 stderr 的 `HUB_READY host port` 读取实际端口，启动两条 MCP stdio bridge 和两个原生 App 实例。真机不得把电脑 loopback 当作自身 loopback：对每个 Android serial 执行 `adb -s <serial> reverse tcp:<device-port> tcp:<hub-port>`，向该设备传 `ws://127.0.0.1:<device-port>/app`；另一方案是中心绑定设备可达地址并传实际 IP，网络受限时明确失败。两个不同 applicationId 在同一设备分别启动并传相同中心端口；电脑 Kotlin/JVM 与模拟器同场接入并各自选择。驱动必须等待 App 的真实 ready/instanceId，而非 sleep 猜就绪；finally 仅移除本测试创建的 reverse 映射、停止自己启动的应用、会话和中心。Kotlin driver 由 Gradle 调用，Flutter Android driver 使用真实 MethodChannel；不能用 Dart 网络 driver 替代。Python 依赖用 `python -m pip install -e './python[test]'` 安装；Flutter 依各包 `fvm flutter pub get`；Kotlin 依 Gradle 配置解析依赖。

故障注入通过测试端控制消息和进程控制实现：断开 WebSocket、延迟 subscribed、暂停租约 handler、重启中心及保留旧响应队列；30 秒离线用可注入时钟单测，并在跨栈测试使用缩短且不超过上限的可配置心跳。新 CLI 中 `--port 0` 专为 OS 动态分配，生产固定端口占用时不自动更换；readiness 输出 stderr，stdout 不含诊断。含设备的 Flutter Android 真机端到端由对应 driver 执行并记录具体重跑命令和 serial；设备不在场时只声明 device_required deferred，不拿本机模拟替代。

## 4. 集成测试方案

在隔离端口运行真实中心与两个独立 MCP stdio 会话、多个原生 App；可控时钟和网络中断注入用于稳定复现重连和 30 秒超时，真实 Kotlin/JVM 与 Flutter Android 原生 transport 验证互通。覆盖同设备多项目、桌面原生宿主与模拟器并存、双 engine 共享连接和 detach 在途屏障。真实设备不可用时标 deferred 并保留重跑命令，不能将 mock 结果写作真机通过。

## 5. 数据与 Mock 策略

跨语言 fixtures 固定结构、非法字段、未知版本和 selector；进程实例 ID 测试使用可注入源；并发测试使用 barrier 控制断线与响应顺序。针对路由的 mock 不替代协议互通测试；持久数据使用隔离临时目录，测试不读取用户 token。

## 6. 暂不测试

第二阶段页面能力自动推送不在本 RC；第一阶段仍需验证主动查询与过期调用。各平台真机具体覆盖范围和在场设备依实施环境确认；本设计不表示测试已执行。
