# R010 设计独立审查 01

- 结论：FAIL；不可进入规划。
- 审查者：`/root/r010_design_review`，后端和 Flutter 分别由其独立子审查执行。
- manifest revision：7；digest：`155cd1e37e0e4f6191a840b0dc5715b346058a880d4a4d7ad53253ed8033f661`。
- manifest 校验：`VERDICT: valid`，`DIGESTS_VERIFIED: 3`。
- 被审 design SHA-256：`f91a6cdf448c2a3be29c1b4ba49b2f421dabaaee29c7a7c98c317f6b46fcfb4e`；test SHA-256：`6c491396c8809a582500cf7751b78e67fad544506aedfbaa7cb95f565181a718`。两份文档之后已修订，本报告不能作为修订后通过证据。

| 维度 | 结论 | 发现 |
|---|---|---|
| D1 | FAIL | 静默失活和关闭后的离线时限缺失；持续变化可能无限推迟通知。 |
| D2 | FAIL | 实例共享快照与会话 binding 混淆；注册不确定与双 engine 缺确定状态转换。 |
| D3 | FAIL | 协议、并发与故障测试不足；图与目录变更范围、灰色节点箭头不一致。 |
| D4 | FAIL | 注册中止、最终释放、恢复和平台失败路径缺可执行契约；集成步骤不可复现。 |
| D5 | CONDITIONAL_PASS | 决策表缺 ID、Type、Must Plan、Source、Blast Radius。 |
| D6 | CONDITIONAL_PASS | 迁移影响未完整覆盖 README、公开 API、pubspec、CI、旧鉴权调用方与 fixtures。 |
| D7 | CONDITIONAL_PASS | 缺架构 DEC、具体约束变更及影响分析。 |
| D8 | FAIL | R008/R009 能力归属、版本演进和迁移顺序不足，存在实际冲突。 |
| D9 | FAIL | 未完整承接有界通知、主动实时快照、重启绑定、版本契约；测试时序与分析不一致。 |

高严重度：事件通知独立于快照水位并按固定 200 ms 窗口及正常条件 3 秒上限投递，失败或队列不可投递不得静默丢失；补最后存活确认起 30 秒离线及立即关闭撤销；定义注册的中止线性化点、tombstone、handler 释放和双 engine acquire/release、失败回滚与 service ownership；明确跨 RC 能力映射、v2 和双向混版、revision 溢出、旧接口删除次序及重启语义；逐平台定义交付与失败行为，电脑端不得默默缩为 Android。

中严重度：纠正“提交成功但响应前回调”的测试，补旧 selector/event token、混版、双 engine、真实宿主启动和清理；补三图、决策元数据、架构 DEC 及受影响文档构建入口。审查只读；本文由主会话据审查结果持久化。
