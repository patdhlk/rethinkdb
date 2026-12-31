#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Write and check the CycloneDX list of what is compiled into RethinkDB.

Versions come from mk/support/pkg/*.sh, so an updated library cannot be forgotten.
components.json has the rest, and the code that was copied into this repository.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPOSITORY = os.path.dirname(HERE)
PACKAGES = os.path.join(REPOSITORY, "mk", "support", "pkg")

# For code without a licence file of its own: where our copy of these terms is.
SHARED_LICENCES = {
    "MIT": "as printed at the end of this file",
    "Apache-2.0": "as in the COPYRIGHT file of RethinkDB",
    "BSD-3-Clause": "as printed for re2, with this copyright holder instead of Google",
    "LGPL-2.1-or-later": "https://www.gnu.org/licenses/old-licenses/lgpl-2.1.txt, "
                         "on Debian also in /usr/share/common-licenses/LGPL-2.1",
}

# The names in "rethinkdb --version", ours, and those of the Debian packages.
LIBRARY_NAMES = {
    "OpenSSL": {"openssl", "libssl3"},
    "zlib": {"zlib", "zlib1g"},
    "curl": {"curl", "libcurl4"},
}


def load_data():
    with open(os.path.join(HERE, "components.json"), encoding="utf-8") as f:
        return json.load(f)


def package_scripts():
    return {name[:-3] for name in os.listdir(PACKAGES)
            if name.endswith(".sh") and name != "pkg.sh"}


def package_version(package):
    with open(os.path.join(PACKAGES, package + ".sh"), encoding="utf-8") as f:
        versions = re.findall(r"^version=(\S+)$", f.read(), re.M)
    if len(versions) != 1:
        raise ValueError("%s.sh has %d version lines" % (package, len(versions)))
    return versions[0]


def fingerprint(path):
    """Hash a file, or all files below a directory, in this repository."""
    full = os.path.join(REPOSITORY, path)
    files = [full] if os.path.isfile(full) else [
        os.path.join(folder, name) for folder, _, names in os.walk(full) for name in names]
    if not files:
        raise ValueError("%s has no files" % path)
    digest = hashlib.sha256()
    for name in sorted(os.path.relpath(f, REPOSITORY).replace(os.sep, "/") for f in files):
        with open(os.path.join(REPOSITORY, name), "rb") as f:
            # Git may check out text files with other line ends on Windows.
            data = f.read().replace(b"\r\n", b"\n")
        digest.update(("%s\n%s\n" % (name, hashlib.sha256(data).hexdigest())).encode())
    return digest.hexdigest()


def check_copied_code(data):
    """Its versions are written by hand, so every change needs a look at the list."""
    for path, expected in data["copied_code"].items():
        actual = fingerprint(path)
        if actual != expected:
            raise ValueError(
                "%s changed. Check its entries in ci/components.json, then set its "
                "copied_code value to %s" % (path, actual))


def component(entry):
    version = entry.get("version") or package_version(entry["package"])
    result = {
        "type": "library",
        "bom-ref": "rethinkdb-embedded:%s@%s" % (entry["name"], version),
        "supplier": {"name": entry["supplier"]},
        "name": entry["name"],
        "version": version,
        "licenses": [{"license": {"id": entry["license"]}}],
    }
    for key in ("cpe", "purl"):
        if key in entry:
            result[key] = entry[key].format(version=version)
    result["properties"] = [
        {"name": "rethinkdb:" + key, "value": entry[key]}
        for key in ("part", "check_by_hand") if key in entry]
    return result


def components(platform, data=None):
    data = data or load_data()
    known = {c["package"] for c in data["components"] if "package" in c}
    known |= set(data["not_shipped"])
    if known != package_scripts():
        raise ValueError("components.json and mk/support/pkg differ: %s"
                         % ", ".join(sorted(known ^ package_scripts())))
    check_copied_code(data)
    return [component(c) for c in data["components"] if platform in c["platforms"]]


def document(platform, version):
    return {
        "$schema": "http://cyclonedx.org/schema/bom-1.6.schema.json",
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": "urn:uuid:" + str(uuid.uuid4()),
        "version": 1,
        "metadata": {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "component": {
                "type": "application",
                "bom-ref": "rethinkdb@" + version,
                "name": "rethinkdb",
                "version": version,
                "description": "Unofficial build for %s. Lists what is compiled in." % platform,
                "licenses": [{"license": {"id": "Apache-2.0"}}],
                "purl": "pkg:github/patdhlk/rethinkdb@" + version,
            },
        },
        "components": components(platform),
    }


def mit_text():
    """The terms in the first comment of rapidjson.h, without its copyright line."""
    lines = []
    with open(os.path.join(REPOSITORY, "src", "rapidjson", "rapidjson.h"), encoding="utf-8") as f:
        for line in f:
            if not line.startswith("//"):
                break
            lines.append(line[2:].strip())
    return "\n".join(lines[1:]).strip()


def comment_with(path, words):
    """The block comment in a source file that contains these words."""
    with open(os.path.join(REPOSITORY, path), encoding="utf-8") as f:
        for text in re.findall(r"/\*(.*?)\*/", f.read(), re.S):
            if words in text:
                return "\n".join(line.strip().lstrip("*").strip() for line in text.splitlines())
    raise ValueError("%s has no comment with %r" % (path, words))


