"""Tests for scan.py. Run with: uv run --no-project python -m unittest discover -s ci"""
import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scan

NOW = datetime.datetime(2026, 12, 31, tzinfo=datetime.timezone.utc)


def match(component, vulnerability, severity="High", related=(), kind="UnknownPackage", fix="fixed"):
    return {"artifact": {"name": component, "version": "1", "type": kind},
            "vulnerability": {"id": vulnerability, "severity": severity, "fix": {"state": fix}},
            "relatedVulnerabilities": [{"id": r} for r in related]}


def result(*matches, built="2026-12-30T06:00:00Z"):
    return {"matches": list(matches),
            "descriptor": {"db": {"status": {"built": built, "valid": True}}}}


def entry(**kwargs):
    return dict({"component": "curl", "ids": ["CVE-1"], "reason": "not reachable",
                 "accepted_by": "someone", "date": datetime.date(2026, 12, 31)}, **kwargs)


def keys(findings):
    return [(f.component, f.id) for f in findings]


class EvaluateTest(unittest.TestCase):
    def test_high_and_critical_are_open(self):
        report = scan.evaluate(result(
            match("curl", "CVE-1"), match("zlib", "CVE-2", "Critical"),
            match("zlib", "CVE-3", "Medium")), [])
        self.assertEqual(keys(report.open), [("curl", "CVE-1"), ("zlib", "CVE-2")])

    def test_accepted_finding_is_not_open(self):
        report = scan.evaluate(result(match("curl", "CVE-1")), [entry()])
        self.assertEqual((keys(report.open), keys(report.accepted)), ([], [("curl", "CVE-1")]))

    def test_entry_applies_to_its_component_and_id_only(self):
        report = scan.evaluate(result(match("curl", "CVE-2"), match("zlib", "CVE-1")), [entry()])
        self.assertEqual(len(report.open), 2)

    def test_related_cve_number_is_enough(self):
        report = scan.evaluate(result(match("curl", "GHSA-x", related=["CVE-1"])), [entry()])
        self.assertEqual(report.open, [])

    def test_proposal_without_a_name_does_not_count(self):
        report = scan.evaluate(result(match("curl", "CVE-1")), [entry(accepted_by="")])
        self.assertEqual(keys(report.proposed), [("curl", "CVE-1")])
        self.assertTrue(report.failed)

    def test_entry_without_a_reason_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "reason"):
            scan.evaluate(result(), [entry(reason=" ")])

    def test_unused_entry_is_reported(self):
        report = scan.evaluate(result(), [entry()])
        self.assertEqual(report.unused, [("curl", "CVE-1")])
        self.assertFalse(report.failed)

    def test_unrated_findings_are_listed_and_minor_ones_counted(self):
        report = scan.evaluate(result(
            match("curl", "CVE-1", "Unknown"), match("curl", "CVE-2", "Medium"),
            match("curl", "CVE-3", "Low")), [])
        self.assertEqual(keys(report.unrated), [("curl", "CVE-1")])
        self.assertEqual(report.minor, 2)
        self.assertFalse(report.failed)

    def test_debian_package_without_a_fix_is_listed_but_does_not_fail(self):
        report = scan.evaluate(result(
            match("libc6", "CVE-1", kind="deb", fix="wont-fix"),
            match("libssl3", "CVE-2", kind="deb", fix="fixed")), [])
        self.assertEqual(keys(report.open), [("libssl3", "CVE-2")])
        self.assertEqual(keys(report.waiting_for_debian), [("libc6", "CVE-1")])


class DatabaseTest(unittest.TestCase):
    def test_recent_database(self):
        scan.check_database(result(), NOW)

    def test_old_missing_or_invalid_database_is_an_error(self):
        broken = result()
        broken["descriptor"]["db"]["status"]["valid"] = False
        for bad in (result(built="2026-12-01T06:00:00Z"), {"matches": [], "descriptor": {}}, broken):
            with self.assertRaises(ValueError):
                scan.check_database(bad, NOW)


class DebianMatchingTest(unittest.TestCase):
    def test_image_without_any_debian_finding_is_an_error(self):
        document = {"components": [{"name": "libc6", "purl": "pkg:deb/debian/libc6@1"}]}
        scan.check_debian_matching(document, result(match("libc6", "CVE-1", "Low", kind="deb")))
        with self.assertRaisesRegex(ValueError, "Debian"):
            scan.check_debian_matching(document, result(match("curl", "CVE-1")))

    def test_list_without_debian_packages_needs_none(self):
        scan.check_debian_matching({"components": [{"name": "curl"}]}, result())


class TriageFileTest(unittest.TestCase):
    def test_file_is_valid(self):
        scan.evaluate(result(), scan.load_triage())


if __name__ == "__main__":
    unittest.main()
