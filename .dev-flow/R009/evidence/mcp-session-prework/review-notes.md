# MCP 会话隔离接线预研

隔离目录 `/private/tmp/r009-mcp-session-integration/` 使用复制的 HubMcpSession、HubSyncBridge 及内存 transport，并用真实 MCP SDK ServerSession 的内存流检查后台 `notifications/tools/list_changed`；尚未接入实际 `Server.run` 会话生命周期、真实网络或客户端。早期独立审查指出旧快照低于 observed revision、旧 generation 视图调用、应用离线时错误关闭 AI 会话及持会话锁等待挂起请求等问题；候选已增测并逐步修订。

最新候选报告 22 项隔离测试通过：同步失效时拒绝旧 view，请求在锁内注册但在锁外有界等待，超时返回 outcome_unknown 且不重放。独立审查尚未覆盖最新版本；注册后协程尚未启动就被取消时 pending 可能泄漏，正在补红测和修复。真实终端租约、会话通知 200 ms / 3 秒时限、网络和客户端均未验收，不能视为 R009 完成。

后续隔离候选通过单一所有者清理发送尚未启动的登记项，发送可能已发生时返回 UNKNOWN 且不重放。独立复审 `/root/r009_mcp_review` 确认 24 项测试通过，旧视图失效、注册前取消、发送后 UNKNOWN 和挂起请求不阻塞切换均有回归。受审源码及测试快照位于 `../mcp-session-24/`；真实 SDK 服务生命周期、网络、终端执行屏障与通知时限仍未验收，仍不能视为正式实现。
