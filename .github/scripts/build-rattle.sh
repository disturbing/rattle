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

# The seed can't read two things of this tree, both from the port to Windows:
#
# - the lang item that #14 added to library/core: "error: unknown lang item" at #[lang = "win64_fn"];
# - the target of a crate that supports Windows too: "error: unknown target" at
#   #![targets("x86_64-linux", "x86_64-windows")].
#
# So it first builds a bridge: this tree's stage 1, from a copy of the crates without that line of
# core, and with only Linux in each such list. Neither changes what is compiled for Linux. The
# bridge knows both, and builds the real stage 1 from the unchanged tree. Only stage 1 is built twice.
# steps.sh is made for `set -euo pipefail` and for this folder. The options for antt are
# those of bootstrap.sh with a compiler given, so that it doesn't build antt again.

# copy_for_seed FOLDER CRATE.. Copies the crates' sources into FOLDER, as the seed can read them. It
# stops if they have either thing in a form that this wasn't written for.
copy_for_seed() {
  local copies=$1 crate folder file lines changed=0
  local both='#![targets("x86_64-linux", "x86_64-windows")]' linux='#![targets("x86_64-linux")]'
  local item='#[lang = "win64_fn"]'
  shift

  rm -rf "$copies"
  for crate; do
    file=$(root "$crate")
    [ -f "$file" ] || { echo "error: the bridge finds no single root file of $crate" >&2; return 1; }
    folder=$(dirname "$file")
    mkdir -p "$copies/$folder"
    cp --recursive --dereference "$folder/." "$copies/$folder"

    file=$copies/$file
    lines=$(grep -E '^[[:space:]]*#!\[[[:space:]]*targets' "$file" || true)
    case $lines in
      '' | "$linux") ;;
      "$both")
        awk -v both="$both" -v linux="$linux" '{ print($0 == both ? linux : $0) }' "$file" > "$copies/rewritten"
        mv "$copies/rewritten" "$file"
        changed=$((changed + 1))
        ;;
      *)
        echo "error: $crate has other targets than the bridge knows, so it needs a review: $lines" >&2
        return 1
        ;;
    esac
  done
  [ "$changed" -gt 0 ] ||
    { echo "error: no crate of stage 1 lists x86_64-windows, so the bridge needs a review" >&2; return 1; }

  file=$copies/library/core/src/ffi/function.rt
  [ "$(grep --recursive --fixed-strings --no-filename 'lang = "win64_fn"' "$copies")" = "$item" ] &&
    [ "$(grep --count --line-regexp --fixed-strings "$item" "$file")" = 1 ] ||
    { echo "error: library/core has no single line $item, so the bridge needs a review" >&2; return 1; }
  grep --invert-match --line-regexp --fixed-strings "$item" "$file" > "$copies/rewritten"
  mv "$copies/rewritten" "$file"
  echo "  the seed reads $# crates, $changed of them with only Linux as their target"
}

build_bridge() (
  # shellcheck source=/dev/null
  source bootstrap/steps.sh
  build_antt --config profile.release.lto=false --config profile.release.codegen-units=16
  generate_sources

  rm -rf build/seed/bridge
  mkdir build/seed/bridge
  # shellcheck disable=SC2046  # No crate's name has a space.
  copy_for_seed build/seed/tree $(crates compiler/cli/bootstrap) || exit 1

  # steps.sh asks this for the file of each crate's root module.
  eval "tree_$(declare -f root)"
  # shellcheck disable=SC2329  # steps.sh calls it.
  root() { echo "build/seed/tree/$(tree_root "$1")"; }
  WITHOUT_LOSSY_CASTS=yes compile build/seed/rattle build/seed/bridge compiler/cli/bootstrap
  link build/seed/rattle build/seed/bridge bootstrap
)

echo "Bridge"
build_bridge
./bootstrap.sh build/seed/bridge/bootstrap

rm -rf build/stage1/antt-cache
