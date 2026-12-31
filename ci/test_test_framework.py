"""Tests for the process handling of the integration test runner (test/common/test_framework.py)."""

import multiprocessing
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

COMMON = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "test", "common")


class SlowStdout:
    """Holds its lock for a while on each call, as a busy output buffer does."""

    encoding = "utf-8"

    def __init__(self):
        self.lock = threading.Lock()
        self.text = ""

    def write(self, text):
        with self.lock:
            time.sleep(0.02)
            self.text += text
        return len(text)

    def flush(self):
        with self.lock:
            time.sleep(0.02)

    def isatty(self):
        return False


@unittest.skipUnless(sys.platform.startswith("linux"), "the runner is only used on Linux")
class ProcessTest(unittest.TestCase):
    def failed_tests(self):
        """Runs twelve tests that pass at once, and returns the names of those reported as failed."""
        multiprocessing.set_start_method("fork", force=True)
        sys.path.insert(0, COMMON)
        self.addCleanup(sys.path.remove, COMMON)
        import test_framework

        class Passing(test_framework.Test):
            def run(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            runner = test_framework.TestRunner(
                [("test%d" % i, Passing()) for i in range(12)], {}, tasks=4, timeout=3,
                output_dir=os.path.join(directory, "results"))
            runner.run()
        return runner.failed_set

    def test_child_does_not_inherit_a_locked_stdout(self):
        # A child forked while another thread holds the lock of stdout can never flush
        # stdout again, so it hangs on exit although its test has passed.
        with mock.patch.object(sys, "stdout", SlowStdout()):
            self.assertEqual(self.failed_tests(), set())

    def test_all_results_are_printed_when_the_run_ends(self):
        stdout = SlowStdout()
        with mock.patch.object(sys, "stdout", stdout):
            self.failed_tests()
            text = stdout.text
        self.assertEqual(text.count("OK   test"), 12, text)

    def test_child_reaped_by_another_thread_is_not_reported_as_running(self):
        # Process.start() also reaps the finished children of the other threads. Let it win
        # the race for them, and take its time until it has stored their exit codes.
        real_waitpid = os.waitpid

        def waitpid(pid, options):
            if options != os.WNOHANG:
                time.sleep(0.05)
            result = real_waitpid(pid, options)
            if options == os.WNOHANG and result[0]:
                time.sleep(0.1)
            return result

        with mock.patch.object(os, "waitpid", waitpid), \
                mock.patch.object(sys, "stdout", SlowStdout()):
            self.assertEqual(self.failed_tests(), set())


if __name__ == "__main__":
    unittest.main()
