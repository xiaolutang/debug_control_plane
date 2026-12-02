#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""hub v2 协议静态检查（R009-BF001）。

校验 `fixtures/hub-v1/` 与 `fixtures/hub-v2/` 全部文件，以及
`PROTOCOL.md` 附录 I 的协议声明锚点。只读消费，不修改任何被检文件。

检查项（与 Sprint Contract R009-BF001 范围内第 5 条一一对应）：
  1. JSON 可解析；文件形态（正例文件为对象数组，invalid.json 为
     `{case, frame}` 数组且文件本身合法 JSON）。
  2. 字段类型：instanceId 为 32 位小写十六进制、generation 为正整数、
     各类型字段约束（附录 H.1 + 附录 I）。
  3. registryRevision 为整数且在安全整数边界 0..9007199254740991 内，
     拒绝负数 / 小数 / 越界 / 非整数。
  4. 正例帧 hubProtocol 与目录版本一致（hub-v1=1、hub-v2=2）。
  5. 正反例分类：正例每帧通过内置最小 v1/v2 帧校验器；反例每 frame
     被拒绝且 case 命名与违规类别对应（EXPECTED_CASES 白名单）。
  6. v2/v1 兼容矩阵四象限静态证据齐备：
     v1 正例 / v2 正例 / hub-v1 unsupported_version（v1 拒 v2）/
     hub-v2 unsupported_version（v2 拒 v1）。
  7. PROTOCOL.md 附录 I 显式列出双向混版拒绝与 registryRevision
     安全整数边界声明（稳定文本锚点，见 PROTOCOL_ANCHORS；锚点语义
     对应记录于任务 evidence）。

退出码：0 = 全部通过；1 = 任一检查失败（输出可定位的失败明细）。

