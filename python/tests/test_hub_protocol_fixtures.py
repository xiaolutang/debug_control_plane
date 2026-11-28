"""R008-BF001: PROTOCOL.md 附录 H（hub v1 中心通道）与 fixtures/hub-v1/ 自洽守卫。

本文件是协议文档与跨语言共享 fixtures 的纯声明性一致性测试：以独立重述的
帧 schema 校验每个 fixture 帧，并反向解析 PROTOCOL.md 附录 H 的帧类型表和
错误码表做三方（文档 / 本测试 / fixtures）一致性断言。它不依赖
``debug_control_plane.hub`` 产品代码（BF002 的编解码契约由 test_hub_protocol.py
覆盖）；中心和原生客户端对帧的实际消费一致性由 BF016 验收。
"""

import json
import os
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = Path(os.environ.get("HUB_FIXTURES_ROOT", REPO_ROOT / "fixtures" / "hub-v1"))
PROTOCOL_DOC = Path(os.environ.get("HUB_PROTOCOL_DOC", REPO_ROOT / "PROTOCOL.md"))

HUB_PROTOCOL_VERSION = 1

# 附录 H.1 帧类型 → 附加必填字段（`type` 与 `hubProtocol` 为所有帧公共必填；
# v1 外层帧字段集合严格等于 type + hubProtocol + 下表字段，缺漏或额外均非法）。
HUB_V1_FIELDS = {
    "hello": ("deviceId", "deviceName", "appId", "appName", "instanceId"),
    "welcome": ("instanceId", "generation"),
    "request": ("requestId", "instanceId", "generation", "method", "segments", "headers", "body"),
    "response": ("requestId", "instanceId", "generation", "status", "body"),
    "snapshot": ("requestId", "instanceId", "generation"),
    "snapshotResult": (
        "requestId",
        "instanceId",
        "generation",
        "registryRevision",
        "capabilities",
    ),
    "subscribe": ("subscriptionId", "instanceId", "generation", "eventTypes"),
    "subscribed": ("subscriptionId", "instanceId", "generation"),
    "event": ("subscriptionId", "instanceId", "generation", "payload"),
    "unsubscribe": ("subscriptionId", "instanceId", "generation"),
    "subscriptionEnd": ("subscriptionId", "instanceId", "generation", "reason"),
}

VALID_FIXTURE_FILES = (
    "hello.json",
    "welcome.json",
    "request.json",
    "response.json",
    "snapshot.json",
    "event.json",
)
EXPECTED_FIXTURE_FILES = {*VALID_FIXTURE_FILES, "invalid.json"}

# 附录 H.2 调用者可识别的错误码枚举（错误语义，不是新增的 App 帧类型）。
HUB_V1_ERROR_CODES = {
    "target_not_selected",
    "binding_changed",
    "target_offline",
    "connection_lost",
    "request_timeout",
    "page_capability_gone",
    "protocol_incompatible",
    "invalid_frame",
    "busy",
    "subscription_timeout",
}

# 非空字符串字段（附录 H.1：标识符与 reason 均须非空）。
NON_EMPTY_STRING_FIELDS = (
    "deviceId",
    "deviceName",
    "appId",
    "appName",
    "requestId",
    "subscriptionId",
    "reason",
)
# instanceId：安全随机源生成的 16 字节，编码为 32 位小写十六进制。
INSTANCE_ID_PATTERN = re.compile(r"[0-9a-f]{32}")

# 附录 H 中安全注销生命周期、订阅确认超时与默认上限的关键契约片段。
APPENDIX_H_REQUIRED_TOKENS = (
    "hubProtocol: 1",
    "closeBegin",
    "closeAwait",
    "invocationId",
    "scope_close_reentrant",
    "CLOSING",
    "binding_epoch",
    "`const`",
    "1 MiB",
    "64 个在途请求",
    "最多 3 秒",
    "16 个事件或等待 1 秒",
    "30 秒未收到有效 pong",
    "subscription_timeout",
    "page_capability_gone",
)


def _capability_is_valid(capability):
    """按附录 H.1（沿用 §3.2 镜像 schema）校验单条 capability 声明。"""
    if type(capability) is not dict:
        return False
    if type(capability.get("id")) is not str or not capability["id"]:
        return False
    scope = capability.get("scope", "app")
    if scope not in ("app", "page"):
        return False
    if scope == "page" and (type(capability.get("pageId")) is not str or not capability["pageId"]):
        return False
    for key in ("pageId", "pageName"):
        if key in capability and type(capability[key]) is not str:
            return False
    if "scopeRevision" in capability and (
        type(capability["scopeRevision"]) is not int or capability["scopeRevision"] < 0
    ):
        return False
    for key in ("resources", "commands"):
        routes = capability.get(key)
        if type(routes) is not list:
            return False
        for route in routes:
            if type(route) is not dict or type(route.get("method")) is not str:
                return False
            path = route.get("path")
            if type(path) is not list or any(type(segment) is not str for segment in path):
                return False
    return True


