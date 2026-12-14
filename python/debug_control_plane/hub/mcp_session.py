"""BF005 partial experiment: NOT a complete MCP integration or product runtime.

R009-BF008 adds the session-side dynamic tools/list_changed machinery on top
of the BF007 per-instance synchronizer. Each bound session observes its
instance's sync state (event watermark plus the shared pending hint), arms a
fixed 200ms merge window whose single armed item captures (instance,
binding_epoch), and dispatches through notify_tools_changed inside the
session's serial face: a stale item is dropped after a switch, and a send
failure keeps dirty and closes the session (fail-closed) — unlike the R008
best-effort points, which stay None-tolerant and flag-only. Active
tools/list snapshots commit through sync_query_commit with the real epoch
predicate when the hub carries the sync surface; duck-typed stubs without it
keep the R008 self-commit semantics (inert capability probing).
"""

import asyncio
import copy
import json
import re
import time

from mcp.server.lowlevel import Server
from mcp.types import CallToolResult, TextContent, Tool

from debug_control_plane.mcp_plane.capability_mirror import _STATIC_META_TOOLS

from .mirror_adapter import provider_tools
from .protocol import MCP_SERVER_NAME
from .registry import SyncError

# Fixed merge window for dynamic tools/list_changed notifications (design §5):
# the first window opens at the first observed pending event and later events
# merge into it — never pushed out; normal scheduling delivers within 3s.
_TOOLS_CHANGED_MERGE_WINDOW = 0.2
_OBSERVE_INTERVAL = 0.02


class SessionError(Exception):
    def __init__(self, code, detail=None):
        self.code = code
        self.detail = detail
        super().__init__(code)


def _app_status_error(result, instance, epoch):
    # Map an App response with status>=400 to a SessionError that keeps the
    # original binding attribution (code from body.code, else app_error).
    body = result.get("body")
    code = body.get("code", "app_error") if isinstance(body, dict) else "app_error"
    return SessionError(
        code,
        {
            "instance_id": instance,
            "binding_epoch": epoch,
            "status": result.get("status"),
            "body": body,
        },
    )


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
            raise _app_status_error(result, self.instance_id, self.binding_epoch)
        return result


