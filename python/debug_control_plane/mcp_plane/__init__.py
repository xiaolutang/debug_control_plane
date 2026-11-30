"""MCP hub assembly, semantic tooling and explicit legacy HTTP client."""
from .bridge_client import (
    BridgeClient,
    BridgeError,
    DeviceHttpError,
    DeviceStale,
)
from .capability_mirror import (
    CapabilityMirror,
    CapabilitySchema,
    CommandDecl,
    ResourceDecl,
    ToolSpec,
)
from .semantic_provider import SemanticProvider
from .server import McpServer, create_hub, create_hub_session

__all__ = [
    # bridge_client
    "BridgeClient",
    "BridgeError",
    "DeviceHttpError",
    "DeviceStale",
    # capability_mirror
    "CapabilityMirror",
    "CapabilitySchema",
    "CommandDecl",
    "ResourceDecl",
    "ToolSpec",
    # semantic_provider (BF002)
    "SemanticProvider",
    # server
    "McpServer",
    "create_hub",
    "create_hub_session",
]
