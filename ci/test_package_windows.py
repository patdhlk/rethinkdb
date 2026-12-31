"""Tests for package_windows.py. Run with: uv run --no-project python -m unittest discover -s ci"""
import hashlib
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import package_windows

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PackageWindowsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = os.path.join(tmp.name, "out")
        self.exe = os.path.join(tmp.name, "rethinkdb.exe")
        with open(self.exe, "wb") as f:
            f.write(b"MZ\r\n\x00binary")
        self.licences = os.path.join(tmp.name, "licences")
        with open(self.licences, "wb") as f:
            f.write(b"terms")

    def test_contents(self):
        path = package_windows.build(self.exe, "2.4.5-p2", self.out, self.licences)
        self.assertEqual(os.path.basename(path), "rethinkdb-2.4.5-p2-windows-x64.zip")
        with zipfile.ZipFile(path) as z:
            # The official zip has a top folder like this, too.
            self.assertEqual(sorted(z.namelist()), [
                "rethinkdb-2.4.5-p2/COPYRIGHT",
                "rethinkdb-2.4.5-p2/NOTES.md",
                "rethinkdb-2.4.5-p2/THIRD-PARTY-LICENSES.txt",
                "rethinkdb-2.4.5-p2/rethinkdb.exe"])
            self.assertEqual(z.read("rethinkdb-2.4.5-p2/rethinkdb.exe"), b"MZ\r\n\x00binary")
            with open(os.path.join(REPOSITORY, "NOTES.md"), "rb") as f:
                self.assertEqual(z.read("rethinkdb-2.4.5-p2/NOTES.md"), f.read())

    def test_checksum_file(self):
        path = package_windows.build(self.exe, "2.4.5-p2", self.out, self.licences)
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        # The format that "sha256sum -c" reads, so no carriage return.
        with open(path + ".sha256", "rb") as f:
            self.assertEqual(
                f.read(), b"%s  rethinkdb-2.4.5-p2-windows-x64.zip\n" % digest.encode())

    def test_missing_exe_is_an_error_and_leaves_no_zip(self):
        os.remove(self.exe)
        with self.assertRaises(FileNotFoundError):
            package_windows.build(self.exe, "2.4.5-p2", self.out, self.licences)
        self.assertFalse(os.path.exists(self.out) and os.listdir(self.out))


if __name__ == "__main__":
    unittest.main()
