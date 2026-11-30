---
type: workflow_recovery_gap
requirement_cycle: R008
task_id: R008-BF018
status: open
---

## 当前 attempt 7 独立只读复核

`R008-BF018-a7-20261127T095355150Z-87f5ca411836` 的 seq1–6 已结束且 evaluate=pass，commit_gate 尚未开始，checkpoint completed=0。当前 index 中五个路径均属任务范围，但四个为 AM、架构文件为 MM；暂存版架构缺少已审的原生连接和共享 owner 两条约束，直接 add 会覆盖现有部分暂存状态。独立审查 `/root/r008_execution_audit` 确认正式非 Markdown 源尚无规范要求的 snapshot、prepared/sealed recovery 和 verified tree/index 可调用入口；仅运行现有 gate 脚本不足以完成提交流程。HEAD/index 尚无 untracked 的 R008 analysis，需单独安排可复核持久化，不能悄悄扩大 BF018 写集。此复核不允许推进 BF019、不声称任务已提交，也未操作设备。

## 可携带回执隔离实验独立审查

`/private/tmp/r008-gate-chain/scripts/xlfoundry_gate_portable_proof.py` 在真实临时 Git/gate/timing fixture 上有 5 项测试通过，但只声称 `untrusted_consistent`。独立审查 `/root/gate_proof_review` 仍在临时仓库复现三项缺陷：采集调用 `git diff` 可触发 clean filter 副作用；自洽但含非法 snapshot 条目的证据包可被接受；输出目录初次检查异常会泄漏 fd。该组件不得用于真实工作区或正式提交。质量角色数据仍为 fixture，可信来源、finish/prepared/sealed、提交事务及 checkpoint 恢复均未完成。已安排隔离修复及回归，不修改真实 index。

隔离修复后，独立复审确认上述三项原始反例已修，但复现新的 `core.fsmonitor` hook 副作用及首次 `fstat` 异常的 fd 泄漏；provider 还存在全量缓存文件和 blob 的内存规模风险。回执依然缺受信来源与完整提交恢复链，不能用于 BF018。已安排在隔离仓库继续修复与测试，没有对真实工作区运行该组件。

再次隔离修复后，复审确认 fsmonitor 和首次 fstat 反例已阻断，但复现 partial clone 的 `git cat-file` 可触发 lazy fetch 外部 helper，及打开父目录后 `token_hex` 异常导致 fd 泄漏。复现仅使用临时 Git 仓库；已安排统一禁用 lazy fetch 并收敛 fd 生命周期。组件仍不得用于真实工作区或授权提交。

后续隔离修复的独立复审确认 lazy fetch、token_hex、clean filter、fsmonitor、fstat 和畸形 snapshot 原反例均已阻断；另发现 runtime 身份与链接结构的无效类型在重算摘要后仍可通过离线一致性验证，已安排补完整 schema 及负例。该组件仍缺可信来源、正式提交和恢复链，不能用于 BF018。

补充 runtime schema 后，独立复审发现合法绝对链接链重复路径被误拒，以及逻辑路径与最终路径未绑定；隔离修复已解决这两项，但复审又复现自环链接省略重复展开仍可被接受，正在补负例。所有这些仅涉及不可信证据的内部一致性，不能替代质量角色来源、提交事务和恢复验证，也未在真实工作区运行。

隔离证据代码、固定 fixture 及测试已整理于 `gate-portable-proof-prototype/`。独立审查核对 48 个摘要一致并在沙箱复跑 38+2 项通过，但使用临时全局 Git 配置复现测试 harness 可继承 `core.hooksPath` 并执行 hook；因此不能声称现有测试环境完全隔离。已安排隔离 global/system 配置、模板与 hooks 并增加负例。证据包仍不具受信来源，也不能授权 BF018。

更新后的证据包经 `/root/gate_package_review` 独立复核：51 文件摘要匹配，41+2 项测试通过，此前恶意 global hooks 反例未执行 hook；system/global 配置、配置注入、模板、fsmonitor 与外部 attributes/filter 的测试覆盖亦已核对。本快照完整 portable 套件未重跑，仍信任 PATH 和 Git 可执行文件；证据来源和完整提交恢复链未完成，仍不能授权 BF018。

独立代理后续在隔离目录试验 attempt/timing 绑定，单项测试调用真实 timing CLI，但角色信息为 fixture、portable 校验为替身，只能输出 untrusted。一次误运行的旧测试 setup 读取了真实工作区三个文档并复制到临时目录，违反本轮仅使用固定 fixture 的限制；未修改工作区或 index。后续必须使用包内固定 fixture，不得将此失败套件或 fixture 角色作为正式门禁证明。真实来源绑定、finish、提交事务与恢复仍未完成。

隔离 v3 gate intent 候选经独立审查 `/root/gate_intent_review` 复现：gate 执行期间替换 operation 目录，第一次返回 unknown 后使用同一 operation 重试可第二次调用 gate；另有 5 项旧测试因 fixture `begin-run` 错误未进入 gate。已安排隔离修复；不得把目录内单一 intent 当作已证明至多执行一次，也不能将 v3 试验当作 v1 prepared/sealed 或 BF018 放行。

后续 v3 隔离修复用 Git 根内 anchor 阻断原 operation 目录替换反例，独立复审确认 gate 仅调用一次、重试为 unknown；6 项 fixture 测试中 4 项确实进入 gate、2 项按预期在 gate 前拒绝。若 anchor 被删除或 Git 根被替换/回滚，复审仍复现 gate 可调用两次；因此该实验的保证仅限根与 anchor 保持完整，不能声称绝对 at-most-once，更不能替代 V1 prepared/sealed 和完整 BF018 提交恢复。

## 2026-11-27 范围收敛与独立审查

本记录后文列出的 index 二进制解析、缓存树重建与多层候选发布均为未部署实验，不再作为常规 Git 暂存的前置条件。独立审查建议使用 Git 原生锁和精确路径的 `git add`，在暂存前保护范围外暂存及部分暂存；失败或结果不确定时保留现场复核，禁止自动重置。临时实现及独立复核的 13 项真实 Git 测试通过，涵盖整目录删除、正常及失败的 clean filter 和暂存后检查失败；该实现尚未接入正式执行流程。

