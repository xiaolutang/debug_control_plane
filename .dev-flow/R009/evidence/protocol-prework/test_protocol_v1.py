import json
import os
import unittest
from pathlib import Path

from debug_control_plane.hub import protocol as p

INSTANCE_ID = "a" * 32
base = {"hubProtocol": 1, "instanceId": INSTANCE_ID}
identity = {"requestId": "r", "instanceId": INSTANCE_ID, "generation": 1}
subscription = {"subscriptionId": "s", "instanceId": INSTANCE_ID, "generation": 1}
examples = {
    "hello": dict(base, deviceId="d", deviceName="phone", appId="a", appName="app"),
    "welcome": dict(base, generation=1),
    "request": dict(identity, method="POST", segments=["command", "x"], headers={}, body={"a": 1}),
    "response": dict(identity, status=200, body={"ok": True}),
    "snapshot": identity,
    "snapshotResult": dict(identity, registryRevision=0, capabilities=[]),
    "subscribe": dict(subscription, eventTypes=["log"]),
    "subscribed": subscription,
    "event": dict(subscription, payload={"message": "hi"}),
    "unsubscribe": subscription,
    "subscriptionEnd": dict(subscription, reason="closed"),
}


class CodecTests(unittest.TestCase):
    def test_all_roundtrip(self):
        for typ, body in examples.items():
            frame = dict(body, type=typ, hubProtocol=1)
            with self.subTest(typ=typ):
                self.assertEqual(p.decode_frame(p.encode_frame(frame)), frame)

    def test_bad_inputs(self):
        frame = dict(examples["request"], type="request", hubProtocol=1)
        cases = [
            "{",
            '{"type":"hello","type":"hello","hubProtocol":1}',
            "NaN",
            json.dumps(dict(frame, hubProtocol=True)),
            json.dumps(dict(frame, hubProtocol=2)),
            json.dumps(dict(frame, generation=True)),
            json.dumps(dict(frame, instanceId="A" * 32)),
            json.dumps(dict(frame, method="DELETE")),
            json.dumps(dict(frame, extra=1)),
            json.dumps({k: v for k, v in frame.items() if k != "requestId"}),
            json.dumps(dict(frame, body="雪" * (p.MAX_FRAME_BYTES // 3))),
        ]
        for raw in cases:
            with self.subTest(raw=raw[:100]), self.assertRaises(p.FrameError):
                p.decode_frame(raw)

    def test_non_json_and_size_encode(self):
        frame = dict(examples["request"], type="request", hubProtocol=1)
        for value in (float("nan"), object(), "x" * p.MAX_FRAME_BYTES):
            with self.subTest(value=type(value)), self.assertRaises(p.FrameError):
                p.encode_frame(dict(frame, body=value))

    def test_nested_json_integrity(self):
        frame = dict(examples["request"], type="request", hubProtocol=1)
        for value in ({"bad": float("inf")}, {"nested": [{1: "bad"}]}):
            with self.assertRaises(p.FrameError):
                p.encode_frame(dict(frame, body=value))
        with self.assertRaises(p.FrameError):
            p.decode_frame(p.encode_frame(frame).replace('"a":1', '"a":1e999'))

    def test_snapshot_capability_schema_rejects_invalid_declarations(self):
        base_frame = dict(examples["snapshotResult"], type="snapshotResult", hubProtocol=1)
        bad = [
            42,
            {},
            {"id": "x", "resources": [], "commands": "bad"},
            {"id": "x", "resources": [{"method": "GET", "path": "bad"}], "commands": []},
            {"id": "x", "scope": "page", "resources": [], "commands": []},
        ]
        for capability in bad:
            with self.subTest(capability=capability), self.assertRaises(p.FrameError):
                p.decode_frame(json.dumps(dict(base_frame, capabilities=[capability])))

    def test_unpaired_surrogates_rejected_on_decode_and_encode(self):
        frame = dict(examples["event"], type="event", hubProtocol=1)
        for payload in ("\ud800", {"\udfff": "value"}, {"x": ["\ud800"]}):
            with self.subTest(payload=ascii(payload)):
                with self.assertRaises(p.FrameError):
                    p.decode_frame(json.dumps(dict(frame, payload=payload)))
                with self.assertRaises(p.FrameError):
                    p.encode_frame(dict(frame, payload=payload))
        valid = dict(frame, payload="\U0001f642")
        self.assertEqual(p.decode_frame(p.encode_frame(valid)), valid)

    def test_shared_bf001_draft_fixtures(self):
        directory = Path(
            os.environ.get(
                "HUB_FIXTURES_ROOT", Path(__file__).resolve().parents[2] / "fixtures" / "hub-v1"
            )
        )
        names = {
            "event.json",
            "hello.json",
            "invalid.json",
            "request.json",
            "response.json",
            "snapshot.json",
            "welcome.json",
        }
        self.assertEqual({p.name for p in directory.glob("*.json")}, names)
        kinds = set()
        for path in sorted(directory.glob("*.json")):
            for sample in json.loads(path.read_text()):
                if path.name == "invalid.json":
                    with self.subTest(case=sample["case"]), self.assertRaises(p.FrameError):
                        p.decode_frame(json.dumps(sample["frame"]))
                else:
                    kinds.add(sample["type"])
                    with self.subTest(file=path.name, frame=sample["type"]):
                        self.assertEqual(p.decode_frame(p.encode_frame(sample)), sample)
        self.assertEqual(kinds, set(p.FIELDS))

    def test_configurable_utf8_byte_limit(self):
        frame = dict(examples["event"], type="event", hubProtocol=1, payload={"value": "雪"})
        raw = p.encode_frame(frame)
        size = len(raw.encode("utf-8"))
        self.assertEqual(p.decode_frame(raw, max_frame_bytes=size), frame)
        self.assertEqual(p.encode_frame(frame, max_frame_bytes=size), raw)
        with self.assertRaises(p.FrameError):
            p.decode_frame(raw, max_frame_bytes=size - 1)
        with self.assertRaises(p.FrameError):
            p.encode_frame(frame, max_frame_bytes=size - 1)
        for invalid in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                p.decode_frame(raw, max_frame_bytes=invalid)

    def test_protocol_incompatible_is_distinct(self):
        with self.assertRaises(p.FrameError) as err:
            p.decode_frame('{"hubProtocol":2}')
        self.assertEqual(err.exception.code, "protocol_incompatible")


if __name__ == "__main__":
    unittest.main()