def _frame_is_valid(frame):
    """按附录 H.1 独立重述的规则判定一帧是否合法（输入须为 JSON 解析结果）。"""
    if type(frame) is not dict:
        return False
    kind = frame.get("type")
    if type(kind) is not str or kind not in HUB_V1_FIELDS:
        return False
    expected_keys = {"type", "hubProtocol", *HUB_V1_FIELDS[kind]}
    if set(frame) != expected_keys:
        return False
    if (
        type(frame["hubProtocol"]) is not int
        or frame["hubProtocol"] != HUB_PROTOCOL_VERSION
    ):
        return False
    for key in NON_EMPTY_STRING_FIELDS:
        if key in frame and (type(frame[key]) is not str or not frame[key]):
            return False
    if "instanceId" in frame and (
        type(frame["instanceId"]) is not str
        or not INSTANCE_ID_PATTERN.fullmatch(frame["instanceId"])
    ):
        return False
    if "generation" in frame and (
        type(frame["generation"]) is not int or frame["generation"] < 1
    ):
        return False
    if "registryRevision" in frame and (
        type(frame["registryRevision"]) is not int or frame["registryRevision"] < 0
    ):
        return False
    if "method" in frame and frame["method"] not in ("GET", "POST"):
        return False
    if "status" in frame and type(frame["status"]) is not int:
        return False
    for key in ("segments", "eventTypes"):
        if key in frame and (
            type(frame[key]) is not list or any(type(item) is not str for item in frame[key])
        ):
            return False
    if "headers" in frame and (
        type(frame["headers"]) is not dict
        or any(type(k) is not str or type(v) is not str for k, v in frame["headers"].items())
    ):
        return False
    if "capabilities" in frame and (
        type(frame["capabilities"]) is not list
        or any(not _capability_is_valid(item) for item in frame["capabilities"])
    ):
        return False
    return True


def _load_fixture(name):
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _load_appendix_h():
    text = PROTOCOL_DOC.read_text(encoding="utf-8")
    head, _, tail = text.partition("## 附录 H")
    assert head and tail, "PROTOCOL.md 缺少附录 H"
    return tail


def _parse_h1_frame_table(appendix):
    """解析 H.1 帧类型表：type → 附加必填字段元组（约束说明以中文分号截断）。"""
    section = appendix.split("### H.1", 1)[1].split("### H.2", 1)[0]
    table = {}
    for line in section.splitlines():
        stripped = line.strip()
        if not (stripped.startswith("| `") and stripped.endswith("|")):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 3:
            continue
        frame_type = cells[0].strip("`")
        field_cell = cells[2].split("；", 1)[0]
        table[frame_type] = tuple(name.strip().strip("`") for name in field_cell.split(","))
    return table


def _parse_h2_error_codes(appendix):
    """解析 H.2 错误码表首列（`protocol_incompatible` / `invalid_frame` 拆成两码）。"""
    section = appendix.split("### H.2", 1)[1].split("### H.3", 1)[0]
    codes = set()
    for line in section.splitlines():
        stripped = line.strip()
        if not (stripped.startswith("| `") and stripped.endswith("|")):
            continue
        first_cell = stripped.strip("|").split("|")[0]
        for part in first_cell.split("/"):
            codes.add(part.strip().strip("`"))
    return codes


class ValidFixtureFramesTest(unittest.TestCase):
    """场景 1：合法 fixture 与附录 H.1 schema 逐字段自洽。"""

    def test_fixture_file_set_matches_appendix_h3(self):
        self.assertEqual(
            {path.name for path in FIXTURES_DIR.glob("*.json")}, EXPECTED_FIXTURE_FILES
        )

    def test_valid_frames_conform_and_cover_all_frame_types(self):
        observed_types = set()
        for name in VALID_FIXTURE_FILES:
            frames = _load_fixture(name)
            with self.subTest(file=name):
                self.assertIsInstance(frames, list)
                self.assertTrue(frames)
            for frame in frames:
                with self.subTest(file=name, frame=frame.get("type")):
                    self.assertTrue(_frame_is_valid(frame), frame)
                observed_types.add(frame["type"])
        self.assertEqual(observed_types, set(HUB_V1_FIELDS))