另有临时任务状态恢复实验，5 项测试覆盖任务文档与 checkpoint 写入之间的幂等重试。独立审查发现工作区更新本身不能保证干净克隆包含完成状态；建议在验证原任务提交后，以仅包含任务状态、checkpoint 和必要证据回填的独立元数据提交持久化。规范提案位于 `/private/tmp/checkpoint-minimal-lab/execution-flow-minimal-review.md`，尚未部署，元数据提交、真实质量门、时间字段及完整端到端恢复仍须验证。以上均不改变 BF018 未完成的事实，也不构成 R008/R009 验收。

对该提案的进一步独立审查指出：恢复必须在按 checkpoint 选择新任务之前定位原任务；checkpoint 的完整预期内容和时间须可持久复核；元数据提交需沿用现有隔离 index 与 HEAD CAS 并保护用户暂存；已推进 checkpoint 后的合法状态必须与原恢复谓词一致。旧 attempt 5 缺失的门禁证据仍无法通过修订规范补造，应在可用流程下重新运行真实质量门。

临时 metadata 原型的 4 项真实 Git 测试验证了子提交、干净克隆、无关暂存保留和模拟中断重试，但独立审查发现暂存冲突检查发生在部分写入之后、子提交存在时未核对工作区、linked worktree 及原子写入尚未支持。该原型仍使用门禁验证替身，不可接入正式流程或用于推进任务；这些确定性缺陷正在修复。

后续隔离原型已针对上述发现修复，并处理连续任务意图、意图原子发布、多父提交和外部 Git index 环境；独立复核的 12 项真实 Git 测试通过。多个意图共存时恢复必须明确传入已验证的任务提交，不能依赖模糊扫描。检查点内容目前仍为测试输入，真实 updater 和质量门尚未接入；不能据此推进 BF018。

已在隔离 clone 调用真实 updater，并增加任务文件、Git 日志、runner 的受控输入检查、精确 evidence SHA 回填及当前任务提交 SHA 校验；相关原型联合 19 项真实 Git 测试通过。独立审查指出正常多任务文件枚举顺序可能误阻断，且 checkpoint 的完整字段和正文还未独立校验。当前尚无已验证的 BF018 任务提交，真实质量门仍是测试替身，这些实验不能用于正式恢复。

后续实验已按原始枚举顺序运行 updater，增加调度摘要、runner、完成和待办记录校验；相关负例仍只覆盖约定字段，不宣称全文校验。另在临时 Git fixture 中真实调用 timing begin、commit gate 和 timing end，3 项测试通过，但质量阶段证据仍为 fixture。独立审查发现该调用原型不支持真实项目的 runtime 符号链接，其 sidecar 格式亦不符合正式恢复规范，缺少 ledger 逆归一、完整来源绑定及 finish/commit；不可在真实项目调用或作为 BF018 放行依据。正式源码尚无完整可调用的 gate provenance 验证器。

符号链接兼容性随后已在隔离原型补充：6 项真实 Git 测试通过，独立只读快照能采集当前项目的 674 项。目录链接仅记录链接与目标类型，不包含目录内规则的内容；相关权威规则仍需明确列入快照。正式 sidecar、ledger 绑定、冷恢复和质量门接入仍未完成。

进一步复盘确认，原规范要求恢复大量中间态而缺少可调用实现，是长期阻塞的重要原因。精简规则草案位于 `/private/tmp/xlfoundry-minimal-recovery-draft/minimal-recovery.patch`：提交前证据不足时保留现场并重新执行真实质量阶段，提交后恢复任务状态及 checkpoint。独立审查发现草案仍须定义提交成功而 intent 未落盘、动态 evidence/ledger 暂存及避免同阶段重试绕过完整新 attempt；版本迁移和正式运行时也未完成，草案尚未部署。

草案已根据审查补充上述中断点，并修正提交前动态文件暂存顺序及 Git add 失败后保留实际 index 的表述。真实 timing CLI 的隔离测试确认：旧 run 为 in_progress 时使用 `--new-attempt`；旧 run 已 succeeded 时须使用普通 begin-run。草案仍需独立终审、版本迁移、正式执行器及真实端到端门禁验证；隔离 spike 曾跳过质量阶段，不得用于正式任务。

## 后续业务准备（未推进任务状态）

**2026-11-27 用户方向调整**：中心连接统一由平台原生端发起；Flutter Dart 侧只承担平台通道与页面能力，不作为 Flutter 的 WebSocket 连接拥有者。当前优先 Android/Kotlin；Flutter Web、未带原生宿主的纯 Dart 直连不属于该方向。R008/R009 已审查产物中关于 Dart 直连的范围需依工作流重新核对，不能直接沿用旧结论；既有 Dart 页面能力、快照及 MethodChannel 仍不可删除。

已撤回 WIP 中对 Dart HubClient 的公开导出；未跟踪的原型与其互通测试暂保留供新需求重规划审计，不能作为 Flutter 连接入口交付。R010 分析已建立并进入独立审查，首轮 FAIL 的发现正修订；当前 active_rc 和队列未因新需求切换。

BF001 协议文档与七份 fixture 草案保存在 `/private/tmp/r008-bf001-draft/`，两轮独立审查后补充实例绑定 epoch、非空页面能力、selector、请求匹配和额外字段约束；4 项示例测试通过。BF002 Python 编解码器原型在 `/private/tmp/r008-bf002-prototype/`，已消费上述样例并修复非有限数字和非字符串 JSON 键问题；测试便携性与未批准的字段限制正修订。两者尚未进入正式工作区、执行正式质量门或验证三端，不能标记完成。

后续已将上述 BF001/BF019/BF002 基础草案作为未暂存 WIP 写入正式工作区：`PROTOCOL.md`、`fixtures/hub-v1/`、`python/pyproject.toml`、`python/debug_control_plane/hub/protocol.py` 和相应测试。当前工作区 Python 3.10 下 7 项编解码测试及 4 项 fixture 测试通过；任务依赖、正式质量门和三端一致性仍未完成，不得标记完成或纳入 BF018 暂存。

进一步已将 Python hub registry/server/MCP session/stdio 代码和测试作为工作区 WIP 写入，修复独立审查发现的 page selector、welcome 前路由、阻塞发送和离线状态问题；Python 3.10 的相关组合测试 42 项通过，新增 hub 入口已构建 wheel 并验证 `--help`。Kotlin `HubClient.kt` 和 OkHttp 声明也作为 WIP 写入；进程身份与启停状态的 Gradle 针对性 9 项通过。两端均尚未完成真实跨端接入，不改变任务完成状态。

