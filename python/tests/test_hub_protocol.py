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


def _fixtures_dir():
    return Path(
        os.environ.get(
            "HUB_FIXTURES_ROOT", Path(__file__).resolve().parents[2] / "fixtures" / "hub-v1"
        )
    )


class CodecTests(unittest.TestCase):
    def test_all_roundtrip(self):
        for typ, body in examples.items():
            frame = dict(body, type=typ, hubProtocol=1)
            with self.subTest(typ=typ):
                self.assertEqual(p.decode_frame(p.encode_frame(frame)), frame)

    def test_bad_inputs(self):
        frame = dict(examples["request"], type="request", hubProtocol=1)
        welcome = dict(examples["welcome"], type="welcome", hubProtocol=1)
        cases = [
            "{",
            '{"type":"hello","type":"hello","hubProtocol":1}',
            "NaN",
            "[]",
            "null",
            json.dumps(dict(frame, hubProtocol=True)),
            json.dumps(dict(frame, hubProtocol=2)),
            json.dumps(dict(frame, generation=True)),
            json.dumps(dict(frame, generation="1")),
            json.dumps(dict(frame, instanceId="A" * 32)),
            json.dumps(dict(frame, instanceId="a" * 31)),
            json.dumps(dict(frame, method="DELETE")),
            json.dumps(dict(frame, headers={"x": 1})),
            json.dumps(dict(frame, extra=1)),
            json.dumps(dict(frame, type="unknown")),
            json.dumps({k: v for k, v in frame.items() if k != "requestId"}),
            json.dumps({k: v for k, v in welcome.items() if k != "instanceId"}),
            json.dumps(dict(frame, body="雪" * (p.MAX_FRAME_BYTES // 3))),
        ]
        for raw in cases:
            with self.subTest(raw=raw[:100]), self.assertRaises(p.FrameError):
                p.decode_frame(raw)

    def test_non_string_raw_rejected(self):
        for raw in (None, b'{"type":"hello","hubProtocol":1}', 42):
            with self.subTest(raw=type(raw)), self.assertRaises(p.FrameError) as err:
                p.decode_frame(raw)
            self.assertEqual(err.exception.code, "invalid_frame")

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

    def test_deep_nesting_converges_to_invalid_frame(self):
        frame = dict(examples["event"], type="event", hubProtocol=1)
        nested = []
        for _ in range(5000):
            nested = [nested]
        with self.subTest(side="encode"), self.assertRaises(p.FrameError):
            p.encode_frame(dict(frame, payload=nested))
        head = p.encode_frame(dict(frame, payload=[]))[:-2]  # 去掉 "payload":[] 的 "]}"
        raw = head + "[" * 5000 + "]" * 5000 + "}"
        with self.subTest(side="decode"), self.assertRaises(p.FrameError):
            p.decode_frame(raw)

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

    def test_shared_bf001_fixtures(self):
        directory = _fixtures_dir()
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

    def test_fixture_invalid_case_error_codes(self):
        cases = {
            item["case"]: item["frame"]
            for item in json.loads((_fixtures_dir() / "invalid.json").read_text())
        }
        self.assertLessEqual(
            {"unsupported_version", "missing_instance", "unknown_outer_field"}, cases.keys()
        )
        for case, frame in cases.items():
            code = "protocol_incompatible" if case == "unsupported_version" else "invalid_frame"
            with self.subTest(case=case), self.assertRaises(p.FrameError) as err:
                p.decode_frame(json.dumps(frame))
            self.assertEqual(err.exception.code, code)

    def test_configurable_utf8_byte_limit(self):
        self.assertEqual(p.MAX_FRAME_BYTES, 1024 * 1024)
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
            with self.subTest(limit=invalid):
                # 配置错误是 ValueError，但不是帧错误（FrameError 是 ValueError 子类）。
                with self.assertRaises(ValueError) as err:
                    p.decode_frame(raw, max_frame_bytes=invalid)
                self.assertNotIsInstance(err.exception, p.FrameError)
                with self.assertRaises(ValueError) as err:
                    p.encode_frame(frame, max_frame_bytes=invalid)
                self.assertNotIsInstance(err.exception, p.FrameError)

    def test_protocol_incompatible_is_distinct(self):
        hello = dict(examples["hello"], type="hello", hubProtocol=1)
        for raw in ('{"hubProtocol":2}', json.dumps(dict(hello, hubProtocol=2))):
            with self.subTest(raw=raw[:40]), self.assertRaises(p.FrameError) as err:
                p.decode_frame(raw)
            self.assertEqual(err.exception.code, "protocol_incompatible")
        for frame in (
            dict(hello, hubProtocol=True),
            dict(hello, type="unknown"),
            dict(hello, extra=True),
        ):
            with self.subTest(frame=frame), self.assertRaises(p.FrameError) as err:
                p.decode_frame(json.dumps(frame))
            self.assertEqual(err.exception.code, "invalid_frame")


if __name__ == "__main__":
    unittest.main()
