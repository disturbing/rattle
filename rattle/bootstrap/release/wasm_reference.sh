#!/usr/bin/env bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# wasm_reference.sh RATTLE FOLDER OUT: with a compiler that runs here and the unpacked archive FOLDER of the same sources,
# writes what test_release.ps1 compares rattle.exe with:
#   OUT/programs/NAME.rt       the programs
#   OUT/programs/NAME.stdout   what each prints in Node
#   OUT/wasm.sums              the sha256 of each module: NAME.wasm made with the library's files, NAME.O3.wasm with -O3
#                              too, and NAME.sources.wasm made with the library's sources
set -euo pipefail
[ $# = 3 ] || { echo "usage: wasm_reference.sh RATTLE FOLDER OUT" >&2; exit 2; }
rattle=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
folder=$(cd "$2" && pwd)
mkdir -p "$3/programs"
out=$(cd "$3" && pwd)
tree=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

cp "$tree/tests/programs/hello/src/main.rt" "$out/programs/hello.rt"
echo hello > "$out/programs/hello.stdout"
# The backend can't compile some others of these yet, such as those that take a square root.
for name in game_of_life rpn word_frequency fraction_arithmetic sequences life library_loans search_tree todo; do
  cp "$tree/tests/first_programs/$name/src/main.rt" "$out/programs/$name.rt"
  cp "$tree/tests/first_programs/$name/expected.txt" "$out/programs/$name.stdout"
done
for name in numbers collections dispatch widening lossy_casts; do
  cp "$tree/compiler/backend/wasm/tests/wasm/$name/main.rt" "$out/programs/$name.rt"
done

libraries=core,os,access,global,alloc,heap,std
files=() sources=()
for crate in core os access global alloc heap std; do files+=("$crate=lib/x86_64-linux/$crate.rti"); done
for crate in core os,core access,core,os global,core alloc,core,global heap,core,os,access,alloc \
  std,core,os,access,heap,global,alloc; do
  sources+=("${crate%%,*}=library/${crate%%,*}/src/lib.rt$(echo "$crate," | sed 's/^[a-z]*//; s/,$//')")
done

# A module holds the paths of the sources, for its messages. So they are relative, and the same on Windows.
cp -r "$out/programs" "$work/programs"
cd "$work"
ln -s "$folder/lib" lib
ln -s "$folder/library" library
# build MODULE NAME WORD..
build() {
  RATTLE_CACHE='' "$rattle" build --unproved --target wasm32 --crate-name "$2" --output "$1" --library-crates "$libraries" \
    "${@:3}" "$2=programs/$2.rt,core,std" 2> notes || { cat notes >&2; exit 1; }
}
for file in programs/*.rt; do
  name=$(basename "$file" .rt)
  build "$name.wasm" "$name" "${files[@]}"
  build "$name.O3.wasm" "$name" -O3 "${files[@]}"
  for module in "$name" "$name.O3"; do
    node "$tree/compiler/backend/wasm/portable/run.mjs" "$module.wasm" < /dev/null > stdout 2> ending || { cat ending >&2; exit 1; }
    [ -e "$out/programs/$name.stdout" ] || cp stdout "$out/programs/$name.stdout"
    cmp stdout "$out/programs/$name.stdout"
  done
done
build hello.sources.wasm hello "${sources[@]}"
sha256sum -- *.wasm > "$out/wasm.sums"
echo "$(wc -l < "$out/wasm.sums") modules"
