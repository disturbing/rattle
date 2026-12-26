#!/bin/bash
# Makes rattle/build/rattle and rattle/build/rattle-checker for a pull request that changes the compiler, from the one that main published last.
# `toolchain.py fetch` has put that one into rattle/build/seed, beside its AnTT, its image and their manifest.
#
# The published compiler builds the whole of this tree's compiler at O3, once. build-rattle.sh would build it five times:
# from an older seed it needs a bridge and stage 1 to get a prover, stages 2 and 3 to get speed, and stages 4 and 5 to
# show that the compiler builds itself. AnTT and the image are built only if something that goes into them has changed.
#
# What this doesn't show, and full.yml does on main:
# - that this tree's compiler can build itself, and that the result is a fixed point;
# - that a compiler which this tree's own code generator made works. The published one's generator made this one.
#   What this tree's generator makes is tested only by the programs that the tests build.
# So the result is never published or cached.

# shellcheck disable=SC2154  # steps.sh sets musl and image.

set -euo pipefail
cd "$(dirname "$0")/../../rattle"

toolchain=$PWD/../.github/scripts/toolchain.py
seed=$PWD/build/seed
# steps.sh is made for `set -euo pipefail` and for this folder.
# shellcheck source=/dev/null
source bootstrap/steps.sh

published() { python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$seed/manifest.json" "$1"; }
prepare_cargo() {
  command -v rustup > /dev/null || { echo "rustup is required to build AnTT" >&2; exit 1; }
  (cd ../antt && rustup target add "$musl")
}

rm -rf build/stage{2,3}
mkdir -p build/stage{2,3}
export ANTT_CACHE_DIR=$PWD/build/stage2/antt-cache

# steps.sh may ask for --lossy-casts, and the published compiler may be older than that option.
help=$("$seed/rattle" --help 2>&1) || true
grep --quiet -e --library-crates <<< "$help" || { echo "::error::The published compiler can't print its options" >&2; exit 1; }
if ! grep --quiet -e --lossy-casts <<< "$help"; then
  export WITHOUT_LOSSY_CASTS=yes
  echo "The published compiler has no --lossy-casts, so an \`as\` that doesn't fit is undefined in what it builds"
fi

if [ "$(python3 -I "$toolchain" antt-key)" = "$(published antt_key)" ]; then
  echo "AnTT: as published"
  install -D "$seed/antt" build/cargo/release/antt
else
  echo "AnTT: it has changed, so Cargo builds it"
  prepare_cargo
  # Like bootstrap.sh with a compiler given.
  build_antt --config profile.release.lto=false --config profile.release.codegen-units=16
fi
generate_sources

explain() {
  echo "::error::The published compiler could not build this tree. If it reports an unknown lang item or syntax, first land" \
    "the part of the compiler that knows it, and use it in library/ or compiler/ once full.yml has published that." >&2
}
trap '[ $? = 0 ] || explain' EXIT

echo "The interfaces, and what the image needs"
compile_with_prover "$seed/rattle" build/stage2

if [ "$(python3 -I "$toolchain" image-key build/stage2/antt.shims build/stage2/rattle.imports)" = "$(published image_key)" ]; then
  echo "Image: as published"
  install -D "$seed/image" "$image"
else
  echo "Image: AnTT or its facade has changed, so Cargo builds it, which takes about 16 minutes"
  prepare_cargo
  # build_image is offline. The published AnTT came without its crates' sources.
  env -C ../antt cargo fetch --locked --target "$musl"
  build_image
fi

echo "The compiler, at O3"
optimize "$seed/rattle" build/stage3 -O3 --profile compiler/cli/rattle/profile.txt
link "$seed/rattle" build/stage3 rattle --image "$image"
install build/stage3/rattle build/rattle

if ! ../.github/scripts/keep-checker.sh "$seed"; then
  build_checker "$seed/rattle"
fi
trap - EXIT

rm -rf build/stage{2,3}
echo "The published compiler built build/rattle. No theorem covers it, and it hasn't built itself."
sha256sum build/rattle build/rattle-checker
