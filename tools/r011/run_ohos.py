"""Build a disposable Flutter HAP and exercise its production OHOS plugin."""

import argparse
import asyncio
from contextlib import ExitStack, contextmanager, suppress
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).with_name("host")
sys.path.insert(0, str(ROOT / "tools/r010"))
from native_platform_harness import PageProvider, fixture_echo, page_sessions

FVM = "ohos/3.41.10-ohos-1.0.1"
DEFAULT_TARGET = "127.0.0.1:5555"


def log(message):
    print(message, flush=True)


@contextmanager
def defer_interruption():
    """Finish a short ownership transition before delivering a parent signal."""
    pending = []
    previous = {}
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous[sig] = signal.signal(
                sig, lambda received, _: pending.append(received)
            )
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        if pending:
            signal.raise_signal(pending[0])


class DeviceCleanup(ExitStack):
    def __exit__(self, *exc):
        with defer_interruption():
            return super().__exit__(*exc)


def run(*argv, cwd=None, timeout=40):
    proc = None
    try:
        with defer_interruption():
            proc = subprocess.Popen(
                argv,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                start_new_session=True,
            )
        output, _ = proc.communicate(timeout=timeout)
    except BaseException:
        if proc is not None:
            with defer_interruption():
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
        raise
    finally:
        if proc is not None:
            proc.stdout.close()
    if proc.returncode:
        lines = [
            line[:400]
            for line in output.splitlines()
            if re.search(r"error|failed|exception", line, re.I)
            and "http" not in line.lower()
        ]
        raise RuntimeError(f"{argv[:4]} exit={proc.returncode}: {lines[:5]}")
    return output


