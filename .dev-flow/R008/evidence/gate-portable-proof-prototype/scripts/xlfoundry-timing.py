#!/usr/bin/env python3
"""Shared stage-timing ledger engine and thin CLI dispatch.

State transitions and P0-P5 report rules live here so the shell entry points do
not create competing implementations.
"""

from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from functools import wraps
from types import MappingProxyType
from typing import Any, Callable


SCHEMA_VERSION = 1
PHASES = (
    "preflight",
    "contract_negotiate",
    "implementer",
    "visual_verify",
    "simplify",
    "evaluate",
    "commit_gate",
)
RUN_STATUSES = {"in_progress", "succeeded", "failed", "blocked", "interrupted"}
TERMINAL_RUN_STATUSES = RUN_STATUSES - {"in_progress"}
RECORD_STATUSES = {"incomplete", "succeeded", "failed", "blocked", "skipped"}
MEASURED_STATUSES = {"succeeded", "failed", "blocked"}
SUBAGENT_PHASES = {
    "contract_negotiate",
    "implementer",
    "visual_verify",
    "simplify",
    "evaluate",
}
ACTIONS = {"begin_run", "begin_phase", "end_phase", "skip_phase", "finish_run"}
SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
OPERATION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
UTC_MILLIS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")
HEX_64_RE = re.compile(r"^[0-9a-f]{64}$")
TASK_HEADING_RE = re.compile(r"^##\s+(\S+?)(?=\s|：|:(?:\s|$)|$)")
MAX_RC_NAMING_INPUT_LENGTH = 512
MAX_RC_PREFIX_LENGTH = 128


