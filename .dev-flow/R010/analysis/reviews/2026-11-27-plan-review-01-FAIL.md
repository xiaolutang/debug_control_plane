# R010 规划独立审查 01：FAIL

当前计划不得进入执行或登记队列。前置门已核验：分析 manifest 有独立 PASS，设计审查 06 和调用方放行记录匹配当前 manifest 与三份设计文件摘要。审查只读。

- Manifest revision `9`；digest `f58bdc24f61910e2d12a1ee9eaf44c9fce51325a56e664aab7dd81f817cf63e4`。
- Tasks SHA-256 `e105de423ebb1b38cc7e9b461c7ada7ae40e55b1924063f1185ce7d189b4a423`；审查前后 manifest、tasks、设计及测试摘要一致。
- 执行证据：`isolation=independent_context`、`provider=direct`、`subagent_role=xlfoundry-plan-review`、`execution_id=xlf-subagent:R010:plan-review:01`、`skill_loaded=false`、`degraded=false`。

| 检查项 | 结果 | 依据 |
|---|---|---|
| A1 | FAIL | 多平台验收缺逐行为、跨文件和实际环境条件。 |
| A2 | FAIL | 29 项中 27 项配置 unit/backend，实际只运行 Python pytest。 |
| A3 | PASS（局部） | 显式依赖图无环；跨 RC 调度和构建有隐含死锁。 |
| A4 | FAIL | 架构修订不保证在协议和实现前完成。 |
| A5 | FAIL | 平台原生网络、构建、插件注册和测试依赖不具体。 |
| A6 | FAIL | 鉴权删除、平台装配、跨 RC 重审和真实验收拆解不足。 |
| A7 | FAIL | 名义覆盖能力，但真实双会话、桌面与模拟器及平台驱动缺可执行链路。 |
| A8 | FAIL | 平台任务要求构建，而平台注册任务反向依赖平台任务；测试域不一致。 |
| Coverage | PASS（声明） | 12 个 must_plan 能力被引用，不证明真实拆解完整。 |
| Package | PASS（身份） | manifest identity 和登记的设计、测试路径一致。 |
| B1/B2/B3/B4/B5 | 2/1/1/1/2 | 覆盖、粒度、验证、依赖与可行性均不足。 |

必须修复：

1. R008 当前 active、R009 planned、R010 未入队；不能等 R010 激活后才重审 R008/R009，否则产生跨 RC 死锁。先受控完成受影响包重审与重规划，并处理当前 checkpoint。
2. R010 分析审查冻结了 R008/R009 分析文件和 architecture；前置修改后须重新绑定受影响摘要、独立审查及任务包，不能只依赖 manifest validator。
3. 平台注册必须在各平台 Flutter 构建之前，拆分平台脚手架、依赖、registry、网络、channel、构建及实际运行验收。
4. 按 Kotlin、Android、Flutter 和各平台配置实际测试命令或任务级覆盖，环境不可用时保持验收未完成，不用 Python 测试替代。
5. 列明 Dart exports/auth store、Flutter auth_policy、Android ChannelProtocol/auth manager、Python token provider、调用方、示例和测试的原子迁移；最终清除公开鉴权 API、路由和凭证传递，历史 token 文件不自动删除。
6. 为两个 applicationId、中心、两个真实 MCP 会话、桌面 JVM 与模拟器、双 engine、故障注入及安全清理提供具体驱动、命令和证据。
7. 将 iOS/macOS/Windows/Linux 的 native 协议编解码、网络库、registry/revision、身份、engine 生命周期、构建文件、fixture 和测试拆成可执行任务。

更新计划后须重新独立审查。本报告由调用方据审查者只读结果持久化。
