import json
import os
import threading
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

# R009-BF013：终态版本入口（默认 v2-only / 显式 v1 {1} / 显式双版本 {1,2}）。
# 默认路径的 v1 已原子移除；v1 编解码仅存于显式 (1,) 入口（fixtures/hub-v1
# 真相源消费与受控版本注入测试面，appendix H 仍是有效契约面）。
V1_ONLY = frozenset({1})
V2_ONLY = frozenset({2})
DUAL = frozenset({1, 2})
MAX_SAFE_INTEGER = 9007199254740991
capabilities_changed = {"instanceId": INSTANCE_ID, "generation": 1, "registryRevision": 0}
examples_v2 = {**examples, "capabilitiesChanged": capabilities_changed}


def _fixtures_dir():
    return Path(
        os.environ.get(
            "HUB_FIXTURES_ROOT", Path(__file__).resolve().parents[2] / "fixtures" / "hub-v1"
        )
    )


def _v2_fixtures_dir():
    # 独立环境变量（合同已确认风险点 2）：与 v1 的 HUB_FIXTURES_ROOT 双语义解耦。
    return Path(
        os.environ.get(
            "HUB_V2_FIXTURES_ROOT", Path(__file__).resolve().parents[2] / "fixtures" / "hub-v2"
        )
    )


def _changed(**overrides):
    frame = {"type": "capabilitiesChanged", "hubProtocol": 2, **capabilities_changed}
    frame.update(overrides)
    return frame


