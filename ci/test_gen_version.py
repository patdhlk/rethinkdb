"""Tests for scripts/gen-version.sh."""
import os
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "scripts", "gen-version.sh")


@unittest.skipIf(os.name == "nt", "the build runs this script in Cygwin")
class GenVersionTest(unittest.TestCase):
    def version_from(self, content):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "VERSION")
            with open(path, "wb") as f:
                f.write(content)
            return subprocess.check_output(
                ["bash", SCRIPT], env=dict(os.environ, VERSION_FILE=path))

    def test_unix_line_ending(self):
        self.assertEqual(self.version_from(b"2.4.5-p1\n"), b"2.4.5-p1\n")

    def test_windows_line_ending(self):
        # A carriage return here ends up inside the MSVC command line.
        self.assertEqual(self.version_from(b"2.4.5-p1\r\n"), b"2.4.5-p1\n")


if __name__ == "__main__":
    unittest.main()