class Device:
    def __init__(self, target, execute=run):
        self.target = target
        self.execute = execute

    def hdc(self, *args):
        return self.execute("hdc", "-t", self.target, *args)

    def snapshot(self):
        ports = self.hdc("fport", "ls")
        rows = self.hdc("shell", "bm", "dump", "-a")
        if "ID:" not in rows or any(k in ports.lower() for k in ("fail", "error")):
            raise RuntimeError("cannot enumerate target resources")
        mappings = {
            tuple(line.split())
            for line in ports.splitlines()
            if line.split() and line.split()[0] == self.target
        }
        packages = {
            line.strip() for line in rows.splitlines() if line.startswith((" ", "\t"))
        }
        return mappings, packages

    def reverse(self, host_port, cleanup, candidates=None):
        if candidates is None:
            candidates = [host_port, *random.sample(range(32000, 60000), 7)]
        for port in candidates:
            local, remote = f"tcp:{port}", f"tcp:{host_port}"
            mappings, _ = self.snapshot()
            if any(local in row[1:3] for row in mappings):
                log(f"occupied target port {local}, retry")
                continue
            # Arm reconciliation before the command. An interrupted reply can
            # follow a successful HDC-side mutation. A definite conflict gives
            # no ownership and disarms this specific attempt.
            attempt = cleanup.enter_context(ExitStack())
            attempt.callback(self.remove_if_present, local, remote)
            reply = self.hdc("rport", local, remote)
            if "result:ok" not in reply.lower():
                if re.search(
                    "already|bind|occupied|in use|listen|duplicate", reply, re.I
                ):
                    attempt.pop_all()
                    continue
                raise RuntimeError(f"rport {local}: {reply.strip()}")
            mappings, _ = self.snapshot()
            assert (self.target, local, remote, "[Reverse]") in mappings, mappings
            log(f"owned reverse {local} -> {remote}")
            return port
        raise RuntimeError("reverse port candidates exhausted")

    def remove_if_present(self, local, remote):
        if (self.target, local, remote, "[Reverse]") in self.snapshot()[0]:
            self.remove(local, remote)

    def remove(self, local, remote):
        reply = self.hdc("fport", "rm", local, remote)
        if "success" not in reply.lower():
            raise RuntimeError(f"failed to remove reverse {local} -> {remote}")
        log(f"removed reverse {local} -> {remote}")

    def install(self, bundle, hap, cleanup):
        if bundle in self.snapshot()[1]:
            raise RuntimeError(f"pre-existing package {bundle}")
        cleanup.callback(self.uninstall_if_present, bundle)
        reply = self.hdc("install", str(hap))
        if "install bundle successfully" not in reply:
            raise RuntimeError(f"HAP installation failed: {reply.strip()[:300]}")
        assert bundle in self.snapshot()[1]

    def uninstall_if_present(self, bundle):
        if bundle not in self.snapshot()[1]:
            return
        reply = self.hdc("uninstall", bundle)
        if "uninstall bundle successfully" not in reply:
            raise RuntimeError(f"failed to uninstall {bundle}")
        log(f"removed package {bundle}")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(root, bundle, target, hub_port, control_port):
    flutter = ("fvm", "spawn", FVM)
    project = root / "r011_host"
    run(
        *flutter,
        "create",
        "--no-pub",
        "--platforms=ohos",
        "--org",
        bundle.rsplit(".", 1)[0],
        str(project),
        cwd=root,
        timeout=100,
    )
    app = project / "ohos/AppScope/app.json5"
    assert f'"{bundle}"' in app.read_text(), app.read_text()
    plugin = root / "flutter_debug_control_plane"
    src = ROOT / plugin.name
    shutil.copytree(src / "lib", plugin / "lib")
    shutil.copytree(
        src / "ohos",
        plugin / "ohos",
        ignore=shutil.ignore_patterns(
            "build",
            "oh_modules",
            ".hvigor",
            ".cxx",
            ".preview",
            "oh-package-lock.json5",
        ),
    )
    shutil.copy(src / "pubspec.yaml", plugin)
    pub = project / "pubspec.yaml"
    pub.write_text(f"""name: r011_host
environment:
  sdk: '>=3.0.0 <4.0.0'
dependencies:
  flutter:
    sdk: flutter
  flutter_debug_control_plane:
    path: {plugin}
dependency_overrides:
  debug_control_plane:
    path: {ROOT / "dart"}
flutter:
  uses-material-design: true
""")
    shutil.copy(FIXTURE / "lib/main.dart", project / "lib/main.dart")
    entry = project / "ohos/entry/src/main"
    shutil.copy(
        FIXTURE / "SharedEngineRunner.ets", entry / "ets/entryability/EntryAbility.ets"
    )
    module = entry / "module.json5"
    if "ohos.permission.INTERNET" not in module.read_text():
        module.write_text(
            module.read_text().replace(
                '"abilities":',
                '"requestPermissions": [{"name":"ohos.permission.INTERNET"}],\n    "abilities":',
                1,
            )
        )
    run(*flutter, "pub", "get", "--offline", cwd=project, timeout=90)
    from urllib.parse import unquote, urlparse

    config = project / ".dart_tool/package_config.json"
    packages = {
        p["name"]: (config.parent / unquote(urlparse(p["rootUri"]).path)).resolve()
        for p in json.loads(config.read_text())["packages"]
    }
    assert (
        packages["flutter_debug_control_plane"] == plugin
        and packages["debug_control_plane"] == ROOT / "dart"
    )
    inputs = hashlib.sha256()
    for folder in [FIXTURE, plugin, ROOT / "dart/lib"]:
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            inputs.update(
                str(path.relative_to(folder)).encode() + bytes.fromhex(digest(path))
            )
    log(f"FVM={FVM} target={target} bundle={bundle} inputs_sha256={inputs.hexdigest()}")
    run(
        *flutter,
        "build",
        "hap",
        "--no-pub",
        "--debug",
        "--no-codesign",
        f"--dart-define=HUB_PORT={hub_port}",
        f"--dart-define=CONTROL_PORT={control_port}",
        f"--dart-define=APP_ID={bundle}",
        f"--dart-define=DEVICE_ID={target}",
        cwd=project,
        timeout=360,
    )
    hap = project / "build/ohos/hap/entry-default-unsigned.hap"
    log(
        f"Hvigor assembleHap exit=0 HAP={hap.name} sha256={digest(hap)} install=hdc unsigned debug"
    )
    return hap


