#!/bin/bash
# Makes rattle/build/rattle, which //:bootstrapped copies and no checkout has.
#
# The seed is a compiler of an older commit of this repository: `bootstrap.sh <seed>` has it
# build stage 1, and the tree's compiler builds itself from there. The seed is then trusted,
# and no stage has a theorem (rattle/bootstrap.sh).
#
# It was built from AnTT, with no seed, at 8c3fdec31, by ci.yml's job bootstrap:
# https://github.com/disturbing/rattle/actions/runs/51543923384. The compiler that this script
# built at the same commit from another seed, mikamika06/rattleup's, has the same bytes. It is
# checked against both sums before it runs, and it is never cached.
#
# A seed must know every lang item of library/core. If a change adds one, use the new item in a
# later change than the one that teaches it to the compiler, or replace the seed: start ci.yml
# on main by hand with run_bootstrap, publish its artifact rattle-from-antt as a release, and
# put its address and the two sums here.

set -euo pipefail

url=https://github.com/disturbing/rattle/releases/download/toolchain-8c3fdec31/rattle-linux-x86_64.gz
archive_sha=98fb7e2d0660a87b41e20a80217280fb77890daf875fe6e3953145eba343e896
compiler_sha=45fbe3b2300b4805bba5278e4d0151f908ee4dec3cc8eeff8ff275e65e191838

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

./bootstrap.sh "$PWD/build/seed/rattle"

rm -rf build/stage1/antt-cache
