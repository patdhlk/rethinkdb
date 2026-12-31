"""Tests for collect_release.py. Run with: uv run --no-project python -m unittest discover -s ci"""
import hashlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import collect_release


class CollectReleaseTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source, self.out = os.path.join(tmp.name, "in"), os.path.join(tmp.name, "out")
        os.makedirs(os.path.join(self.source, "artifact"))
        for name in collect_release.file_names("2.4.5-p2"):
            self.add(name, name.encode())

    def add(self, name, data, checksum=None):
        path = os.path.join(self.source, "artifact", name)
        with open(path, "wb") as f:
            f.write(data)
        with open(path + ".sha256", "w") as f:
            f.write("%s  %s\n" % (checksum or hashlib.sha256(data).hexdigest(), name))

    def test_names(self):
        self.assertEqual(collect_release.file_names("2.4.5-p2"), [
            "rethinkdb-2.4.5-p2-debian.cdx.json",
            "rethinkdb-2.4.5-p2-debian12-amd64.deb",
            "rethinkdb-2.4.5-p2-image-linux-amd64.tar.gz",
            "rethinkdb-2.4.5-p2-image.cdx.json",
            "rethinkdb-2.4.5-p2-windows-x64.zip",
            "rethinkdb-2.4.5-p2-windows.cdx.json"])

    def test_collects_the_files_and_one_checksum_list(self):
        collect_release.collect("2.4.5-p2", self.source, self.out)
        names = collect_release.file_names("2.4.5-p2")
        self.assertEqual(sorted(os.listdir(self.out)), sorted(names + ["SHA256SUMS"]))
        with open(os.path.join(self.out, "SHA256SUMS")) as f:
            self.assertEqual([line.split("  ")[1].strip() for line in f], names)

    def test_missing_file_wrong_checksum_and_missing_checksum_are_errors(self):
        name = "rethinkdb-2.4.5-p2-windows-x64.zip"
        self.add(name, b"changed", checksum="0" * 64)
        with self.assertRaisesRegex(ValueError, name):
            collect_release.collect("2.4.5-p2", self.source, self.out)
        os.remove(os.path.join(self.source, "artifact", name + ".sha256"))
        with self.assertRaises(ValueError):
            collect_release.collect("2.4.5-p2", self.source, self.out)
        os.remove(os.path.join(self.source, "artifact", name))
        with self.assertRaisesRegex(ValueError, name):
            collect_release.collect("2.4.5-p2", self.source, self.out)


if __name__ == "__main__":
    unittest.main()
