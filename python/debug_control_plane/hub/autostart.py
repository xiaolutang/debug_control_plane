"""Arbitrate local Hub startup using the actual listening socket."""

import asyncio
import errno
import socket
import subprocess
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from urllib.parse import urlsplit

from mcp.shared.version import SUPPORTED_PROTOCOL_VERSIONS
from websockets.exceptions import InvalidHandshake

from .protocol import HUB_PROTOCOLS_FIELD, MCP_EXTENSION, MCP_SERVER_NAME, SUPPORTED_HUB_PROTOCOL


def check_initialize(result, uri):
    info = result.get("serverInfo") if isinstance(result, dict) else None
    name = info.get("name") if isinstance(info, dict) else None
    if name != MCP_SERVER_NAME:
        raise ConnectionError(f"incompatible Hub identity at {uri}: {name!r}")
    version = result.get("protocolVersion")
    if version not in SUPPORTED_PROTOCOL_VERSIONS:
        raise ConnectionError(f"incompatible Hub MCP protocol: {version!r}")
    capabilities = result.get("capabilities")
    experimental = capabilities.get("experimental", {}) if isinstance(capabilities, dict) else None
    if not isinstance(experimental, dict):
        raise ConnectionError("invalid Hub MCP capabilities")
    # Released 0.6.0 hubs predate this advertisement and use Hub protocol 2.
    if MCP_EXTENSION in experimental:
        extension = experimental[MCP_EXTENSION]
        versions = extension.get(HUB_PROTOCOLS_FIELD) if isinstance(extension, dict) else None
        if (
            not isinstance(versions, list)
            or any(type(v) is not int for v in versions)
            or SUPPORTED_HUB_PROTOCOL not in versions
        ):
            raise ConnectionError(f"incompatible App/Hub protocols: {versions!r}")


def _launch(port, ipv6):
    if port == 0:
        raise ValueError("automatic startup requires a fixed nonzero port")
    dual = socket.has_dualstack_ipv6()
    family = socket.AF_INET6 if dual or ipv6 else socket.AF_INET
    address = ("::" if family == socket.AF_INET6 else "0.0.0.0", port)
    try:
        listener = socket.create_server(address, family=family, dualstack_ipv6=dual)
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            return None
        raise
    with listener:
        fd = listener.fileno()
        return subprocess.Popen(
            [sys.executable, "-m", "debug_control_plane.hub.server", "--listen-fd", str(fd)],
            cwd=sys.prefix,
            pass_fds=(fd,),
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


@asynccontextmanager
async def managed_connection(uri, connect, *, auto_start, timeout):
    async with AsyncExitStack() as stack:

        async def open_socket():
            try:
                return await stack.enter_async_context(connect(uri))
            except ConnectionRefusedError:
                if not auto_start:
                    raise ConnectionError(f"no Hub at {uri}; automatic startup disabled") from None
            parts = urlsplit(uri)
            child = _launch(parts.port if parts.port is not None else 80, parts.hostname == "::1")
            # Only the winner inherits the listening socket. Other processes connect to it.
            try:
                while True:
                    try:
                        return await stack.enter_async_context(connect(uri))
                    except ConnectionRefusedError:
                        if child is not None:
                            raise
                        # Another process may have bound but not reached listen() yet.
                        await asyncio.sleep(0.05)
            except (OSError, InvalidHandshake) as exc:
                if child is not None and child.poll() is not None:
                    raise RuntimeError(f"Hub startup failed (exit {child.returncode})") from exc
                if isinstance(exc, asyncio.TimeoutError):
                    raise
                raise ConnectionError(f"port occupied or Hub unavailable at {uri}: {exc}") from exc

        try:
            ws = await asyncio.wait_for(open_socket(), timeout)
        except asyncio.TimeoutError as exc:
            raise TimeoutError(f"Hub at {uri} did not become ready within {timeout:g}s") from exc
        except InvalidHandshake as exc:
            raise ConnectionError(
                f"port occupied by an incompatible service at {uri}: {exc}"
            ) from exc
        yield ws
