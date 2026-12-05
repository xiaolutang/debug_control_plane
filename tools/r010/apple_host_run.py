"""Generate a disposable Flutter host and drive its named macOS page test."""

import argparse
import asyncio
import hashlib
import json
import os
import platform
import plistlib
import shutil
import signal
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlparse

from native_platform_harness import (
    NativePlatformHarness,
    PageProvider,
    fixture_echo,
    page_sessions,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).with_name("host")
PLUGIN = ROOT / "flutter_debug_control_plane"


def digest(paths):
    h = hashlib.sha256()
    for path in sorted(paths):
        h.update(path.name.encode() + b"\0" + path.read_bytes())
    return h.hexdigest()


async def wait_child(child):
    while child.poll() is None:
        await asyncio.sleep(0.1)
    if child.returncode:
        raise RuntimeError(f"{child.args[0]} pid={child.pid} exit={child.returncode}")


async def run(directory):
    import anyio
    from debug_control_plane.hub.mcp_transport import install
    from debug_control_plane.hub.server import HubServer
    from websockets.asyncio.server import serve

    flutter = shutil.which("flutter")
    if not flutter or platform.system() != "Darwin":
        raise RuntimeError("macOS host and local Flutter SDK required")
    project = directory / "r010_host"
    print(
        f"scenario=page host={platform.platform()} target=macos/{platform.machine()} tmp={directory}"
    )
    with NativePlatformHarness() as owned:

        def start(manager, *args, cwd=directory):
            print(f"command={args}", flush=True)
            return manager.start(args, cwd=cwd, start_new_session=True)

        async def command(*args, cwd=directory):
            with NativePlatformHarness() as command_owner:
                child = start(command_owner, *args, cwd=cwd)
                await asyncio.wait_for(wait_child(child), 180)

        await command(flutter, "--version")
        await command("xcodebuild", "-version")
        await command("xcrun", "--sdk", "macosx", "--show-sdk-version")
        await command(flutter, "create", "--platforms=macos", "--no-pub", str(project))
        manifest = (
            (FIXTURE / "pubspec.yaml").read_text().replace("../../../", str(ROOT) + "/")
        )
        (project / "pubspec.yaml").write_text(manifest)
        for folder in ("lib", "integration_test"):
            shutil.copytree(FIXTURE / folder, project / folder, dirs_exist_ok=True)
        entitlement = project / "macos/Runner/DebugProfile.entitlements"
        permissions = plistlib.loads(entitlement.read_bytes())
        permissions["com.apple.security.network.client"] = True
        entitlement.write_bytes(plistlib.dumps(permissions))
        await command(flutter, "pub", "get", "--offline", cwd=project)
        config = project / ".dart_tool/package_config.json"
        package = next(
            p
            for p in json.loads(config.read_text())["packages"]
            if p["name"] == "flutter_debug_control_plane"
        )
        actual = (config.parent / unquote(urlparse(package["rootUri"]).path)).resolve()
        if actual != PLUGIN:
            raise RuntimeError(f"plugin path mismatch: {actual}")
        print(
            f"plugin={actual} host_sha256={digest(p for p in FIXTURE.rglob('*') if p.is_file())} "
            f"native_sha256={digest((PLUGIN / 'darwin/Classes').glob('*.swift'))}",
            flush=True,
        )

        hub = HubServer()
        install(
            hub, providers=[PageProvider()], tool_handlers={"r010_echo": fixture_echo}
        )
        completed = asyncio.get_running_loop().create_future()
        async with await hub.start("127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]

            async def handle(socket):
                if socket.request.path != "/page":
                    return
                try:
                    with anyio.fail_after(90):
                        await page_sessions(port, socket)
                except Exception as error:
                    if not completed.done():
                        completed.set_exception(error)
                else:
                    if not completed.done():
                        completed.set_result(True)

            async with serve(handle, "127.0.0.1", 0) as control:
                control_port = control.sockets[0].getsockname()[1]
                runner = start(
                    owned,
                    flutter,
                    "test",
                    "--no-pub",
                    "-d",
                    "macos",
                    "--reporter=expanded",
                    f"--dart-define=R010_HUB_PORT={port}",
                    f"--dart-define=R010_CONTROL_PORT={control_port}",
                    "integration_test/native_platform_hub_test.dart",
                    cwd=project,
                )
                try:
                    with anyio.fail_after(float(os.getenv("R010_HOST_TIMEOUT", "480"))):
                        while not completed.done():
                            if runner.poll() is not None:
                                raise RuntimeError(
                                    f"host exited before page completion: {runner.returncode}"
                                )
                            await asyncio.sleep(0.1)
                        await completed
                        await wait_child(runner)
                finally:
                    if not completed.done():
                        completed.cancel()
                    # Break pending socket reads before closing the listener.
                    control.close()
                registrar = project / "macos/Flutter/GeneratedPluginRegistrant.swift"
                if (
                    "DebugControlPlaneFlutterPlugin.register("
                    not in registrar.read_text()
                ):
                    raise RuntimeError(
                        f"missing generated plugin registration: {registrar}"
                    )
                (executable,) = project.glob(
                    "build/macos/Build/Products/Debug/*.app/Contents/MacOS/r010_host"
                )
                print(
                    f"registrar_sha256={digest([registrar])} executable_sha256={digest([executable])} "
                    f"host_exit={runner.returncode}",
                    flush=True,
                )
                if any(row.online for row in hub.registry.entries.values()):
                    raise RuntimeError(
                        "native instance still online after host release"
                    )
        print(
            "page passed; native instance offline; loopback servers closed", flush=True
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--platform", required=True, choices=["macos"])
    parser.add_argument("--scenario", required=True, choices=["page"])
    parser.parse_args()

    def interrupt(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    with tempfile.TemporaryDirectory(prefix="r010-page-") as directory:
        try:
            asyncio.run(run(Path(directory)))
        finally:
            print(f"removing owned temporary host {directory}", flush=True)


if __name__ == "__main__":
    main()
