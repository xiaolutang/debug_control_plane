# R008 原生方向设计独立审查 07：FAIL

不得放行规划。Manifest revision 12，digest `5dd3876cb3c6220f9a5d20396fed089a1e1afd690db6be490b2c7056fa0c809c`；validator valid，四个路径及摘要通过。独立审查 `isolation=independent_context`、`provider=direct`、`subagent_role=xlfoundry-design-review`、`execution_id=xlf-subagent:R008:design-review:07`、`skill_loaded=false`、`degraded=false`，含后端与客户端二级审查。

审查时后端 SHA `400ab3fefa6bfe4054c68c9f86f8d393add7b0b9575d0c9b2c715dd7ffdaac29`，客户端 SHA `7870cc49ee57b45167e5f6bb6fb39d9217b60327253d46014b0e3571719afc12`，测试 SHA `10ca12310ea51de200244fea41ae7e1042761421c659678cde04212bea0f71d2`；文档之后修订，本结论不放行新内容。

| 维度 | 后端 | 客户端 | 发现 |
|---|---|---|---|
| D1 | PASS | PASS | 接入、选择、调用与恢复路径存在。 |
| D2 | FAIL | FAIL | 事件身份缺失，默认启动及取消后租约语义冲突。 |
| D3 | FAIL | FAIL | 真机拓扑、旧事件及双 engine 测试不足，客户端缺删除节点。 |
| D4 | FAIL | FAIL | 真机 loopback 不可达，共享 owner 和状态通道未完整落在 R008。 |
| D5 | PASS | PASS | 决策编号、来源及影响已列。 |
| D6 | PASS | PASS | 鉴权、公开 API、调用方与文档迁移已识别。 |
| D7 | PASS | PASS | 原生连接和无鉴权架构影响已识别。 |
| D8 | CONDITIONAL_PASS | FAIL | R010 放行已撤销，R008 不可依赖其未来放行。 |
| D9 | FAIL | FAIL | 默认启用、租约释放及事件注册代次不一致。 |

高：补事件 token 双端原子匹配和旧 SDK 限制；真机使用 adb reverse 或可达 IP、端口及就绪和清理步骤；统一默认零连接与显式 start；区分 handler 实际终止和通道取消，未确认时结果未知并隔离；R008 自包含共享 owner、acquire/release、配置冲突、单 engine stop、service ownership、epoch/operationId 和状态通道。中：补两个不同 applicationId、双 engine 交错 detach、先注册与重建等测试，以及客户端红色删除节点。主会话据独立只读结果持久化。
