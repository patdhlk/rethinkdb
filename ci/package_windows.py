#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Pack rethinkdb.exe and its documents into a zip with a checksum file."""
import argparse
import hashlib
import os
import zipfile

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCUMENTS = ["COPYRIGHT", "NOTES.md"]


def build(exe, version, out_dir, licences):
    """Write the zip and its .sha256 file to out_dir. Return the path of the zip."""
    folder = "rethinkdb-" + version
    files = [("rethinkdb.exe", exe), ("THIRD-PARTY-LICENSES.txt", licences)]
    files += [(name, os.path.join(REPOSITORY, name)) for name in DOCUMENTS]
    for _, source in files:
        if not os.path.isfile(source):
            raise FileNotFoundError(source)

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, folder + "-windows-x64.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, source in files:
            z.write(source, folder + "/" + name)

    with open(path, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    with open(path + ".sha256", "w", encoding="ascii", newline="\n") as f:
        f.write("%s  %s\n" % (digest, os.path.basename(path)))
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe")
    parser.add_argument("--version", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--licences", required=True, help="made by sbom.py licences")
    args = parser.parse_args()
    print(build(args.exe, args.version, args.out, args.licences))


if __name__ == "__main__":
    main()
