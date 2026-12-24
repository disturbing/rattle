#!/bin/bash
# Makes rattle/build/rattle, which //:bootstrapped copies and no checkout has.
#
# No prebuilt compiler is built from this tree. The only one is of anthropics/rattle
# 3237c14, which has none of d-rattle's compiler changes, so tests run with it would
# not test this tree. It is used as a seed instead: `bootstrap.sh <seed>` has it
# build stage 1, and the tree's compiler builds itself from there. The seed is then
# trusted, and no stage has a theorem (rattle/bootstrap.sh).
#
# The seed was built by mikamika06/rattleup, not by us or by Anthropic. It is
# checked against both sums before it runs, and it is never cached.

set -euo pipefail

url=https://github.com/disturbing/rattle/releases/download/toolchain-3237c1496/rattle-linux-x86_64.gz
archive_sha=b96babe9970fa4a717ab8689c19b9279ac3cd6e9b714e93f44175971faf69cf5
compiler_sha=f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0

cd "$(dirname "$0")/../../rattle"

command -v rustup > /dev/null || { echo "rustup is required to build AnTT" >&2; exit 1; }
(cd ../antt && rustup target add x86_64-unknown-linux-musl)

# REPO.bazel keeps build/seed out of the workspace.
mkdir -p build/seed
curl --fail --location --silent --show-error --proto '=https' --retry 3 \
  --output build/seed/rattle.gz "$url"
echo "$archive_sha  build/seed/rattle.gz" | sha256sum --check --strict -
gzip --decompress --stdout build/seed/rattle.gz > build/seed/rattle
echo "$compiler_sha  build/seed/rattle" | sha256sum --check --strict -
chmod +x build/seed/rattle

./bootstrap.sh build/seed/rattle

rm -rf build/stage1/antt-cache
