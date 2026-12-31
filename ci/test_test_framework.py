"""Tests for the process handling of the integration test runner (test/common/test_framework.py)."""

import multiprocessing
import os
import sys
import tempfile
import threading
import time
import unittest

COMMON = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "test", "common")


class SlowStdout:
    """Holds its lock for a while on each call, as a busy output buffer does."""

    encoding = "utf-8"

    def __init__(self):
        self.lock = threading.Lock()

    def write(self, text):
        with self.lock:
            time.sleep(0.02)
        return len(text)

    def flush(self):
        with self.lock:
            time.sleep(0.02)

    def isatty(self):
        return False


@unittest.skipUnless(sys.platform.startswith("linux"), "the runner is only used on Linux")
class ForkTest(unittest.TestCase):
    def test_child_does_not_inherit_a_locked_stdout(self):
        # A child forked while another thread holds the lock of stdout can never flush
        # stdout again, so it hangs on exit although its test has passed.
        multiprocessing.set_start_method("fork", force=True)
        sys.path.insert(0, COMMON)
        self.addCleanup(sys.path.remove, COMMON)
        import test_framework

        class Passing(test_framework.Test):
            def run(self):
                pass

        with tempfile.TemporaryDirectory() as directory:
            self.addCleanup(setattr, sys, "stdout", sys.stdout)
            sys.stdout = SlowStdout()
            runner = test_framework.TestRunner(
                [("test%d" % i, Passing()) for i in range(12)], {}, tasks=4, timeout=3,
                output_dir=os.path.join(directory, "results"))
            runner.run()
        self.assertEqual(runner.failed_set, set())


if __name__ == "__main__":
    unittest.main()
