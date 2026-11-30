"""Tests use the actual project CapabilityMirror and ToolSpec, not a replacement."""

import unittest

from debug_control_plane.hub.mirror_adapter import provider_tools
from debug_control_plane.mcp_plane.capability_mirror import ToolSpec


class Provider:
    def __init__(self):
        self.schema = {
            "type": "object",
            "properties": {"speed": {"type": "integer"}},
            "required": ["speed"],
        }
        self.seen = []

    def matches(self, schema, **kwargs):
        self.seen.append(schema)
        return schema.capability_id == "demo"

    def build_tools(self, schema):
        return [ToolSpec("drive_demo", "Drive", self.schema)]


class Tests(unittest.TestCase):
    def test_actual_provider_name_schema_and_scope(self):
        p = Provider()
        cap = {
            "id": "demo",
            "scope": "page",
            "pageId": "p",
            "scopeRevision": 3,
            "resources": [],
            "commands": [],
        }
        tools = provider_tools([cap], [p], 4)
        self.assertEqual(tools[0].name, "drive_demo")
        self.assertEqual(tools[0].inputSchema["properties"]["binding_epoch"]["const"], 4)
        self.assertEqual((p.seen[0].page_id, p.seen[0].scope_revision), ("p", 3))
        self.assertNotIn("binding_epoch", p.schema["properties"])

    def test_unmatched_is_not_invented_and_collision_is_rejected(self):
        p = Provider()
        self.assertEqual(provider_tools([{"id": "other"}], [p], 1), [])
        with self.assertRaises(ValueError):
            provider_tools([{"id": "demo"}, {"id": "demo"}], [p], 1)
