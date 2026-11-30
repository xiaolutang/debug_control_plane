"""Assembly for an explicitly started hub and its per-connection MCP sessions."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from debug_control_plane.hub.mcp_session import HubMcpSession
    from debug_control_plane.hub.server import HubServer


def create_hub_session(hub: HubServer, providers=(), tool_handlers=None, *, notify=None) -> HubMcpSession:
    from debug_control_plane.hub.mcp_session import HubMcpSession

    return HubMcpSession(hub, notify, providers=providers, tool_handlers=tool_handlers)


def create_hub(*, providers=(), tool_handlers=None) -> HubServer:
    """Build a router with MCP and App endpoints. Listening starts explicitly."""
    from debug_control_plane.hub.mcp_transport import install
    from debug_control_plane.hub.server import HubServer

    hub = HubServer()
    install(hub, providers=providers, tool_handlers=tool_handlers)
    return hub


class McpServer:
    """Migration diagnostic for callers of the former direct HTTP adapter."""

    def __init__(self, *args, **kwargs):
        raise RuntimeError(
            "The legacy McpServer adapter is incompatible with the hub protocol. "
            "Use create_hub(providers=..., tool_handlers=...) and serve_hub(hub=...)."
        )


def main():
    from debug_control_plane.hub.stdio_bridge import main as stdio_main

    return stdio_main()


if __name__ == "__main__":
    raise SystemExit(main())
