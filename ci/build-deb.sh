#!/bin/bash
# Build the Debian 12 package. Run as root in a bookworm container that has uv, from an
# unpacked copy of the source. Usage: ci/build-deb.sh OUTPUT_DIRECTORY
set -euo pipefail

out=$(realpath "$1")
cd "$(dirname "$0")/.."

apt-get update -q
DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends \
  build-essential bzip2 ca-certificates curl debhelper devscripts fakeroot git \
  libcurl4-openssl-dev libncurses5-dev libprotobuf-dev libssl-dev m4 \
  protobuf-compiler python-is-python3 python3 wget zlib1g-dev

# The build scripts call python.
uv venv --python 3.11 /opt/venv
export PATH="/opt/venv/bin:$PATH"

# These are compiled in. OpenSSL, curl, zlib and protobuf come from Debian.
./configure --fetch boost --fetch gtest --fetch re2 --fetch jemalloc --fetch quickjs
make fetch
uv run --script ci/sbom.py licences --platform linux \
  --out packaging/debian/THIRD-PARTY-LICENSES.txt
echo debian/THIRD-PARTY-LICENSES.txt >> packaging/debian/docs
make build-deb DEB_RELEASE=bookworm

mkdir -p "$out"
cp build/packages/rethinkdb_*.deb "$out"
ls -l "$out"
