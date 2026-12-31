#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Scan SBOMs with grype. Fail on high or critical findings nobody has accepted.

Prints only vulnerability numbers and components, because the CI log is public.
Exit codes: 0 nothing open, 1 open findings, 2 the scan itself did not work.
"""
import argparse
import collections
import dataclasses
import datetime
import json
import os
import subprocess
import sys
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
SERIOUS = ("High", "Critical")
MAX_DATABASE_AGE = datetime.timedelta(days=7)

Finding = collections.namedtuple("Finding", "component version id severity")


@dataclasses.dataclass
class Report:
    open: list
    proposed: list
    accepted: list
    waiting_for_debian: list
    unused: list
    unrated: list
    minor: int

    @property
    def failed(self):
        return bool(self.open or self.proposed)


def load_triage():
    with open(os.path.join(HERE, "triage.toml"), "rb") as f:
        return tomllib.load(f).get("finding", [])


def check_database(result, now):
    status = result.get("descriptor", {}).get("db", {}).get("status", {})
    if not status.get("valid") or "built" not in status:
        raise ValueError("grype used no valid vulnerability database")
    built = datetime.datetime.fromisoformat(status["built"])
    if now - built > MAX_DATABASE_AGE:
        raise ValueError("the vulnerability database is too old: %s" % built)


def evaluate(result, triage):
    entries = {}
    for entry in triage:
        if not entry["reason"].strip():
            raise ValueError("triage entry for %s has no reason" % entry["component"])
        for number in entry["ids"]:
            entries[entry["component"], number] = entry

    report = Report([], [], [], [], [], [], 0)
    used = set()
    for match in result["matches"]:
        artifact, vulnerability = match["artifact"], match["vulnerability"]
        finding = Finding(artifact["name"], artifact["version"], vulnerability["id"],
                          vulnerability["severity"])
        if finding.severity == "Unknown":
            report.unrated.append(finding)
            continue
        if finding.severity not in SERIOUS:
            report.minor += 1
            continue
        numbers = [vulnerability["id"]] + [r["id"] for r in match["relatedVulnerabilities"]]
        keys = [(finding.component, n) for n in numbers if (finding.component, n) in entries]
        used.update(keys)
        if keys:
            signed = any(entries[key]["accepted_by"].strip() for key in keys)
            (report.accepted if signed else report.proposed).append(finding)
        elif artifact["type"] == "deb" and vulnerability["fix"]["state"] != "fixed":
            # Nothing we could install yet. A new image gets the fix once Debian has it.
            report.waiting_for_debian.append(finding)
        else:
            report.open.append(finding)
    report.unused = sorted(set(entries) - used)
    return report


def check_debian_matching(document, result):
    """A Debian image always has some findings. None means that matching is broken."""
    packages = any(c.get("purl", "").startswith("pkg:deb/") for c in document["components"])
    if packages and not any(m["artifact"]["type"] == "deb" for m in result["matches"]):
        raise ValueError("the scanner matched no Debian package")


def run_grype(sbom):
    run = subprocess.run(["grype", "sbom:" + sbom, "-q", "-o", "json"], stdout=subprocess.PIPE)
    if run.returncode != 0:
        raise ValueError("grype failed with code %d" % run.returncode)
    result = json.loads(run.stdout)
    check_database(result, datetime.datetime.now(datetime.timezone.utc))
    with open(sbom, encoding="utf-8") as f:
        check_debian_matching(json.load(f), result)
    return result


def merge(results):
    return {"matches": [match for result in results for match in result["matches"]]}


def check_the_check(sbom):
    """The scanner must find problems in an SBOM that names the old OpenSSL 3.0.7."""
    with open(sbom, encoding="utf-8") as f:
        document = json.load(f)
    for component in document["components"]:
        if component["name"] == "openssl":
            for key in ("cpe", "purl"):
                component[key] = component[key].replace(component["version"], "3.0.7")
            component["version"] = "3.0.7"
    old = sbom + ".old-openssl.json"
    with open(old, "w", encoding="utf-8") as f:
        json.dump(document, f)
    report = evaluate(run_grype(old), [])
    if not any(finding.component == "openssl" and finding.version == "3.0.7"
               for finding in report.open):
        raise ValueError("the scanner found nothing in OpenSSL 3.0.7")


def by_hand(sboms):
    found = {}
    for sbom in sboms:
        with open(sbom, encoding="utf-8") as f:
            for component in json.load(f)["components"]:
                for item in component.get("properties", []):
                    if item["name"] == "rethinkdb:check_by_hand":
                        found[component["name"], component["version"]] = item["value"]
    return found


def print_report(report, sboms):
    for title, findings in (
            ("OPEN", report.open),
            ("PROPOSED, needs a name in ci/triage.toml", report.proposed),
            ("Accepted", report.accepted),
            ("Waiting for a fix from Debian", report.waiting_for_debian),
            ("Not rated yet, look at these", report.unrated)):
        print("\n%s: %d" % (title, len(set(findings))))
        for finding in sorted(set(findings)):
            print("  %s %s %s (%s)" % finding)
    print("\nMedium or lower: %d" % report.minor)
    print("\nNo longer found, remove from ci/triage.toml: %d" % len(report.unused))
    for key in report.unused:
        print("  %s %s" % key)
    print("\nScanners do not know these. Check by hand:")
    for (name, version), reason in sorted(by_hand(sboms).items()):
        print("  %s %s: %s" % (name, version, reason))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sbom", nargs="+", help="the first one must list OpenSSL")
    args = parser.parse_args()
    try:
        check_the_check(args.sbom[0])
        report = evaluate(merge([run_grype(sbom) for sbom in args.sbom]), load_triage())
    except (ValueError, KeyError) as error:
        print("ERROR: the scan did not work: %r" % error)
        return 2
    print_report(report, args.sbom)
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
