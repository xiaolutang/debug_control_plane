# Debugging safely

[中文安全说明](#调试安全) · [Project home](README.en.md)

**The Hub and legacy HTTP interface do not authenticate callers.** Use test accounts and synthetic data. Never expose these endpoints to the public internet.

- For a local session, start `debug-control-plane-hub --host 127.0.0.1 --port 38081`. Use `debug-control-plane-server --no-auto-start --hub-uri ws://127.0.0.1:38081/mcp` so a missing Hub fails closed. Shut down the Hub explicitly when done.
- The default Hub command binds to `0.0.0.0`. The automatic launcher also binds a wildcard address. The Hub restricts `/mcp` to loopback peers without an `Origin` header. Other local processes can still connect. The `/app` endpoint accepts reachable peers. Verify the instance before invoking a command. Closing a client leaves the shared Hub running.
- Gate connection **and** registration in the host. Keep them out of release builds. Expose only required fields and operations, omit secrets from events and errors, and enforce business permissions and confirmation inside each handler. A page ID identifies a target and grants no authority.
- To report a suspected vulnerability, use GitHub's private vulnerability reporting option if available. Otherwise ask the maintainer for a private channel without posting sensitive details, credentials or device logs.

## 调试安全

**Hub 和旧 HTTP 接口均无身份验证。** 请使用测试账号和模拟数据，避免将端口暴露到公网。

- 本机调试时显式运行 `debug-control-plane-hub --host 127.0.0.1 --port 38081`。用 `debug-control-plane-server --no-auto-start --hub-uri ws://127.0.0.1:38081/mcp` 连接，Hub 不可用时直接报错。用完后显式停止 Hub。
- 手动启动默认监听 `0.0.0.0`，自动启动也会监听通配地址。`/mcp` 仅接受无 `Origin` 请求头的回环连接，本机其他进程仍可能访问。`/app` 允许网络可达的设备接入，执行命令前请核实目标。关闭客户端后共享 Hub 仍会运行。
- 宿主应同时限制建连和能力注册，发布构建中禁用两者。只开放必要字段和操作，事件与错误消息也要脱敏。处理函数仍需执行业务权限检查和操作确认。页面 ID 只用于定位目标。
- 若发现疑似漏洞，请优先使用 GitHub 的私密漏洞报告入口。若仓库未开启该功能，请先向维护者索取私下联系方式，避免公开敏感细节、凭证或设备日志。
