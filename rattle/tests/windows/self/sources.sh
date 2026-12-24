#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# sources.sh OUT: on Linux, after bootstrap.sh and `bootstrap/windows.sh --objects`, writes what self_build.sh builds rattle.exe
# from on Windows, where the three generated crates can't be made and symlinks need a setting:
#   OUT/tree            the .rt and .rs files of the compiler, the library and the generated crates, with no symlinks
#   OUT/crates          a line for each crate of rattle.exe, after its dependencies: NAME|ROOT|DEPENDENCIES|ALL CRATES BELOW
#   OUT/objects.sha256  the sha256 of the object that the Linux compiler made of each crate
set -euo pipefail
[ $# = 1 ] || { echo "usage: sources.sh OUT" >&2; exit 2; }
mkdir -p "$1"
out=$(realpath "$1")
cd "$(dirname "$(realpath "$0")")/../../.."
source bootstrap/steps.sh
objects=${OBJECTS:-build/windows/objects}
[ -f "$objects/rattle.object" ] || { echo "sources.sh: no $objects/rattle.object (run bootstrap/windows.sh --objects)" >&2; exit 1; }

rm -rf "$out/tree"
mkdir -p "$out/tree"
find -L compiler library build/compiler -type f \( -name '*.rt' -o -name '*.rs' \) -print0 |
  tar --create --dereference --null --files-from=- | tar --extract --directory "$out/tree"

names() { local crate; for crate in "$@"; do name "$crate"; done | xargs; }
export TARGET=x86_64-windows
for crate in $(crates compiler/cli/rattle); do
  # `crates` ends with the crate itself.
  echo "$(name "$crate")|$(root "$crate")|$(names $(dependencies "$crate"))|$(names $(crates "$crate" | sed '$d'))"
done > "$out/crates"

while IFS='|' read -r crate root _; do
  [ -f "$out/tree/$root" ] || { echo "sources.sh: $crate has no root module in the tree ($root)" >&2; exit 1; }
  (cd "$objects" && sha256sum "$crate.object")
done < "$out/crates" > "$out/objects.sha256"
echo "$(wc -l < "$out/crates") crates"
