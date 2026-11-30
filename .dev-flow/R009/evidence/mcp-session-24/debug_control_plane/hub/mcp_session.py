"""BF005 partial experiment: NOT a complete MCP integration or product runtime."""

import asyncio
import copy
import json
import re

from mcp.server.lowlevel import Server
from mcp.types import CallToolResult, TextContent, Tool

from debug_control_plane.mcp_plane.capability_mirror import _STATIC_META_TOOLS

from .mirror_adapter import provider_tools


class SessionError(Exception):
    def __init__(self, code, detail=None):
        self.code = code
        self.detail = detail
        super().__init__(code)


class BoundBridge:
    def __init__(self, session, instance, epoch, generation, selector):
        self.session = session
        self.instance_id = instance
        self.binding_epoch = epoch
        self.generation = generation
        self.selector = selector

    async def request(self, method, segments, headers, body):
        headers = dict(headers)
        lowered = {k.lower(): v for k, v in self.selector.items()}
        reserved = {
            "x-dcp-capability-id",
            "x-dcp-capability-scope",
            "x-dcp-page-id",
            "x-dcp-scope-revision",
        }
        if any(
            k.lower() in reserved and (k.lower() not in lowered or v != lowered[k.lower()])
            for k, v in headers.items()
        ):
            raise SessionError("selector_conflict")
        headers = {k: v for k, v in headers.items() if k.lower() not in lowered}
        headers.update(self.selector)
        result = await self.session._fixed_request(
            self.instance_id,
            self.generation,
            {
                "type": "request",
                "method": method,
                "segments": segments,
                "headers": headers,
                "body": body,
            },
        )
        if result.get("status", 500) >= 400:
            body = result.get("body")
            code = body.get("code", "app_error") if isinstance(body, dict) else "app_error"
            raise SessionError(
                code,
                {
                    "instance_id": self.instance_id,
                    "binding_epoch": self.binding_epoch,
                    "status": result.get("status"),
                    "body": body,
                },
            )
        return result


