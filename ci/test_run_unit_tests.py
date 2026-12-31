"""Tests for run-unit-tests.py. Run with: uv run --no-project python -m unittest discover -s ci"""
import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run-unit-tests.py")

FAKE_GTEST = """#!{python}
import os, sys, time
if "--gtest_list_tests" in sys.argv:
    print({listing!r})
    sys.exit(0)
name = [a for a in sys.argv if a.startswith("--gtest_filter=")][0].split("=", 1)[1]
if name == "A.crash":
    os.abort()
if name == "A.hang":
    time.sleep(60)
if name.startswith("A.flaky") and not os.path.exists(
        os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), name)):
    # Fails on its first run only. The state lives next to the binary.
    open(os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), name), "x").close()
    print("first run")
    sys.exit(1)
if name.startswith("A.file"):
    open("fixed-name", "x").close()
"""


def load_script():
    spec = importlib.util.spec_from_file_location("run_unit_tests", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ParsingTest(unittest.TestCase):
    def test_parse_test_list(self):
        m = load_script()
        self.assertEqual(
            m.parse_test_list("A.\n  one\n  two  # GetParam() = 1\nB.\n  x\n"),
            ["A.one", "A.two", "B.x"])

    def test_compare(self):
        m = load_script()
        self.assertEqual(
            m.compare({"A.one", "A.two"}, {"A.two", "B.x"}), ({"A.one"}, {"B.x"}))


@unittest.skipIf(os.name == "nt", "fake test binary needs a shebang")
class RunnerTest(unittest.TestCase):
    def run_script(self, listing, baseline="", extra=()):
        with tempfile.TemporaryDirectory() as tmp:
            binary = os.path.join(tmp, "fake-gtest")
            with open(binary, "w") as f:
                f.write(FAKE_GTEST.format(python=sys.executable, listing=listing))
            os.chmod(binary, os.stat(binary).st_mode | stat.S_IXUSR)
            baseline_path = os.path.join(tmp, "baseline.txt")
            with open(baseline_path, "w") as f:
                f.write(baseline)
            return subprocess.run(
                [sys.executable, SCRIPT, binary, "--baseline", baseline_path,
                 "--timeout", "2", *extra],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=50)

    def test_crash_and_hang_are_failures(self):
        result = self.run_script("A.\n  ok\n  crash\n  hang")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("FAIL A.crash", result.stdout)
        self.assertIn("FAIL A.hang", result.stdout)
        self.assertNotIn("FAIL A.ok", result.stdout)

    def test_baselined_failures_do_not_fail_the_run(self):
        result = self.run_script(
            "A.\n  ok\n  crash", "# comment\nA.crash  # aborts\nA.ok\n")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("NOW PASSING A.ok", result.stdout)

    def test_tests_do_not_share_a_working_directory(self):
        result = self.run_script("A.\n  file1\n  file2")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_named_flaky_test_is_retried_once_and_reported(self):
        result = self.run_script("A.\n  ok\n  flaky", extra=["--retry", "A.flaky"])
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("RETRIED A.flaky", result.stdout)
        self.assertIn("first run", result.stdout)

    def test_other_flaky_tests_are_not_retried(self):
        result = self.run_script("A.\n  flaky\n  flaky2", extra=["--retry", "A.flaky"])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("NEW FAILURE A.flaky2", result.stdout)
        self.assertNotIn("NEW FAILURE A.flaky\n", result.stdout)

    def test_retried_test_that_fails_again_is_a_failure(self):
        result = self.run_script("A.\n  crash", extra=["--retry", "A.crash"])
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("NEW FAILURE A.crash", result.stdout)

    def test_empty_test_list_is_an_error(self):
        result = self.run_script("")
        self.assertEqual(result.returncode, 2)
        self.assertIn("no tests found", result.stdout)


if __name__ == "__main__":
    unittest.main()