async def request_echo(hub, key, row, cap, ticket):
    headers = {
        "X-DCP-Capability-Id": cap["id"],
        "X-DCP-Capability-Scope": cap["scope"],
        "X-DCP-Scope-Revision": str(cap["scopeRevision"]),
    }
    if cap.get("pageId"):
        headers["X-DCP-Page-Id"] = cap["pageId"]
    return await hub.request_fixed(
        key,
        row.generation,
        {
            "type": "request",
            "method": "GET",
            "segments": ["echo", ticket],
            "headers": headers,
            "body": None,
        },
    )


async def exchange(socket, cmd):
    await socket.send(cmd)
    return await socket.recv()


async def dual(hub, host, stream, pid, app_connections):
    identity = {}
    channels = {}
    for name in ("A", "B"):
        cmd = "create" + name
        assert await exchange(host, cmd) == "done " + cmd
        channels[name] = await stream(name)
        worker = json.loads(await channels[name].recv())
        assert worker["pid"] == pid and worker["engine"] == name
        assert worker["epoch"] and worker["isolate"]
        identity[name] = worker
        log(f"worker={worker}")
    assert (
        len({w["epoch"] for w in identity.values()})
        == len({w["isolate"] for w in identity.values()})
        == 2
    )
    ((key, row),) = [(k, r) for k, r in hub.registry.entries.items() if r.online]
    assert len(app_connections) == 2 and row.connection.id == app_connections[-1]
    snapshot = await hub.request_fixed(key, row.generation, {"type": "snapshot"})
    caps = {c["id"].split(".")[-1]: c for c in snapshot["capabilities"]}
    assert set(caps) == {"A", "B"}

    async def echo(name, count):
        ticket = uuid.uuid4().hex
        response = await request_echo(hub, key, row, caps[name], ticket)
        assert response["status"] == 200 and response["body"] == {
            "engine": name,
            "epoch": identity[name]["epoch"],
            "ticket": ticket,
            "count": count,
        }, response
        log(
            f"engine={name} instance={key} generation={row.generation} response={response['body']}"
        )

    for name in channels:
        assert await exchange(channels[name], "count") == "0"
    await echo("A", 1)
    assert await exchange(channels["B"], "count") == "0"
    await echo("B", 1)
    assert await exchange(channels["A"], "count") == "1"
    assert await exchange(host, "dropA") == "done dropA"
    stale = await request_echo(hub, key, row, caps["A"], "stale")
    assert (
        stale["status"] == 409 and stale["body"]["code"] == "capability_scope_expired"
    ), stale
    await echo("B", 2)
    assert await exchange(host, "dropB") == "done dropB"
    while row.connected:
        await asyncio.sleep(0.05)
    assert len(app_connections) == 2 and int(await exchange(host, "pid")) == pid
    log(
        "A released stale=409; B remained responsive; last engine released original connection while host alive"
    )


