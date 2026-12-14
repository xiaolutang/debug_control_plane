"""One MCP SDK session per admitted hub WebSocket."""

import anyio
from mcp.server.lowlevel.server import NotificationOptions
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage

from debug_control_plane.mcp_plane.server import create_hub_session

from .protocol import HUB_PROTOCOLS_FIELD, MCP_EXTENSION


def install(hub, *, providers=(), tool_handlers=None):
    providers = tuple(providers)
    tool_handlers = dict(tool_handlers or {})

    async def handler(ws):
        incoming, read = anyio.create_memory_object_stream(0)
        write, outgoing = anyio.create_memory_object_stream(0)
        session = create_hub_session(hub, providers, tool_handlers)

        async def notify():
            await session.sdk.request_context.session.send_tool_list_changed()

        session.notify = notify

        async def receive():
            try:
                async for raw in ws:
                    if type(raw) is not str:
                        raise ValueError("binary frame")
                    await incoming.send(SessionMessage(JSONRPCMessage.model_validate_json(raw)))
            finally:
                await incoming.aclose()

        async def send():
            async for msg in outgoing:
                await ws.send(msg.message.model_dump_json(by_alias=True, exclude_none=True))

        try:
            async with anyio.create_task_group() as group:
                group.start_soon(receive)
                group.start_soon(send)
                try:
                    await session.sdk.run(
                        read,
                        write,
                        session.sdk.create_initialization_options(
                            notification_options=NotificationOptions(tools_changed=True),
                            experimental_capabilities={
                                MCP_EXTENSION: {HUB_PROTOCOLS_FIELD: sorted(hub.protocol_versions)}
                            },
                        ),
                    )
                finally:
                    group.cancel_scope.cancel()
        finally:
            await session.close()
            for stream in (incoming, read, write, outgoing):
                await stream.aclose()

    hub.mcp_handler = handler
