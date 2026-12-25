# debug-control-plane (Python)

Run a shared Hub and connect MCP clients to Flutter apps.
[Local demo](../README.en.md#quick-start) · [Architecture](../docs/architecture/overview.md) · [Security](../SECURITY.md)

用共享 Hub 将 MCP 客户端连接到 Flutter 应用。
[本机示例](../flutter_debug_control_plane/example/README.md) · [架构图](../docs/architecture/overview.zh-CN.md) · [安全边界](../SECURITY.md#调试安全)

Provides / 提供：
- **device_discovery**: USB/WiFi device discovery + cross-identity pairing (USB identity source / LAN scan / VPN-immune subnet / device pool with TTL).
  USB/WiFi 设备发现 + 跨身份配对（USB 身份源 / LAN 扫描 / VPN 免疫网段 / 带 TTL 的设备池）。
- **mcp_plane**: MCP adapter slice — capability mirror, HTTP bridge client, and a `SemanticProvider` protocol hook for product semantic sugar. MCP serving itself moved to the central hub assembly (`hub/`, R008).
  MCP 适配切片——能力镜像、HTTP 桥客户端，以及供产品语义糖接入的 `SemanticProvider` 协议钩子。MCP 服务本身已迁移到中心 hub 装配（`hub/`，R008）。
- **hub**: central hub server + per-connection MCP sessions (WebSocket `/app` and `/mcp` channels; protocol per `PROTOCOL.md` appendix H). No authentication on any channel.
  中心 hub 服务端 + 每连接 MCP 会话（WebSocket `/app` 与 `/mcp` 通道；协议见 `PROTOCOL.md` 附录 H）。任何通道均无鉴权。

## Dependency direction / 依赖方向

```
business apps   业务应用
        │  depends on (downward)                     依赖（向下）
        ▼
debug_control_plane (this package)                        本包
        │  depends on (downward)                     依赖（向下）
        ▼
  mcp (SDK) · httpx (HTTP client)
```

This package is **pure infrastructure**: it MUST NOT import any business package. Business apps depend on this package; never the reverse.
本包是**纯基础设施**：绝不 import 任何业务包。业务应用依赖本包，反之禁止。

## Install / 安装

```bash
# editable install — picks up source changes without reinstall
# 可编辑安装——源码改动即时生效，无需重装
python -m pip install -e .

# import sanity check / 导入自检
python -c "import debug_control_plane; print(debug_control_plane.__version__)"
```

## Layout / 结构

```
python/
├── pyproject.toml                  # package metadata / 包元数据
├── README.md                       # this file
├── LICENSE                         # MIT
└── debug_control_plane/
    ├── __init__.py                 # Package version
    ├── device_discovery/           # USB/LAN device discovery + device pool
    │   ├── device_candidates.py
    │   ├── device_pool.py          # identity-keyed pool, TTL expiry / 身份键池，TTL 过期
    │   ├── endpoint.py
    │   ├── protocol.py
    │   └── discovery/
    │       ├── usb_identity.py     # USB identity source (adb / flutter devices) / USB 身份源
    │       ├── lan_scan.py         # LAN /hello probe / LAN /hello 探测
    │       ├── vpn_immune.py       # VPN-immune subnet calc / VPN 免疫网段计算
    │       ├── cross_identify.py   # USB ⊕ LAN cross pairing / USB ⊕ LAN 交叉配对
    │       └── manual_registry.py  # manually-told devices / 人工告知设备
    ├── hub/                        # central hub (R008) / 中心 hub
    │   ├── server.py               # WebSocket /app + /mcp channels / WebSocket 通道
    │   ├── stdio_bridge.py         # thin stdio MCP entry / 薄 stdio MCP 入口
    │   ├── mcp_session.py          # per-connection MCP session / 每连接 MCP 会话
    │   ├── mcp_transport.py        # MCP tool surface install / MCP 工具面安装
    │   ├── registry.py             # instance registry / 实例注册表
    │   ├── mirror_adapter.py       # capability mirror adapter / 能力镜像适配
    │   └── protocol.py             # Hub frame codec / Hub 帧编解码
    └── mcp_plane/                  # MCP adapter slice / MCP 适配切片
        ├── capability_mirror.py    # dynamic tools from /hello / 由 /hello 动态镜像 tools
        ├── bridge_client.py        # HTTP bridge client / HTTP 桥客户端
        ├── server.py               # hub assembly helpers (create_hub / create_hub_session) / hub 装配助手
        └── semantic_provider.py    # SemanticProvider Protocol (product hook) / 语义糖协议钩子
```

## Console scripts / 控制台脚本

```
debug-control-plane-hub      # central hub server / 中心 hub 服务端
debug-control-plane-server   # thin stdio MCP entry (bridges to the hub) / 薄 stdio MCP 入口（桥接到 hub）
```

- `debug-control-plane-hub` → `debug_control_plane.hub.server:main`（`--host`/`--port`，默认 `0.0.0.0:18080`）。
- `debug-control-plane-server` → `debug_control_plane.hub.stdio_bridge:main`（`--hub-uri`，默认 `ws://127.0.0.1:18080/mcp`）；`mcp_plane.server:main` 是同一入口的兼容转发。
- 业务 semantic provider / 自定义 tool_handlers 不进这两个裸入口：用 `create_hub(providers=..., tool_handlers=...)` 自行装配（见下节迁移说明）。

## 多项目共享本机 Hub（macOS）

Python 包从 `0.6.1` 起支持自动启动共享 Hub，Flutter 插件可以继续使用 `0.6.0`。

```toml
[mcp_servers.debug-control-plane]
command = "uvx"
args = ["--from", "debug-control-plane==0.6.1", "debug-control-plane-server"]
```

首次建立 MCP 连接时，入口连接本机 `ws://127.0.0.1:18080/mcp`。端口空闲时自动启动独立 Hub，同时打开多个项目只启动一个进程。没有 App 在线时，`list_instances` 返回空列表。多个项目使用相同端口即可共享；未配置 MCP 的项目不会启动 Hub。

自动 Hub 在设备可访问的接口上监听，`/mcp` 只接受本机连接。手机使用 `ws://<电脑局域网地址>:18080/app`；Android 也可以用 `adb reverse tcp:18080 tcp:18080` 后连接 `ws://127.0.0.1:18080/app`。在受信任的调试网络使用。仅需本机访问时，可先手动运行 `debug-control-plane-hub --host 127.0.0.1`。

关闭项目只释放自己的 MCP 会话。所有项目退出后 Hub 继续运行，保留 App 连接。Hub 异常退出时，当前 MCP 会话会结束；客户端重新建立会话时可以自动启动新的 Hub。在途业务命令不会自动重放。

可在 MCP 命令参数末尾追加 `--no-auto-start`（使用自行部署的 Hub）、`--hub-uri ws://127.0.0.1:<端口>/mcp` 或 `--startup-timeout 15`（连接和 MCP 初始化分别使用的秒数，默认 10）。握手会核对 Hub 名称和 MCP 协议，以及新版 Hub 声明的 App 协议。遇到端口占用或协议不兼容时，原因写入 stderr，现有进程继续运行。

## 0.6.0 migration / 迁移

The R008 line removes the authorization/token surface and moves MCP serving to the central hub assembly.
R008 版本线移除授权 / token 面，MCP 服务迁移到中心 hub 装配。

- Deleted modules: `mcp_plane.authorization` and `mcp_plane.token_provider`. `BridgeClient` drops the `token_provider` parameter and the `auth_request` / `auth_status` / `auth_claim` / `install_token_provider_if_absent` surface. 已删除模块：`mcp_plane.authorization`、`mcp_plane.token_provider`；`BridgeClient` 移除 `token_provider` 参数与 `auth_*` 方法面。
- The legacy direct-HTTP `McpServer` adapter is incompatible: constructing it raises a `RuntimeError` pointing at the hub assembly. 旧直连 HTTP 的 `McpServer` adapter 不兼容：构造即抛 `RuntimeError`，指向 hub 装配。
- New entry: `create_hub(providers=..., tool_handlers=...)` builds the hub (listening starts explicitly), `create_hub_session(...)` wires per-connection MCP sessions; `serve_hub`/stdio bridging via the console scripts above. 新入口：`create_hub(providers=..., tool_handlers=...)` 构建 hub（显式开始监听）；`create_hub_session(...)` 装配每连接 MCP 会话；经上述控制台脚本桥接 stdio。
- HTTP plane calls need no token anymore: `Authorization` headers are ignored and `/auth/*` returns `404 not_found` (wire matrix in [`../PROTOCOL.md`](../PROTOCOL.md) §2). HTTP 平面调用不再需要 token：`Authorization` 头被忽略，`/auth/*` 返回 `404 not_found`（线上兼容矩阵见 [`../PROTOCOL.md`](../PROTOCOL.md) §2）。
- Historical token file `~/.debug-control-plane/tokens.json` is neither read nor deleted; remove it manually if desired. 历史 token 文件 `~/.debug-control-plane/tokens.json` 不读取、不自动删除；可手动清理。

## Version / 版本

Python Hub / MCP `0.6.1` 配套 Flutter 插件 `0.6.0`。

## License / 许可证

Licensed under the MIT License — see [LICENSE](LICENSE).
采用 MIT 许可证授权——见 [LICENSE](LICENSE)。
