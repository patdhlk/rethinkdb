#!/bin/bash
# Write the SBOM of our container image, and compare it with the server in the image.
# Needs docker, syft and uv. Usage: ci/image-sbom.sh IMAGE VERSION OUTPUT_FILE
set -euo pipefail

tmp=$(mktemp -d)
trap 'rm -r "$tmp"' EXIT
here=$(dirname "$0")

syft scan "docker:$1" -q -o "cyclonedx-json@1.6=$tmp/packages.json"
uv run --script "$here/sbom.py" write --platform linux --version "$2" \
  --merge "$tmp/packages.json" --out "$3"
docker run --rm "$1" rethinkdb --version > "$tmp/version.txt"
uv run --script "$here/sbom.py" check "$3" "$tmp/version.txt"
