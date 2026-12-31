"""Tests for sbom.py. Run with: uv run --no-project python -m unittest discover -s ci"""
import copy
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import sbom


def by_name(components):
    return {component["name"]: component for component in components}


class ComponentsTest(unittest.TestCase):
    def test_openssl_on_windows(self):
        openssl = by_name(sbom.components("windows"))["openssl"]
        self.assertEqual(openssl["version"], "3.5.10")
        self.assertEqual(
            openssl["cpe"], "cpe:2.3:a:openssl:openssl:3.5.10:*:*:*:*:*:*:*")
        self.assertEqual(openssl["licenses"], [{"license": {"id": "Apache-2.0"}}])

    def test_only_compiled_in_libraries_are_listed(self):
        windows, linux = (set(by_name(sbom.components(p))) for p in ("windows", "linux"))
        self.assertLessEqual({"curl", "zlib", "protobuf", "boost", "quickjs", "re2"}, windows)
        self.assertNotIn("jemalloc", windows)
        # The Debian package uses these from the system.
        self.assertFalse({"openssl", "curl", "zlib", "protobuf"} & linux)
        self.assertLessEqual({"jemalloc", "boost", "quickjs", "re2"}, linux)
        # Tests do not ship.
        self.assertNotIn("gtest", windows | linux)

    def test_embedded_code_is_listed(self):
        found = by_name(sbom.components("linux"))
        self.assertEqual(found["jquery"]["purl"], "pkg:npm/jquery@1.7.2")
        self.assertIn("cJSON", found)

    def test_package_script_without_an_entry_is_an_error(self):
        data = copy.deepcopy(sbom.load_data())
        data["components"] = [c for c in data["components"] if c.get("package") != "re2"]
        with self.assertRaisesRegex(ValueError, "re2"):
            sbom.components("windows", data)

    def test_entry_without_a_package_script_is_an_error(self):
        data = copy.deepcopy(sbom.load_data())
        data["not_shipped"]["nosuchlib"] = "test"
        with self.assertRaisesRegex(ValueError, "nosuchlib"):
            sbom.components("windows", data)


class CopiedCodeTest(unittest.TestCase):
    def test_known_copied_code_is_listed(self):
        found = by_name(sbom.components("windows"))
        self.assertEqual(found["http_parser"]["version"], "2.3.0")
        for name in ("sha1", "less", "jquery.lightbox_me", "jquery.color", "datejs"):
            self.assertIn(name, found)
        # The page has two versions of this library.
        self.assertEqual(
            {c["version"] for c in sbom.components("windows") if c["name"] == "handlebars"},
            {"1.0.0", "3.0.1"})

    def test_windows_line_ends_do_not_count_as_a_change(self):
        with tempfile.TemporaryDirectory(dir=sbom.REPOSITORY) as tmp:
            path = os.path.join(tmp, "file.cc")
            results = []
            for data in (b"a\nb\n", b"a\r\nb\r\n", b"a\nc\n"):
                with open(path, "wb") as f:
                    f.write(data)
                results.append(sbom.fingerprint(os.path.relpath(path, sbom.REPOSITORY)))
        self.assertEqual(results[0], results[1])
        self.assertNotEqual(results[0], results[2])

    def test_changed_copied_code_is_an_error(self):
        data = copy.deepcopy(sbom.load_data())
        for path in ("src/cjson", "src/gen/web_assets.cc", "src/http/http_parser.cc"):
            self.assertIn(path, data["copied_code"])
        data["copied_code"]["src/cjson"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "src/cjson"):
            sbom.components("windows", data)


