#!/usr/bin/env bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# planted.sh COMPILER: plants three bugs that a real change could make, each in a copy of the crate, and requires that check.sh
# fails for it. A bug is caught only if the crate still builds, the tests that fail are exactly the ones named here, and the second
# reader names the rule that is named here. The checkout is never written to. Exit 0 only if all three are caught.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
crate=$(cd "$here/.." && pwd)
[ $# = 1 ] && [ -x "$1" ] || { echo "usage: planted.sh COMPILER" >&2; exit 2; }
work=$(mktemp -d)

# name | file | exact text | replacement | tests that must fail | rule that the reader must name
bugs=(
  "image-size|src/headers.rt|layout.image_size() as u32, layout.headers_size() as u32|layout.image_size() as u32 - 0x1000, layout.headers_size() as u32|pe::tests::optional_header_fields pe::tests::nothing_to_import_or_relocate|SizeOfImage is the end of the last section"
  "import-name|src/imports.rt|put_u64s(&mut out, &[section_rva + entry]);|put_u64s(&mut out, &[section_rva + entry + 1]);|pe::tests::imports_by_name|hint/name entries are 2-aligned"
  "missing-block|src/relocations.rt|while start < places.len() {|while start + 1 < places.len() {|pe::tests::relocation_blocks|is not in .reloc"
)

caught=0
for bug in "${bugs[@]}"; do
  IFS='|' read -r name file from to tests rule <<< "$bug"
  copy="$work/$name"; mkdir -p "$copy"; cp -r "$crate/." "$copy/"
  python3 -I - "$copy/$file" "$from" "$to" <<'PY' || { echo "FAIL  $name: the text to replace is not in $file exactly once"; continue; }
import sys
path, old, new = sys.argv[1:]
text = open(path, encoding="utf-8").read()
if text.count(old) != 1: sys.exit(1)
open(path, "w", encoding="utf-8", newline="\n").write(text.replace(old, new))
PY
  report=$(PE_CRATE="$copy" bash "$here/check.sh" "$1" "$work/$name-out" 2>&1); status=$?
  failing=$(sed -n 's/^FAIL  tests: [0-9]* of [0-9]* failed: //p' <<< "$report")
  reader=$(sed -n 's/^FAIL  reader: //p' <<< "$report")
  if [ $status != 0 ] && ! grep -q "did not build" <<< "$report" && [ "$(tr ' ' '\n' <<< "$failing" | sort | tr '\n' ' ')" = "$(tr ' ' '\n' <<< "$tests" | sort | tr '\n' ' ')" ] && [[ $reader == *"$rule"* ]]; then
    echo "caught  $name: tests failed: $failing; reader: $reader"
    caught=$((caught + 1))
  else
    echo "MISSED  $name (status $status); wanted tests [$tests] and reader rule [$rule]; got:"; sed 's/^/        /' <<< "$report"
  fi
done
rm -rf "$work"
echo "$caught of ${#bugs[@]} planted bugs caught"
[ $caught = ${#bugs[@]} ]
