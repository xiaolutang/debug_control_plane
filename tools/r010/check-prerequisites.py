"""Check archived XLFoundry tasks and their independent delivery history."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

CONFIG = Path(".dev-flow/config.json")
INDEPENDENT = "[impl:direct_subagent eval:direct_subagent]"


def git(*args):
    result = subprocess.run(["git", *args], capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode().strip() or f"git {args} failed")
    return result.stdout


def frontmatter(document, path):
    match = re.match(r"\A---\n(.*?)^---$", document, re.M | re.S)
    if not match:
        raise ValueError(f"{path}: missing initial frontmatter")
    return match[1]


def field(block, key, path):
    values = re.findall(rf"^{re.escape(key)}:[ \t]*(.*)$", block, re.M)
    if len(values) != 1:
        raise ValueError(f"{path}: expected one {key} field, got {values}")
    return values[0].strip()


def expect(block, key, expected, path):
    actual = field(block, key, path)
    if actual != expected:
        raise ValueError(f"{path}: {key}: expected {expected!r}, got {actual!r}")


def registrations(config, rc):
    try:
        entries = json.loads(config)["archived_requirement_cycles"]
        return [item for item in entries if item["id"] == rc]
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError(f"{CONFIG}: invalid archive registrations: {error}") from error


def task_ids(document, path, entry):
    header = frontmatter(document, path)
    rc = entry["id"]
    expect(header, "requirement_cycle", rc, path)
    expect(header, "topic", entry["name"], path)
    expect(header, "status", "archived", path)
    sections = re.split(r"^## ", document, flags=re.M)
    tasks = []
    for section in sections[1:]:
        heading, _, block = section.partition("\n")
        match = re.match(r"(R\d+(?:-PATCH\d+)?-[A-Z]+\d+)(?=[:： \t]|$)", heading)
        if match:
            task = match[1]
            if not task.startswith(rc + "-") or task in tasks:
                raise ValueError(f"{path}: duplicate or foreign task {task}")
            expect(block, "- status", "completed", f"{path} {task}")
            tasks.append(task)
    if len(tasks) != entry["total_tasks"]:
        raise ValueError(f"{path}: expected {entry['total_tasks']} tasks, got {len(tasks)}")
    return tasks


def archive_commit(path, entry, tasks):
    rc = entry["id"]
    changes = git("log", "--format=%H", "-G^status: archived$", "HEAD", "--", path)
    for commit in changes.decode().splitlines():
        after = git("show", f"{commit}:{path}").decode()
        if field(frontmatter(after, path), "status", path) != "archived":
            continue
        parents = git("show", "-s", "--format=%P", commit).decode().split()
        for parent in parents:
            if registrations(git("show", f"{parent}:{CONFIG}"), rc):
                continue
            before = frontmatter(git("show", f"{parent}:{path}").decode(), path)
            expect(before, "requirement_cycle", rc, path)
            expect(before, "topic", entry["name"], path)
            if field(before, "status", path) == "archived":
                continue
            if registrations(git("show", f"{commit}:{CONFIG}"), rc) != [entry]:
                raise ValueError(f"{commit}:{CONFIG}: archive registration differs")
            if set(task_ids(after, path, entry)) != set(tasks):
                raise ValueError(f"{commit}:{path}: archived tasks differ from current tasks")
            return commit
    raise ValueError(f"{path}: no reachable archive transition and registration (check clone history)")


def verify_report(rc, task, path, archive):
    if not path.is_file():
        raise ValueError(f"missing report {path}")
    current = path.read_bytes()
    header = frontmatter(current.decode(), path)
    expect(header, "task_id", task, path)
    expect(header, "requirement_cycle", rc, path)
    expect(header, "evaluate_status", "pass", path)
    if git("show", f"{archive}:{path}") != current:
        raise ValueError(f"{path}: differs from archived report at {archive}")

    boundary = re.compile(rf"(?<![\w-]){re.escape(task)}(?![\w-])", re.ASCII)
    history = git("log", "--format=%H%x09%s", archive, "--", path)
    for line in history.decode().splitlines():
        commit, title = line.split("\t", 1)
        if commit != archive and boundary.search(title) and INDEPENDENT in title:
            print(f"{task} {path} delivery={commit}")
            return
    raise ValueError(f"{path}: missing independent delivery commit before {archive}")


def verify(rc):
    entries = registrations(CONFIG.read_bytes(), rc)
    if len(entries) != 1:
        raise ValueError(f"expected one archive registration in {CONFIG}, got {len(entries)}")
    entry = entries[0]
    for key in ("completed_at", "total_tasks", "archive_dir", "name"):
        if key not in entry:
            raise ValueError(f"{CONFIG}: missing {key}")
    if not isinstance(entry["completed_at"], str) or not entry["completed_at"].strip():
        raise ValueError(f"{CONFIG}: missing completed_at")
    if type(entry["total_tasks"]) is not int or entry["total_tasks"] < 1:
        raise ValueError(f"{CONFIG}: expected positive integer total_tasks")
    path = CONFIG.parent / entry["archive_dir"] / (entry["name"] + "-tasks.md")
    tasks = task_ids(path.read_text(), path, entry)
    archive = archive_commit(path, entry, tasks)
    print(f"{rc} archive={archive} completed_at={entry['completed_at']} list={path}")
    for task in tasks:
        verify_report(rc, task, path.parent / "evidence" / f"{task}.md", archive)
    print(f"{rc}: {len(tasks)}/{entry['total_tasks']} verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--require-archived", nargs="+", required=True, metavar="RC")
    for rc in parser.parse_args().require_archived:
        try:
            verify(rc)
        except (OSError, ValueError, KeyError, TypeError) as error:
            sys.exit(f"{rc}: {error}")


if __name__ == "__main__":
    main()