class DocumentTest(unittest.TestCase):
    def test_document(self):
        document = sbom.document("windows", "2.4.5-p2")
        self.assertEqual((document["bomFormat"], document["specVersion"]), ("CycloneDX", "1.6"))
        self.assertEqual(document["metadata"]["component"]["name"], "rethinkdb")
        self.assertEqual(document["metadata"]["component"]["version"], "2.4.5-p2")
        refs = [c["bom-ref"] for c in document["components"]]
        self.assertEqual(len(refs), len(set(refs)))
        json.dumps(document)

    def test_merge_keeps_both_lists(self):
        scanned = {"bomFormat": "CycloneDX", "specVersion": "1.6",
                   "metadata": {"component": {"name": "image"}},
                   "components": [{"bom-ref": "x", "type": "library", "name": "libssl3",
                                   "version": "3.0.17-1~deb12u3"}]}
        merged = sbom.merge(scanned, sbom.components("linux"))
        self.assertLessEqual({"libssl3", "quickjs"}, set(by_name(merged["components"])))
        self.assertEqual(merged["metadata"]["component"]["name"], "image")


class ChangesTest(unittest.TestCase):
    def test_changed_added_and_removed(self):
        def listing(**versions):
            return {"components": [{"name": n, "version": v} for n, v in versions.items()]}
        self.assertEqual(
            sbom.changes(listing(libssl3="1", zlib1g="1", old="1"),
                         listing(libssl3="2", zlib1g="1", new="1")),
            ["libssl3: 1 -> 2", "new: none -> 1", "old: 1 -> none"])


class LicencesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.external = tmp.name
        for c in sbom.load_data()["components"]:
            if "package" in c:
                folder = os.path.join(tmp.name, "%s_%s" % (
                    c["package"], sbom.package_version(c["package"])))
                os.mkdir(folder)
                with open(os.path.join(folder, c["license_file"]), "w") as f:
                    f.write("terms of " + c["name"])

    def test_full_texts_and_notices(self):
        text = sbom.licences("windows", self.external)
        self.assertIn("terms of openssl", text)
        self.assertNotIn("terms of jemalloc", text)
        self.assertIn("jquery 1.7.2, MIT, copyright jQuery", text)
        self.assertIn("Copyright (c) 2011, Micael Hildenborg", text)
        self.assertIn("Permission is hereby granted, free of charge", text)

    def test_missing_text_is_an_error(self):
        os.remove(os.path.join(self.external, "openssl_3.5.10", "LICENSE.txt"))
        with self.assertRaises(FileNotFoundError):
            sbom.licences("windows", self.external)

    def test_every_licence_without_its_own_text_is_covered(self):
        for c in sbom.load_data()["components"]:
            if "license_file" not in c and "license_comment" not in c:
                self.assertIn(c["license"], sbom.SHARED_LICENCES)


class CompareTest(unittest.TestCase):
    WINDOWS = "rethinkdb 2.4.5-p2 (MSC)\nLibraries: OpenSSL 3.5.10, zlib 1.4, curl 8.24.0\n"

    def test_equal(self):
        sbom.compare(sbom.document("windows", "2.4.5-p2"), self.WINDOWS)

    def test_different_version_is_an_error(self):
        for output in (self.WINDOWS.replace("3.5.10", "3.5.1"),
                       self.WINDOWS.replace("3.5.10", "3.5.11"),
                       self.WINDOWS.replace("zlib 1.4", "zlib 1.4.1")):
            with self.assertRaises(ValueError):
                sbom.compare(sbom.document("windows", "2.4.5-p2"), output)

    def test_missing_library_or_line_is_an_error(self):
        document = sbom.document("windows", "2.4.5-p2")
        with self.assertRaisesRegex(ValueError, "Libraries"):
            sbom.compare(document, "rethinkdb 2.4.5-p2\n")
        document["components"] = [
            c for c in document["components"] if c["name"] != "zlib"]
        with self.assertRaisesRegex(ValueError, "zlib"):
            sbom.compare(document, self.WINDOWS)

    def test_debian_versions(self):
        document = {"components": [
            {"name": "libssl3", "version": "3.0.17-1~deb12u3"},
            {"name": "zlib1g", "version": "1:1.2.13.dfsg-1"},
            {"name": "libcurl4", "version": "7.88.1-10+deb12u15"}]}
        output = "Libraries: OpenSSL 3.0.17, zlib 1.2.13, curl 7.88.1\n"
        sbom.compare(document, output)
        with self.assertRaises(ValueError):
            sbom.compare(document, output.replace("3.0.17", "3.0.1"))


if __name__ == "__main__":
    unittest.main()
