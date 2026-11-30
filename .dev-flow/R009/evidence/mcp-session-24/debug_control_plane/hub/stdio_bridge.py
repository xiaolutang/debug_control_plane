"""Experimental MCP stdio to local WebSocket relay; not wired to production."""

import argparse
import asyncio
import os
import sys
from urllib.parse import urlsplit

import anyio
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage
from websockets.asyncio.client import connect


def validate_uri(uri):
    parts = urlsplit(uri)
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
    return uri


async def relay_socket(ws, reader, writer):
    async with anyio.create_task_group() as group:

        async def forward_input():
            try:
                async for message in reader:
                    if isinstance(message, Exception):
                        raise ValueError("invalid stdio JSON-RPC")
                    await ws.send(message.message.model_dump_json(by_alias=True, exclude_none=True))
            finally:
                group.cancel_scope.cancel()

        async def forward_output():
            try:
                async for raw in ws:
                    if not isinstance(raw, str):
                        raise ValueError("binary MCP frame")
                    await writer.send(SessionMessage(JSONRPCMessage.model_validate_json(raw)))
            finally:
                group.cancel_scope.cancel()

        group.start_soon(forward_input)
        group.start_soon(forward_output)


async def run_stdio_bridge(uri):
    async with connect(validate_uri(uri), max_size=1024 * 1024) as ws:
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

            async def forward_input():
                while True:
                    raw = await reader.readline()
                    if not raw:
                        return
                    message = JSONRPCMessage.model_validate_json(raw)
                    payload = message.model_dump(by_alias=True, exclude_none=True)
                    if "method" in payload and "id" in payload:
                        outstanding.add(payload["id"])
                    await ws.send(message.model_dump_json(by_alias=True, exclude_none=True))

            async def read_output():
                async for raw in ws:
                    if type(raw) is not str:
                        raise ValueError("binary MCP frame")
                    message = JSONRPCMessage.model_validate_json(raw)
                    payload = message.model_dump(by_alias=True, exclude_none=True)
                    if "method" not in payload and "id" in payload:
                        outstanding.discard(payload["id"])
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
                for f in (forward_input, read_output, write_output, watch_close)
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--hub-uri", default="ws://127.0.0.1:18080/mcp")
    args = parser.parse_args()
    try:
        asyncio.run(run_stdio_bridge(args.hub_uri))
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        print("hub bridge unavailable:", type(exc).__name__, str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
