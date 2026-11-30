---
module: native-hub-connection
version: 1.0
date: 2026-11-27
tags: [test, native, flutter, hub]
type: design_test
status: designed
requirement_cycle: R010
source_analysis: [S01-native, S02-bridge, integration]
architecture_md_updates: true
---

# 原生中心连接测试设计

> 关联设计：[原生中心连接设计](2026-11-27--native-hub-connection-design.md)

## 1. 测试策略

Kotlin/Android、Flutter Dart 和 Python 分层单测覆盖状态机及错误分支，目标 unit ≥80%；协议 fixture 和跨栈集成覆盖全部关键链路；真实 Flutter Android engine、原生连接、中心和 MCP 客户端完成主场景。覆盖率不能代替真实设备证据。设备不可用时明确未验收，不将 mock 结果升级为端到端通过。

## 2. 测试场景矩阵

| 编号 | 层级 | 正常与异常场景 |
|---|---|---|
| BF401–406 | Kotlin/集成 | 并发实例、身份与 generation、连接失败重试、stop 竞态、旧响应、未知结果不重放 |
| FF401–403 | Flutter/Android/真 engine | start/stop；注册提交成功但回复前回调、响应丢失、tombstone 容量不足、取消与迟到；关闭租约和自注销重入；不同 engine 身份隔离 |
| FF401–403 | 双 engine | A 创建 B 加入，A detach 后 B 可调用和收事件；B 退出最终清理；并发创建、service-owned plane 和失败回滚 |
| BF407 | Kotlin/Android | 快照与 revision 原子一致；成功提交递增，准备/失败/中止不产生成功变更 |
| BF408 | Python/跨栈 | 实例/代次隔离、重复乱序、dirty 合并、并发刷新、快照失败、断线和重连 |
| BF409 | MCP/跨栈 | 同实例多会话通知、异实例隔离、绑定切换丢弃旧结果、队列有界、不处理通知的客户端主动重查 |
| BF401–409 | 时钟/协议 | 最后 pong 起 30 秒判离线与传输关闭立即撤销；固定 200 ms 合并、正常条件 3 秒上限、持续变化与快照抢先；v1/v2 双向拒绝和 v2 不兼容停重连 |
| BF407–409 | 故障/竞态 | revision 耗尽后连接关闭且旧调用拒绝、可销毁；非法帧或信号发送失败关闭连接；绑定校验后、实际发送前切换经串行队列排序 |
| FF401–403 | detach | 已获租约调用可确认完成或返回结果未知；迟到响应不能送至新 engine；确认屏障完成后释放资源 |
| FF401–403 | 调用屏障 | detach 时 Future 取消不算 handler 已结束；未确认副作用返回 result_unknown 并隔离租约，只有完成或执行环境确已终止的证据才能释放；旧响应不送新 engine |
| FF401–403 | 生命周期 | attach 分配 epoch、先注册后 start、重建拒绝旧 epoch；同配置双 engine 共用单连接，A stop 不影响 B，不同配置拒绝，最后引用关闭；service ownership 与失败回滚 |
| BF407 | 发送水位 | 观察者安装、snapshot 复制、信号写入及确认各阶段注入提交，验证 snapshot 不清待发信号、写成功才确认且高水位保留；换 generation 与 stop 拒绝旧任务 |
| BF408 | 快照水位 barrier | 已提交 5、观察事件 7 后快照 6 到达时丢弃并重取；主动查询返回前切换 binding 或 generation 不返回旧快照 |
| FF401 | 启动代次 | 同 engine 并发 start 不重复计引用；stop 后再次 start，旧 operation 的无 generation 状态事件和迟到握手结果均被拒 |
| FF402 | 事件身份 | 同 scoped key 重注册后旧 eventToken 被拒，新 token 可投递；无 token 旧 SDK 限制明确 |
| DEC-R010-04 | 各平台构建与网络 | Darwin 验证 Foundation WebSocket 与 iOS 13、macOS 10.15 部署边界及低版本可识别失败；Windows 验证 WinHTTP 握手，静默对端 pending receive、pending send/receive、重复 stop 和迟到回调下的有界取消、最终回调屏障与句柄释放；Linux 验证 libsoup 3 依赖、单一 main context 与取消清理，均需真实中心互通 |
| 全链路 | 安全与兼容 | 新路径无鉴权；旧 token 不被发送；旧页面失败；旧无 eventToken 客户端限制明确；迁移后旧 API 与源码检查 |

## 3. 验收标准

每个场景检查可观察结果及资源清理，关键链路以真实平台通道、原生 WebSocket、中心和 MCP 会话取得证据；设备和进程、instanceId、generation、revision、会话绑定均记录以证明无串线。无可运行平台时输出未完成项，不伪造通过。

## 4. 集成测试方案

在电脑启动中心及两个 MCP 会话，分别启动两个 Android 应用实例（包括同设备多项目和多模拟器场景），指定可达中心地址；Flutter 页面动态注册与注销并在会话中调用。注入断网、中心重启、响应丢失、通知合并和注册并发；记录日志与选择目标后按相反顺序清理应用、会话和中心。双 Flutter engine 用真实宿主创建并交错 detach；JVM mock 测试只能作为补充。其他原生平台只有适配与环境具备时分别验收。

可复现入口须随实现交付自动化脚本：在进行任何设备操作前检查其他终端的调试或测试活动；设备被使用或无法安全确认空闲时等待，不能抢占、中断其他终端或把未执行测试记为通过。空闲后用 `adb devices -l` 和 Flutter 设备列表记录真机及模拟器，启动 `debug-control-plane-hub` 并记录监听地址；使用独立宿主安装两个不同 applicationId 的调试构建，分别传入中心地址、设备与应用 ID，启动两个 MCP 客户端并记录绑定和工具结果。再运行电脑 Kotlin/JVM 宿主与模拟器同时接入，断网通过测试代理或受控连接关闭注入，响应丢失由测试 channel 包装器指定请求注入，验证日志中断前后 generation、revision、binding epoch。脚本必须在 finally 中停止测试宿主、会话和自身启动的中心，不清理用户其他进程。现阶段脚本尚不存在，不将本步骤标为已验证。

## 5. 测试数据与 Mock 实现策略

使用协议 fixtures 验证两端一致性；设备、应用、实例、注册与会话 ID 使用可区分且确定的测试数据。仅在单元测试中模拟网络时序、丢回复和时钟；测试必须观察公开行为或协议消息，而非只断言内部实现。真实互通不得以 mock 对端替代。

## 6. 暂不测试

Web 本轮不纳入。iOS 与桌面当前无对应 Flutter 插件与验收证据，须纳入对应原生实现和平台验收，未完成时不得标记通过。真实设备或模拟器不足时记录具体缺口与复测命令，保留验收未完成状态。
