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
#
# To replace it with one that we build: start ci.yml on main by hand with run_bootstrap,
# which builds a compiler from AnTT with no seed. Its artifact rattle-from-antt has the
# compiler and SHA256SUMS. Publish both as a release, and put its address and the two sums
# here. That compiler knows this tree's lang items, so then delete the bridge too.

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

# The seed refuses library/core, since it doesn't know the lang item that #14 added there:
# "error: unknown lang item" at #[lang = "win64_fn"]. So it first builds a bridge: this
# tree's stage 1, from a copy of core without that line. The bridge knows the item, and
# builds the real stage 1 from the unchanged tree. Only stage 1 is built twice.
# steps.sh is made for `set -euo pipefail` and for this folder. The options for antt are
# those of bootstrap.sh with a compiler given, so that it doesn't build antt again.
build_bridge() (
  # shellcheck source=/dev/null
  source bootstrap/steps.sh
  build_antt --config profile.release.lto=false --config profile.release.codegen-units=16
  generate_sources

  rm -rf build/seed/{core,bridge}
  mkdir build/seed/bridge
  cp --recursive --dereference library/core build/seed/core
  local marker='#[lang = "win64_fn"]' file=build/seed/core/src/ffi/function.rt
  [ "$(grep --count --line-regexp --fixed-strings "$marker" "$file")" = 1 ] ||
    { echo "error: library/core has no single line $marker, so the bridge needs a review" >&2; exit 1; }
  grep --invert-match --line-regexp --fixed-strings "$marker" "$file" > build/seed/function.rt
  mv build/seed/function.rt "$file"

  # steps.sh asks this for the file of each crate's root module.
  eval "tree_$(declare -f root)"
  # shellcheck disable=SC2329  # steps.sh calls it.
  root() {
    if [ "$1" = library/core ]; then echo build/seed/core/src/lib.rt; else tree_root "$1"; fi
  }
  WITHOUT_LOSSY_CASTS=yes compile build/seed/rattle build/seed/bridge compiler/cli/bootstrap
  link build/seed/rattle build/seed/bridge bootstrap
)

echo "Bridge"
build_bridge
./bootstrap.sh build/seed/bridge/bootstrap

rm -rf build/stage1/antt-cache
