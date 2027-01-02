#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail

curl_patch=$(realpath "$(dirname "$0")/curl-variant-deps.patch")
cd "$1"
url=https://github.com/yahuisme/packages.git
rm -f .custom-revisions.tsv
stage=$(mktemp -d -t mx4200-packages.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
git clone --depth=1 --single-branch --branch main "$url" "$stage/packages"
revision=$(git -C "$stage/packages" rev-parse --verify HEAD)
[[ "$revision" =~ ^[0-9a-f]{40}$ ]]

recipes=(luci-app-easyproxy sing-box-tiny luci-app-easymesh prplmesh-easymesh)
for name in "${recipes[@]}"; do
    test -s "$stage/packages/$name/Makefile" || { echo "ERROR: missing $name/Makefile" >&2; exit 1; }
done
# Keep the GnuTLS variant's dependencies out of the OpenSSL build.
if ! git apply --reverse --check --quiet "$curl_patch"; then
    git apply "$curl_patch"
fi
# Remove the official sing-box link and the former custom directory as well.
if [ -d package/feeds ]; then
    matches=(-name sing-box)
    for name in "${recipes[@]}"; do
        matches+=(-o -name "$name")
    done
    find package/feeds -type l \( "${matches[@]}" \) -delete
fi
for name in sing-box "${recipes[@]}"; do
    rm -rf -- "package/$name"
done
for name in "${recipes[@]}"; do
    cp -a -- "$stage/packages/$name" "package/$name"
done
printf 'yahuisme/packages\t%s\t%s\n' "$url" "$revision" > .custom-revisions.tsv
printf 'Custom packages source: %s\n' "$revision"
