---
type: replanning_handoff
requirement_cycle: R010
status: in_progress
---

# 跨需求包重规划交接

2026-11-27 独立规划审查发现：R010 尚未入队，而当前 active_rc 是 R008；不能把 R008/R009 的重审作为未来 R010 执行任务，否则会先等待 R008 完成才能解除 R008 的前置条件。重规划在制定阶段直接处理目标 RC，不修改 active_rc，不先登记未通过审查的 R010。

## 受控顺序

1. 固定当前 R008 工作区、执行 checkpoint、审查报告与未提交证据；不得将 BF018 attempt 6 的未闭合计时链补造为通过，也不得把工作区代码当作已完成任务。当前 checkpoint 是 completed=0、active_task=R008-BF018、runner_id=none；正式 gate、finish 和 commit 尚未通过。
2. 以 R008 为 target_rc 更新受影响 analysis，完成独立 analysis-review，再同步 design、test 和 tasks，经独立 design-review、plan-review；保留旧报告、旧摘要及在途执行历史。重规划后按真实调度规则重新检查 checkpoint 和 BF018 当前 attempt 的处理；不得直接把状态置为 completed 或删除证据。
3. 以 R009 为 target_rc 对动态变化链作同等重审和重规划，移除纯 Dart 中心发送路径而保留原生 outbox、中心同步、MCP 通知、混版和真实跨端验收；记录与 R008 的真实依赖。
4. R010 独立分析审查 05 冻结的 context_refs 包含 R008 的 S01 和客户端设计、R009 客户端设计及 architecture；任何已冻结引用变化均使该报告不能继续证明新内容。重新计算相关摘要并按工作流取得新的独立分析和设计审查，随后重写并重审 R010 任务清单；旧 PASS 仅保留为历史。
5. 只有新的计划审查 PASS、登记与当前 checkpoint 一致后才继续对应执行任务；不能因为当前 workspace 中存在实现而跳过评估。

## 已识别冲突定位

| 需求包 | 必须处理的已审内容 | 保留约束 |
|---|---|---|
| R008 | S01 中 Dart 中心连接，客户端设计，BF010/BF024、BF016 双语言直连 driver 和验收、关联依赖 | 原生 Kotlin 连接、Flutter 页面桥、多实例、无鉴权、会话隔离、请求不重放、真实设备验收 |
| R009 | 动态能力分析及客户端设计中的 Dart HubClient 信号，BF004/BF006 及双语言直连相关测试/切换项 | 原生 registry 同锁 revision/outbox、v2 混版拒绝、中心观察水位、会话通知时限和真实跨栈测试 |
| R010 | 对上述旧文件内容的冻结证据、三份设计及 29 项未通过审查的计划 | 原生持有中心连接、各原生平台交付与真实验收、页面安全关闭和共享 engine 生命周期 |

该记录是控制变更顺序与保留证据的工作文档，不是任务完成、质量门 PASS、提交或设备验收证明。