async def scenario(device, root, bundle, cleanup):
    from debug_control_plane.hub.server import HubServer
    from debug_control_plane.hub.mcp_transport import install
    from websockets.asyncio.server import serve

    connections = []

    class ObservedHub(HubServer):
        async def handle(self, socket):
            if socket.request.path == "/app":
                connections.append(socket.id)
            await super().handle(socket)

    streams = {
        name: asyncio.get_running_loop().create_future() for name in ("host", "A", "B")
    }

    async def accept(socket):
        name = socket.request.path.lstrip("/")
        if name in streams and not streams[name].done():
            streams[name].set_result(socket)
            await socket.wait_closed()

    hub = ObservedHub()
    install(hub, providers=[PageProvider()], tool_handlers={"r010_echo": fixture_echo})
    async with (
        await hub.start("127.0.0.1", 0) as server,
        serve(accept, "127.0.0.1", 0) as ctrl,
    ):
        hub_port = server.sockets[0].getsockname()[1]
        hp = device.reverse(hub_port, cleanup)
        cp = device.reverse(ctrl.sockets[0].getsockname()[1], cleanup)
        hap = build(root, bundle, device.target, hp, cp)
        device.install(bundle, hap, cleanup)
        assert "start ability successfully" in device.hdc(
            "shell", "aa", "start", "-b", bundle, "-a", "EntryAbility"
        )
        log("HDC installation and launch passed")
        async with asyncio.timeout(90):
            host = await streams["host"]

            async def stale(key, selector):
                row = hub.registry.entries[key]
                response = await request_echo(hub, key, row, selector, "stale")
                assert (
                    response["status"] == 410
                    and response["body"]["code"] == "page_capability_gone"
                ), response
                log(
                    f"old page selector scopeRevision={selector['scopeRevision']} status=410"
                )

            await page_sessions(
                hub_port,
                host,
                device_id=device.target,
                app_id=bundle,
                verify_stale=stale,
            )
            assert await host.recv() == "released"
            pid = int(device.hdc("shell", "pidof", bundle).strip())
            assert int(await exchange(host, "pid")) == pid
            await dual(hub, host, streams.__getitem__, pid, connections)


def main(target):
    device = Device(target)
    if target not in run("hdc", "list", "targets").splitlines():
        raise RuntimeError(f"missing HDC target {target}")
    model = device.hdc("shell", "param", "get", "const.product.model").strip()
    arch = device.hdc("shell", "uname", "-m").strip()
    log(f"target={target} model={model} architecture={arch}")
    baseline = device.snapshot()
    log(
        f"target={target} initial_mappings={sorted(baseline[0])} initial_packages={len(baseline[1])}"
    )
    # Exercise partial acquisition and install rejection on the actual target.
    with tempfile.TemporaryDirectory(prefix="r011-fault-") as tmp:
        invalid_bundle = "dev.r011.invalid" + uuid.uuid4().hex
        bad_hap = Path(tmp) / f"{invalid_bundle}.hap"
        bad_hap.write_bytes(b"R011 invalid HAP fault fixture")
        try:
            with DeviceCleanup() as cleanup:
                candidates = random.sample(range(32000, 60000), 8)
                first = device.reverse(candidates[0], cleanup, candidates)
                device.reverse(candidates[1], cleanup, [first, *candidates[1:]])
                device.install(invalid_bundle, bad_hap, cleanup)
        except RuntimeError as error:
            if "HAP installation failed" not in str(error):
                raise
            log("target rejected invalid HAP after acquiring two reverse mappings")
        else:
            raise AssertionError("target accepted an invalid HAP")
        assert device.snapshot() == baseline
        log("partial failure cleanup verified against original target inventory")
    for attempt in (1, 2):
        bundle = "dev.r011.run" + uuid.uuid4().hex + ".r011_host"
        try:
            with (
                tempfile.TemporaryDirectory(prefix="r011-") as tmp,
                DeviceCleanup() as cleanup,
            ):
                asyncio.run(scenario(device, Path(tmp).resolve(), bundle, cleanup))
        finally:
            assert device.snapshot() == baseline, (
                "target mapping/package inventory changed"
            )
            log("cleanup verified against original target inventory")
        log(f"device run={attempt} passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=["all"], default="all")
    parser.add_argument("--target", default=DEFAULT_TARGET)
    args = parser.parse_args()
    start = time.monotonic()
    if not __debug__:
        sys.exit("assertions must be enabled")

    def interrupt(signum, frame):
        raise KeyboardInterrupt(f"runner interrupted by {signal.Signals(signum).name}")

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, interrupt)
    try:
        main(args.target)
    except Exception as error:
        import traceback

        traceback.print_exception(error)
        sys.exit(1)
    log(f"2 device runs passed elapsed={time.monotonic() - start:.1f}s exit=0")