本地运行：python3 ci/r009-protocol-static-check.py
"""

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES_ROOT = REPO_ROOT / "fixtures"
PROTOCOL_MD = REPO_ROOT / "PROTOCOL.md"

SAFE_INT_MAX = 9007199254740991
INSTANCE_ID_RE = re.compile(r"^[0-9a-f]{32}$")

# ---------------------------------------------------------------------------
# 帧字段集合（附录 H.1 v1 表 + 附录 I v2 新增 capabilitiesChanged）
# ---------------------------------------------------------------------------

COMMON_FIELDS = ("type", "hubProtocol")

V1_FRAME_FIELDS = {
    "hello": ("deviceId", "deviceName", "appId", "appName", "instanceId"),
    "welcome": ("instanceId", "generation"),
    "request": ("requestId", "instanceId", "generation",
                "method", "segments", "headers", "body"),
    "response": ("requestId", "instanceId", "generation", "status", "body"),
    "snapshot": ("requestId", "instanceId", "generation"),
    "snapshotResult": ("requestId", "instanceId", "generation",
                       "registryRevision", "capabilities"),
    "subscribe": ("subscriptionId", "instanceId", "generation", "eventTypes"),
    "subscribed": ("subscriptionId", "instanceId", "generation"),
    "event": ("subscriptionId", "instanceId", "generation", "payload"),
    "unsubscribe": ("subscriptionId", "instanceId", "generation"),
    "subscriptionEnd": ("subscriptionId", "instanceId", "generation", "reason"),
}

V2_FRAME_FIELDS = dict(V1_FRAME_FIELDS)
V2_FRAME_FIELDS["capabilitiesChanged"] = ("instanceId", "generation",
                                          "registryRevision")

# 每目录必须存在的文件（hub-v1 七文件 / hub-v2 三文件）。
REQUIRED_FILES = {
    "hub-v1": ("event.json", "hello.json", "invalid.json", "request.json",
               "response.json", "snapshot.json", "welcome.json"),
    "hub-v2": ("capabilities-changed.json", "hello.json", "invalid.json"),
}

# 反例 case → (期望拒绝类别, 期望违规字段或 None=不核字段名)。
# 新增反例 case 必须同步登记，否则检查失败（case 命名与违规类别对应）。
EXPECTED_CASES = {
    ("hub-v1", "unsupported_version"): ("version_mismatch", "hubProtocol"),
    ("hub-v1", "missing_instance"): ("missing_field", "instanceId"),
    ("hub-v1", "bad_generation_type"): ("field_constraint", "generation"),
    ("hub-v1", "unknown_type"): ("unknown_type", "type"),
    ("hub-v1", "bad_instance_id"): ("field_constraint", "instanceId"),
    ("hub-v1", "invalid_method"): ("field_constraint", "method"),
    ("hub-v1", "unknown_outer_field"): ("unknown_field", None),
    ("hub-v2", "unsupported_version"): ("version_mismatch", "hubProtocol"),
    ("hub-v2", "negative_registry_revision"): ("field_constraint", "registryRevision"),
    ("hub-v2", "fractional_registry_revision"): ("field_constraint", "registryRevision"),
    ("hub-v2", "registry_revision_above_safe_integer"): ("field_constraint", "registryRevision"),
    ("hub-v2", "missing_generation"): ("missing_field", "generation"),
    ("hub-v2", "missing_registry_revision"): ("missing_field", "registryRevision"),
    ("hub-v2", "registry_revision_string_type"): ("field_constraint", "registryRevision"),
    ("hub-v2", "bad_generation_type"): ("field_constraint", "generation"),
    ("hub-v2", "unknown_type"): ("unknown_type", "type"),
    ("hub-v2", "unknown_outer_field"): ("unknown_field", None),
}

# PROTOCOL.md 附录 I 稳定文本锚点 → 协议声明语义：
#   "hubProtocol: 2"            版本 2 帧声明（I.1）
#   "capabilitiesChanged"       新增变化帧（I.2）
#   "0..9007199254740991"       registryRevision 安全整数边界（I.2）
#   "fail-closed"               上界后的注册表行为（I.2）
#   "protocol_incompatible"     混版拒绝错误码（I.1）
#   "停止自动重连"               v2 App 连 v1 Hub 的拒绝后行为（I.1）
#   "不作虚构承诺"               v1 客户端重连行为不虚构（I.1）
#   "X-DCP-Capability-Id"       selector 沿用附录 H.1（I.3）
#   "X-DCP-Page-Id"             selector 沿用附录 H.1（I.3）
#   "page_capability_gone"      hub 通道错误语义沿用 H.2（I.3）
#   "capability_scope_expired"  HTTP 通道 409 错误沿用 §5.2（I.3）
PROTOCOL_ANCHORS = (
    "hubProtocol: 2",
    "capabilitiesChanged",
    "0..9007199254740991",
    "fail-closed",
    "protocol_incompatible",
    "停止自动重连",
    "不作虚构承诺",
    "X-DCP-Capability-Id",
    "X-DCP-Page-Id",
    "page_capability_gone",
    "capability_scope_expired",
)

APPENDIX_HEADER = "## 附录 I"


def is_int(value):
    """精确整数判定（排除 bool——bool 是 int 子类）。"""
    return type(value) is int


def is_nonempty_str(value):
    return isinstance(value, str) and value != ""


def validate_frame(frame, version):
    """内置最小帧校验器。通过返回 None，否则返回 (category, field, detail)。

    category ∈ {version_mismatch, unknown_type, missing_field,
                unknown_field, field_constraint, not_object}
    """
    if not isinstance(frame, dict):
        return ("not_object", None, "帧不是 JSON 对象")

    hub_protocol = frame.get("hubProtocol")
    if not is_int(hub_protocol) or hub_protocol != version:
        return ("version_mismatch", "hubProtocol",
                "hubProtocol 应为整数 %d，实际 %r" % (version, hub_protocol))

    frame_type = frame.get("type")
    fields_map = V1_FRAME_FIELDS if version == 1 else V2_FRAME_FIELDS
    if not isinstance(frame_type, str) or frame_type not in fields_map:
        return ("unknown_type", "type", "未知 type: %r" % (frame_type,))

    expected = set(COMMON_FIELDS) | set(fields_map[frame_type])
    actual = set(frame.keys())
    missing = sorted(expected - actual)
    if missing:
        return ("missing_field", missing[0], "缺必填字段 %s" % missing[0])
    extra = sorted(actual - expected)
    if extra:
        return ("unknown_field", extra[0], "多余字段 %s" % extra[0])

    def constraint(field, detail):
        return ("field_constraint", field, detail)

    if "instanceId" in expected:
        value = frame["instanceId"]
        if not isinstance(value, str) or not INSTANCE_ID_RE.fullmatch(value):
            return constraint("instanceId",
                              "instanceId 应为 32 位小写十六进制，实际 %r" % (value,))
    if "generation" in expected:
        value = frame["generation"]
        if not is_int(value) or value < 1:
            return constraint("generation",
                              "generation 应为正整数，实际 %r" % (value,))
    if "registryRevision" in expected:
        value = frame["registryRevision"]
        if not is_int(value) or not 0 <= value <= SAFE_INT_MAX:
            return constraint(
                "registryRevision",
                "registryRevision 应为整数且在 0..%d 内，实际 %r"
                % (SAFE_INT_MAX, value))
    for field in ("deviceId", "deviceName", "appId", "appName",
                  "requestId", "subscriptionId", "reason"):
        if field in expected and not is_nonempty_str(frame[field]):
            return constraint(field, "%s 应为非空字符串，实际 %r"
                              % (field, frame[field]))
    if "method" in expected and frame["method"] not in ("GET", "POST"):
        return constraint("method",
                          "method 应为 GET 或 POST，实际 %r" % (frame["method"],))
    for field in ("segments", "eventTypes"):
        if field in expected:
            value = frame[field]
            if not isinstance(value, list) or not all(
                    isinstance(item, str) for item in value):
                return constraint(field, "%s 应为字符串数组，实际 %r"
                                  % (field, value))
    if "headers" in expected:
        value = frame["headers"]
        if not isinstance(value, dict) or not all(
                isinstance(key, str) and isinstance(item, str)
                for key, item in value.items()):
            return constraint("headers", "headers 应为字符串映射，实际 %r"
                              % (value,))
    if "status" in expected and not is_int(frame["status"]):
        return constraint("status", "status 应为整数，实际 %r"
                          % (frame["status"],))
    if "capabilities" in expected:
        value = frame["capabilities"]
        if not isinstance(value, list):
            return constraint("capabilities",
                              "capabilities 应为数组，实际 %r" % (value,))
    return None


class Report(object):
    """收集检查结果；失败非零退出。"""

    def __init__(self):
        self.failures = []
        self.passed = 0

    def check(self, ok, label, detail=""):
        if ok:
            self.passed += 1
            print("[ok] %s" % label)
        else:
            self.failures.append("%s%s" % (label, (": " + detail) if detail else ""))
            print("[FAIL] %s%s" % (label, (": " + detail) if detail else ""))

    def finish(self):
        if self.failures:
            print("\n%d 项检查失败：" % len(self.failures))
            for failure in self.failures:
                print("  - %s" % failure)
            return 1
        print("\nPASS: %d 项检查全部通过" % self.passed)
        return 0


def load_json(report, path):
    """解析 JSON 文件；失败返回 None 并记录。"""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as error:
        report.check(False, "%s JSON 可解析" % path.relative_to(REPO_ROOT),
                     str(error))
        return None


def check_directory(report, dir_name, version):
    """校验单个 fixtures 目录（形态 + 正反例分类）。"""
    directory = FIXTURES_ROOT / dir_name
    if not directory.is_dir():
        report.check(False, "fixtures/%s/ 目录存在" % dir_name)
        return None, []

    for name in REQUIRED_FILES[dir_name]:
        report.check((directory / name).is_file(),
                     "fixtures/%s/%s 存在" % (dir_name, name))

    json_files = sorted(path for path in directory.glob("*.json"))
    known = set(REQUIRED_FILES[dir_name])
    unknown_files = [path.name for path in json_files
                     if path.name not in known]
    report.check(not unknown_files,
                 "fixtures/%s/ 无未登记文件" % dir_name,
                 "未登记: %s" % ", ".join(unknown_files))

    positive_frames = []
    invalid_entries = []
    for path in json_files:
        data = load_json(report, path)
        if data is None:
            continue
        rel = path.relative_to(REPO_ROOT)
        if not isinstance(data, list) or not data:
            report.check(False, "%s 为非空数组" % rel, "实际类型 %s"
                         % type(data).__name__)
            continue
        if path.name == "invalid.json":
            entries_ok = True
            for index, entry in enumerate(data):
                if (not isinstance(entry, dict)
                        or not isinstance(entry.get("case"), str)
                        or "frame" not in entry):
                    report.check(False, "%s[%d] 形态 {{case, frame}}" % (rel, index))
                    entries_ok = False
            if entries_ok:
                invalid_entries = data
        else:
            all_objects = all(isinstance(frame, dict) for frame in data)
            report.check(all_objects, "%s 为对象数组" % rel)
            if all_objects:
                positive_frames.extend((rel, index, frame)
                                       for index, frame in enumerate(data))

    # 正例：每帧通过对应版本的最小帧校验器（含 hubProtocol 与目录版本一致）。
    for rel, index, frame in positive_frames:
        rejection = validate_frame(frame, version)
        report.check(rejection is None, "%s[%d] 通过 v%d 帧校验" % (rel, index, version),
                     "被拒: %s" % (rejection,))

    # 反例：每 frame 被拒，且 case 命名与违规类别对应。
    for entry in invalid_entries:
        case = entry["case"]
        rejection = validate_frame(entry["frame"], version)
        expected = EXPECTED_CASES.get((dir_name, case))
        if expected is None:
            report.check(False, "fixtures/%s/invalid.json case『%s』已登记类别"
                         % (dir_name, case), "未在 EXPECTED_CASES 白名单中")
            continue
        if rejection is None:
            report.check(False, "fixtures/%s/invalid.json case『%s』被拒绝"
                         % (dir_name, case), "反例帧意外通过校验")
            continue
        category, field = expected
        ok = rejection[0] == category and (field is None or rejection[1] == field)
        report.check(ok, "fixtures/%s/invalid.json case『%s』类别对应" % (dir_name, case),
                     "期望 (%s, %s)，实际 (%s, %s)"
                     % (category, field, rejection[0], rejection[1]))

    return positive_frames, invalid_entries


def extract_appendix_i(text):
    """截取附录 I 段落（标题行到下一个二级标题或文件尾）。"""
    header_at = text.find(APPENDIX_HEADER)
    if header_at < 0:
        return None
    next_section = text.find("\n## ", header_at + len(APPENDIX_HEADER))
    if next_section < 0:
        return text[header_at:]
    return text[header_at:next_section]


def main():
    report = Report()

    v1_frames, v1_invalid = check_directory(report, "hub-v1", 1)
    v2_frames, v2_invalid = check_directory(report, "hub-v2", 2)

    # ---- 兼容矩阵四象限静态证据 -------------------------------------------
    # 象限 1：v1 正例（hub-v1/hello.json 存在且全帧通过 v1 校验）。
    v1_positive_ok = v1_frames is not None and any(
        str(rel).endswith("hub-v1/hello.json") for rel, _, _ in v1_frames)
    report.check(v1_positive_ok, "矩阵象限1: v1 正例（hub-v1/hello.json）")

    # 象限 2：v2 正例（hello + capabilities-changed）；
    #         且 capabilities-changed.json 含 registryRevision 上下界正例。
    if v2_frames is None:
        report.check(False, "矩阵象限2: v2 正例（hub-v2/hello.json 等）")
        revision_values = set()
    else:
        hello_ok = any(str(rel).endswith("hub-v2/hello.json")
                       for rel, _, _ in v2_frames)
        changed = [frame for rel, _, frame in v2_frames
                   if str(rel).endswith("capabilities-changed.json")]
        report.check(hello_ok and changed,
                     "矩阵象限2: v2 正例（hub-v2/hello.json + capabilities-changed.json）")
        revision_values = {frame.get("registryRevision") for frame in changed}
    report.check(0 in revision_values and SAFE_INT_MAX in revision_values,
                 "registryRevision 上下界正例（0 与 %d）" % SAFE_INT_MAX,
                 "实际出现的值: %s" % sorted(revision_values, key=repr))

    # 象限 3：hub-v1 unsupported_version（v1 拒 v2）。
    # 象限 4：hub-v2 unsupported_version（v2 拒 v1）。
    for dir_name, invalid in (("hub-v1", v1_invalid), ("hub-v2", v2_invalid)):
        cases = {entry.get("case") for entry in invalid}
        report.check("unsupported_version" in cases,
                     "矩阵象限%s: %s/invalid.json 含 unsupported_version"
                     % ("3（v1 拒 v2）" if dir_name == "hub-v1"
                        else "4（v2 拒 v1）", dir_name))

    # ---- PROTOCOL.md 附录 I 声明锚点 --------------------------------------
    try:
        protocol_text = PROTOCOL_MD.read_text(encoding="utf-8")
    except OSError as error:
        report.check(False, "PROTOCOL.md 可读取", str(error))
        protocol_text = ""
    appendix = extract_appendix_i(protocol_text)
    if appendix is None:
        report.check(False, "PROTOCOL.md 附录 I 存在",
                     "未找到标题『%s』" % APPENDIX_HEADER)
    else:
        for anchor in PROTOCOL_ANCHORS:
            report.check(anchor in appendix,
                         "附录 I 锚点『%s』" % anchor)

    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