BF019 依赖草案在 `/private/tmp/bf019-proposal/`，已使用隔离 Python 3.10.20 构建并安装 wheel，实际解析 `websockets 16.1.1`、`mcp 1.30.0`，`websockets.asyncio.server.serve` 导入成功；正式协商与验收仍待依赖 BF018 完成后进行。

BF003 注册表及 BF004 App 连接隔离原型分别位于 `/private/tmp/r008-bf003-prototype/`、`/private/tmp/r008-bf004-prototype/`。独立审查发现并修正过期连接复活、请求 deadline 起点、无人等待时容量泄漏，以及三连接交错替换导致旧代次 welcome 等问题；复审记录 registry 10 项测试及 Python 3.10 真实 WebSocket 4 项测试通过。两者尚未进入正式项目；BF004 的 MCP 入口、完整订阅/转发与实际心跳离线边界等仍待实现和验证。

BF004 草案随后增加请求往返、订阅、CLI 等基础路径；独立真实 WebSocket 复现 snapshot 接受错误类型响应、订阅确认前事件被交付两项缺陷，正在修复。BF005 的真实 MCP SDK 会话、订阅断连与终态等仍未完成，不可将隔离回环测试当作完整链路验收。BF018 已精确暂存其五个允许路径；临时 v1 门禁实验覆盖真实 fixture 调用和回执，但 prepared 持久化、finish 与 seal 仍未完成，正式 gate 尚未运行。

BF004 隔离草案已修复错误响应类型、确认前事件、请求发送取消泄漏和本地编码失败误断连；独立复核记录 Python 3.10 真实 WebSocket 12 项测试通过。MCP SDK 会话尚未装配，订阅离线时限等边界还在检查。上述实验未进入正式项目。

BF005 临时草案位于 `/private/tmp/r008-bf005-prototype/`，已尝试真实 MCP SDK 内存消息流、会话绑定 epoch 和工具调用；hub 仍是测试替身，固定连接代次的接口、完整动态工具与真实 WebSocket/MCP 端到端尚待接入。BF018 的 prepared 写入实验经独立审查发现来源绑定、严格 v1 schema 和 ledger 冷读取等缺口，仍不能用于真实门禁或提交。

后续隔离联调已将 BF005 接至 BF004 的 `request_fixed`：一个测试使用真实 MCP SDK 内存消息流和真实 App WebSocket、模拟 App，通过两个会话及旧代次拒绝的基本路径。独立审查指出它尚未经过 `/mcp` WebSocket 或真实 App，且工具结果的跨会话隔离、`list_capabilities` 的 epoch 校验、真实通知与错误语义等仍缺，不构成 BF005 验收。

BF005 后续实验补充了真实 SDK 双会话工具返回与旧 epoch 拒绝；独立审查仍发现能力视图变化通知、动态工具和 HTTP 错误映射缺口。BF006 的临时 stdio 桥 `/private/tmp/r008-bf006-prototype/` 通过双会话、无中心与 stdin EOF 三项真实子进程测试，但使用 fixture 服务端，存在未定位的内存流资源警告，通知及真实 `/mcp` 联调尚未完成。以上均非正式任务通过。

后续隔离修订：BF005 试用现有 CapabilityMirror/Provider，绑定页面 selector、拒绝旧 revision 与冲突覆盖，但通用工具和旧 handler 迁移仍未完成。BF006 已修复 fixture 资源警告、异常断连以及 EOF/输出背压处理；独立复审记录 10 项真实进程测试通过，仍仅验证 macOS/Unix 且未接完整 Hub。BF018 的 prepared 存证仍在隔离验证，正式 gate/finish/commit 未执行。

最新隔离整合 `/private/tmp/r008-mcp-integration/` 已运行真实 MCP SDK 客户端→stdio 子进程→中心 `/mcp` WebSocket→会话→`/app` WebSocket→Python 模拟 App 的双客户端测试；独立复核发现并修正初始化 `tools.listChanged` 声明，现两客户端均验证声明并收到选择通知。该单项集成测试不证明真实 Dart/Kotlin、页面变化通知、完整关闭/并发或正式交付；相关代码仍未进入正式项目。

## BF018 第 6 次真实执行

旧 attempt 5 已由真实 timing CLI 标记 interrupted，并启动 attempt 6。预检、独立 implementer、正式 backend 回归（399 passed、13 skipped）和独立 simplify 已执行；第一次 evaluate 因文档场景与六视角调度要求 FAIL。已对 xlfoundry 源仓库应用经独立复审的最小规则修订（纯静态文档的可复跑断言与语义审阅；六位独立审查者按容量分批），两项契约测试通过。补充三场景记录并实际分批运行六位独立审查者后，新的独立 evaluate `xlf-subagent:R008:evaluate:BF018:09` 对架构文档 PASS。仍未运行本次 commit gate、finish 或提交，也未更新 checkpoint；不代表中心服务已经实现。

纠正：调度者开始 evaluate seq9 时遗漏对 seq6 FAIL 使用 `--retry-of-sequence 6`。独立只读审计确认两条记录没有规范要求的重试关联，因此 attempt 6 的阶段链不合规，不能以其作为提交依据；不得改写旧 ledger。完成规范与执行入口后须启动新 attempt 并完整重跑真实质量阶段。

# R008 执行恢复缺口

当前第 5 次 attempt 在真实 commit gate 成功后，恢复记录的写后复核失败；门禁前 evidence 已恢复，未执行 finish-run、Git 提交或推进 checkpoint。该失败由调度者自制校验脚本造成，不能当成任务通过。

## 可复现的状态冲突

1. `scripts/update-checkpoint.sh` 根据 tasks.md 任务标题中的 `✅/已完成` 判断任务是否完成。门禁前保留 `🔧 进行中` 并原样提交时，执行更新脚本仍选 BF018。
2. 若在门禁前把 BF018 标为完成并暂存，正常不间断路径可以提交并推进 checkpoint；但在 `finish-run` 前发生中断时，旧 checkpoint 仍选择 BF018，`scripts/xlfoundry-timing.py` 的 begin-run 候选校验拒绝已完成任务，返回 `invalid_checkpoint`。
3. 执行规范的提交序列没有明确的任务完成状态转换步骤；`checkpoint-only` 恢复分支只允许证据 SHA 回填与 checkpoint 更新，不允许临时修改任务文件以绕过该冲突。

隔离复现：`python3 -m unittest -v test_real_timing`，工作目录 `/private/tmp/xlf-recovery-lab`。`test_completed_task_with_old_checkpoint_cannot_begin_resume` 验证第 2 点；另一个测试验证复制项目中的真实计时脚本、真实门禁和正常路径。临时目录中的实验代码不是正式运行器，也不是本需求的实现或验收证据。

