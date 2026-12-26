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
# later change than the one that teaches it to the compiler, or replace the seed: start full.yml
# on main by hand with from_antt, publish its artifact rattle-from-antt as a release, and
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

# The seed can't read the target of a crate that supports Windows too: "error: unknown target" at
# #![targets("x86_64-linux", "x86_64-windows")]. So it first builds a bridge: this tree's stage 1, from a
# copy of the crates with only Linux in each such list, which changes nothing that is compiled for Linux.
# The bridge knows the target, and builds the real stage 1 from the unchanged tree. Only stage 1 is built
# twice. As long as no crate lists Windows, there is no bridge, and the seed builds stage 1 itself.
# Delete this when the seed is replaced by a compiler that knows the target.
# steps.sh is made for `set -euo pipefail` and for this folder. The options for antt are
# those of bootstrap.sh with a compiler given, so that it doesn't build antt again.

# Whether a crate of stage 1 supports Windows. It reads only what is checked in: `line.rt` is the first line of a
# generated crate. If it misses one, the seed stops at that crate's list.
needs_bridge() (
  # shellcheck source=/dev/null
  source bootstrap/steps.sh
  for crate in $(crates compiler/cli/bootstrap); do
    for file in $(root "$crate") "${crate%:*}/line.rt"; do
      if [ -f "$file" ] && grep -qE '^[[:space:]]*#!\[[[:space:]]*targets.*x86_64-windows' "$file"; then exit 0; fi
    done
  done
  exit 1
)

# copy_for_seed FOLDER CRATE.. Copies the crates' sources into FOLDER, as the seed can read them. It
# stops if they have a list in a form that this wasn't written for.
copy_for_seed() {
  local copies=$1 crate folder file lines changed=0
  local both='#![targets("x86_64-linux", "x86_64-windows")]' linux='#![targets("x86_64-linux")]'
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

if needs_bridge; then
  echo "Bridge"
  build_bridge
  ./bootstrap.sh build/seed/bridge/bootstrap
else
  ./bootstrap.sh "$PWD/build/seed/rattle"
fi

rm -rf build/stage1/antt-cache
