#!/bin/bash
# Install syft and grype on an x64 Linux machine. Usage: ci/install-scanners.sh DIRECTORY
set -euo pipefail

mkdir -p "$1"
install_tool () {
    local archive=$1_$2_linux_amd64.tar.gz tmp
    tmp=$(mktemp -d)
    curl -fsSL --retry 3 -o "$tmp/$archive" \
      "https://github.com/anchore/$1/releases/download/v$2/$archive"
    echo "$3  $tmp/$archive" | sha256sum -c -
    tar xzf "$tmp/$archive" -C "$4" "$1"
    rm -r "$tmp"
}
install_tool syft 1.58.0 8bf6b1b9f1cd0b9eaca595f8f4b45f5d2815850a5b0f78d31fac0023772d24e8 "$1"
install_tool grype 0.124.0 eac3d7bfde660dcf286c32da3e470e1dd957fe5fe31bf4b32967587b35fb28fe "$1"