## 安全恢复条件

应先明确并独立审查任务完成状态与中断恢复的原子语义，覆盖 gate 前后、prepared/sealed、finish 前后、提交及 checkpoint 更新失败。计时运行时不得仅凭同任务存在 in-progress run 放宽已完成任务的选择条件：仍须校验 checkpoint、门禁快照、真实 sidecar、计时记录、任务状态来源及并发状态。任何无法证明一致的状态必须保留证据并停止。

恢复工具还须对真实门禁回执、source cardinality、精确暂存和未跟踪基线、文件身份、写后失败回滚、提交 CAS 及 checkpoint-only 分支进行完整故障注入；实验性原型尚未达到这些条件。用户已经授权继续，无需重复询问同一授权。

## 隔离验证进展

在临时 Git 仓库中，以真实 timing CLI 和 commit gate 验证了任务保持 `in_progress` 直至提交，再转换任务状态、幂等重放和更新 checkpoint 的路径。单独进程的只读实验检查磁盘中的门禁回执、计时记录、提交、任务和证据；测试还注入了回执、日志、配置及工作区漂移。命令：`python3 -m unittest -v test_real_timing`，工作目录 `/private/tmp/xlf-recovery-lab`。

这些测试使用复制的项目子集、模拟的阶段成功记录和实验组件；`cold_verify.py` 增加了仅用于隔离仓库的完成与重放实验，但不是正式恢复入口，也不能证明真实子代理验收、所有来源基数、跨进程中断后的完整写入恢复或完整并发安全。正式状态仍不得据此推进。

独立审查还发现，普通文件必须把门禁快照中暂存内容的哈希、模式和状态与最终提交逐项绑定；隔离反例已验证门禁时为 A、提交时改为 B 会被拒绝。动态的 evidence 与 ledger 仍有待解决的区别：快照中的暂存版本只有哈希，而可反向归一的内容来自当时工作区；如果两者不同，现有记录无法还原暂存字节。后续规范需要在门禁前证明两者一致并记录可复核的原始内容，或持久化绑定暂存 blob；无法证明的旧记录不能推断为通过。

隔离实验现已尝试第二种方式：从真实 Git index 捕获两份暂存字节，按快照哈希保存，并在全部写入和复核成功后发布完成标记；未完成捕获不能作为有效记录。`python3 -m unittest -v test_overlay_store test_cold_binding test_real_timing` 在 `/private/tmp/xlf-recovery-lab` 中通过。该实验仍需定义正式规范与故障恢复语义、接入执行器并经过完整独立审查，不能用于修复当前 attempt 或直接推进 checkpoint。

补充：对空目录、缺少 blob 或仅缺完成标记的捕获，隔离原型会在目录锁内重新核验 index、补齐缺失文件并同步目录链，再发布标记；已有 blob 内容不完整或存在多余文件仍拒绝恢复。测试覆盖了进程在写入期间退出，但尚未证明所有中断点均可自动恢复，也未把这些语义接入项目工作流。

隔离冷启动校验已增加既有 tracked 未暂存修改的场景：在临时仓库中保留原修改并拒绝其进一步漂移；同时清理 Git 环境变量，避免误读外部 index。这仍不证明普通文件在并发替换期间的文件身份安全，也不代表已覆盖真实仓库的全部基线。

进一步的隔离测试检查了文件内容和执行位变化、文件被替换为符号链接，以及 Git `core.filemode=false`、`assume-unchanged` 和 `skip-worktree` 对枚举的影响；原型对隐藏索引标记采取拒绝策略。这些检查仍未覆盖父目录替换和完整快照期间的并发变化。

隔离原型新增任务来源解析，按任务中的模式、风险、领域和测试声明识别日志、合同和视觉证据；allowlist 会拒绝 `blocked_files` 交集及正式日志，合同/视觉证据也绑定门禁快照哈希。该解析器仍是保守的 Markdown 子集，通用冷启动路径尚未得到跨任务充分验证，也未接入正式调度器。

当前隔离入口可在提交后从独立进程核验磁盘证据、完成任务状态并生成 checkpoint；checkpoint 先在影子目录生成并核验，再原子替换，已覆盖旧 checkpoint 重放、更新后重放和损坏摘要拒绝。恢复锁是协作锁，实验仍未证明实际进程在全部写入/同步点退出后的恢复，也未接入现有四分支正式状态机；不能用于推进实际 BF018。

独立审查指出，若任务完成状态只留在提交后的工作区，最后一个任务没有后续提交时，干净 clone 会回到旧状态。隔离规范草案因此加入版本化 v2 存证、完成回执及受控 metadata commit；这些目前仅是候选规则，配套执行器、旧版本兼容和干净 clone 验证均尚未完成。

针对独立审查发现的 Git 锁遗留问题，隔离原型新增了可识别所属操作的锁记录，并在提交发布前实际终止持锁进程后验证重启；重启时仅在暂存内容与预期逐项一致时复用已有暂存，测试通过：`python3 -m unittest -v test_verified_commit` 和 `python3 -m unittest -v test_real_timing.RealTimingTests.test_complete_task_after_verified_commit_and_resume`。这些仍是实验代码；提交发布后、释放锁之前终止的路径尚未验证，也不能用于真实任务恢复。

后续隔离测试已在 Git 更新提交引用后、释放锁之前实际终止进程：重启验证提交与完成回执后，识别并清理该操作的遗留锁；另一测试确认不删除不属于该操作的 Git 锁。上述两条测试命令均通过。该原型仍需独立审查、正式执行器集成及完整兼容验证，不能用于推进 BF018。

独立审查补充：上述锁测试只证明被测条件下的行为，不证明任意并发安全。锁路径的身份检查与删除之间仍有竞争窗口；PID 也可能复用，因此不能据此承诺绝不删除其他进程的锁。暂存内容不一致时，原型会保守停止。正式方案必须先限定并验证并发模型，或者在不能可靠确认锁归属时停止并提供人工恢复路径。

进一步审查发现，锁创建后若目录同步失败，同一进程重试会保守阻断；隔离故障注入已复现。BF018 第 5 次 attempt 未保存新版所需的门禁时 index 字节，不能事后补造。可行的候选恢复方向是保留该 attempt 的记录并以 `--new-attempt` 将其结算为 interrupted，然后重新执行独立质量门和真实 gate；这仍依赖正式 v2 运行器完成并经验证，尚未对真实 attempt 执行。

