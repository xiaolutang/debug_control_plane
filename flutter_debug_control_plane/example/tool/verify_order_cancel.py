"""Verify the cancellation flow of an open demo order A using a real MCP session."""

import argparse
import asyncio
import json
import sys

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client


async def verify(hub_uri, *, no_auto_start=False):
    changed = asyncio.Event()

    async def on_message(message):
        if isinstance(message, types.ServerNotification) and isinstance(
            message.root, types.ToolListChangedNotification
        ):
            changed.set()

    bridge_args = ["-m", "debug_control_plane.hub.stdio_bridge", "--hub-uri", hub_uri]
    if no_auto_start:
        bridge_args.append("--no-auto-start")
    params = StdioServerParameters(command=sys.executable, args=bridge_args)
    async with (
        stdio_client(params) as streams,
        ClientSession(*streams, message_handler=on_message) as client,
    ):
        await client.initialize()

        async def call(name, **args):
            response = await asyncio.wait_for(client.call_tool(name, args), 10)
            if response.isError:
                raise RuntimeError(f"{name}: {response.content}")
            return json.loads(response.content[0].text)

        instances = [
            i
            for i in await call("list_instances")
            if i["online"] and i["app_id"] == "order.demo"
        ]
        if len(instances) != 1:
            raise RuntimeError("请连接一个订单示例实例并打开订单 A")
        instance = instances[0]
        binding = await call("select_instance", instance_id=instance["instance_id"])
        epoch = binding["binding_epoch"]

        async def snapshot():
            return (await call("list_capabilities", binding_epoch=epoch))[
                "capabilities"
            ]

        async def invoke(cap, action=None):
            args = {
                "device_id": instance["device_id"],
                "binding_epoch": epoch,
                "capability_id": cap["id"],
                "scope": "page",
                "page_id": cap["pageId"],
                "scope_revision": cap["scopeRevision"],
            }
            if action is None:
                return (
                    await call(
                        "read_resource", resource_path=["order", "summary"], **args
                    )
                )["result"]
            return await call(
                "invoke_command",
                command_path=["order", "cancel", action],
                args={},
                **args,
            )

        caps = await snapshot()
        for detail in caps:
            if (
                detail["id"] == "order.detail"
                and (await invoke(detail))["orderId"] == "A"
            ):
                break
        else:
            raise RuntimeError("请先打开订单 A")
        page = detail["pageId"]

        def request_cap(items):
            return next(
                (
                    c
                    for c in items
                    if c["id"] == "order.cancel.request" and c["pageId"] == page
                ),
                None,
            )

        def dialog_cap(items):
            return next(
                (
                    c
                    for c in items
                    if c["id"] == "order.cancel.dialog"
                    and c["pageId"].startswith(page + "-dialog-")
                ),
                None,
            )

        async def after_action(cap, action, expected):
            changed.clear()
            await invoke(cap, action)

            async def wait_snapshot():
                while True:
                    await changed.wait()
                    changed.clear()
                    current = await snapshot()
                    if expected(current):
                        return current

            return await asyncio.wait_for(wait_snapshot(), 10)

        for action, expected_status in [("keep", "待发货"), ("confirm", "已取消")]:
            request = request_cap(caps)
            if not request or dialog_cap(caps):
                raise RuntimeError("请关闭弹窗并重新打开一张待发货的订单 A")
            caps = await after_action(request, "request", dialog_cap)
            print("收到能力变更通知，确认框已打开", flush=True)
            caps = await after_action(
                dialog_cap(caps),
                action,
                lambda items, keep=action == "keep": (
                    not dialog_cap(items) and bool(request_cap(items)) == keep
                ),
            )
            result = await invoke(detail)
            if result["status"] != expected_status or result["canCancel"] != (
                action == "keep"
            ):
                raise RuntimeError(f"订单状态异常: {result}")
            print(f"{action}: 确认框能力已撤销，订单 A 为{expected_status}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hub-uri", default="ws://127.0.0.1:18080/mcp")
    parser.add_argument(
        "--no-auto-start",
        action="store_true",
        help="Require an existing Hub (debug-control-plane >= 0.6.1).",
    )
    options = parser.parse_args()
    asyncio.run(verify(options.hub_uri, no_auto_start=options.no_auto_start))