def licences(platform, external):
    """The licence texts of everything compiled in. external has the unpacked sources."""
    texts, notices = [], []
    for entry in load_data()["components"]:
        if platform not in entry["platforms"]:
            continue
        version = entry.get("version") or package_version(entry["package"])
        title = "%s %s, %s, copyright %s" % (
            entry["name"], version, entry["license"], entry["supplier"])
        if "license_file" in entry:
            path = os.path.join(
                external, "%s_%s" % (entry["package"], version), entry["license_file"])
            with open(path, encoding="utf-8", errors="replace") as f:
                texts.append("%s\n%s\n%s\n\n%s" % ("=" * 78, title, "=" * 78, f.read().strip()))
        elif "license_comment" in entry:
            texts.append("%s\n%s\n%s\n\n%s" % ("=" * 78, title, "=" * 78, comment_with(
                entry["license_comment"], entry["supplier"]).strip()))
        else:
            notices.append("%s\n    Terms: %s" % (title, SHARED_LICENCES[entry["license"]]))
    rule = "=" * 78
    return "\n\n".join(
        ["This build of RethinkDB contains the following software of others."] + texts
        + ["%s\nCode copied into RethinkDB, and parts of the admin page\n%s" % (rule, rule),
           "\n".join(notices), "%s\nMIT\n%s" % (rule, rule), mit_text()]) + "\n"


def merge(scanned, embedded):
    return dict(scanned, components=scanned.get("components", []) + embedded)


def changes(old, new):
    """Describe every component whose version differs."""
    before, after = ({c["name"]: c.get("version", "unknown") for c in s["components"]}
                     for s in (old, new))
    return ["%s: %s -> %s" % (name, before.get(name, "none"), after.get(name, "none"))
            for name in sorted(set(before) | set(after))
            if before.get(name) != after.get(name)]


def compare(sbom, version_output):
    """Raise ValueError unless the SBOM has the versions that the binary reports."""
    lines = re.findall(r"^Libraries: (.*?)\s*$", version_output, re.M)
    if len(lines) != 1:
        raise ValueError("no Libraries line in %r" % version_output)
    for library in lines[0].split(", "):
        name, actual = library.split(" ")
        listed = [c["version"] for c in sbom["components"]
                  if c["name"] in LIBRARY_NAMES[name]]
        if not listed:
            raise ValueError("the SBOM lacks %s" % name)
        for version in listed:
            # Debian: 1:1.2.13.dfsg-1 is zlib 1.2.13.
            upstream = re.sub(r"^\d+:", "", version)
            if not re.fullmatch(re.escape(actual) + r"(\.dfsg.*|[-+~].*)?", upstream):
                raise ValueError("the SBOM lists %s %s, but the binary has %s"
                                 % (name, version, actual))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("write")
    write.add_argument("--platform", choices=["windows", "linux"], required=True)
    write.add_argument("--version", required=True)
    write.add_argument("--merge", help="add our components to this SBOM, made by syft")
    write.add_argument("--out", required=True)
    texts = commands.add_parser("licences")
    texts.add_argument("--platform", choices=["windows", "linux"], required=True)
    texts.add_argument("--external", default=os.path.join(REPOSITORY, "external"))
    texts.add_argument("--out", required=True)
    check = commands.add_parser("check")
    check.add_argument("sbom")
    check.add_argument("version_output", help="file with the output of rethinkdb --version")
    difference = commands.add_parser("changes")
    difference.add_argument("old")
    difference.add_argument("new")
    args = parser.parse_args()

    if args.command == "changes":
        with open(args.old, encoding="utf-8") as old, open(args.new, encoding="utf-8") as new:
            print("\n".join(changes(json.load(old), json.load(new))) or "No changes.")
        return
    if args.command == "check":
        with open(args.sbom, encoding="utf-8") as f, \
                open(args.version_output, encoding="utf-8-sig") as output:
            compare(json.load(f), output.read())
        print("The SBOM matches the binary.")
        return
    if args.command == "licences":
        text = licences(args.platform, args.external)
        with open(args.out, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return
    if args.merge:
        with open(args.merge, encoding="utf-8") as f:
            result = merge(json.load(f), components(args.platform))
    else:
        result = document(args.platform, args.version)
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
