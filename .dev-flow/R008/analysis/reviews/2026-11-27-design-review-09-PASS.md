## R008 设计独立复审 09：PASS

R008 后端、客户端和测试设计已完成独立复审。第 08 轮的最后引用退出及 `indeterminate` 注册屏障问题已修复；本次没有阻断发现。

- Manifest revision：`12`
- Manifest digest：`5dd3876cb3c6220f9a5d20396fed089a1e1afd690db6be490b2c7056fa0c809c`
- Manifest SHA-256：`fb598f4a102dae64fff8ded6a1f1c5d8cf5d1e8f1e4d1ab494b8e91e6393fe96`
- 后端设计 SHA-256：`73642bf657829d44bcc824d8e6b03d634a2464a514ac51ce7a3c33afa4968c15`
- 客户端设计 SHA-256：`3938e68b143d65151d3a46d680f6f036c4f0b8aaf2d89d8f0eebd2867cde0644`
- 测试设计 SHA-256：`fc00f7f6d94347b95765398406648ae57923a513c80a311c9560c80992c4441d`
- 校验器：`VERDICT: valid`，4 个分析路径及摘要通过；审查前后输入摘要一致。
- 执行证据：`isolation=independent_context`、`provider=direct`、`subagent_role=xlfoundry-design-review`、`execution_id=xlf-subagent:R008:design-review:09`、`skill_loaded=false`、`degraded=false`。含独立后端和客户端子审查。

| 维度 | 后端 | 客户端 | 结论依据 |
|---|---|---|---|
| D1 | PASS | PASS | 接入、选择、调用及恢复路径明确。 |
| D2 | PASS | PASS | 未确认注册与在途调用的状态和释放屏障一致。 |
| D3 | PASS | PASS | 关键竞态、双 engine 和真实设备网络场景已纳入测试。 |
| D4 | PASS | PASS | 真实设备访问中心、动态端口与清理方案明确。 |
| D5 | PASS | PASS | 决策项和影响范围已列出。 |
| D6 | PASS | PASS | 鉴权、公开 API、调用方、协议和文档影响已识别。 |
| D7 | PASS | PASS | 原生连接和无鉴权架构变更已识别。 |
| D8 | PASS | PASS | R008 自包含共享 owner 契约，不依赖先执行 R010。 |
| D9 | PASS | PASS | 后端、客户端和测试设计的关键生命周期契约一致。 |

上轮阻断项已明确：最后引用退出后，只有全部租约具备 handler 已完成或执行环境确已终止的证据，才释放 plane；无法确认时保持 `closing` 并隔离资源。`indeterminate` 注册即使遇到 engine detach，也不能仅据此释放已开始执行的 handler；测试设计增加了对应 barrier。

低严重度备注：客户端项目结构中的授权装配红色删除项未完整出现在依赖图中，不影响运行契约。

本次审查只读。PASS 表示设计可供后续规划，**不表示实现、正式任务验收或真实设备测试已完成**。

## 调用方放行记录

```yaml
release_eligible: true
degraded: false
skill_loaded: false
isolation: independent_context
provider: direct
subagent_role: xlfoundry-design-review
execution_id: xlf-subagent:R008:design-review:09
```