class TimingError(Exception):
    """Expected, stable timing-engine failure."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclasses.dataclass(frozen=True)
class TaskFact:
    task_id: str
    status: str
    dependencies: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class TimingSnapshot:
    inventory: tuple[str, ...]
    task_facts: Mapping[str, TaskFact]
    tasks_source: str


def _freeze_snapshot(
    inventory: tuple[str, ...],
    facts: Mapping[str, TaskFact],
    tasks_source: str,
) -> TimingSnapshot:
    return TimingSnapshot(
        tuple(inventory),
        MappingProxyType(dict(facts)),
        tasks_source,
    )


@dataclasses.dataclass(frozen=True)
class TimingContext:
    root: Path
    rc_id: str
    rc_dir: Path
    tasks_path: Path
    evidence_dir: Path
    ledger_path: Path
    snapshot: TimingSnapshot
    checkpoint: dict[str, str | None] | None
    task_id: str | None = None

    @property
    def inventory(self) -> tuple[str, ...]:
        return self.snapshot.inventory

    @property
    def task_facts(self) -> Mapping[str, TaskFact]:
        return self.snapshot.task_facts

    @property
    def tasks_source(self) -> str:
        return self.snapshot.tasks_source


def error_result(error: TimingError | str) -> dict[str, Any]:
    code = error.code if isinstance(error, TimingError) else str(error)
    return {"result_code": code, "data": None, "warnings": []}


def _fail(code: str) -> None:
    raise TimingError(code)


def _normalize_type_errors(function: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(function)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        try:
            return function(*args, **kwargs)
        except TimingError:
            raise
        except TypeError:
            _fail("invalid_timing_data")

    return wrapped


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_semver(value: Any) -> tuple[int, int, int]:
    if not isinstance(value, str):
        _fail("invalid_timing_data")
    match = SEMVER_RE.fullmatch(value)
    if not match:
        _fail("invalid_timing_data")
    return tuple(int(match.group(index)) for index in (1, 2, 3))


def _parse_timestamp(value: Any) -> dt.datetime:
    if not isinstance(value, str) or not UTC_MILLIS_RE.fullmatch(value):
        _fail("invalid_timing_data")
    try:
        return dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(
            tzinfo=dt.timezone.utc
        )
    except ValueError:
        _fail("invalid_timing_data")


def _duration_ms(start_ts: str, end_ts: str) -> int:
    value = int((_parse_timestamp(end_ts) - _parse_timestamp(start_ts)).total_seconds() * 1000)
    if value < 0:
        _fail("invalid_timing_data")
    return value


def _canonical_json(value: Any) -> str:
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        )
    except (TypeError, ValueError, RecursionError):
        _fail("invalid_timing_data")


def _strict_json_loads(
    value: str,
    error_code: str,
    *,
    constant_error_code: str | None = None,
) -> Any:
    def reject_constant(_: str) -> None:
        _fail(constant_error_code or error_code)

    try:
        parsed = json.loads(value, parse_constant=reject_constant)
        json.dumps(parsed, allow_nan=False)
        return parsed
    except TimingError:
        raise
    except json.JSONDecodeError:
        _fail(error_code)
    except ValueError:
        _fail(constant_error_code or error_code)
    except (TypeError, RecursionError):
        _fail(error_code)


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _reject_path_identifier(value: Any) -> str:
    if not isinstance(value, str) or not value:
        _fail("invalid_target_package")
    if value in {".", ".."} or "/" in value or "\\" in value or os.path.isabs(value):
        _fail("invalid_target_package")
    return value


def _rc_regex(rc_naming: str | None) -> re.Pattern[str]:
    if rc_naming is None or rc_naming == "R{NNN}":
        base = r"R\d{3}"
    elif isinstance(rc_naming, str) and "{NNN}" in rc_naming:
        base = re.escape(rc_naming).replace(re.escape("{NNN}"), r"\d{3}")
    elif isinstance(rc_naming, str) and rc_naming:
        try:
            base = f"(?:{rc_naming})"
            re.compile(base)
        except re.error:
            _fail("invalid_target_package")
    else:
        _fail("invalid_target_package")
    return re.compile(rf"^(?:{base})(?:-PATCH\d{{2}})?$")


def _safe_rc_naming_pattern(prefix: Any, digits: Any) -> str:
    if (
        not isinstance(prefix, str)
        or not prefix
        or len(prefix) > MAX_RC_PREFIX_LENGTH
        or "/" in prefix
        or "\\" in prefix
        or not _is_int(digits)
        or digits <= 0
        or digits > 12
    ):
        _fail("invalid_target_package")
    return rf"{re.escape(prefix)}\d{{{digits}}}"


def _lstat(path: Path) -> os.stat_result:
    try:
        return path.lstat()
    except OSError:
        _fail("invalid_target_package")


def _require_directory(path: Path) -> None:
    info = _lstat(path)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        _fail("invalid_target_package")


def _require_regular_file(path: Path) -> None:
    info = _lstat(path)
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        _fail("invalid_target_package")


def _parse_list(value: str) -> tuple[str, ...]:
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    if not value.strip():
        return ()
    return tuple(item.strip().strip("'\"`") for item in value.split(",") if item.strip())


def _parse_tasks(path: Path, rc_id: str) -> tuple[tuple[str, ...], dict[str, TaskFact]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        _fail("invalid_target_package")

    ordered: list[str] = []
    raw: dict[str, dict[str, Any]] = {}
    current: str | None = None
    prefix = f"{rc_id}-"
    for line in lines:
        heading = TASK_HEADING_RE.match(line)
        if heading:
            candidate = heading.group(1)
            current = candidate if candidate.startswith(prefix) else None
            if current is not None:
                _reject_path_identifier(current)
                if current in raw:
                    _fail("invalid_target_package")
                ordered.append(current)
                raw[current] = {"status": "pending", "dependencies": ()}
            continue
        if current is None:
            continue
        stripped = line.strip()
        if stripped.startswith("- status:"):
            raw[current]["status"] = stripped.split(":", 1)[1].strip().lower()
        elif stripped.startswith("- depends_on:"):
            raw[current]["dependencies"] = _parse_list(stripped.split(":", 1)[1])

    if not ordered:
        _fail("invalid_target_package")
    facts = {
        task_id: TaskFact(
            task_id=task_id,
            status=str(raw[task_id]["status"]),
            dependencies=tuple(raw[task_id]["dependencies"]),
        )
        for task_id in ordered
    }
    return tuple(ordered), facts


def _parse_checkpoint(path: Path) -> dict[str, str | None] | None:
    if not path.exists():
        return None
    _require_regular_file(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        _fail("invalid_checkpoint")
    result: dict[str, str | None] = {}
    for key in ("active_task", "next_pending", "blocked_task", "blocked_reason"):
        match = re.search(rf"(?m)^(?:-\s*)?{key}:\s*(.*?)\s*$", text)
        if not match:
            _fail("invalid_checkpoint")
        value = match.group(1).strip().strip("'\"")
        result[key] = None if value.lower() in {"", "none", "null"} else value
    return result


def resolve_context(
    root: Path | str,
    rc_id: str,
    task_id: str | None = None,
    rc_naming: str | None = None,
) -> TimingContext:
    _reject_path_identifier(rc_id)
    if not _rc_regex(rc_naming).fullmatch(rc_id):
        _fail("invalid_target_package")
    if task_id is not None:
        _reject_path_identifier(task_id)
        if not task_id.startswith(f"{rc_id}-"):
            _fail("invalid_target_package")

    root_path = Path(root)
    if not root_path.exists() or not root_path.is_dir():
        _fail("invalid_target_package")
    try:
        canonical_root = root_path.resolve(strict=True)
    except OSError:
        _fail("invalid_target_package")

    dev_flow = canonical_root / ".dev-flow"
    if dev_flow.exists() or dev_flow.is_symlink():
        _require_directory(dev_flow)
    rc_dir = dev_flow / rc_id
    if not rc_dir.exists() and not rc_dir.is_symlink():
        _fail("target_not_found")
    _require_directory(rc_dir)

    try:
        task_candidates = [
            child
            for child in rc_dir.iterdir()
            if child.name.endswith("-tasks.md")
        ]
    except OSError:
        _fail("invalid_target_package")
    if len(task_candidates) != 1:
        _fail("invalid_target_package")
    tasks_path = task_candidates[0]
    _require_regular_file(tasks_path)

    evidence_dir = rc_dir / "evidence"
    _require_directory(evidence_dir)
    ledger_path = evidence_dir / "stage-timing-ledger.json"
    if ledger_path.exists() or ledger_path.is_symlink():
        _require_regular_file(ledger_path)

    tasks_source = tasks_path.relative_to(canonical_root).as_posix()
    inventory, facts = _parse_tasks(tasks_path, rc_id)
    snapshot = _freeze_snapshot(inventory, facts, tasks_source)
    if task_id is not None and task_id not in snapshot.task_facts:
        _fail("target_not_found")
    return TimingContext(
        root=canonical_root,
        rc_id=rc_id,
        rc_dir=rc_dir,
        tasks_path=tasks_path,
        evidence_dir=evidence_dir,
        ledger_path=ledger_path,
        snapshot=snapshot,
        checkpoint=None,
        task_id=task_id,
    )


def _validate_record(record: Any) -> None:
    required = {
        "sequence",
        "phase",
        "start_ts",
        "end_ts",
        "duration_ms",
        "status",
        "quality_outcome",
        "subagent_execution_id",
        "retry_of_sequence",
        "superseded_by_sequence",
    }
    if not isinstance(record, dict) or not required.issubset(record):
        _fail("invalid_timing_data")
    if not _is_int(record["sequence"]) or record["sequence"] <= 0:
        _fail("invalid_timing_data")
    if record["phase"] not in PHASES or record["status"] not in RECORD_STATUSES:
        _fail("invalid_timing_data")
    if record["quality_outcome"] not in {None, "pass", "fail"}:
        _fail("invalid_timing_data")
    for key in ("retry_of_sequence", "superseded_by_sequence"):
        if record[key] is not None and (not _is_int(record[key]) or record[key] <= 0):
            _fail("invalid_timing_data")
        if record[key] == record["sequence"]:
            _fail("invalid_timing_data")
    execution_id = record["subagent_execution_id"]
    if execution_id is not None and (
        not isinstance(execution_id, str)
        or not execution_id
        or record["phase"] not in SUBAGENT_PHASES
    ):
        _fail("invalid_timing_data")

    status_value = record["status"]
    if status_value == "incomplete":
        _parse_timestamp(record["start_ts"])
        if record["end_ts"] is not None or record["duration_ms"] is not None:
            _fail("invalid_timing_data")
        if record["quality_outcome"] is not None:
            _fail("invalid_timing_data")
    elif status_value == "skipped":
        if any(record[key] is not None for key in ("start_ts", "end_ts", "duration_ms")):
            _fail("invalid_timing_data")
        if record["quality_outcome"] is not None:
            _fail("invalid_timing_data")
    else:
        if not _is_int(record["duration_ms"]) or record["duration_ms"] < 0:
            _fail("invalid_timing_data")
        if _duration_ms(record["start_ts"], record["end_ts"]) != record["duration_ms"]:
            _fail("invalid_timing_data")
        if status_value != "succeeded" and record["quality_outcome"] is not None:
            _fail("invalid_timing_data")


def _validate_run(run: Any) -> None:
    required = {"task_id", "run_id", "attempt", "run_status", "records"}
    if not isinstance(run, dict) or not required.issubset(run):
        _fail("invalid_timing_data")
    if not isinstance(run["task_id"], str) or not run["task_id"]:
        _fail("invalid_timing_data")
    if not isinstance(run["run_id"], str) or not run["run_id"]:
        _fail("invalid_timing_data")
    if not _is_int(run["attempt"]) or run["attempt"] <= 0:
        _fail("invalid_timing_data")
    if run["run_status"] not in RUN_STATUSES or not isinstance(run["records"], list):
        _fail("invalid_timing_data")
    expected_run_id = re.compile(
        rf"^{re.escape(run['task_id'])}-a{run['attempt']}-"
        rf"\d{{8}}T\d{{9}}Z-[0-9a-f]{{12}}$"
    )
    if not expected_run_id.fullmatch(run["run_id"]):
        _fail("invalid_timing_data")

    sequences: dict[int, dict[str, Any]] = {}
    active = 0
    for expected_sequence, record in enumerate(run["records"], start=1):
        _validate_record(record)
        sequence = record["sequence"]
        if sequence != expected_sequence or sequence in sequences:
            _fail("invalid_timing_data")
        sequences[sequence] = record
        if record["status"] == "incomplete":
            active += 1
    if active > 1:
        _fail("invalid_timing_data")
    if run["run_status"] != "in_progress" and active:
        _fail("invalid_timing_data")

    for record in sequences.values():
        retry_of = record["retry_of_sequence"]
        superseded_by = record["superseded_by_sequence"]
        if retry_of is not None:
            target = sequences.get(retry_of)
            if (
                target is None
                or retry_of >= record["sequence"]
                or target["phase"] != record["phase"]
                or target["superseded_by_sequence"] != record["sequence"]
                or not (
                    target["status"] == "failed"
                    or (
                        target["status"] == "succeeded"
                        and target["quality_outcome"] == "fail"
                    )
                )
            ):
                _fail("invalid_timing_data")
        if superseded_by is not None:
            replacement = sequences.get(superseded_by)
            if (
                replacement is None
                or replacement["phase"] != record["phase"]
                or replacement["retry_of_sequence"] != record["sequence"]
            ):
                _fail("invalid_timing_data")


def validate_ledger(data: dict[str, Any], system_version: str) -> None:
    _canonical_json(data)
    system_semver = _parse_semver(system_version)
    required = {
        "schema_version",
        "xlfoundry_version",
        "rc_id",
        "tasks_source",
        "expected_task_ids",
        "runs",
        "operations",
    }
    if not isinstance(data, dict) or not required.issubset(data):
        _fail("invalid_timing_data")
    if not _is_int(data["schema_version"]):
        _fail("invalid_timing_data")
    ledger_semver = _parse_semver(data["xlfoundry_version"])
    if not isinstance(data["rc_id"], str) or not data["rc_id"]:
        _fail("invalid_timing_data")
    if not isinstance(data["tasks_source"], str) or not data["tasks_source"]:
        _fail("invalid_timing_data")
    expected = data["expected_task_ids"]
    if (
        not isinstance(expected, list)
        or any(not isinstance(item, str) or not item for item in expected)
        or len(expected) != len(set(expected))
    ):
        _fail("invalid_timing_data")
    if not isinstance(data["runs"], list) or not isinstance(data["operations"], list):
        _fail("invalid_timing_data")

    run_ids: set[str] = set()
    attempts: set[tuple[str, int]] = set()
    last_attempt_by_task: dict[str, int] = {}
    for run in data["runs"]:
        _validate_run(run)
        if run["run_id"] in run_ids or (run["task_id"], run["attempt"]) in attempts:
            _fail("invalid_timing_data")
        expected_attempt = last_attempt_by_task.get(run["task_id"], 0) + 1
        if run["attempt"] != expected_attempt:
            _fail("invalid_timing_data")
        run_ids.add(run["run_id"])
        attempts.add((run["task_id"], run["attempt"]))
        last_attempt_by_task[run["task_id"]] = run["attempt"]

    operation_ids: set[str] = set()
    for operation in data["operations"]:
        if not isinstance(operation, dict) or not {
            "operation_id",
            "task_id",
            "action",
            "payload_sha256",
            "result",
        }.issubset(operation):
            _fail("invalid_timing_data")
        operation_id = operation["operation_id"]
        result = operation.get("result")
        if (
            not isinstance(operation_id, str)
            or not OPERATION_ID_RE.fullmatch(operation_id)
            or operation_id in operation_ids
            or not isinstance(operation["task_id"], str)
            or operation["action"] not in ACTIONS
            or not isinstance(operation["payload_sha256"], str)
            or not HEX_64_RE.fullmatch(operation["payload_sha256"])
            or (
                "caller_semantic_sha256" in operation
                and (
                    not isinstance(operation["caller_semantic_sha256"], str)
                    or not HEX_64_RE.fullmatch(operation["caller_semantic_sha256"])
                )
            )
            or not isinstance(result, dict)
            or set(result) != {"result_code", "data", "warnings"}
            or not isinstance(result["result_code"], str)
            or not result["result_code"]
            or not isinstance(result["data"], dict)
            or not isinstance(result["warnings"], list)
            or any(not isinstance(item, dict) for item in result["warnings"])
        ):
            _fail("invalid_timing_data")
        operation_ids.add(operation_id)

    if data["schema_version"] != SCHEMA_VERSION or ledger_semver[0] != system_semver[0]:
        _fail("invalid_timing_version")


def _initial_ledger(ctx: TimingContext, system_version: str) -> dict[str, Any]:
    _parse_semver(system_version)
    return {
        "schema_version": SCHEMA_VERSION,
        "xlfoundry_version": system_version,
        "rc_id": ctx.rc_id,
        "tasks_source": ctx.tasks_source,
        "expected_task_ids": list(ctx.inventory),
        "runs": [],
        "operations": [],
    }


def _read_ledger(path: Path) -> dict[str, Any]:
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = -1
    try:
        try:
            before = path.lstat()
        except OSError:
            _fail("invalid_target_package")
        if stat.S_ISLNK(before.st_mode) or not stat.S_ISREG(before.st_mode):
            _fail("invalid_target_package")
        try:
            fd = os.open(path, flags)
        except OSError:
            _fail("invalid_target_package")
        after = os.fstat(fd)
        if (
            not stat.S_ISREG(after.st_mode)
            or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)
        ):
            _fail("invalid_target_package")
        with os.fdopen(fd, "r", encoding="utf-8") as handle:
            fd = -1
            value = _strict_json_loads(handle.read(), "invalid_timing_data")
    except TimingError:
        raise
    except (OSError, UnicodeError):
        _fail("invalid_timing_data")
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
    if not isinstance(value, dict):
        _fail("invalid_timing_data")
    return value


def _validate_temp_file(path: Path, system_version: str) -> None:
    validate_ledger(_read_ledger(path), system_version)


def _write_temp_json(handle: Any, ledger: dict[str, Any]) -> None:
    json.dump(
        ledger,
        handle,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def _flush_temp(handle: Any) -> None:
    handle.flush()


def _open_temp_handle(fd: int) -> Any:
    return os.fdopen(fd, "w", encoding="utf-8")


def _persist_ledger(ctx: TimingContext, ledger: dict[str, Any], system_version: str) -> None:
    fd = -1
    temp_path: Path | None = None
    try:
        fd, raw_path = tempfile.mkstemp(
            prefix=".stage-timing-ledger.", suffix=".tmp", dir=ctx.evidence_dir
        )
        temp_path = Path(raw_path)
        with _open_temp_handle(fd) as handle:
            fd = -1
            _write_temp_json(handle, ledger)
            _flush_temp(handle)
            os.fsync(handle.fileno())
        _validate_temp_file(temp_path, system_version)
        os.replace(temp_path, ctx.ledger_path)
        temp_path = None
    except TimingError:
        _fail("timing_persist_failed")
    except (OSError, TypeError, ValueError):
        _fail("timing_persist_failed")
    finally:
        if fd >= 0:
            os.close(fd)
        if temp_path is not None:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                pass


def _open_lock(ctx: TimingContext) -> int:
    temp_root = Path(os.environ.get("TMPDIR") or tempfile.gettempdir())
    try:
        temp_root_info = temp_root.lstat()
    except OSError:
        _fail("timing_persist_failed")
    if stat.S_ISLNK(temp_root_info.st_mode) or not stat.S_ISDIR(temp_root_info.st_mode):
        _fail("timing_persist_failed")
    digest = _sha256_text(str(ctx.ledger_path))
    lock_path = temp_root / f"xlfoundry-timing-{digest}.lock"
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = -1
    try:
        fd = os.open(lock_path, flags, 0o600)
        before = lock_path.lstat()
        after = os.fstat(fd)
        if (
            stat.S_ISLNK(before.st_mode)
            or not stat.S_ISREG(before.st_mode)
            or not stat.S_ISREG(after.st_mode)
            or (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino)
        ):
            _fail("timing_persist_failed")
        return fd
    except TimingError:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        raise
    except OSError:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        _fail("timing_persist_failed")


def _is_completed(status_value: str) -> bool:
    return status_value in {"completed", "complete", "done", "pass"} or "完成" in status_value


def _is_blocked(status_value: str) -> bool:
    return status_value == "blocked" or "阻塞" in status_value


def _select_candidate(ctx: TimingContext) -> str:
    if ctx.checkpoint is None:
        candidate = next(
            (
                task_id
                for task_id in ctx.inventory
                if not _is_completed(ctx.task_facts[task_id].status)
                and not _is_blocked(ctx.task_facts[task_id].status)
                and all(
                    dependency in ctx.task_facts
                    and _is_completed(ctx.task_facts[dependency].status)
                    for dependency in ctx.task_facts[task_id].dependencies
                )
            ),
            None,
        )
        if candidate is None:
            _fail("no_pending_task")
    else:
        active = ctx.checkpoint["active_task"]
        next_pending = ctx.checkpoint["next_pending"]
        blocked = ctx.checkpoint["blocked_task"]
        reason = ctx.checkpoint["blocked_reason"]
        if (blocked is None) != (reason is None):
            _fail("invalid_checkpoint")
        if active is not None and next_pending != active:
            _fail("invalid_checkpoint")
        candidate = active if active is not None else next_pending
        if candidate is not None and candidate == blocked:
            _fail("invalid_checkpoint")
        if candidate is None:
            _fail("checkpoint_blocked" if blocked is not None else "no_pending_task")

    fact = ctx.task_facts.get(candidate)
    if fact is None or _is_completed(fact.status) or _is_blocked(fact.status):
        _fail("invalid_checkpoint")
    if any(
        dependency not in ctx.task_facts
        or not _is_completed(ctx.task_facts[dependency].status)
        for dependency in fact.dependencies
    ):
        _fail("invalid_checkpoint")
    if ctx.task_id is not None and ctx.task_id != candidate:
        _fail("invalid_checkpoint")
    return candidate


def _current_facts(
    ctx: TimingContext,
) -> tuple[tuple[str, ...], dict[str, TaskFact], str]:
    try:
        candidates = [
            child
            for child in ctx.rc_dir.iterdir()
            if child.name.endswith("-tasks.md")
        ]
    except OSError:
        _fail("invalid_target_package")
    if len(candidates) != 1 or candidates[0] != ctx.tasks_path:
        _fail("invalid_target_package")
    _require_regular_file(candidates[0])
    inventory, facts = _parse_tasks(candidates[0], ctx.rc_id)
    return inventory, facts, candidates[0].relative_to(ctx.root).as_posix()


def _reconcile(
    ledger: dict[str, Any], ctx: TimingContext, persist: bool
) -> TimingSnapshot:
    if persist:
        inventory, facts, tasks_source = _current_facts(ctx)
        snapshot = _freeze_snapshot(inventory, facts, tasks_source)
    else:
        snapshot = ctx.snapshot
    current = set(snapshot.inventory)
    for run in ledger["runs"]:
        if run["task_id"] not in current and run["run_status"] == "in_progress":
            _fail("timing_resume_conflict")
    if persist:
        ledger["expected_task_ids"] = list(snapshot.inventory)
        ledger["tasks_source"] = snapshot.tasks_source
    return snapshot


def _reject_multiple_active_lineages(ledger: dict[str, Any]) -> None:
    active_by_task: dict[str, int] = {}
    for run in ledger["runs"]:
        if run["run_status"] != "in_progress":
            continue
        task_id = run["task_id"]
        active_by_task[task_id] = active_by_task.get(task_id, 0) + 1
        if active_by_task[task_id] > 1:
            _fail("timing_resume_conflict")


def _find_run(ledger: dict[str, Any], run_id: str) -> dict[str, Any]:
    matches = [run for run in ledger["runs"] if run["run_id"] == run_id]
    if len(matches) != 1:
        _fail("invalid_timing_data")
    return matches[0]


def _find_record(run: dict[str, Any], sequence: int) -> dict[str, Any]:
    matches = [record for record in run["records"] if record["sequence"] == sequence]
    if len(matches) != 1:
        _fail("invalid_timing_data")
    return matches[0]


def _operation_result(code: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"result_code": code, "data": data, "warnings": []}


def _compact_timestamp(timestamp: str) -> str:
    parsed = _parse_timestamp(timestamp)
    return parsed.strftime("%Y%m%dT%H%M%S") + f"{parsed.microsecond // 1000:03d}Z"


def _new_record(
    sequence: int,
    phase: str,
    *,
    start_ts: str | None,
    status_value: str,
    retry_of: int | None = None,
) -> dict[str, Any]:
    return {
        "sequence": sequence,
        "phase": phase,
        "start_ts": start_ts,
        "end_ts": None,
        "duration_ms": None,
        "status": status_value,
        "quality_outcome": None,
        "subagent_execution_id": None,
        "retry_of_sequence": retry_of,
        "superseded_by_sequence": None,
    }


def _apply_action(
    ledger: dict[str, Any],
    ctx: TimingContext,
    task_id: str,
    operation_id: str,
    action: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    if action == "begin_run":
        start_ts = payload.get("start_ts")
        mode = payload.get("mode")
        _parse_timestamp(start_ts)
        if mode not in {"resume_or_create", "new_attempt"}:
            _fail("invalid_timing_data")
        runs = [run for run in ledger["runs"] if run["task_id"] == task_id]
        if any(
            run["task_id"] != task_id and run["run_status"] == "in_progress"
            for run in ledger["runs"]
        ):
            _fail("timing_resume_conflict")
        latest = max(runs, key=lambda run: run["attempt"], default=None)
        if mode == "new_attempt" and (
            latest is None or latest["run_status"] != "in_progress"
        ):
            _fail("invalid_timing_data")
        if latest is not None and latest["run_status"] == "in_progress":
            if mode == "resume_or_create":
                return _operation_result(
                    "run_resumed",
                    {
                        "task_id": task_id,
                        "run_id": latest["run_id"],
                        "attempt": latest["attempt"],
                        "run_status": latest["run_status"],
                    },
                )
            for record in latest["records"]:
                if record["status"] == "incomplete":
                    record["end_ts"] = start_ts
                    record["duration_ms"] = _duration_ms(record["start_ts"], start_ts)
                    record["status"] = "failed"
            latest["run_status"] = "interrupted"
        attempt = max((run["attempt"] for run in runs), default=0) + 1
        run_id = (
            f"{task_id}-a{attempt}-{_compact_timestamp(start_ts)}-"
            f"{_sha256_text(operation_id)[:12]}"
        )
        run = {
            "task_id": task_id,
            "run_id": run_id,
            "attempt": attempt,
            "run_status": "in_progress",
            "records": [],
        }
        ledger["runs"].append(run)
        return _operation_result(
            "run_started",
            {
                "task_id": task_id,
                "run_id": run_id,
                "attempt": attempt,
                "run_status": "in_progress",
            },
        )

    run_id = payload.get("run_id")
    if not isinstance(run_id, str):
        _fail("invalid_timing_data")
    run = _find_run(ledger, run_id)
    if run["task_id"] != task_id or run["run_status"] != "in_progress":
        _fail("invalid_timing_data")

    if action == "begin_phase":
        phase = payload.get("phase")
        start_ts = payload.get("start_ts")
        retry_of = payload.get("retry_of_sequence")
        if phase not in PHASES:
            _fail("invalid_timing_data")
        _parse_timestamp(start_ts)
        if retry_of is not None and (not _is_int(retry_of) or retry_of <= 0):
            _fail("invalid_timing_data")
        active = [record for record in run["records"] if record["status"] == "incomplete"]
        target: dict[str, Any] | None = None
        if retry_of is None:
            if active:
                _fail("invalid_timing_data")
        else:
            target = _find_record(run, retry_of)
            if (
                target["phase"] != phase
                or target["superseded_by_sequence"] is not None
                or not (
                    target["status"] == "incomplete"
                    or (
                        target["status"] == "succeeded"
                        and target["quality_outcome"] == "fail"
                    )
                )
            ):
                _fail("invalid_timing_data")
            if target["status"] == "incomplete":
                if len(active) != 1 or active[0] is not target:
                    _fail("invalid_timing_data")
                target["end_ts"] = start_ts
                target["duration_ms"] = _duration_ms(target["start_ts"], start_ts)
                target["status"] = "failed"
            elif active:
                _fail("invalid_timing_data")
        sequence = max((record["sequence"] for record in run["records"]), default=0) + 1
        record = _new_record(
            sequence,
            phase,
            start_ts=start_ts,
            status_value="incomplete",
            retry_of=retry_of,
        )
        if target is not None:
            target["superseded_by_sequence"] = sequence
        run["records"].append(record)
        return _operation_result(
            "phase_started",
            {"run_id": run_id, "sequence": sequence, "phase": phase, "start_ts": start_ts},
        )

    if action == "end_phase":
        sequence = payload.get("sequence")
        end_ts = payload.get("end_ts")
        status_value = payload.get("status")
        outcome = payload.get("quality_outcome")
        execution_id = payload.get("subagent_execution_id")
        if not _is_int(sequence) or status_value not in {"succeeded", "failed", "blocked"}:
            _fail("invalid_timing_data")
        record = _find_record(run, sequence)
        if record["status"] != "incomplete":
            _fail("invalid_timing_data")
        _parse_timestamp(end_ts)
        if status_value == "succeeded":
            if outcome not in {None, "pass", "fail"}:
                _fail("invalid_timing_data")
        elif outcome is not None:
            _fail("invalid_timing_data")
        if execution_id is not None and (
            not isinstance(execution_id, str)
            or not execution_id
            or record["phase"] not in SUBAGENT_PHASES
        ):
            _fail("invalid_timing_data")
        record["end_ts"] = end_ts
        record["duration_ms"] = _duration_ms(record["start_ts"], end_ts)
        record["status"] = status_value
        record["quality_outcome"] = outcome
        record["subagent_execution_id"] = execution_id
        if status_value in {"failed", "blocked"}:
            run["run_status"] = status_value
        return _operation_result(
            f"phase_{status_value}",
            {
                "run_id": run_id,
                "sequence": sequence,
                "phase": record["phase"],
                "status": status_value,
                "duration_ms": record["duration_ms"],
            },
        )

    if action == "skip_phase":
        phase = payload.get("phase")
        if phase not in PHASES or any(
            record["phase"] == phase for record in run["records"]
        ) or any(record["status"] == "incomplete" for record in run["records"]):
            _fail("invalid_timing_data")
        sequence = max((record["sequence"] for record in run["records"]), default=0) + 1
        run["records"].append(
            _new_record(sequence, phase, start_ts=None, status_value="skipped")
        )
        return _operation_result(
            "phase_skipped",
            {"run_id": run_id, "sequence": sequence, "phase": phase, "status": "skipped"},
        )

    if action == "finish_run":
        run_status = payload.get("run_status")
        if run_status not in TERMINAL_RUN_STATUSES or any(
            record["status"] == "incomplete" for record in run["records"]
        ):
            _fail("invalid_timing_data")
        if run_status == "succeeded":
            latest_by_phase: dict[str, dict[str, Any]] = {}
            for record in run["records"]:
                if record["superseded_by_sequence"] is None:
                    latest_by_phase[record["phase"]] = record
            if any(
                record["status"] not in {"succeeded", "skipped"}
                or (
                    record["status"] == "succeeded"
                    and record["quality_outcome"] == "fail"
                )
                for record in latest_by_phase.values()
            ):
                _fail("invalid_timing_data")
        run["run_status"] = run_status
        return _operation_result(
            "run_finished",
            {"run_id": run_id, "run_status": run_status, "attempt": run["attempt"]},
        )

    _fail("invalid_timing_data")


def _mutate_atomic_core(
    ctx: TimingContext,
    *,
    operation_id: str,
    action: str,
    system_version: str,
    task_id: str | None,
    payload_factory: Callable[[], dict[str, Any]],
    payload_digest: str | None = None,
    caller_semantic_digest: str | None = None,
) -> dict[str, Any]:
    if (
        not isinstance(operation_id, str)
        or not OPERATION_ID_RE.fullmatch(operation_id)
        or action not in ACTIONS
    ):
        _fail("invalid_timing_data")
    _parse_semver(system_version)
    if action == "begin_run" and task_id is None:
        task_id = ctx.task_id
    elif not isinstance(task_id, str) or task_id not in ctx.task_facts:
        _fail("target_not_found")
    if caller_semantic_digest is not None and not HEX_64_RE.fullmatch(
        caller_semantic_digest
    ):
        _fail("invalid_timing_data")

    lock_fd = _open_lock(ctx)
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
        except OSError:
            _fail("timing_persist_failed")
        _require_directory(ctx.rc_dir)
        _require_directory(ctx.evidence_dir)
        if ctx.ledger_path.exists() or ctx.ledger_path.is_symlink():
            ledger = _read_ledger(ctx.ledger_path)
            validate_ledger(ledger, system_version)
            if ledger["rc_id"] != ctx.rc_id:
                _fail("invalid_timing_data")
        else:
            ledger = _initial_ledger(ctx, system_version)

        for operation in ledger["operations"]:
            if operation["operation_id"] != operation_id:
                continue
            receipt_matches = (
                operation.get("caller_semantic_sha256") == caller_semantic_digest
                if caller_semantic_digest is not None
                else operation["payload_sha256"] == payload_digest
            )
            if (
                (task_id is None or operation["task_id"] == task_id)
                and operation["action"] == action
                and receipt_matches
            ):
                return copy.deepcopy(operation["result"])
            _fail("invalid_timing_data")

        payload = payload_factory()
        if not isinstance(payload, dict) or payload.get("system_version") != system_version:
            _fail("invalid_timing_data")
        actual_payload_digest = _sha256_text(
            _canonical_json({"action": action, "payload": payload})
        )
        if payload_digest is not None and actual_payload_digest != payload_digest:
            _fail("invalid_timing_data")

        _reject_multiple_active_lineages(ledger)
        current_snapshot = _reconcile(ledger, ctx, persist=True)
        if task_id is not None and task_id not in current_snapshot.task_facts:
            _fail("target_not_found")
        if action == "begin_run":
            refreshed = dataclasses.replace(
                ctx,
                snapshot=current_snapshot,
                checkpoint=_parse_checkpoint(
                    ctx.evidence_dir / "execute-checkpoint.md"
                ),
            )
            selected_task = _select_candidate(refreshed)
            if task_id is not None and selected_task != task_id:
                _fail("invalid_checkpoint")
            task_id = selected_task
        if not isinstance(task_id, str):
            _fail("invalid_timing_data")
        version_warnings = _version_warning(ledger["xlfoundry_version"], system_version)
        ledger["xlfoundry_version"] = system_version
        result = _apply_action(ledger, ctx, task_id, operation_id, action, payload)
        result["warnings"] = version_warnings
        receipt = {
            "operation_id": operation_id,
            "task_id": task_id,
            "action": action,
            "payload_sha256": actual_payload_digest,
            "result": copy.deepcopy(result),
        }
        if caller_semantic_digest is not None:
            receipt["caller_semantic_sha256"] = caller_semantic_digest
        ledger["operations"].append(receipt)
        validate_ledger(ledger, system_version)
        _persist_ledger(ctx, ledger, system_version)
        return result
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(lock_fd)
        except OSError:
            pass


def mutate_atomic(
    ctx: TimingContext,
    *,
    operation_id: str,
    action: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        _fail("invalid_timing_data")
    system_version = payload.get("system_version")
    task_id = payload.get("task_id")
    payload_digest = _sha256_text(
        _canonical_json({"action": action, "payload": payload})
    )
    return _mutate_atomic_core(
        ctx,
        operation_id=operation_id,
        action=action,
        system_version=system_version,
        task_id=task_id,
        payload_factory=lambda: payload,
        payload_digest=payload_digest,
    )


def begin_run(
    ctx: TimingContext,
    *,
    operation_id: str,
    system_version: str,
    start_ts: str,
    mode: str = "resume_or_create",
) -> dict[str, Any]:
    return mutate_atomic(
        ctx,
        operation_id=operation_id,
        action="begin_run",
        payload={
            "system_version": system_version,
            "start_ts": start_ts,
            "mode": mode,
        },
    )


def begin_phase(
    ctx: TimingContext,
    *,
    operation_id: str,
    system_version: str,
    run_id: str,
    phase: str,
    start_ts: str,
    retry_of_sequence: int | None = None,
) -> dict[str, Any]:
    task_id = ctx.task_id
    if task_id is None:
        _fail("invalid_timing_data")
    return mutate_atomic(
        ctx,
        operation_id=operation_id,
        action="begin_phase",
        payload={
            "task_id": task_id,
            "system_version": system_version,
            "run_id": run_id,
            "phase": phase,
            "start_ts": start_ts,
            "retry_of_sequence": retry_of_sequence,
        },
    )


def end_phase(
    ctx: TimingContext,
    *,
    operation_id: str,
    system_version: str,
    run_id: str,
    sequence: int,
    end_ts: str,
    status: str,
    quality_outcome: str | None = None,
    subagent_execution_id: str | None = None,
) -> dict[str, Any]:
    task_id = ctx.task_id
    if task_id is None:
        _fail("invalid_timing_data")
    return mutate_atomic(
        ctx,
        operation_id=operation_id,
        action="end_phase",
        payload={
            "task_id": task_id,
            "system_version": system_version,
            "run_id": run_id,
            "sequence": sequence,
            "end_ts": end_ts,
            "status": status,
            "quality_outcome": quality_outcome,
            "subagent_execution_id": subagent_execution_id,
        },
    )


def skip_phase(
    ctx: TimingContext,
    *,
    operation_id: str,
    system_version: str,
    run_id: str,
    phase: str,
) -> dict[str, Any]:
    task_id = ctx.task_id
    if task_id is None:
        _fail("invalid_timing_data")
    return mutate_atomic(
        ctx,
        operation_id=operation_id,
        action="skip_phase",
        payload={
            "task_id": task_id,
            "system_version": system_version,
            "run_id": run_id,
            "phase": phase,
        },
    )


def finish_run(
    ctx: TimingContext,
    *,
    operation_id: str,
    system_version: str,
    run_id: str,
    run_status: str,
) -> dict[str, Any]:
    task_id = ctx.task_id
    if task_id is None:
        _fail("invalid_timing_data")
    return mutate_atomic(
        ctx,
        operation_id=operation_id,
        action="finish_run",
        payload={
            "task_id": task_id,
            "system_version": system_version,
            "run_id": run_id,
            "run_status": run_status,
        },
    )


def _version_warning(ledger_version: str, system_version: str) -> list[dict[str, Any]]:
    return (
        []
        if ledger_version == system_version
        else [
            {
                "code": "version_mismatch_warning",
                "ledger_version": ledger_version,
                "system_version": system_version,
            }
        ]
    )


def _anomaly_warnings(
    runs: list[dict[str, Any]], task_ids: set[str]
) -> list[dict[str, Any]]:
    warnings = [
        {
            "code": "execution_anomaly",
            "task_id": run["task_id"],
            "run_id": run["run_id"],
            "sequence": record["sequence"],
            "phase": record["phase"],
            "status": record["status"],
        }
        for run in runs
        if run["task_id"] in task_ids
        for record in run["records"]
        if record["status"] in {"failed", "blocked"}
    ]
    return sorted(
        warnings,
        key=lambda item: (
            item["task_id"],
            item["run_id"],
            item["sequence"],
            item["phase"],
            item["status"],
        ),
    )


def _task_report(
    ledger: dict[str, Any], task_id: str, warnings: list[dict[str, Any]]
) -> dict[str, Any]:
    runs = [run for run in ledger["runs"] if run["task_id"] == task_id]
    records = [
        dict(record, run_id=run["run_id"], attempt=run["attempt"])
        for run in runs
        for record in run["records"]
    ]
    if not records:
        return _operation_result("no_timing_data", {"scope": "task", "task_id": task_id}) | {
            "warnings": warnings
        }
    incomplete = any(record["status"] == "incomplete" for record in records)
    measured = [record for record in records if record["status"] in MEASURED_STATUSES]
    total = sum(record["duration_ms"] for record in measured)
    if incomplete:
        code = "partial_data"
    elif not measured:
        code = "no_measured_duration"
    elif total == 0:
        code = "zero_measured_duration"
    else:
        code = "report_ready"
    max_duration = max((record["duration_ms"] for record in measured), default=None)
    output_records = []
    for record in records:
        item = copy.deepcopy(record)
        if code == "report_ready" and record["status"] in MEASURED_STATUSES:
            item["percent"] = record["duration_ms"] / total
            item["slowest"] = record["duration_ms"] == max_duration
        else:
            item["percent"] = None
            item["slowest"] = None
        output_records.append(item)
    if code in {"partial_data", "zero_measured_duration", "report_ready"}:
        warnings += _anomaly_warnings(runs, {task_id})
    return {
        "result_code": code,
        "data": {
            "scope": "task",
            "task_id": task_id,
            "measured_duration_ms": total,
            "records": output_records,
        },
        "warnings": warnings,
    }


def _rc_report(
    ledger: dict[str, Any], expected: tuple[str, ...], warnings: list[dict[str, Any]]
) -> dict[str, Any]:
    expected_set = set(expected)
    runs = [run for run in ledger["runs"] if run["task_id"] in expected_set]
    records_by_task: dict[str, list[dict[str, Any]]] = {
        task_id: [] for task_id in expected
    }
    for run in runs:
        records_by_task[run["task_id"]].extend(run["records"])
    if not any(records_by_task.values()):
        return {
            "result_code": "no_timing_data",
            "data": {
                "scope": "rc",
                "rc_id": ledger["rc_id"],
                "missing_task_ids": list(expected),
            },
            "warnings": warnings,
        }
    missing = [task_id for task_id, records in records_by_task.items() if not records]
    incomplete = any(
        record["status"] == "incomplete"
        for records in records_by_task.values()
        for record in records
    )
    per_phase: dict[str, dict[str, int]] = {phase: {} for phase in PHASES}
    for task_id, records in records_by_task.items():
        for phase in PHASES:
            durations = [
                record["duration_ms"]
                for record in records
                if record["phase"] == phase and record["status"] in MEASURED_STATUSES
            ]
            if durations:
                per_phase[phase][task_id] = sum(durations)
    phase_rows = []
    for phase in PHASES:
        values = list(per_phase[phase].values())
        total = sum(values)
        phase_rows.append(
            {
                "phase": phase,
                "sum": total,
                "avg": total / len(values) if values else None,
                "max": max(values) if values else None,
                "task_count": len(values),
            }
        )
    measured_count = sum(row["task_count"] for row in phase_rows)
    total_duration = sum(row["sum"] for row in phase_rows)
    if incomplete or missing:
        code = "partial_data"
    elif measured_count == 0:
        code = "no_measured_duration"
    elif total_duration == 0:
        code = "zero_measured_duration"
    else:
        code = "report_ready"
    if code in {"partial_data", "zero_measured_duration", "report_ready"}:
        warnings += _anomaly_warnings(runs, expected_set)
    return {
        "result_code": code,
        "data": {
            "scope": "rc",
            "rc_id": ledger["rc_id"],
            "missing_task_ids": missing,
            "phases": phase_rows,
        },
        "warnings": warnings,
    }


def build_report(
    ctx: TimingContext,
    *,
    system_version: str,
    task_id: str | None = None,
) -> dict[str, Any]:
    _parse_semver(system_version)
    if (
        ctx.task_id is not None
        and task_id is not None
        and ctx.task_id != task_id
    ):
        _fail("invalid_target_package")
    requested = ctx.task_id if ctx.task_id is not None else task_id
    if (
        ctx.task_id is None
        and requested is not None
        and requested not in ctx.snapshot.task_facts
    ):
        _fail("target_not_found")
    _require_directory(ctx.rc_dir)
    _require_directory(ctx.evidence_dir)
    if not ctx.ledger_path.exists() and not ctx.ledger_path.is_symlink():
        return {
            "result_code": "no_timing_data",
            "data": {
                "scope": "task" if requested is not None else "rc",
                **(
                    {"task_id": requested}
                    if requested is not None
                    else {
                        "rc_id": ctx.rc_id,
                        "missing_task_ids": list(ctx.snapshot.inventory),
                    }
                ),
            },
            "warnings": [],
        }
    ledger = _read_ledger(ctx.ledger_path)
    validate_ledger(ledger, system_version)
    if ledger["rc_id"] != ctx.rc_id:
        _fail("invalid_timing_data")
    snapshot = _reconcile(ledger, ctx, persist=False)
    warnings = _version_warning(ledger["xlfoundry_version"], system_version)
    if requested is not None:
        return _task_report(ledger, requested, warnings)
    return _rc_report(ledger, snapshot.inventory, warnings)


resolve_context = _normalize_type_errors(resolve_context)
validate_ledger = _normalize_type_errors(validate_ledger)
mutate_atomic = _normalize_type_errors(mutate_atomic)
begin_run = _normalize_type_errors(begin_run)
begin_phase = _normalize_type_errors(begin_phase)
end_phase = _normalize_type_errors(end_phase)
skip_phase = _normalize_type_errors(skip_phase)
finish_run = _normalize_type_errors(finish_run)
build_report = _normalize_type_errors(build_report)


_CLI_ACTION_OPTIONS = {
    "begin-run": {
        "required": {"--rc", "--task", "--operation-id"},
        "optional": {"--new-attempt"},
    },
    "begin-phase": {
        "required": {
            "--rc",
            "--task",
            "--operation-id",
            "--run-id",
            "--phase",
        },
        "optional": {"--retry-of-sequence"},
    },
    "end-phase": {
        "required": {
            "--rc",
            "--task",
            "--operation-id",
            "--run-id",
            "--sequence",
            "--status",
        },
        "optional": {"--outcome", "--execution-id"},
    },
    "skip-phase": {
        "required": {
            "--rc",
            "--task",
            "--operation-id",
            "--run-id",
            "--phase",
        },
        "optional": set(),
    },
    "finish-run": {
        "required": {
            "--rc",
            "--task",
            "--operation-id",
            "--run-id",
            "--status",
        },
        "optional": set(),
    },
}
_CLI_COMMON_OPTIONS = {"--root", "--system-version-file"}
_CLI_VALUE_OPTIONS = (
    _CLI_COMMON_OPTIONS
    | set().union(
        *(
            values["required"] | values["optional"]
            for values in _CLI_ACTION_OPTIONS.values()
        )
    )
) - {"--new-attempt"}
_CLI_EXIT_ONE_CODES = {
    "target_not_found",
    "no_timing_data",
    "checkpoint_blocked",
    "no_pending_task",
}
_CLI_REPORT_OPTIONS = {
    "--task",
    "--rc",
    "--json",
    "--root",
    "--system-version-file",
    "--rc-naming",
}
_CLI_REPORT_VALUE_OPTIONS = _CLI_REPORT_OPTIONS - {"--json"}


def _cli_parse_positive_int(value: str) -> int:
    if not value.isdigit() or int(value) <= 0:
        _fail("invalid_timing_data")
    return int(value)


def _cli_parse_mutation(argv: list[str]) -> tuple[str, dict[str, str | bool]]:
    if not argv or argv[0] not in _CLI_ACTION_OPTIONS:
        _fail("invalid_timing_data")
    action = argv[0]
    allowed = (
        _CLI_ACTION_OPTIONS[action]["required"]
        | _CLI_ACTION_OPTIONS[action]["optional"]
        | _CLI_COMMON_OPTIONS
    )
    values: dict[str, str | bool] = {}
    index = 1
    while index < len(argv):
        option = argv[index]
        if option not in allowed or option in values:
            _fail("invalid_timing_data")
        if option == "--new-attempt":
            values[option] = True
            index += 1
            continue
        if option not in _CLI_VALUE_OPTIONS or index + 1 >= len(argv):
            _fail("invalid_timing_data")
        value = argv[index + 1]
        if not value or value.startswith("--"):
            _fail("invalid_timing_data")
        values[option] = value
        index += 2

    required = _CLI_ACTION_OPTIONS[action]["required"] | _CLI_COMMON_OPTIONS
    if not required.issubset(values):
        _fail("invalid_timing_data")
    return action, values


def _cli_parse_report(argv: list[str]) -> dict[str, str | bool]:
    values: dict[str, str | bool] = {}
    index = 0
    while index < len(argv):
        option = argv[index]
        if option not in _CLI_REPORT_OPTIONS or option in values:
            _fail("invalid_timing_data")
        if option == "--json":
            values[option] = True
            index += 1
            continue
        if (
            option not in _CLI_REPORT_VALUE_OPTIONS
            or index + 1 >= len(argv)
            or not argv[index + 1]
            or argv[index + 1].startswith("--")
        ):
            _fail("invalid_timing_data")
        values[option] = argv[index + 1]
        index += 2

    if not {"--root", "--system-version-file"}.issubset(values):
        _fail("invalid_timing_data")
    if ("--task" in values) == ("--rc" in values):
        _fail("invalid_timing_data")
    return values


def _cli_system_version(path_value: str) -> str:
    path = Path(path_value)
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            _fail("invalid_timing_data")
        value = _strict_json_loads(
            path.read_text(encoding="utf-8"), "invalid_timing_data"
        )
    except TimingError:
        raise
    except (OSError, UnicodeError):
        _fail("invalid_timing_data")
    if not isinstance(value, dict):
        _fail("invalid_timing_data")
    version = value.get("system_version")
    _parse_semver(version)
    return version


def _cli_rc_naming(root_value: str) -> str | None:
    try:
        root = Path(root_value).resolve(strict=True)
    except OSError:
        _fail("invalid_target_package")
    dev_flow = root / ".dev-flow"
    if not dev_flow.exists() and not dev_flow.is_symlink():
        return None
    _require_directory(dev_flow)
    config_path = dev_flow / "config.json"
    if not config_path.exists() and not config_path.is_symlink():
        return None
    _require_regular_file(config_path)
    try:
        config = _strict_json_loads(
            config_path.read_text(encoding="utf-8"),
            "invalid_target_package",
            constant_error_code="invalid_timing_data",
        )
    except TimingError:
        raise
    except (OSError, UnicodeError):
        _fail("invalid_target_package")
    if not isinstance(config, dict):
        _fail("invalid_target_package")
    release_management = config.get("release_management")
    if release_management is None:
        return None
    if not isinstance(release_management, dict):
        _fail("invalid_target_package")
    naming = release_management.get("rc_naming")
    if naming is None:
        return None
    if not isinstance(naming, dict):
        _fail("invalid_target_package")
    prefix = naming.get("prefix")
    digits = naming.get("digits")
    return _safe_rc_naming_pattern(prefix, digits)


def _cli_report_rc_naming(value: str) -> str:
    if len(value) > MAX_RC_NAMING_INPUT_LENGTH:
        _fail("invalid_target_package")
    naming = _strict_json_loads(value, "invalid_target_package")
    if not isinstance(naming, dict) or set(naming) != {"prefix", "digits"}:
        _fail("invalid_target_package")
    return _safe_rc_naming_pattern(naming["prefix"], naming["digits"])


def _cli_task_rc(task_id: str, rc_naming: str | None) -> str:
    _reject_path_identifier(task_id)
    pattern = _rc_regex(rc_naming)
    candidates = [
        task_id[:index]
        for index, character in enumerate(task_id)
        if character == "-"
        and index + 1 < len(task_id)
        and pattern.fullmatch(task_id[:index])
    ]
    if not candidates:
        _fail("invalid_target_package")
    return max(candidates, key=len)


def _cli_timestamp() -> str:
    now = dt.datetime.now(dt.timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def _cli_mutate(argv: list[str]) -> dict[str, Any]:
    action, values = _cli_parse_mutation(argv)
    version = _cli_system_version(str(values["--system-version-file"]))
    root = str(values["--root"])
    task_id = str(values["--task"])
    ctx = resolve_context(
        root,
        str(values["--rc"]),
        task_id=task_id,
        rc_naming=_cli_rc_naming(root),
    )
    operation_id = str(values["--operation-id"])
    if action == "begin-run":
        semantic_payload = {
            "system_version": version,
            "task_id": task_id,
            "mode": (
                "new_attempt" if values.get("--new-attempt") else "resume_or_create"
            ),
        }

        def payload_factory() -> dict[str, Any]:
            return {
                "system_version": version,
                "start_ts": _cli_timestamp(),
                "mode": semantic_payload["mode"],
            }

    elif action == "begin-phase":
        retry = values.get("--retry-of-sequence")
        semantic_payload = {
            "task_id": task_id,
            "system_version": version,
            "run_id": str(values["--run-id"]),
            "phase": str(values["--phase"]),
            "retry_of_sequence": (
                _cli_parse_positive_int(str(retry)) if retry is not None else None
            ),
        }

        def payload_factory() -> dict[str, Any]:
            return dict(semantic_payload, start_ts=_cli_timestamp())

    elif action == "end-phase":
        semantic_payload = {
            "task_id": task_id,
            "system_version": version,
            "run_id": str(values["--run-id"]),
            "sequence": _cli_parse_positive_int(str(values["--sequence"])),
            "status": str(values["--status"]),
            "quality_outcome": (
                str(values["--outcome"]) if "--outcome" in values else None
            ),
            "subagent_execution_id": (
                str(values["--execution-id"])
                if "--execution-id" in values
                else None
            ),
        }

        def payload_factory() -> dict[str, Any]:
            return dict(semantic_payload, end_ts=_cli_timestamp())

    elif action == "skip-phase":
        semantic_payload = {
            "task_id": task_id,
            "system_version": version,
            "run_id": str(values["--run-id"]),
            "phase": str(values["--phase"]),
        }

        def payload_factory() -> dict[str, Any]:
            return dict(semantic_payload)

    else:
        semantic_payload = {
            "task_id": task_id,
            "system_version": version,
            "run_id": str(values["--run-id"]),
            "run_status": str(values["--status"]),
        }

        def payload_factory() -> dict[str, Any]:
            return dict(semantic_payload)

    caller_semantic_digest = _sha256_text(
        _canonical_json({"action": action, "payload": semantic_payload})
    )
    return _mutate_atomic_core(
        ctx,
        operation_id=operation_id,
        action=action.replace("-", "_"),
        system_version=version,
        task_id=task_id,
        payload_factory=payload_factory,
        caller_semantic_digest=caller_semantic_digest,
    )


def _cli_report(argv: list[str]) -> tuple[dict[str, Any], bool]:
    values = _cli_parse_report(argv)
    version = _cli_system_version(str(values["--system-version-file"]))
    root = str(values["--root"])
    rc_naming = (
        _cli_report_rc_naming(str(values["--rc-naming"]))
        if "--rc-naming" in values
        else None
    )
    task_id = str(values["--task"]) if "--task" in values else None
    rc_id = (
        _cli_task_rc(task_id, rc_naming)
        if task_id is not None
        else str(values["--rc"])
    )
    ctx = resolve_context(
        root,
        rc_id,
        task_id=task_id,
        rc_naming=rc_naming,
    )
    return (
        build_report(ctx, system_version=version, task_id=task_id),
        bool(values.get("--json")),
    )


def _cli_display(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return format(value, ".12g")
    return str(value)


def _cli_render_report(result: dict[str, Any]) -> str:
    lines = [f"result_code: {result['result_code']}"]
    data = result.get("data")
    if isinstance(data, dict):
        scope = data.get("scope")
        lines.append(f"scope: {_cli_display(scope)}")
        if scope == "task":
            lines.append(f"task_id: {_cli_display(data.get('task_id'))}")
            if "measured_duration_ms" in data:
                lines.append(
                    "measured_duration_ms: "
                    f"{_cli_display(data['measured_duration_ms'])}"
                )
            records = data.get("records")
            if isinstance(records, list):
                lines.append(
                    "phases: phase attempt sequence status duration_ms "
                    "percent slowest run_id"
                )
                for record in records:
                    lines.append(
                        "  "
                        + " ".join(
                            _cli_display(record.get(key))
                            for key in (
                                "phase",
                                "attempt",
                                "sequence",
                                "status",
                                "duration_ms",
                                "percent",
                                "slowest",
                                "run_id",
                            )
                        )
                    )
        elif scope == "rc":
            lines.append(f"rc_id: {_cli_display(data.get('rc_id'))}")
            if "missing_task_ids" in data:
                lines.append(
                    "missing_task_ids: "
                    + ",".join(str(item) for item in data["missing_task_ids"])
                )
            phases = data.get("phases")
            if isinstance(phases, list):
                lines.append("phases: phase sum avg max task_count")
                for phase in phases:
                    lines.append(
                        "  "
                        + " ".join(
                            _cli_display(phase.get(key))
                            for key in ("phase", "sum", "avg", "max", "task_count")
                        )
                    )
    warnings = result.get("warnings")
    lines.append(f"warnings: {len(warnings) if isinstance(warnings, list) else 0}")
    if isinstance(warnings, list):
        lines.extend(
            "  "
            + json.dumps(
                item,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
                allow_nan=False,
            )
            for item in warnings
        )
    return "\n".join(lines)


def _cli_exit_code(result: dict[str, Any]) -> int:
    code = result["result_code"]
    if code in _CLI_EXIT_ONE_CODES:
        return 1
    if code in {
        "partial_data",
        "no_measured_duration",
        "zero_measured_duration",
        "report_ready",
    }:
        return 0
    return 2


def _cli_main(argv: list[str]) -> int:
    json_output = not argv or argv[0] != "report" or "--json" in argv[1:]
    try:
        if not argv:
            _fail("invalid_timing_data")
        if argv[0] == "mutate":
            result = _cli_mutate(argv[1:])
            exit_code = 0
        elif argv[0] == "report":
            result, json_output = _cli_report(argv[1:])
            exit_code = _cli_exit_code(result)
        else:
            _fail("invalid_timing_data")
    except TimingError as error:
        result = error_result(error)
        exit_code = 1 if error.code in _CLI_EXIT_ONE_CODES else 2
    except (OSError, TypeError, ValueError):
        result = error_result("invalid_timing_data")
        exit_code = 2
    try:
        serialized = _canonical_json(result)
        output = serialized if json_output else _cli_render_report(result)
    except TimingError:
        result = error_result("invalid_timing_data")
        exit_code = 2
        output = _canonical_json(result) if json_output else _cli_render_report(result)
    print(output)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(_cli_main(sys.argv[1:]))
