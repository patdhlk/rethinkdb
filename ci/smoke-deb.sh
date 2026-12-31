#!/bin/bash
# Run the smoke test on an installed Debian package. Run as root in a clean
# bookworm container that has uv. Usage: ci/smoke-deb.sh DEB VERSION
set -euo pipefail

deb=$(realpath "$1")
version=$2
cd "$(dirname "$0")/.."

apt-get update -q
DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends \
  ca-certificates curl openssl "$deb"

case $(dpkg --print-architecture) in
  amd64) sha256=6de377de369f7f4a2a72ef901fe69eaafccfdb6ccd8b698d2f6f6085ba3358bc ;;
  arm64) sha256=6af48c0fd656eb7fb1265a38f47d7c008da05ec6ebb7048a8ce99caf741fb573 ;;
esac
curl -fsSL --retry 3 -o /tmp/official.deb "https://download.rethinkdb.com/repository/debian-bookworm/pool/r/rethinkdb/rethinkdb_2.4.4~0bookworm_$(dpkg --print-architecture).deb"
echo "$sha256  /tmp/official.deb" | sha256sum -c -
dpkg-deb -x /tmp/official.deb /tmp/official

export PYTHONDONTWRITEBYTECODE=1
uv run --locked ci/smoke.py /usr/bin/rethinkdb --expect-version "$version" \
  --stock-binary /tmp/official/usr/bin/rethinkdb
