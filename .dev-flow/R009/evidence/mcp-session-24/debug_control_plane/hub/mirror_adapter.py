"""Partial integration experiment using existing CapabilityMirror DTOs/providers.

No legacy HTTP bridge, handler translation, executor or session wiring here.
"""

import copy

from mcp.types import Tool

from debug_control_plane.mcp_plane.capability_mirror import CapabilityMirror


def provider_tools(capabilities, providers, epoch):
    if type(epoch) is not int or epoch < 1:
        raise ValueError("invalid epoch")
    mirror = CapabilityMirror(client=None, providers=providers)
    result = []
    seen = set()
    for capability in capabilities:
        parsed = CapabilityMirror._parse_one(capability)
        if not parsed.capability_id:
            raise ValueError("invalid capability id")
        for spec in mirror._build_sugar(parsed):
            if spec.name in seen:
                raise ValueError("ambiguous provider tool")
            seen.add(spec.name)
            schema = copy.deepcopy(spec.input_schema)
            if schema.get("type") != "object":
                raise ValueError("unsupported schema")
            properties = schema.setdefault("properties", {})
            if "binding_epoch" in properties:
                raise ValueError("provider schema conflicts with epoch")
            properties["binding_epoch"] = {"type": "integer", "const": epoch}
            required = schema.setdefault("required", [])
            if "binding_epoch" in required:
                raise ValueError("provider schema conflicts with epoch")
            required.append("binding_epoch")
            if parsed.scope == "page":
                if (
                    parsed.scope_revision is None
                    or "capability_revision" in properties
                    or "capability_revision" in required
                ):
                    raise ValueError("page revision unavailable or reserved")
                properties["capability_revision"] = {
                    "type": "integer",
                    "const": parsed.scope_revision,
                }
                required.append("capability_revision")
            result.append(Tool(name=spec.name, description=spec.description, inputSchema=schema))
    return result