class HubMcpSession:
    def __init__(self, hub, notify, *, providers=(), tool_handlers=None):
        self.hub = hub
        self.notify = notify
        self.lock = asyncio.Lock()
        self.providers = list(providers)
        self.tool_handlers = dict(tool_handlers or {})
        self.instance = None
        self.epoch = 0
        self.view = None
        self.closed = False
        self.snapshot_sequence = 0
        self.sdk = Server("debug-control-plane-hub")

        @self.sdk.list_tools()
        async def list_tools():
            return await self.list_tools()

        @self.sdk.call_tool()
        async def call_tool(name, arguments):
            try:
                if name == "list_instances":
                    result = await self.list_instances()
                elif name == "select_instance":
                    result = {"binding_epoch": await self.select_instance(arguments["instance_id"])}
                elif name == "list_capabilities":
                    result = await self.snapshot(arguments["binding_epoch"])
                elif name in ("read_resource", "invoke_command", "get_state", "subscribe_events"):
                    result = await self.invoke_meta(name, arguments)
                else:
                    result = await self.invoke_provider(name, arguments)
                return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False))]
            except Exception as exc:
                return CallToolResult(
                    isError=True,
                    content=[
                        TextContent(
                            type="text",
                            text=json.dumps(
                                {
                                    "error": getattr(exc, "code", "invalid_arguments"),
                                    "detail": getattr(exc, "detail", None),
                                    "outcome_unknown": getattr(exc, "outcome_unknown", False),
                                }
                            ),
                        )
                    ],
                )

    async def select_instance(self, instance):
        async with self.lock:
            if self.closed:
                raise SessionError("session_closed")
            self.hub.registry.live(instance)
            self.instance = instance
            self.epoch += 1
            self.view = None
            epoch = self.epoch
        try:
            await self.notify()
        except Exception:
            self.notification_failed = True  # Binding was already committed.
        return epoch

    async def list_instances(self):
        async with self.lock:
            if self.closed:
                raise SessionError("session_closed")
            self.hub.registry.expire()
            return [
                {
                    "instance_id": key,
                    "device_id": value.identity[0],
                    "device_name": value.device_name,
                    "app_id": value.identity[1],
                    "app_name": value.app_name,
                    "online": value.online,
                }
                for key, value in self.hub.registry.entries.items()
            ]

    async def _fixed_request(self, instance, generation, fields):
        # BF004 must supply an atomic generation-checked registration API.
        method = getattr(self.hub, "request_fixed", None)
        if method is None:
            raise SessionError("fixed_generation_unavailable")
        return await method(instance, generation, fields)

    async def snapshot(self, expected_epoch=None):
        async with self.lock:
            if self.closed:
                raise SessionError("session_closed")
            if self.instance is None:
                raise SessionError("target_not_selected")
            if expected_epoch is not None and (
                type(expected_epoch) is not int or expected_epoch != self.epoch
            ):
                raise SessionError("binding_changed")
            instance, epoch = self.instance, self.epoch
            generation = self.hub.registry.live(instance).generation
            self.snapshot_sequence += 1
            sequence = self.snapshot_sequence
        result = await self._fixed_request(instance, generation, {"type": "snapshot"})
        async with self.lock:
            if self.closed or self.instance != instance or self.epoch != epoch:
                raise SessionError("binding_changed")
            if sequence != self.snapshot_sequence:
                raise SessionError("snapshot_superseded")
            if (
                self.hub.registry.live(instance).generation != generation
                or result.get("generation") != generation
                or result.get("instanceId") != instance
            ):
                raise SessionError("binding_changed")
            capabilities = result.get("capabilities")
            if not isinstance(capabilities, list):
                raise SessionError("invalid_snapshot")
            changed = self.view is not None and self.view != capabilities
            self.view = capabilities
        if changed:
            try:
                await self.notify()
            except Exception:
                self.notification_failed = True
        return result

    async def list_tools(self):
        static = [
            Tool(
                name="list_instances",
                description="List instances",
                inputSchema={"type": "object", "properties": {}},
            ),
            Tool(
                name="select_instance",
                description="Select instance",
                inputSchema={
                    "type": "object",
                    "properties": {"instance_id": {"type": "string"}},
                    "required": ["instance_id"],
                },
            ),
            Tool(
                name="list_capabilities",
                description="Read live capabilities",
                inputSchema={
                    "type": "object",
                    "properties": {"binding_epoch": {"type": "integer"}},
                    "required": ["binding_epoch"],
                },
            ),
        ]
        async with self.lock:
            if self.closed:
                raise SessionError("session_closed")
            selected = self.instance is not None
            before = (self.instance, self.epoch)
        if not selected:
            return static
        await self.snapshot()
        async with self.lock:
            if (self.instance, self.epoch) != before:
                raise SessionError("binding_changed")
            epoch = self.epoch
            tools = [tool for tool, _ in self._provider_bindings(self.view, epoch)]
            if any(t.name not in self.tool_handlers for t in tools):
                raise SessionError("provider_handler_missing")
            return static + self._meta_tools(epoch) + tools

    def _provider_bindings(self, capabilities, epoch):
        bindings = []
        names = {
            "list_instances",
            "select_instance",
            "list_capabilities",
            "invoke",
            "get_state",
            "read_resource",
            "invoke_command",
            "subscribe_events",
        }
        for capability in capabilities:
            for tool in provider_tools([capability], self.providers, epoch):
                if tool.name in names:
                    raise SessionError("provider_tool_name_conflict")
                names.add(tool.name)
                bindings.append((tool, capability))
        return bindings

    def _meta_tools(self, epoch):
        result = []
        for spec in _STATIC_META_TOOLS:
            if spec.name not in (
                "read_resource",
                "invoke_command",
                "get_state",
                "subscribe_events",
            ):
                continue
            schema = copy.deepcopy(spec.input_schema)
            schema.setdefault("properties", {})["binding_epoch"] = {
                "type": "integer",
                "const": epoch,
            }
            schema.setdefault("required", []).append("binding_epoch")
            result.append(Tool(name=spec.name, description=spec.description, inputSchema=schema))
        return result

    def _meta_selector(self, name, args):
        if self.view is None:
            raise SessionError("capability_snapshot_required")
        path = args["resource_path" if name == "read_resource" else "command_path"]
        method = "GET" if name == "read_resource" else "POST"
        route_key = "resources" if name == "read_resource" else "commands"
        candidates = []
        for cap in self.view:
            if cap.get("id") != args.get("capability_id"):
                continue
            for route in cap.get(route_key, []):
                pattern = route.get("path", [])
                if (
                    route.get("method") == method
                    and len(pattern) == len(path)
                    and all(
                        a == b or re.fullmatch(r"\{[^{}]+\}", a)
                        for a, b in zip(pattern, path, strict=True)
                    )
                ):
                    candidates.append(cap)
                    break
        if "scope" in args:
            candidates = [
                c
                for c in candidates
                if c.get("scope", "app") == args["scope"]
                and (args["scope"] != "page" or c.get("pageId") == args.get("page_id"))
            ]
        if len(candidates) != 1:
            raise SessionError("capability_selector_ambiguous")
        cap = candidates[0]
        scope = cap.get("scope", "app")
        revision = cap.get("scopeRevision")
        if scope == "page" and (
            args.get("scope") != "page"
            or not cap.get("pageId")
            or type(revision) is not int
            or args.get("scope_revision") != revision
        ):
            raise SessionError("page_capability_gone")
        if "scope_revision" in args and args["scope_revision"] != revision:
            raise SessionError("capability_scope_expired")
        selector = {"X-DCP-Capability-Id": cap["id"], "X-DCP-Capability-Scope": scope}
        if scope == "page":
            selector["X-DCP-Page-Id"] = cap["pageId"]
            selector["X-DCP-Scope-Revision"] = str(revision)
        elif revision is not None:
            selector["X-DCP-Scope-Revision"] = str(revision)
        return selector

    async def invoke_meta(self, name, args):
        async with self.lock:
            if self.closed:
                raise SessionError("session_closed")
            if self.instance is None:
                raise SessionError("target_not_selected")
            if type(args.get("binding_epoch")) is not int or args["binding_epoch"] != self.epoch:
                raise SessionError("binding_changed")
            instance, epoch = self.instance, self.epoch
            entry = self.hub.registry.live(instance)
            generation = entry.generation
            if args.get("device_id") != entry.identity[0]:
                raise SessionError("binding_changed")
            selector = (
                self._meta_selector(name, args)
                if name in ("read_resource", "invoke_command")
                else {}
            )
        if name == "subscribe_events":
            events = await self.hub.subscribe_fixed(
                instance, generation, args.get("event_types") or [], session=self
            )
            return {"instance_id": instance, "binding_epoch": epoch, "result": events}
        if name == "get_state":
            method, segments, headers, body = "GET", ["state"], {}, None
        else:
            method = "GET" if name == "read_resource" else "POST"
            segments = list(args["resource_path" if name == "read_resource" else "command_path"])
            headers = selector
            body = args.get("args") if name == "invoke_command" else None
        result = await self._fixed_request(
            instance,
            generation,
            {
                "type": "request",
                "method": method,
                "segments": segments,
                "headers": headers,
                "body": body,
            },
        )
        if result.get("status", 500) >= 400:
            body = result.get("body")
            code = body.get("code", "app_error") if isinstance(body, dict) else "app_error"
            raise SessionError(
                code,
                {
                    "instance_id": instance,
                    "binding_epoch": epoch,
                    "status": result.get("status"),
                    "body": body,
                },
            )
        return {"instance_id": instance, "binding_epoch": epoch, "result": result["body"]}

    async def invoke_provider(self, name, arguments):
        async with self.lock:
            if self.closed:
                raise SessionError("session_closed")
            if (
                type(arguments.get("binding_epoch")) is not int
                or arguments["binding_epoch"] != self.epoch
            ):
                raise SessionError("binding_changed")
            binding = next(
                (
                    (t, c)
                    for t, c in self._provider_bindings(self.view or [], self.epoch)
                    if t.name == name
                ),
                None,
            )
            if binding is None or name not in self.tool_handlers:
                raise SessionError("unknown_tool")
            tool, capability = binding
            expected = tool.inputSchema["properties"].get("capability_revision")
            if expected is not None and arguments.get("capability_revision") != expected.get(
                "const"
            ):
                raise SessionError("page_capability_gone")
            instance, epoch = self.instance, self.epoch
            generation = self.hub.registry.live(instance).generation
            selector = {
                "X-DCP-Capability-Id": capability["id"],
                "X-DCP-Capability-Scope": capability.get("scope", "app"),
            }
            if capability.get("pageId") is not None:
                selector["X-DCP-Page-Id"] = capability["pageId"]
            if capability.get("scopeRevision") is not None:
                selector["X-DCP-Scope-Revision"] = str(capability["scopeRevision"])
        context = BoundBridge(self, instance, epoch, generation, selector)
        result = await self.tool_handlers[name](
            context,
            {
                k: v
                for k, v in arguments.items()
                if k not in ("binding_epoch", "capability_revision")
            },
        )
        return {"instance_id": instance, "binding_epoch": epoch, "result": result}

    async def invoke(self, arguments):
        instance, epoch, generation = await self.check_epoch(arguments["binding_epoch"])
        result = await self._fixed_request(
            instance,
            generation,
            {
                "type": "request",
                "method": arguments["method"],
                "segments": arguments["segments"],
                "headers": arguments["headers"],
                "body": arguments["body"],
            },
        )
        if result.get("status", 500) >= 400:
            body = result.get("body")
            code = body.get("code", "app_error") if isinstance(body, dict) else "app_error"
            raise SessionError(
                code,
                {
                    "instance_id": instance,
                    "binding_epoch": epoch,
                    "status": result.get("status"),
                    "body": body,
                },
            )
        return {"instance_id": instance, "binding_epoch": epoch, "result": result}

    async def check_epoch(self, epoch):
        async with self.lock:
            if self.closed:
                raise SessionError("session_closed")
            if self.instance is None:
                raise SessionError("target_not_selected")
            if type(epoch) is not int or epoch != self.epoch:
                raise SessionError("binding_changed")
            return self.instance, self.epoch, self.hub.registry.live(self.instance).generation

    async def close(self):
        async with self.lock:
            if self.closed:
                return
            self.closed = True
            self.instance = None
            self.view = None
        self.hub.close_session(self)
