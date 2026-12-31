#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Collect the files of a release from the CI artifacts, and check their checksums."""
import argparse
import hashlib
import os
import re
import shutil

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAX_NOTES = 120000  # GitHub refuses 125000 characters and more.


def file_names(version):
    prefix = "rethinkdb-" + version
    return sorted([
        prefix + "-windows-x64.zip",
        prefix + "-windows.cdx.json",
        prefix + "-debian.cdx.json",
        prefix + "-image-linux-amd64.tar.gz",
        prefix + "-image.cdx.json",
        prefix + "-debian12-amd64.deb",
    ])


def notes(version, text):
    """The section about this version in NOTES.md, without its heading."""
    match = re.search(r"^# Release %s\b(?![-.])[^\n]*\n(.*?)(?=^# Release |\Z)" % re.escape(version),
                      text, re.M | re.S)
    if not match:
        raise ValueError("NOTES.md has no section for %s" % version)
    section = match.group(1).strip() + "\n"
    if len(section) > MAX_NOTES:
        raise ValueError("the notes for %s are too long" % version)
    return section


def collect(version, source, out):
    found = {name: os.path.join(folder, name)
             for folder, _, names in os.walk(source) for name in names}
    lines = []
    for name in file_names(version):
        if name not in found or name + ".sha256" not in found:
            raise ValueError("%s or its checksum is missing" % name)
        with open(found[name], "rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        with open(found[name + ".sha256"], encoding="ascii") as f:
            if f.read().split()[0].lower() != digest:
                raise ValueError("%s does not match its checksum" % name)
        lines.append("%s  %s\n" % (digest, name))

    os.makedirs(out)
    for name in file_names(version):
        shutil.copyfile(found[name], os.path.join(out, name))
    with open(os.path.join(out, "SHA256SUMS"), "w", encoding="ascii", newline="\n") as f:
        f.writelines(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("source")
    parser.add_argument("out")
    parser.add_argument("notes", help="file to write the release notes to")
    args = parser.parse_args()
    with open(os.path.join(REPOSITORY, "NOTES.md"), encoding="utf-8") as f:
        section = notes(args.version, f.read())
    collect(args.version, args.source, args.out)
    with open(args.notes, "w", encoding="utf-8") as f:
        f.write(section)


if __name__ == "__main__":
    main()