候选源码仓库 `/private/tmp/xlfoundry-recovery-fix` 已整理出实验性 `scripts/xlfoundry_gate_overlay_store.py` 和对应 12 项测试，独立运行通过。当前标准执行流程并不安装旧 `xlfoundry-run.sh`；已有 commit gate 也不负责生成完整快照及 gate operation ID。该模块尚未接入实际 gate，仍需正式编排、receipt 摘要绑定、冷恢复验证及安装入口；不得据此标记工作流修复完成。

候选仓库现新增 v2 overlay marker 和重新读取存储后计算摘要、invocation 与摘要的绑定校验，以及 receipt/ledger provenance 的 v2 校验；相关 overlay 测试 15 项、completion 测试 52 项通过。独立审查确认这些仍是分离的组件：没有生产入口强制串联存储重读、摘要校验、v2 provenance 和状态机，也没有版本分派阻断旧路径；当前 overlay 仅支持两个 present index blob。故不能据此认定真实 gate 或恢复已完成。

候选仓库新增 v2 provenance 组合检查：重读磁盘 sidecar 和 overlay，再验证摘要及 ledger，拒绝旧 schema，并绑定快照消息和外部期望版本；19 项 gate 相关测试通过。独立审查指出，组合函数的 overlay 路径目前仍由调用方提供，尚未从可信任务来源强制解析；真实 gate/index/ledger 端到端、状态机接线和完整 manifest 校验均未完成。

候选组合校验现按 task ID 推导该 RC 的证据和 ledger 固定路径，替换成其他两份自洽文件的负例会被拒绝；20 项 gate 测试通过。独立审查确认路径与规范一致，但指出当前存储仍不支持规范要求的 index absent / HEAD blob 状态，合法任务可能因此被阻断。ledger 的可信读取、完整 manifest、真实 gate 联测和正式接线仍需完成。

候选校验新增提交消息中任务 ID 和版本尾缀的绑定，相关 gate 测试 21 项通过。对未变更 overlay 的进一步分析发现：现有快照仅列出 staged 差异，缺项既可能是 HEAD/index 一致的文件，也可能是删除或真正不存在；现有 marker 未固定 gate 时 HEAD，不能在冷恢复时用当前 HEAD 补推。需要先明确捕获时 HEAD/index 的绑定协议，再实现这些状态，当前实现仍保守拒绝。

独立审查给出的候选修订：门禁前固定 HEAD commit 和引用，在快照中单独记录两条 overlay 的真实 index 与 HEAD 状态（present/deleted/absent），连同文件模式和 blob 身份纳入快照与 marker 摘要；捕获前后重新核验 HEAD/ref/index，提交时使用该固定 HEAD 作为预期父提交。marker/receipt 和 exact schema 必须同步修订，旧记录缺少这些信息时不得补造。该建议尚未实现，不能代替真实门禁联测。

候选仓库新增独立 Git 状态采集组件，真实 Git 测试覆盖 unchanged/modified/added/deleted/absent、冲突和非法文件模式、读取间漂移；5 项测试通过。组件记录 detached HEAD，但候选协议草案要求上层阻断该状态。组件尚未与快照、marker、回执或编排器接线；两次采样不能证明不存在 ABA 或采集后并发修改。

候选仓库已增加独立实验性 v3 overlay 存储，记录 gate HEAD/ref 和两条路径的 index/HEAD 状态并提供磁盘冷读校验；3 项真实 Git 测试通过，覆盖未变、更改、新增、删除、不存在和 blob 篡改。marker 摘要尚未绑定真实 receipt/ledger，写入中断后的幂等恢复和完整并发保护尚未实现，v3 未接入正式流程。

v3 捕获和读取现使用相同大小上限；读取保留文件模式与 Git 对象 ID，并根据内容校验 blob 对象哈希。6 项 v3 真实 Git 测试通过，包含超限拒绝、对象 ID 篡改和中断后保守停止。该组件仍未证明 HEAD tree 与记录的 blob 关联，也不能自动恢复中断，尚未接入真实门禁。

候选实现进一步在读取 Git blob 前检查其大小，并在文件读取过程中逐块限制累计字节；Git 状态采集 6 项、v3 overlay 8 项测试通过。独立审查给出了完整来源绑定的接口草案：完整快照须由任务来源、所有 staged diff 和工作区基线独立生成，overlay 只能接收并核验完整快照，不能只接受调用方提供的摘要。该接口仍未实现，现有 v3 入口不可作为正式门禁。

候选仓库新增实验性任务来源解析及 Git 工作区变更采集组件：分别运行 12 项和 9 项测试通过，覆盖真实 R008/R009 样本、mode1/UI 来源、日志、暂存/未暂存和若干路径替换。真实 RC 样本测试目前依赖本机工作区；这些组件尚未组合成完整快照，也不提供原子性或真实 gate 接线。

独立审查复现并修正两处候选缺陷：暂存重命名时 Git 默认检测会遗漏旧路径删除，现显式禁用重命名检测；任务声明的正式测试日志不能进入提交 allowlist。针对性测试分别为 10 项和 13 项通过。删除状态父目录身份、多次读取一致性以及真实完整快照编排仍需处理。

候选 Git 采集器已对 worktree 删除状态固定并复核目录链，12 项测试通过，包括缺失中间目录和观察时替换父目录；这不排除 ABA 或返回后变化。另新增静态来源采集原型，2 项测试验证 UI 来源、日志变化与缺失来源阻断；它尚未与 Git 全量状态和门禁时序组合，规范化及身份绑定仍待独立审查。

独立审查发现静态采集原型误沿用 V1 manifest 标记；候选代码已改为 V2，并拒绝旧标记、重复及顺序错误的标记，3 项来源测试通过。该原型仍缺少全来源篡改矩阵、完整 Git snapshot 和 gate 后重采，不能作为正式门禁证明。

候选组合采集器现可在隔离仓库组合静态来源、Git 变更与固定 HEAD/overlay 状态，并通过两次观察检测可见漂移；2 项组合测试、4 项静态来源测试通过。独立审查指出该实验结构是 v3 扩展，而现行规范仅接受 v2 exact keys：必须先定义和审查 v3 schema 与版本分派，不能直接交给现有恢复器。真实门禁后 ledger 归一化、全量恢复和并发语义仍待验证。

独立审查另指出组合采集器未拒绝 allowlist 外的暂存文件；已补充该检查及负例，组合测试 3 项通过。未跟踪文件基线仍须在同一受控序列独立持久化，gate 后重采和协议版本接线均未实现。

