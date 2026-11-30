"""Experimental hub v1/v2 codec for isolated R009 prework. Limit is UTF-8 bytes; default 1 MiB.

Transport must enforce the same configured limit while receiving, before full
frames are buffered. Codec checks again on decode and after serialization.
"""

import json
import math
import re

MAX_FRAME_BYTES = 1024 * 1024
MAX_SAFE_INTEGER = 9007199254740991
DEFAULT_ACCEPTED_VERSIONS = (1,)
INSTANCE = re.compile(r"^[0-9a-f]{32}$")
FIELDS = {
    "hello": ("deviceId", "deviceName", "appId", "appName", "instanceId"),
    "welcome": ("instanceId", "generation"),
    "request": ("requestId", "instanceId", "generation", "method", "segments", "headers", "body"),
    "response": ("requestId", "instanceId", "generation", "status", "body"),
    "snapshot": ("requestId", "instanceId", "generation"),
    "snapshotResult": ("requestId", "instanceId", "generation", "registryRevision", "capabilities"),
    "subscribe": ("subscriptionId", "instanceId", "generation", "eventTypes"),
    "subscribed": ("subscriptionId", "instanceId", "generation"),
    "event": ("subscriptionId", "instanceId", "generation", "payload"),
    "unsubscribe": ("subscriptionId", "instanceId", "generation"),
    "subscriptionEnd": ("subscriptionId", "instanceId", "generation", "reason"),
}


FIELDS_V2 = {**FIELDS, "capabilitiesChanged": ("instanceId", "generation", "registryRevision")}


class FrameError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise FrameError("invalid_frame")
        out[key] = value
    return out


def _json_value(value):
    if type(value) is str:
        if any(0xD800 <= ord(c) <= 0xDFFF for c in value):
            raise FrameError("invalid_frame")
        return
    if value is None or type(value) in (bool, int):
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise FrameError("invalid_frame")
        return
    if type(value) is list:
        for item in value:
            _json_value(item)
        return
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise FrameError("invalid_frame")
            _json_value(key)
            _json_value(item)
        return
    raise FrameError("invalid_frame")


def _validate_capability(capability):
    if type(capability) is not dict or type(capability.get("id")) is not str or not capability["id"]:
        raise FrameError("invalid_frame")
    scope = capability.get("scope", "app")
    if scope not in ("app", "page"):
        raise FrameError("invalid_frame")
    if scope == "page" and (type(capability.get("pageId")) is not str or not capability["pageId"]):
        raise FrameError("invalid_frame")
    for key in ("pageId", "pageName", "description"):
        if key in capability and type(capability[key]) is not str:
            raise FrameError("invalid_frame")
    if "scopeRevision" in capability and (type(capability["scopeRevision"]) is not int or capability["scopeRevision"] < 0):
        raise FrameError("invalid_frame")
    for key in ("resources", "commands"):
        routes = capability.get(key)
        if type(routes) is not list:
            raise FrameError("invalid_frame")
        for route in routes:
            if (type(route) is not dict or type(route.get("method")) is not str
                or type(route.get("path")) is not list
                or any(type(segment) is not str for segment in route["path"])
                or ("description" in route and type(route["description"]) is not str)):
                raise FrameError("invalid_frame")


def _validate(frame, accepted_versions):
    try:
        _json_value(frame)
    except RecursionError as exc:
        raise FrameError("invalid_frame") from exc
    if type(frame) is not dict:
        raise FrameError("invalid_frame")
    if type(frame.get("hubProtocol")) is not int:
        raise FrameError("invalid_frame")
    if frame["hubProtocol"] not in accepted_versions:
        raise FrameError("protocol_incompatible")
    kind = frame.get("type")
    fields = FIELDS_V2 if frame["hubProtocol"] == 2 else FIELDS
    if type(kind) is not str or kind not in fields:
        raise FrameError("invalid_frame")
    if set(frame) != {"type", "hubProtocol", *fields[kind]}:
        raise FrameError("invalid_frame")
    for key in (
        "deviceId",
        "deviceName",
        "appId",
        "appName",
        "requestId",
        "subscriptionId",
        "reason",
    ):
        if key in frame and (type(frame[key]) is not str or not frame[key]):
            raise FrameError("invalid_frame")
    if "instanceId" in frame and (
        type(frame["instanceId"]) is not str or not INSTANCE.fullmatch(frame["instanceId"])
    ):
        raise FrameError("invalid_frame")
    for key in ("generation", "registryRevision"):
        if key in frame and (
            type(frame[key]) is not int or frame[key] < (1 if key == "generation" else 0)
            or (key == "registryRevision" and frame["hubProtocol"] == 2 and frame[key] > MAX_SAFE_INTEGER)
        ):
            raise FrameError("invalid_frame")
    if "status" in frame and type(frame["status"]) is not int:
        raise FrameError("invalid_frame")
    if "method" in frame and frame["method"] not in ("GET", "POST"):
        raise FrameError("invalid_frame")
    for key in ("segments", "eventTypes"):
        if key in frame and (
            type(frame[key]) is not list or any(type(v) is not str for v in frame[key])
        ):
            raise FrameError("invalid_frame")
    if "headers" in frame and (
        type(frame["headers"]) is not dict
        or any(type(k) is not str or type(v) is not str for k, v in frame["headers"].items())
    ):
        raise FrameError("invalid_frame")
    if "capabilities" in frame:
        if type(frame["capabilities"]) is not list:
            raise FrameError("invalid_frame")
        for capability in frame["capabilities"]:
            _validate_capability(capability)
    return frame


def _limit(value):
    if type(value) is not int or value <= 0:
        raise ValueError("max_frame_bytes must be a positive integer")
    return value


def _versions(accepted_versions):
    if (type(accepted_versions) is not tuple or not accepted_versions
        or any(type(version) is not int or version not in (1, 2) for version in accepted_versions)
        or len(set(accepted_versions)) != len(accepted_versions)):
        raise ValueError("accepted_versions must be a nonempty tuple of unique supported versions")
    return accepted_versions


def decode_frame(raw, *, max_frame_bytes=MAX_FRAME_BYTES, accepted_versions=DEFAULT_ACCEPTED_VERSIONS):
    _versions(accepted_versions)
    _limit(max_frame_bytes)
    if type(raw) is not str:
        raise FrameError("invalid_frame")
    try:
        if len(raw.encode("utf-8")) > max_frame_bytes:
            raise FrameError("invalid_frame")
        frame = json.loads(
            raw,
            object_pairs_hook=_pairs,
            parse_constant=lambda _: (_ for _ in ()).throw(FrameError("invalid_frame")),
        )
        return _validate(frame, accepted_versions)
    except (ValueError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, FrameError):
            raise
        raise FrameError("invalid_frame") from exc


def encode_frame(frame, *, max_frame_bytes=MAX_FRAME_BYTES, accepted_versions=DEFAULT_ACCEPTED_VERSIONS):
    _versions(accepted_versions)
    _limit(max_frame_bytes)
    _validate(frame, accepted_versions)
    try:
        raw = json.dumps(frame, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        return raw if len(raw.encode("utf-8")) <= max_frame_bytes else _too_large()
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        if isinstance(exc, FrameError):
            raise
        raise FrameError("invalid_frame") from exc


def _too_large():
    raise FrameError("invalid_frame")
