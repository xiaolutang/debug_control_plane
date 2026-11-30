# MCP SDK 会话适配预验证

- 环境：项目 `python/.venv` 内 MCP SDK；不是新的产品代码。
- 方法：使用 `anyio.create_memory_object_stream` 分别创建两对流，同时运行两个独立 `mcp.server.lowlevel.Server.run` 和 `mcp.client.session.ClientSession`；每个服务的 `list_tools` 返回不同名称。
- 结果：客户端 A 初始化并得到 `target_A`；客户端 B 初始化并得到 `target_B`。`Server.run` 接收 `MemoryObjectReceiveStream[SessionMessage | Exception]` 与 `MemoryObjectSendStream[SessionMessage]`。`JSONRPCMessage.model_validate_json` 和 `model_dump_json(by_alias=True, exclude_none=True)` 可在文本帧与 SDK message 间往返。
- 结论范围：证明 SDK 允许各会话拥有独立服务器和结构化消息流；不证明 WebSocket 网络桥接、消息取消、错误、重连或 MCP 客户端兼容，仍需实现与测试。
