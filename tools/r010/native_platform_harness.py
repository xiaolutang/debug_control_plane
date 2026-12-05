"""Own direct children of a native-platform acceptance run."""

from collections.abc import Callable, Sequence
from contextlib import ExitStack
from functools import partial
import subprocess
import time


class NativePlatformHarness:
    def __init__(self, launch=subprocess.Popen):
        self._launch = launch
        self._cleanup = None

    def __enter__(self):
        if self._cleanup is not None:
            raise RuntimeError("harness is already active")
        self._cleanup = ExitStack()
        return self

    def __exit__(self, *exc):
        try:
            self._cleanup.close()
        finally:
            self._cleanup = None

    def start(self, command: Sequence[str]) -> subprocess.Popen:
        """Start a host process and register the returned child for cleanup."""
        if self._cleanup is None:
            raise RuntimeError("start requires an active harness")
        child = self._launch(command)
        self._cleanup.callback(self._stop, child)
        return child

    @staticmethod
    def _stop(child: subprocess.Popen):
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()

    def start_android(
        self,
        command: Sequence[str],
        is_idle: Callable[[], bool | None],
        *,
        wait: Callable[[], None] = partial(time.sleep, 1),
        attempts: int = 30,
    ) -> subprocess.Popen:
        """Launch after the caller's device-specific probe confirms idle.

        False means occupied, None means unknown. Both require a fresh probe.
        """
        for attempt in range(attempts):
            try:
                idle = is_idle()
            except (OSError, subprocess.SubprocessError):
                idle = None
            if idle is True:
                return self.start(command)
            if attempt + 1 < attempts:
                wait()
        raise TimeoutError("Android device idle state could not be confirmed")