候选代码现可在快照前后捕获并复核未跟踪文件基线；4 项组合测试通过。另新增实验性 v3 快照绑定入口：接收完整快照，重新采集并比较 HEAD/ref、固定路径及 overlay 元数据，4 项真实 Git 测试通过；旧裸摘要底层接口仍存在，真实 gate/receipt/ledger、持久化基线、锁与最终 CAS 均尚未接入，后验失败遗留 marker 不代表门禁通过。

独立审查补充：未跟踪基线尚未由绑定入口在捕获前后重新验证或纳入回执；若两次调用之间漂移，现有原型可能仍接受过时基线。必须在同一受控序列验证并持久化该基线，不能把目前两组测试视为完整事务验证。

候选绑定入口现接收完整 gate inputs，并在捕获前后重新核对未跟踪基线；5 项测试通过，覆盖新增、删除和修改。另验证后验失败可留下 marker 但无 gate receipt，同 operation 重试保守拒绝。该基线仍未持久绑定真实 receipt，marker 的消费边界和恢复流程尚未接入正式执行器，不能据此推进任务。

候选代码新增 v3 快照结构校验和实验性真实 gate 调用入口：临时 Git 中复制正式 gate 脚本及 R008 evidence，成功后写入并复读包含快照、未跟踪基线和 marker 摘要的 sidecar；拒绝时不发布 sidecar，2 项测试通过。结构校验经审查补充必要来源类型和数量检查；但来源条件和 overlay/index 全关系仍需验证。该 gate 入口尚无 timing begin/end/ledger 绑定、跨进程锁或安全重放，不是完整提交授权，未安装到正式工作流。

独立审查确认真实 gate 入口存在重复调用窗口：并发执行可同时调用 gate；若调用后、回执发布前退出，重试也可能重复调用。必须先持久化调用意图并使用跨进程锁，对结果不确定的操作停止而非盲目重试；当前测试不证明 once 语义。

候选 v3 入口现以协作 flock 和门禁调用前持久化的不可复用 intent 限制同 operation 重复调用；真实 gate 的并发及调用后进程退出测试在内共 4 项通过。intent 后结果不确定仍保守阻断，没有自动恢复。另一独立审查发现更早的正常时序冲突：真实 begin-phase 会修改 ledger，而当前 v3 入口要求整个门禁前快照完全相等，故尚无法接入标准 begin→gate→end→finish 流程；必须验证真实操作并严格归一化允许的 ledger 变化。

候选新增 begin-phase ledger 比对组件，用真实 timing CLI 测试指定 begin 操作之外的变化及重复 operation，2 项通过；当前只支持非重试 begin，不证明真实调用来源或重算 payload 摘要，尚未接入 invocation。快照结构校验经独立审查修正同一 Git OID 对应不同内容摘要的问题，5 项测试通过；真实全状态关系仍需补充验证。

该 ledger 组件的独立审查复现两项误放行：替换 payload/semantic 摘要为其他合法值仍通过，非规范重序列化后的 ledger 也因只比较对象而通过。必须按真实 timing 算法绑定 payload，并验证可恢复的规范原始字节；该组件目前不能作为 gate 来源证明。

候选 begin 校验现按 timing CLI 重算 payload 和必需的 caller semantic 摘要，并严格检查规范 JSON 原字节、整数类型、UTC 时间和 warnings；真实 CLI 测试 3 项通过，覆盖这些篡改及缺失 semantic 摘要。独立复审指出它仍依赖调用方验证并绑定可信门禁前 ledger，也尚未接入 invocation 或证明真实 begin 来源。

新增实验性 begin 后 inputs 比较器，将门禁前后 ledger 原始字节分别绑定快照记录，只归一允许的 begin 变化，并核对其他快照字段和未跟踪基线；3 项测试通过，其中 worktree 从无到有使用真实 timing CLI/Git，有到无使用真实 timing 字节构造快照。它仅支持已跟踪普通 ledger 和非 retry begin，依赖上层可信采集，尚未接入真实 invocation/receipt。

独立审查发现此前有到无测试构造了 OID 与内容不一致的 index，且两份快照同时遗漏来源可能通过。候选代码已检查双方结构并在 worktree 无差异时用 ledger 原字节重算 Git blob OID；测试改为真实 Git 状态构造，新增双方缺失来源与伪造 OID 负例，4 项通过。该构造仅验证比较边界，不代表真实 begin 的执行顺序；比较器仍需可信采集和正式 gate/timing 接线。

候选仓库新增实验性 begin→gate 集成：在临时 Git 中采集输入和 marker，运行真实 timing begin-phase，核对 ledger 差异后运行真实 gate 并写入带 run/sequence/begin 的 sidecar；2 项测试通过，早期阶段证据为夹具。独立审查指出 timing shell/Python 运行时本身尚未纳入快照或可信固定来源，且没有 end/finish、冷读取及正式质量验收，因此不得视为完成门禁授权。

候选 v3 invocation 已要求 timing 身份，拒绝缺省路径；原并发单次执行和门禁后死亡测试改用真实 timing begin。集成测试 3 项通过，包含拒绝重复字段的 begin JSON。timing runtime 来源尚未绑定：项目采用指向外部规则仓库的符号链接，需同时绑定 wrapper、Python 实现和系统规则并保留链接兼容；仅核对文件不消除并发替换窗口。

候选新增独立 timing runtime 来源采集，覆盖绝对、相对和多级符号链接及缺失/循环/漂移，3 项测试通过；只读确认项目 wrapper/Python 指向外部 ai_rules。该采集尚未绑定快照或执行器，也未固定解释器或保证观察到执行之间的原子性。另将 invocation 锁改为非阻塞，持锁冲突测试通过，避免无限等待。

独立审查明确该 runtime 采集只记录观察值，不证明首次读取的文件来自已审查版本；正式流程必须定义可信发布清单或明确本地运行环境信任根，并考虑 shell、Python 和导入路径。不能把采集到的任意 hash 当成授权凭证。

独立审查复现 `scripts` 目录为符号链接时，wrapper 实际读取的规则可能不是此前采集的项目规则；候选路径采集已按真实 wrapper 的 `scripts/../rules` 解析，真实执行回归在内 4 项测试通过。另在隔离 Git 中实际运行 begin→真实 gate→end，验证 end 写入 ledger；这仍未绑定 end 回执、finish 或完整恢复，早期阶段证据仍为夹具。