class CodecTests(unittest.TestCase):
    def test_all_roundtrip(self):
        # v1 examples keep byte-exact roundtripping through the explicit (1,)
        # entry (appendix H truth source); v2 examples ride the DEFAULT entry
        # (R009-BF013 flip: default path is v2-only).
        for typ, body in examples.items():
            frame = dict(body, type=typ, hubProtocol=1)
            with self.subTest(typ=typ, entry="explicit_v1"):
                raw = p.encode_frame(frame, protocol_versions=V1_ONLY)
                self.assertEqual(p.decode_frame(raw, protocol_versions=V1_ONLY), frame)
        for typ, body in examples_v2.items():
            frame = dict(body, type=typ, hubProtocol=2)
            with self.subTest(typ=typ, entry="default"):
                self.assertEqual(p.decode_frame(p.encode_frame(frame)), frame)

    def test_bad_inputs(self):
        frame = dict(examples["request"], type="request", hubProtocol=2)
        welcome = dict(examples["welcome"], type="welcome", hubProtocol=2)
        cases = [
            "{",
            '{"type":"hello","type":"hello","hubProtocol":2}',
            "NaN",
            "[]",
            "null",
            json.dumps(dict(frame, hubProtocol=True)),
            json.dumps(dict(frame, hubProtocol=1)),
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
        for raw in (None, b'{"type":"hello","hubProtocol":2}', 42):
            with self.subTest(raw=type(raw)), self.assertRaises(p.FrameError) as err:
                p.decode_frame(raw)
            self.assertEqual(err.exception.code, "invalid_frame")

    def test_non_json_and_size_encode(self):
        frame = dict(examples["request"], type="request", hubProtocol=2)
        for value in (float("nan"), object(), "x" * p.MAX_FRAME_BYTES):
            with self.subTest(value=type(value)), self.assertRaises(p.FrameError):
                p.encode_frame(dict(frame, body=value))

    def test_nested_json_integrity(self):
        frame = dict(examples["request"], type="request", hubProtocol=2)
        for value in ({"bad": float("inf")}, {"nested": [{1: "bad"}]}):
            with self.assertRaises(p.FrameError):
                p.encode_frame(dict(frame, body=value))
        with self.assertRaises(p.FrameError):
            p.decode_frame(p.encode_frame(frame).replace('"a":1', '"a":1e999'))

    def test_deep_nesting_converges_to_invalid_frame(self):
        frame = dict(examples["event"], type="event", hubProtocol=2)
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
        base_frame = dict(examples["snapshotResult"], type="snapshotResult", hubProtocol=2)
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
        frame = dict(examples["event"], type="event", hubProtocol=2)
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
                        p.decode_frame(json.dumps(sample["frame"]), protocol_versions=V1_ONLY)
                else:
                    kinds.add(sample["type"])
                    with self.subTest(file=path.name, frame=sample["type"]):
                        raw = p.encode_frame(sample, protocol_versions=V1_ONLY)
                        self.assertEqual(
                            p.decode_frame(raw, protocol_versions=V1_ONLY), sample
                        )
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
                p.decode_frame(json.dumps(frame), protocol_versions=V1_ONLY)
            self.assertEqual(err.exception.code, code)

    def test_configurable_utf8_byte_limit(self):
        self.assertEqual(p.MAX_FRAME_BYTES, 1024 * 1024)
        frame = dict(examples["event"], type="event", hubProtocol=2, payload={"value": "雪"})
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
        hello = dict(examples["hello"], type="hello", hubProtocol=2)
        # BF013 flip: the DEFAULT entry is v2-only — a well-formed v1 frame is
        # the out-of-set rejection; v2 decodes through the default entry.
        for raw in ('{"hubProtocol":1}', json.dumps(dict(hello, hubProtocol=1))):
            with self.subTest(raw=raw[:40]), self.assertRaises(p.FrameError) as err:
                p.decode_frame(raw)
            self.assertEqual(err.exception.code, "protocol_incompatible")
        self.assertEqual(p.decode_frame(json.dumps(hello)), hello)
        for frame in (
            dict(hello, hubProtocol=True),
            dict(hello, type="unknown"),
            dict(hello, extra=True),
        ):
            with self.subTest(frame=frame), self.assertRaises(p.FrameError) as err:
                p.decode_frame(json.dumps(frame))
            self.assertEqual(err.exception.code, "invalid_frame")


class V2CodecTests(unittest.TestCase):
    """R009-BF002 入口族 + R009-BF013 终态：默认入口 = v2-only（v1 仅显式 (1,) 入口）。"""

    def test_v2_frame_set_roundtrip(self):
        for typ, body in examples_v2.items():
            frame = dict(body, type=typ, hubProtocol=2)
            with self.subTest(typ=typ):
                raw = p.encode_frame(frame, protocol_versions=V2_ONLY)
                self.assertEqual(p.decode_frame(raw, protocol_versions=V2_ONLY), frame)
                self.assertEqual(p.decode_frame(raw, protocol_versions=DUAL), frame)
                # BF013 flip: the default entry IS the v2-only entry now.
                self.assertEqual(p.decode_frame(raw), frame)
                self.assertEqual(p.encode_frame(frame), raw)

    def test_v2_registry_revision_bounds_apply_to_all_v2_frames(self):
        # 评估方 Q4 裁定：安全整数上界适用于一切含 registryRevision 的 v2 帧（含 snapshotResult）。
        v2_snapshot = dict(
            examples["snapshotResult"],
            type="snapshotResult",
            hubProtocol=2,
            registryRevision=MAX_SAFE_INTEGER,
        )
        raw = p.encode_frame(v2_snapshot, protocol_versions=V2_ONLY)
        self.assertEqual(p.decode_frame(raw, protocol_versions=V2_ONLY), v2_snapshot)
        for name, frame in (
            ("snapshotResult", dict(v2_snapshot, registryRevision=MAX_SAFE_INTEGER + 1)),
            ("capabilitiesChanged", _changed(registryRevision=MAX_SAFE_INTEGER + 1)),
        ):
            with self.subTest(frame=name), self.assertRaises(p.FrameError) as err:
                p.decode_frame(json.dumps(frame), protocol_versions=V2_ONLY)
            self.assertEqual(err.exception.code, "invalid_frame")
        # v1 模式保持 ≥ 0 无上界不变（零回归，评估方 Q4；显式 (1,) 入口）。
        v1_snapshot = dict(v2_snapshot, hubProtocol=1)
        v1_raw = p.encode_frame(v1_snapshot, protocol_versions=V1_ONLY)
        self.assertEqual(p.decode_frame(v1_raw, protocol_versions=V1_ONLY), v1_snapshot)

    def test_hub_v2_fixtures(self):
        """场景 1：正反例 fixtures 真跑（目录集合恰三文件防漂移，禁止 mock 代替）。"""
        directory = _v2_fixtures_dir()
        self.assertEqual(
            {path.name for path in directory.glob("*.json")},
            {"hello.json", "capabilities-changed.json", "invalid.json"},
        )
        revisions = set()
        for name in ("hello.json", "capabilities-changed.json"):
            for sample in json.loads((directory / name).read_text()):
                with self.subTest(file=name, frame=sample.get("type")):
                    raw = p.encode_frame(sample, protocol_versions=V2_ONLY)
                    self.assertEqual(p.decode_frame(raw, protocol_versions=V2_ONLY), sample)
                    if sample["type"] == "capabilitiesChanged":
                        revisions.add(sample["registryRevision"])
        self.assertLessEqual({0, MAX_SAFE_INTEGER}, revisions)  # 附录 I.4 上下界正例

        cases = {
            item["case"]: item["frame"]
            for item in json.loads((directory / "invalid.json").read_text())
        }
        self.assertEqual(len(cases), 10)
        for case, frame in cases.items():
            code = "protocol_incompatible" if case == "unsupported_version" else "invalid_frame"
            with self.subTest(case=case), self.assertRaises(p.FrameError) as err:
                p.decode_frame(json.dumps(frame), protocol_versions=V2_ONLY)
            self.assertEqual(err.exception.code, code)

    def test_v2_negative_matrix(self):
        """场景 2：错误代次、非法值、未知帧与字段集合负例（decode + encode 双侧）。"""
        missing = [
            (f"missing_{field}", {k: v for k, v in _changed().items() if k != field})
            for field in ("type", "hubProtocol", "instanceId", "generation", "registryRevision")
        ]
        bad = [
            ("zero_generation", _changed(generation=0)),
            ("negative_generation", _changed(generation=-1)),
            ("string_generation", _changed(generation="1")),
            ("bool_generation", _changed(generation=True)),
            ("uppercase_instance_id", _changed(instanceId="A" * 32)),
            ("short_instance_id", _changed(instanceId="a" * 31)),
            ("negative_registry_revision", _changed(registryRevision=-1)),
            ("fractional_registry_revision", _changed(registryRevision=1.5)),
            ("revision_above_safe_integer", _changed(registryRevision=MAX_SAFE_INTEGER + 1)),
            ("string_registry_revision", _changed(registryRevision="3")),
            ("bool_registry_revision", _changed(registryRevision=True)),
            ("unknown_type", dict(_changed(), type="unknown")),
            ("unknown_outer_field", dict(_changed(), extra=True)),
        ]
        for name, frame in missing + bad:
            with self.subTest(case=name):
                with self.assertRaises(p.FrameError) as err:
                    p.decode_frame(json.dumps(frame), protocol_versions=V2_ONLY)
                self.assertEqual(err.exception.code, "invalid_frame")
                with self.assertRaises(p.FrameError) as err:
                    p.encode_frame(frame, protocol_versions=V2_ONLY)
                self.assertEqual(err.exception.code, "invalid_frame")

    def test_v2_json_layer_strictness(self):
        """场景 2：v2 入口 JSON 层严格性抽查（重复键、NaN、孤立代理项）沿用拒绝。"""
        duplicate_key = (
            '{"type":"capabilitiesChanged","hubProtocol":2,'
            f'"instanceId":"{INSTANCE_ID}","generation":1,'
            '"registryRevision":0,"registryRevision":0}'
        )
        v2_hello = dict(examples["hello"], type="hello", hubProtocol=2)
        for raw in (duplicate_key, "NaN", json.dumps(dict(v2_hello, deviceId="\ud800"))):
            with self.subTest(raw=raw[:60]):
                with self.assertRaises(p.FrameError) as err:
                    p.decode_frame(raw, protocol_versions=V2_ONLY)
                self.assertEqual(err.exception.code, "invalid_frame")
        with self.assertRaises(p.FrameError):
            p.encode_frame(dict(v2_hello, deviceId="\ud800"), protocol_versions=V2_ONLY)

    def test_version_matrix_and_two_codes_distinct(self):
        """场景 3：版本错误矩阵与 protocol_incompatible/invalid_frame 可区分性（BF013 终态腿）。"""
        v1_hello = dict(examples["hello"], type="hello", hubProtocol=1)
        v2_hello = dict(examples["hello"], type="hello", hubProtocol=2)
        v3_hello = dict(examples["hello"], type="hello", hubProtocol=3)
        # BF013 翻转后默认入口 = v2-only：字段齐全的合法 v1 帧 → protocol_incompatible。
        with self.subTest(case="default_rejects_v1"), self.assertRaises(p.FrameError) as err:
            p.decode_frame(json.dumps(v1_hello))
        self.assertEqual(err.exception.code, "protocol_incompatible")
        # 默认入口接受 v2（正例锚定）。
        self.assertEqual(p.decode_frame(json.dumps(v2_hello)), v2_hello)
        # 显式 v2-only 入口与默认入口行为一致（翻转的形式锚）。
        with self.subTest(case="v2_only_rejects_v1"), self.assertRaises(p.FrameError) as err:
            p.decode_frame(json.dumps(v1_hello), protocol_versions=V2_ONLY)
        self.assertEqual(err.exception.code, "protocol_incompatible")
        # v1 仅经显式 (1,) 入口为正例（appendix H 真相源消费面）。
        self.assertEqual(p.decode_frame(json.dumps(v1_hello), protocol_versions=V1_ONLY), v1_hello)
        # 双版本显式入口同时接受 v1 与 v2（受控注入测试面）。
        self.assertEqual(p.decode_frame(json.dumps(v1_hello), protocol_versions=DUAL), v1_hello)
        self.assertEqual(p.decode_frame(json.dumps(v2_hello), protocol_versions=DUAL), v2_hello)
        # 未支持整数版本（如 3）在默认/v2-only/双版本入口均 → protocol_incompatible。
        for versions in (None, V2_ONLY, DUAL):
            kwargs = {} if versions is None else {"protocol_versions": versions}
            with self.subTest(entry=versions), self.assertRaises(p.FrameError) as err:
                p.decode_frame(json.dumps(v3_hello), **kwargs)
            self.assertEqual(err.exception.code, "protocol_incompatible")
        # hubProtocol 非 int（bool/字符串/浮点）→ invalid_frame（与 protocol_incompatible 可区分）。
        for bad_version in (True, "2", 2.0):
            with self.subTest(hubProtocol=bad_version), self.assertRaises(p.FrameError) as err:
                p.decode_frame(json.dumps(dict(v2_hello, hubProtocol=bad_version)))
            self.assertEqual(err.exception.code, "invalid_frame")

    def test_encode_version_gates_mirror_decode(self):
        v1_welcome = dict(examples["welcome"], type="welcome", hubProtocol=1)
        # BF013 翻转后的镜像腿：默认入口（v2-only）拒 v1 帧，显式 (1,) 入口拒 v2 帧。
        for frame, versions in ((v1_welcome, None), (_changed(), V1_ONLY)):
            kwargs = {} if versions is None else {"protocol_versions": versions}
            with self.subTest(hubProtocol=frame["hubProtocol"], entry=versions):
                with self.assertRaises(p.FrameError) as err:
                    p.encode_frame(frame, **kwargs)
                self.assertEqual(err.exception.code, "protocol_incompatible")
        # 默认入口对 v2 帧为正例（encode 镜像 decode 的翻转锚）。
        self.assertEqual(p.decode_frame(p.encode_frame(_changed())), _changed())
        for frame in (_changed(), v1_welcome):
            raw = p.encode_frame(frame, protocol_versions=DUAL)
            self.assertEqual(p.decode_frame(raw, protocol_versions=DUAL), frame)

    def test_protocol_versions_config_errors(self):
        raw = json.dumps(dict(examples["hello"], type="hello", hubProtocol=1))
        frame = json.loads(raw)
        for bad in (frozenset(), {1, 3}, {0}, {2.0}, frozenset({True}), 1, "12", None):
            with self.subTest(bad=bad):
                # 配置错误是 ValueError，但不是帧错误（与 max_frame_bytes 同款纪律）。
                with self.assertRaises(ValueError) as err:
                    p.decode_frame(raw, protocol_versions=bad)
                self.assertNotIsInstance(err.exception, p.FrameError)
                with self.assertRaises(ValueError) as err:
                    p.encode_frame(frame, protocol_versions=bad)
                self.assertNotIsInstance(err.exception, p.FrameError)


class DecodeCapabilitiesChangedTests(unittest.TestCase):
    """R009-BF002：已解析帧的 v2 capabilitiesChanged 定型消费入口。"""

    def test_valid_frame_returns_original(self):
        frame = _changed()
        self.assertIs(p.decode_capabilities_changed(frame), frame)

    def test_protocol_incompatible_for_non_v2_int_version(self):
        for version in (1, 3, 0, -2):
            with self.subTest(hubProtocol=version), self.assertRaises(p.FrameError) as err:
                p.decode_capabilities_changed(dict(_changed(), hubProtocol=version))
            self.assertEqual(err.exception.code, "protocol_incompatible")

    def test_invalid_frames(self):
        bad = [
            ("non_dict_list", []),
            ("non_dict_none", None),
            ("non_dict_int", 42),
            ("string_frame", json.dumps(_changed())),
            ("missing_hub_protocol", {k: v for k, v in _changed().items() if k != "hubProtocol"}),
            ("string_hub_protocol", dict(_changed(), hubProtocol="2")),
            ("bool_hub_protocol", dict(_changed(), hubProtocol=True)),
            ("float_hub_protocol", dict(_changed(), hubProtocol=2.0)),
            ("wrong_type_hello", dict(examples["hello"], type="hello", hubProtocol=2)),
            ("wrong_type_welcome", dict(examples["welcome"], type="welcome", hubProtocol=2)),
            ("extra_field", dict(_changed(), extra=True)),
            ("zero_generation", _changed(generation=0)),
            ("bad_instance_id", _changed(instanceId="a" * 31)),
            ("revision_above_safe_integer", _changed(registryRevision=MAX_SAFE_INTEGER + 1)),
            ("revision_negative", _changed(registryRevision=-1)),
        ]
        bad.extend(
            (f"missing_{field}", {k: v for k, v in _changed().items() if k != field})
            for field in ("type", "instanceId", "generation", "registryRevision")
        )
        for name, frame in bad:
            with self.subTest(case=name), self.assertRaises(p.FrameError) as err:
                p.decode_capabilities_changed(frame)
            self.assertEqual(err.exception.code, "invalid_frame")


class CodecConcurrencyTests(unittest.TestCase):
    """tasks.md 执行与测试入口的并发场景（基线要求，不可移除）：codec 为无状态纯函数，
    多线程并发反复调用同一合法/非法帧集合，断言结果确定、无异常类型漂移。"""

    def test_concurrent_codec_calls_are_deterministic(self):
        v1_raw = p.encode_frame(dict(examples["request"], type="request", hubProtocol=1), protocol_versions=V1_ONLY)
        changed = _changed(registryRevision=MAX_SAFE_INTEGER)
        v2_raw = p.encode_frame(changed, protocol_versions=V2_ONLY)
        corpus = (
            (v1_raw, V1_ONLY),
            (v1_raw, DUAL),
            (v2_raw, V2_ONLY),
            (v2_raw, DUAL),
            (v2_raw, None),  # 默认入口（BF013 后 = v2-only）接受 v2 帧
            (v1_raw, None),  # 默认入口拒 v1 帧
            (v1_raw, V2_ONLY),  # v2-only 入口拒 v1 帧
            (json.dumps(dict(examples["hello"], type="hello", hubProtocol=3)), None),
            (json.dumps(dict(examples["hello"], type="hello", hubProtocol=3)), DUAL),
            (json.dumps(dict(examples["hello"], type="hello", hubProtocol=2)), V2_ONLY),
            (json.dumps(_changed(registryRevision=-1)), V2_ONLY),
        )

        def outcomes():
            result = []
            for raw, versions in corpus:
                kwargs = {} if versions is None else {"protocol_versions": versions}
                try:
                    frame = p.decode_frame(raw, **kwargs)
                    result.append(("ok", p.encode_frame(frame, **kwargs)))
                except p.FrameError as exc:
                    result.append(("FrameError", exc.code))
                except Exception as exc:  # 异常类型漂移哨兵：非 FrameError 即记录
                    result.append(("unexpected", type(exc).__name__))
            for frame in (
                changed,
                dict(changed, hubProtocol=1),
                dict(changed, registryRevision=MAX_SAFE_INTEGER + 1),
            ):
                try:
                    decoded = p.decode_capabilities_changed(frame)
                    result.append(("ok", p.encode_frame(decoded, protocol_versions=V2_ONLY)))
                except p.FrameError as exc:
                    result.append(("FrameError", exc.code))
                except Exception as exc:  # 异常类型漂移哨兵：非 FrameError 即记录
                    result.append(("unexpected", type(exc).__name__))
            return result

        expected = outcomes()
        self.assertNotIn("unexpected", [outcome[0] for outcome in expected])
        mismatches = []

        def worker():
            for _ in range(50):
                if outcomes() != expected:
                    mismatches.append("mismatch")
                    return

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(mismatches, [])


if __name__ == "__main__":
    unittest.main()