class HubMcpSession:
    def __init__(
        self,
        hub,
        notify,
        *,
        providers=(),
        tool_handlers=None,
        monotonic=time.monotonic,
        sleep=asyncio.sleep,
        observe_interval=_OBSERVE_INTERVAL,
    ):
        self.hub = hub
        self.notify = notify
        self.lock = asyncio.Lock()
        self.providers = list(providers)
        self.tool_handlers = dict(tool_handlers or {})
        self.instance = None
        self.epoch = 0
        self.view = None
        self.closed = False
        self.notification_failed = False
        self.snapshot_sequence = 0
        # R009-BF008 dynamic notification state (injectable timing face; the
        # defaults keep the R008 construction and behavior unchanged).
        self._monotonic = monotonic
        self._sleep = sleep
        self._observe_interval = observe_interval
        self._dirty = False
        self._notify_generation = None
        self._notify_watermark = None
        self._notify_due = None
        self._armed = None
        self._observer_task = None
        self.sdk = Server(MCP_SERVER_NAME)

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

    async def _notify_best_effort(self):
        # None means "no notification channel" (assembler assigns before sdk.run),
        # which is not a failure; committed binding/view state is never rolled back.
        if self.notify is None:
            return
        try:
            await self.notify()
        except Exception:
            self.notification_failed = True

    # R009-BF008 dynamic tools/list_changed machinery. Two deliberately
    # distinct disciplines: the R008 best-effort points above (select and
    # snapshot-content change — None tolerated, failures only flagged) and the
    # fail-closed dynamic path below (a send failure keeps dirty and closes
    # the session; nothing is ever silently dropped).

    def _sync_face(self):
        # Capability probe: duck-typed stub hubs (the R008 test fakes) carry no
        # BF007 sync surface — the dynamic machinery stays inert without one.
        registry = getattr(self.hub, "registry", None)
        return getattr(registry, "sync_state", None)

    def _sync_commit_face(self):
        registry = getattr(self.hub, "registry", None)
        return getattr(registry, "sync_query_commit", None)

    def _disarm(self):
        self._armed = None
        self._notify_due = None

    def _reset_notification_tracking(self):
        # A fresh binding starts level with the instance's current sync state:
        # pre-binding events are not this session's to announce (the select
        # itself sends the R008 best-effort hint). Called only right after
        # self.instance was assigned, under the session lock.
        face = self._sync_face()
        sync = face(self.instance) if face is not None else None
        self._notify_generation = sync.generation if sync is not None else None
        self._notify_watermark = sync.event_watermark if sync is not None else None
        self._dirty = False
        self._disarm()

    def _ensure_observer(self):
        # Strong reference for the whole session lifetime; close() cancels and
        # awaits it deterministically (the BF012 residual bare create_task
        # shape is not repeated here). No channel, already closed, or no sync
        # surface → inert.
        if (
            self.notify is None
            or self._observer_task is not None
            or self.closed
            or self._sync_face() is None
        ):
            return
        self._observer_task = asyncio.create_task(self._observe_loop())

    def _observe_once(self):
        # One synchronous observation pass; returns the delay until the next
        # wanted wake (the observe cadence, or less while a window is armed).
        # The loop's closed gate and this pass's synchronous body bound the
        # state it may see; a detached instance surfaces as sync None here.
        face = self._sync_face()
        sync = face(self.instance) if face is not None else None
        if sync is None:
            return self._observe_interval
        if sync.generation != self._notify_generation:
            # A generation change is itself a dirty trigger; watermarks are
            # never compared across generations (appendix I.2).
            self._notify_generation = sync.generation
            self._notify_watermark = sync.event_watermark
            self._arm()
        elif sync.event_watermark > self._notify_watermark or sync.notification_pending:
            # The shared pending flag is only a hint; this session's own
            # watermark comparison is the correctness mechanism, so consuming
            # the flag elsewhere can never make this session miss an event.
            self._notify_watermark = sync.event_watermark
            self._arm()
        # An armed window is exactly "_notify_due is not None" (set by _arm,
        # cleared by _disarm, always alongside the dirty flag).
        if self._notify_due is not None:
            remaining = self._notify_due - self._monotonic()
            if remaining <= 0:
                return 0.0
            return min(self._observe_interval, remaining)
        return self._observe_interval

    def _arm(self):
        # At most one armed item per session (bounded queue): the window opens
        # at the first observed pending event and later events merge into it.
        self._dirty = True
        if self._notify_due is None:
            self._notify_due = self._monotonic() + _TOOLS_CHANGED_MERGE_WINDOW
            self._armed = (self.instance, self.epoch)

    async def _observe_loop(self):
        while not self.closed:
            try:
                delay = self._observe_once()
            except Exception:
                delay = self._observe_interval
            if delay <= 0:
                await self._dispatch_due()
                continue
            await self._sleep(delay)

    async def _dispatch_due(self):
        armed = self._armed
        if armed is not None:
            await self.notify_tools_changed(armed[0], armed[1])

    async def notify_tools_changed(self, instance_id: str, binding_epoch: int):
        """Send one merged tools/list_changed notification for an armed item.

        The armed item captured (instance_id, binding_epoch) when its window
        opened; this entry rechecks both inside the session's serial face and
        holds that face across the send, so a concurrent select_instance can
        never slip between the check and the send (design §5). A mismatched or
        stale item is dropped (never sent after the switch completed); a send
        failure keeps dirty and closes the session — fail-closed, unlike the
        R008 best-effort points.
        """
        if self.notify is None:
            # No channel is not a failure: the client degrades to active
            # tools/list queries and the session stays open (R008 semantics).
            self._disarm()
            return
        failed = False
        async with self.lock:
            if (
                self.closed
                or self.instance != instance_id
                or type(binding_epoch) is not int
                or binding_epoch != self.epoch
            ):
                self._disarm()
                return
            try:
                await self.notify()
            except Exception:
                self._dirty = True  # the loss is never silent
                failed = True
            else:
                face = self._sync_face()
                sync = face(instance_id) if face is not None else None
                if sync is not None:
                    # The just-sent no-payload hint covers everything observed
                    # up to now; the shared pending flag is consumed here —
                    # the single clearing point, owned by the notification queue.
                    self._notify_generation = sync.generation
                    self._notify_watermark = sync.event_watermark
                    sync.clear_notification()
                self._dirty = False
                self._disarm()
        if failed:
            await self.close()

    async def select_instance(self, instance):
        async with self.lock:
            if self.closed:
                raise SessionError("session_closed")
            self.hub.registry.live(instance)
            self.instance = instance
            self.epoch += 1
            self.view = None
            self._reset_notification_tracking()
            self._ensure_observer()
            epoch = self.epoch
        await self._notify_best_effort()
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
            entry = self.hub.registry.live(instance)
            generation = entry.generation
            connection = getattr(entry, "connection", None)
            self.snapshot_sequence += 1
            sequence = self.snapshot_sequence
        result = await self._fixed_request(instance, generation, {"type": "snapshot"})
        capabilities = result.get("capabilities")
        # Every commit form requires a capability list — a hub without the
        # BF007 sync face (duck-typed stub) falls through to the R008
        # self-commit two-phase check below; the synchronizer's commit face
        # additionally requires the integer registryRevision.
        if not isinstance(capabilities, list):
            raise SessionError("invalid_snapshot")
        commit = self._sync_commit_face()
        if commit is not None:
            # Active-query commit through the synchronizer barrier with the
            # real epoch predicate (appendix H.2 four-fold recheck rides on
            # the predicate plus the barrier's generation+connection recheck);
            # the same commit face the BF012 background refresh uses.
            revision = result.get("registryRevision")
            if type(revision) is not int:
                raise SessionError("invalid_snapshot")

            def epoch_check():
                return not self.closed and self.instance == instance and self.epoch == epoch

            try:
                commit(
                    instance,
                    generation,
                    connection,
                    revision,
                    capabilities,
                    epoch_check=epoch_check,
                )
            except SyncError as exc:
                if exc.code in ("stale_generation", "binding_changed"):
                    raise SessionError("binding_changed") from None
                # inconsistent_snapshot passes through as its own additive
                # session code: the fetched snapshot was behind the observed
                # invalidations and must not masquerade as a live result.
                raise SessionError(exc.code) from None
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
            changed = self.view is not None and self.view != capabilities
            self.view = capabilities
        if changed:
            await self._notify_best_effort()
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
        requested_scope = args.get("scope")
        page_id = args.get("page_id")
        if "page_id" in args and (
            requested_scope != "page" or not isinstance(page_id, str) or not page_id
        ):
            raise SessionError("selector_conflict")
        if requested_scope is not None:
            candidates = [
                c
                for c in candidates
                if c.get("scope", "app") == requested_scope
                and (requested_scope != "page" or c.get("pageId") == page_id)
            ]
        if len(candidates) != 1:
            raise SessionError("capability_selector_ambiguous")
        cap = candidates[0]
        scope = cap.get("scope", "app")
        revision = cap.get("scopeRevision")
        if scope == "page" and (
            requested_scope != "page"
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
            raise _app_status_error(result, instance, epoch)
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
            raise _app_status_error(result, instance, epoch)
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
        task = None
        async with self.lock:
            if self.closed:
                return
            self.closed = True
            self.instance = None
            self.view = None
            self._disarm()
            task = self._observer_task
            self._observer_task = None
        self.hub.close_session(self)
        if task is not None and task is not asyncio.current_task():
            # Deterministic bounded teardown: cancel, then await the
            # cancellation (the observer loop exits on closed and every wait
            # it holds is cancellable). The loop itself closes the session on
            # a failed send, so it must not cancel or await itself here.
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