候选新增非 retry 成功 end 的 ledger 差异校验，真实 timing CLI 2 项测试通过；新增 v3 gate intent/receipt 冷读取及一致性检查，真实 gate 侧回执测试通过。独立审查指出冷读取的布尔序号等价问题与目录链复核缺失，候选已补严格类型和复读检查；并发故障注入尚未完成。end 校验仍未绑定可信 begin/gate 和完整 timing 状态，不能作为完成证明。

候选新增磁盘 gate receipt 与 timing begin/end 账本差异的实验性联合检查；3 项真实临时 Git、timing CLI 和 gate 测试通过，覆盖 ID 交叉及 sidecar 篡改。完整快照和 begin 前/后/end 后原始 ledger 仍由调用方提供，未在调用前持久固定；无法凭当前组件单独证明生产来源或冷恢复完整性。回执冷读额外测试读取期间 intent 被修改会阻断。

独立审查进一步确认，当前联合检查无法证明 gate receipt 在 end 之前已持久化：现有记录没有固定 end ID/argv 和绑定 gate receipt 摘要的 end intent。需要在首次 end 前持久化这些信息，且调用结果未知时只能用相同 ID/参数重放；同时必须从固定磁盘证据重读完整快照、ledger、overlay 和 runtime，而不能信任调用方传入的摘要或字节。当前实现只是局部关系检查。

候选新增实验性 end intent：先读取并绑定 gate receipt，固定 end ID/argv，持久化后调用真实 timing end；隔离测试覆盖成功调用后进程死亡、同 ID 重放且 ledger 只保留一个 operation，以及不同 ID/篡改拒绝，2 项通过。完整 snapshot、前置 ledger 和 runtime 仍未持久绑定与独立验证，该入口未接正式恢复流程。

独立审查发现 end intent/result 直接写最终文件，中断可能留下不完整文件并阻断重放；调用前后也未从可信磁盘基线验证完整 begin→gate→end 和实际 ledger。需要补充不可覆盖的原子发布及故障注入，并在实际修改 timing 前后校验真实证据；现有 2 项测试不能证明完整恢复。

候选 end intent/result 改为临时文件同步后无覆盖发布，5 项测试覆盖真实进程退出；独立复审确认中断后残留临时文件仍会阻断，即使最终文件已完整也不自动恢复。另新增门禁前 snapshot、未跟踪基线、原始 ledger 与 runtime 描述的独立持久化原型，7 项测试通过；它只验证传入内容一致性，不证明真实来源或已在 gate 前执行，也尚未接入运行器。

独立复审发现基线发布后、调用方收到摘要前退出时，尚无独立持久化的权威摘要用于安全恢复；测试中预先计算的摘要不能证明实际运行具备这一条件。基线自身也不验证完整来源或 timing 历史；已修正对象 ID 长度接受 41–63 位的格式错误，但完整来源验证、可认证发现和重放仍需实现。

候选新增编排意图原型：保存基线后固定 begin 参数和摘要；冷发现仅报告状态，不授权执行，校验需外部独立提供来源并重算。真实临时 Git/timing 的 6 项测试通过，包括 intent 发布后进程退出和冷发现。它未接入正式 gate，且校验不自动证明当前 live 状态；完整可信来源和恢复链仍待审查与实现。

独立审查确认该原型仍有关键时序缺口：baseline 发布后、intent 发布前中断会形成不可自动恢复的 baseline-only 状态；intent 没有绑定 gate overlay marker，现有测试甚至可在 marker 不存在时开始 begin。冷读仍依赖调用方提供门禁前来源，不能证明 begin 后全新进程可重建可信基线；不能将这些实验测试当作完整恢复或正式时序通过。

候选意图现于发布前捕获并绑定 overlay marker；11 项隔离测试通过，覆盖 marker 缺失/内容变化及 marker→intent→真实 begin 顺序。独立复审发现当前 `run_gate` 仍会尝试重复创建同一 marker，二者尚无法直接串联；部分 index absent/deleted 情况也被后续 ledger 校验拒绝。baseline-only 与 begin 后新进程可信恢复仍未实现，测试依赖之前采集的输入。

候选增加 baseline-only 的窄范围恢复：在尚未 begin 且当前来源与基线精确一致时复核或建立 marker 并发布 intent；真实进程中断及重启测试 4 项通过。独立审查指出锁尚未覆盖原 prepare 和其他写入者，部分 marker/临时文件残留、intent 已发布或 begin 已启动仍会阻断；恢复发布不等于授权开始，也不证明完整质量门。

候选新增 begin 后冷启动只读分类器，真实 Git/timing/gate 独立进程 4 项测试通过，区分当前无 gate intent、结果未知和未受信 receipt。独立审查确认其依赖外部可信 baseline digest，测试仍从原进程传入；当前路径无 intent 不能证明过去从未调用 gate，不得据此自动重跑。end/finish 后状态、完整锁及来源认证均未覆盖，分类本身不授权操作。

候选新增 end 后只读分类器，真实 timing 子进程测试 2 项通过，区分结果未知与完成待验证，均标为 untrusted。独立审查指出 baseline digest 和 begin 后原始 ledger 仍从父进程传入；当前来源、runtime 与并发状态未重新固定，且不覆盖 finish 后。该分类不能授权 finish 或证明完整冷恢复。

候选新增只读 begin ledger 重建：从持久 baseline 和当前 end 后 ledger 反向恢复，再用 begin/end 差异校验复核；独立进程真实 timing 测试 2 项通过。审查确认这仅覆盖非 retry 成功 end、之后无其他操作的窄情况，baseline 摘要仍来自外部，也未验证 gate/运行时/工作区来源；结果明确 untrusted，不能授权 finish。

候选 cold_end 现使用磁盘 ledger 自行重建 begin 后状态，不再由调用方传入该副本；4 项真实 timing/独立进程测试通过，包括执行子进程退出后再分类。独立复审指出测试父进程仍传递基线摘要和操作 ID，不能证明整条控制进程死亡后的可信发现；工作区与运行时未重采，状态仍 untrusted，不能授权 finish。

候选 cold_end 已加入工作区、HEAD/ref、index、未跟踪文件和 timing runtime 的重采，5 项测试通过。独立审查确认部分漂移会被拒绝，但当前实现只支持提前暂存、普通文件且模式一致的 ledger；快照层允许的 absent/deleted 等状态仍被冷恢复拒绝。基线摘要来源、并发与 prepared/finish 后状态也未解决，结果仍不能授权 finish。

