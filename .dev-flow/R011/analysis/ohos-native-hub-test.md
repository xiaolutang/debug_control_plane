---
module: ohos-native-hub
version: 1.0
date: 2026-12-07
tags: [flutter, ohos, hub]
status: designed
requirement_cycle: R011
source_analysis: [S01-native, S02-host, integration]
architecture_md_updates: true
source_manifest_revision: 4
source_manifest_digest: cb8701dab7a9bedff75f4a5d60cdcbe58b756b0136a64edae0bf8dce2229c219
type: design_test
---

# 鸿蒙插件验收设计

## 1. 测试策略

为 BF001、BF002 的协议转换与状态逻辑运行确定性单元或平台测试，新增可测核心目标行覆盖率 80%；宿主具名主链必须全部实跑。BF003 使用本地中心、HDC 指定目标和相互独立的 MCP 会话。

## 2. 测试场景矩阵

| 能力、情形 | 证据与断言 |
| --- | --- |
| BF001 首次接入与停止 | 真实插件自动注册，engine.describe 返回 epoch。attach 阶段中心为空，显式 hello/welcome 后只出现一条连接；最后停止后离线。 |
| BF001 故障及多引擎 | 可控连接消失再恢复；新代次不会收到旧请求。正式协议的版本不兼容停重试。共享配置的 A/B 不同 epoch，A 退出 B 继续响应；冲突配置拒绝。 |
| BF002 注册与关闭 | 首次登记、重复 registerId、确认丢失再对账以及关闭与在途调用并发，用已准入处理器计数核对，只有当它完成后才释放。旧 selector 不能调用同名重开页面；其他 engine 的结果不得完成原调用。 |
| BF002 状态与订阅 | 当前 epoch 的状态和事件可达，关闭/重连后旧 eventToken 的迟到事件不送给新会话。 |
| BF003 用户主链 | 空列表→打开真实测试页→两个已选会话收到更新并各自发起不同 ticket→分别精确回显→关闭→两端收到更新并主动重列确认本页 echo 缺席→旧 selector 被拒。记录目标、HAP 摘要、中心 instance、revision、会话别名、handler 计数与释放。 |
| BF003 失败恢复 | 无设备、映射争用有限换端口仍失败、安装失败或超时退出非零；核对既有映射及用户包保留，回收后可以重跑。 |

两份独立 MCP 会话并发发出不同 ticket，对每份响应核对 instance_id、该会话的 binding_epoch、pageId、ticket 与该处理器的调用次数。分别复查 tools/list 与能力快照，既有工具可以保留，退出页面的 echo 必须同时从两种视图消失。旧调用不得增加页面计数。

同一 Ability 的真实引擎用 GeneratedPluginRegistrant 各自装配。A、B 的不同 epoch 共用一个原生连接；先销毁 A，旧 A selector 返回过期，B 正常回显；最后销毁 B 后中心观察断开。状态逻辑另用确定性测试覆盖中心重启重复 generation 时按 socket 身份拒绝迟到结果、scope_close_reentrant 以及 pendingCleanup 重试。

## 3. 验收标准

宿主在实际 OHOS 进程运行并向本地中心登记，成功请求和页面退出均有双侧证据。无设备、无实际用例、mock 或仅能编译不会产生设备验收 PASS。两个会话任一 ticket 不一致即失败。

## 4. 集成测试方案

Mac 启动 loopback hub 与页面协调服务，HDC 将设备所用端口反向映射至这两个服务。以唯一测试包名构建应用，确认安装前不存在，安装、启动、按设备回调推进页面步骤，限定各阶段时限。finally 释放本次会话、中心监听、特定映射和测试应用。对残留用同一设备再次查询并保留结果。

## 5. 测试数据与 Mock 策略

复用 R008/R009 公共 fixture、固定的页面 echo 声明、动态 ticket。单测可注入时钟、socket 与延迟 handler，分别断言连接代次及关闭时序；设备验收始终使用实际装配、实际页面与中心。日志使用测试标识，避免输出签名资料或业务数据。

## 6. 暂不测试

商店分发、跨所有设备型号的兼容性及 R010 四平台联合收据另行处理。设备接受未签名测试 HAP 的结果只适用于该开发目标。
