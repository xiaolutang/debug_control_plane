"""Run with python3 -m unittest tools.r010.native_platform_harness_test."""

import subprocess
import sys
import unittest
from unittest.mock import Mock

from tools.r010.native_platform_harness import NativePlatformHarness


SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]


class NativePlatformHarnessTest(unittest.TestCase):
    def setUp(self):
        self.external = subprocess.Popen(SLEEP)
        self.addCleanup(self.stop, self.external)

    @staticmethod
    def stop(child):
        child.kill()
        child.wait(timeout=5)

    def test_normal_exit_reaps_owned_children_and_preserves_external(self):
        with NativePlatformHarness() as harness:
            children = [harness.start(SLEEP), harness.start(SLEEP)]
            for child in children:
                self.addCleanup(self.stop, child)
                self.assertIsNone(child.poll())
        for child in children:
            self.assertIsNotNone(child.returncode)
        self.assertIsNone(self.external.poll())

    def test_launch_failure_reaps_already_started_child(self):
        with self.assertRaises(FileNotFoundError):
            with NativePlatformHarness() as harness:
                child = harness.start(SLEEP)
                self.addCleanup(self.stop, child)
                harness.start(["/nonexistent/r010-bf021-program"])
        self.assertIsNotNone(child.returncode)
        self.assertIsNone(self.external.poll())

    def test_android_waits_for_confirmed_idle(self):
        events = []
        states = iter([False, None, True])

        def idle():
            state = next(states)
            events.append(state)
            return state

        def launch(command):
            events.append("launch")
            return subprocess.Popen(command)

        with NativePlatformHarness(launch=launch) as harness:
            child = harness.start_android(SLEEP, idle, wait=lambda: events.append("wait"))
            self.addCleanup(self.stop, child)
            self.assertEqual(events, [False, "wait", None, "wait", True, "launch"])

    def test_android_never_operates_if_idle_cannot_be_confirmed(self):
        for state in (False, None):
            with self.subTest(state=state):
                launch, wait = Mock(), Mock()
                with NativePlatformHarness(launch=launch) as harness:
                    with self.assertRaises(TimeoutError):
                        harness.start_android(SLEEP, lambda: state, wait=wait, attempts=2)
                launch.assert_not_called()
                wait.assert_called_once_with()