重新核对规范后，正常 gate 前必须精确暂存包括 ledger 的 allowlist，因此实际 index absent/deleted 与前置冲突，应在 begin 前阻断；候选 prepare/resume 已补该检查及未暂存变化负例，尚不负责实际执行 staging。独立审查还确认 timing 原子写回可让 index 100755 的 ledger 工作区变为 100644；候选 begin/cold_end 已分别按状态验证，真实 Git/timing 测试分别 5 项和 6 项通过。该行为仍依赖当前 timing 实现，正式 runtime 绑定尚未完成。

候选新增 exact staging 原型，真实 Git 测试 7 项通过。审查指出 postcheck 失败时 index 可能已被修改，尚无安全回滚/独立 index 发布；因此不能称为无损或用于正式执行。另修复 `git check-ignore` 与全局 literal pathspec 不兼容导致返回错误却被当作未忽略的问题；现在工具错误会在暂存前阻断。

候选新增临时 index 构建原型，6 项真实 Git 测试中真实 index 均保持不变；它不发布真实 index。独立审查指出 Git add 仍可能执行仓库配置的 clean filter 并写对象库，不能称为完全无副作用；候选文件身份、HEAD 和来源尚未绑定到安全发布协议，CAS、并发及中断恢复也未实现。

候选暂存构建现先检查所有 tracked 路径与 allowlist 的转换属性及 autocrlf/eol，静态测试中在运行 diff/add 前阻断 clean/process filter，9 项测试通过。独立复审确认这是保守子集：常见的显式文本转换配置也会被拒绝；检查后配置仍可能变化，Git 也仍会写对象库。安全发布、配置锁定和正式接线尚未完成。

候选新增标准 `index.lock` 下复核与原子发布原型，5 项真实 Git 测试通过。独立审查发现发布入口的 `inspect_candidate` 可对任意文件生成自洽摘要，不能证明候选来自合法构建；构建后工作区/HEAD 漂移也未阻断。发布前死亡会留下无归属信息的锁，需保守停止，发布后同步失败则结果不确定。该原型不得用于正式暂存。

候选新增一体化构建/复核入口，但由于尚不能验证完整 index 扩展，当前无条件阻断发布；最新 2 项测试通过，验证真实 index 保持不变及来源/候选漂移拒绝。旧底层 inspect/publish 接口仍可单独调用，尚未关闭旁路；该入口不是可交付的暂存实现。审查期间代码和测试曾并行变化，早期成功路径测试结果已不适用。

候选新增 Git index 只读格式检查，真实 SHA-1/SHA-256 等 6 项测试通过。独立审查复现陈旧 TREE 缓存与条目不一致时 Git 仍可能输出旧树；默认检查现拒绝未验证 TREE，观察模式不授权发布。该限制也会阻断正常含 TREE 的 index，尚不能作为正式 staging 实现。

候选另新增从 stage-0 条目在临时 index 重建 tree 的实验，避免沿用原 TREE；独立审查发现原实现未确认对象实际类型，现已要求 OID 指向存在的 blob。真实 Git 错类型/缺失对象及 SHA-1/SHA-256 缓存反例共 4 项测试通过。该实验会写 tree 对象，不验证工作区/配置来源，也不授权 index 发布。

候选新增 staging candidate 与独立 fresh-tree 的组合验证，真实 SHA-1/SHA-256、stale TREE、特殊 flag 阻断共 3 项测试通过，结果固定为不可发布。独立复审指出重建的是另一棵 tree，原 candidate 的 TREE 未修复，不能原样发布；index 其他元数据、HEAD/来源采样窗口及锁内 CAS 仍未闭合，实验不构成正式 staging 或质量门证明。

候选新增从 stage-0 条目生成无 TREE 的 fresh index，真实 Git SHA-1/SHA-256 等 2 项测试通过；它不修改原 index，结果仍标不可发布。独立审查指出该方法丢弃 stat cache，只保留受支持的 path/mode/OID，且尚未把任意输入候选与可信任务/原 index/工作区绑定；临时路径竞争、复杂 flags/扩展及发布语义均待处理。

fresh index 补充真实 Git status/diff 对照：SHA-1/SHA-256 临时仓库中混合 staged、unstaged、untracked、删除、mode 与模拟 racy timestamp，原候选和 fresh 的结果一致，3 项测试通过。该测试不证明所有文件系统或 Git 配置下语义一致，stat cache 仍丢弃；未启用发布。

候选另尝试将构建、fresh index 和发布串联；由于丢弃 metadata 的完整等价性未证明，当前版本主动阻断发布，3 项测试只证明阻断时真实 index 不变。曾在临时版本中运行的发布成功测试不适用于当前版本；旧底层发布接口仍在，正式接线与旁路限制未完成。

候选新增 prepare→真实 begin→真实 gate→真实 end 的组合入口，可复用已发布 marker；隔离测试 3 项通过，早期质量阶段为 fixture。独立审查发现 begin 前未确认 git_dir 和 end 前来源漂移可先修改 timing；候选已加入检查，针对性负例通过。该链仍无中断恢复、正式接线和完整可信来源保证。另新增 finish 差异校验，完整七阶段的真实 timing CLI 测试 4 项通过，但执行角色 ID 仍为 fixture，不能证明真实验收。

finish 差异校验经独立审查修复重复 live phase 和倒序阶段误放行；真实 timing CLI 的连续同阶段 incomplete/quality-fail retry 可通过，9 项测试通过。真实合法跨阶段 fallback 因 ledger 不含可信 next_action，目前保守拒绝；要支持它仍需额外阶段证据。所有角色 ID 是 fixture，不代表正式质量门。

检查历史资料发现，并非每次 contract/simplify 回退都保留与 run/sequence 绑定的返回原因；R008 BF018 旧 simplify 路由无法从当前证据重建。候选仅对一个旧版 evaluate 记录格式实现只读提取，5 项测试通过；该归档样本没有独立验证的 gate snapshot 来锚定 evidence，不能据此证明执行或放行 finish。

候选提取器补充对归档 R001 timing ledger 中唯一 evaluate 失败记录的 execution ID 内容关联，提取器与 finish 校验联合 14 项测试通过；这仍不证明归档 evidence 的来源或完整回退链，未接入放行。候选 `test_gate_*.py` 一次汇总运行 131 项通过，但它们仍是实验组件测试，部分在并行修改期间运行，不能视为正式工作流或 R008/R009 验收。
