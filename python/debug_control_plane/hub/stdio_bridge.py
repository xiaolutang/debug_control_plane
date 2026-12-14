"""Thin MCP stdio entry: relays stdin JSON-RPC lines to the local hub /mcp
WebSocket as single text frames and writes reply frames back as stdout lines;
diagnostics go to stderr only."""

import argparse
import asyncio
import os
import socket
import sys
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from mcp.types import JSONRPCMessage
from websockets.asyncio.client import connect


def validate_uri(hub_uri: str) -> str:
    parts = urlsplit(hub_uri)
    if (
        parts.scheme != "ws"
        or parts.hostname not in ("127.0.0.1", "localhost", "::1")
        or parts.username is not None
        or parts.password is not None
        or parts.path != "/mcp"
        or parts.query
        or parts.fragment
    ):
        raise ValueError("expected local ws /mcp URI")
    return hub_uri


@asynccontextmanager
async def _local_connection(hub_uri):
    parts = urlsplit(validate_uri(hub_uri))
    port = parts.port if parts.port is not None else 80
    hosts = ("127.0.0.1", "::1") if parts.hostname == "localhost" else (parts.hostname,)
    for host in hosts:
        family = socket.AF_INET6 if host == "::1" else socket.AF_INET
        with socket.socket(family, socket.SOCK_STREAM) as sock:
            sock.setblocking(False)
            try:
                await asyncio.wait_for(asyncio.get_running_loop().sock_connect(sock, (host, port)), 10)
            except OSError:
                if host == hosts[-1]:
                    raise
                continue
            # A connected socket disables proxy selection in websockets 15+
            # and works with websockets 14, which has no proxy keyword.
            async with connect(hub_uri, sock=sock, max_size=1024 * 1024) as ws:
                yield ws
            return


async def run_stdio_bridge(hub_uri: str, *, connection=None, timeout=10) -> None:
    async with (connection or _local_connection)(hub_uri) as ws:
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=1024 * 1024 + 1)
        input_transport = None
        output_fd = None
        old_blocking = None
        tasks = []
        try:
            input_transport, _ = await loop.connect_read_pipe(
                lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer
            )
            output_fd = sys.stdout.fileno()
            old_blocking = os.get_blocking(output_fd)
            os.set_blocking(output_fd, False)
            queue = asyncio.Queue(maxsize=1)
            outstanding = set()
            init_ids = set()
            init_sent = asyncio.Event()
            init_done = asyncio.Event()

            async def check_handshake_timeout():
                await init_sent.wait()
                try:
                    await asyncio.wait_for(init_done.wait(), timeout)
                except asyncio.TimeoutError as exc:
                    raise TimeoutError(f"Hub MCP initialize timed out at {hub_uri}") from exc
                await asyncio.Future()

            async def forward_input():
                while True:
                    raw = await reader.readline()
                    if not raw:
                        return
                    message = JSONRPCMessage.model_validate_json(raw)
                    payload = message.model_dump(by_alias=True, exclude_none=True)
                    if "method" in payload and "id" in payload:
                        outstanding.add(payload["id"])
                        if payload["method"] == "initialize":
                            init_ids.add(payload["id"])
                            init_sent.set()
                    await ws.send(message.model_dump_json(by_alias=True, exclude_none=True))

            async def read_output():
                async for raw in ws:
                    if type(raw) is not str:
                        raise ValueError("binary MCP frame")
                    message = JSONRPCMessage.model_validate_json(raw)
                    payload = message.model_dump(by_alias=True, exclude_none=True)
                    if "method" not in payload and "id" in payload:
                        outstanding.discard(payload["id"])
                        if payload["id"] in init_ids:
                            from .autostart import check_initialize

                            if "error" not in payload:
                                check_initialize(payload.get("result"), hub_uri)
                            init_ids.remove(payload["id"])
                            init_done.set()
                    await queue.put(
                        (message.model_dump_json(by_alias=True, exclude_none=True) + "\n").encode(
                            "utf-8"
                        )
                    )

            async def writable():
                ready = loop.create_future()
                loop.add_writer(output_fd, lambda: not ready.done() and ready.set_result(None))
                try:
                    await ready
                finally:
                    loop.remove_writer(output_fd)

            async def write_output():
                while True:
                    data = await queue.get()
                    try:
                        view = memoryview(data)
                        while view:
                            try:
                                n = os.write(output_fd, view)
                            except BlockingIOError:
                                await writable()
                                continue
                            if n <= 0:
                                raise OSError("short stdout write")
                            view = view[n:]
                    finally:
                        queue.task_done()

            async def watch_close():
                await ws.wait_closed()
                if ws.close_code not in (1000, 1001):
                    raise ConnectionError("hub connection closed unexpectedly")

            tasks = [
                asyncio.create_task(f())
                for f in (forward_input, read_output, write_output, watch_close, check_handshake_timeout)
            ]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
            if tasks[0] in done:
                if outstanding:
                    raise ConnectionError("stdin EOF with outstanding requests")
                await ws.close()
            # Do not claim success until already received frames are fully written.
            if tasks[0] in done or tasks[1] in done or tasks[3] in done:
                await asyncio.wait_for(tasks[1], 2)
                await asyncio.wait_for(queue.join(), 2)
            if outstanding:
                raise ConnectionError("hub closed with outstanding requests")
            if ws.close_code not in (None, 1000, 1001):
                raise ConnectionError("hub connection closed unexpectedly")
        finally:
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            try:
                if output_fd is not None and old_blocking is not None:
                    os.set_blocking(output_fd, old_blocking)
            finally:
                if input_transport is not None:
                    input_transport.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hub-uri", default="ws://127.0.0.1:18080/mcp")
    parser.add_argument("--auto-start", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--startup-timeout", type=float, default=10)
    args = parser.parse_args()
    if not 0 < args.startup_timeout < float("inf"):
        parser.error("--startup-timeout must be positive and finite")
    from .autostart import managed_connection

    def connection(uri):
        return managed_connection(uri, _local_connection, auto_start=args.auto_start, timeout=args.startup_timeout)

    try:
        asyncio.run(run_stdio_bridge(args.hub_uri, connection=connection, timeout=args.startup_timeout))
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print("hub bridge unavailable:", type(exc).__name__, str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