class InvalidFixtureFramesTest(unittest.TestCase):
    """场景 1：invalid.json 的帧按本契约确实非法（文件本身是合法 JSON）。"""

    def test_every_invalid_case_fails_validation(self):
        cases = _load_fixture("invalid.json")
        self.assertIsInstance(cases, list)
        self.assertTrue(cases)
        for item in cases:
            with self.subTest(case=item.get("case")):
                self.assertEqual(set(item), {"case", "frame"})
                self.assertIs(type(item["case"]), str)
                self.assertTrue(item["case"])
                self.assertFalse(_frame_is_valid(item["frame"]), item["case"])

    def test_unsupported_version_case_rejects_non_v1_protocol(self):
        cases = _load_fixture("invalid.json")
        version_case = next(item for item in cases if item["case"] == "unsupported_version")
        frame = version_case["frame"]
        self.assertNotEqual(frame.get("hubProtocol"), HUB_PROTOCOL_VERSION)
        self.assertIn(frame["type"], HUB_V1_FIELDS)
        self.assertFalse(_frame_is_valid(frame))


class CorrelatedExchangeTest(unittest.TestCase):
    """场景 1：关联交换的标识一致（请求/响应配对、订阅链、页面 selector）。"""

    def test_snapshot_request_and_result_are_paired(self):
        frames = _load_fixture("snapshot.json")
        self.assertEqual([frame["type"] for frame in frames], ["snapshot", "snapshotResult"])
        request, result = frames
        for key in ("requestId", "instanceId", "generation"):
            self.assertEqual(request[key], result[key])
        self.assertIs(type(result["registryRevision"]), int)
        self.assertIsInstance(result["capabilities"], list)

    def test_subscription_chain_shares_subscription_identity(self):
        frames = _load_fixture("event.json")
        self.assertEqual(
            [frame["type"] for frame in frames],
            ["subscribe", "subscribed", "event", "unsubscribe", "subscriptionEnd"],
        )
        for key in ("subscriptionId", "instanceId", "generation"):
            self.assertEqual(len({frame[key] for frame in frames}), 1)
        subscribe = frames[0]
        event = frames[2]
        # eventTypes 过滤按事件 payload 的 DebugEvent `type` 字段匹配（§4.2）。
        self.assertIn(event["payload"]["type"], subscribe["eventTypes"])

    def test_response_answers_request(self):
        requests = _load_fixture("request.json")
        responses = _load_fixture("response.json")
        self.assertEqual({frame["method"] for frame in requests}, {"GET", "POST"})
        self.assertEqual(len(responses), 1)
        response = responses[0]
        matched = [
            frame
            for frame in requests
            if all(frame[key] == response[key] for key in ("requestId", "instanceId", "generation"))
        ]
        self.assertEqual(len(matched), 1)
        self.assertIs(type(response["status"]), int)

    def test_page_selector_headers_match_snapshot_capability(self):
        result = _load_fixture("snapshot.json")[1]
        capabilities = result["capabilities"]
        self.assertEqual({capability["scope"] for capability in capabilities}, {"app", "page"})
        page = next(capability for capability in capabilities if capability["scope"] == "page")
        page_request = next(
            frame for frame in _load_fixture("request.json") if frame["method"] == "POST"
        )
        headers = page_request["headers"]
        self.assertEqual(headers["X-DCP-Capability-Id"], page["id"])
        self.assertEqual(headers["X-DCP-Capability-Scope"], page["scope"])
        self.assertEqual(headers["X-DCP-Page-Id"], page["pageId"])
        self.assertEqual(int(headers["X-DCP-Scope-Revision"]), page["scopeRevision"])
        # 页面调用示例的 segments 必须命中该 page capability 声明的 command path。
        self.assertIn(page_request["segments"], [route["path"] for route in page["commands"]])


class ProtocolDocumentConsistencyTest(unittest.TestCase):
    """场景 2：PROTOCOL.md 附录 H 的版本、帧字段表与错误码枚举一致。"""

    def setUp(self):
        self.appendix = _load_appendix_h()

    def test_h1_frame_table_matches_schema_field_by_field(self):
        table = _parse_h1_frame_table(self.appendix)
        self.assertEqual(set(table), set(HUB_V1_FIELDS))
        for frame_type, fields in HUB_V1_FIELDS.items():
            with self.subTest(frame_type=frame_type):
                self.assertEqual(table[frame_type], fields)

    def test_h2_error_code_enum_is_complete(self):
        self.assertEqual(_parse_h2_error_codes(self.appendix), HUB_V1_ERROR_CODES)

    def test_error_codes_are_not_frame_types(self):
        self.assertFalse(HUB_V1_ERROR_CODES & set(HUB_V1_FIELDS))

    def test_lifecycle_timeout_and_limit_clauses_present(self):
        for token in APPENDIX_H_REQUIRED_TOKENS:
            with self.subTest(token=token):
                self.assertIn(token, self.appendix)


if __name__ == "__main__":
    unittest.main()
