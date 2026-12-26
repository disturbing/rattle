#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# same_files.sh RATTLE CHECKER: the two write the same interfaces, byte for byte, each reads the other's, and the checker
# neither writes nor reads what only a compiler may. The headers say as much, and this shows that they are right.
set -euo pipefail

rattle=$PWD/$1 checker=$PWD/$2 work=$TEST_TMPDIR
mkdir "$work"/{rattle,checker}

echo '#[derive(Clone, Copy)] pub struct Pair { pub x: u8, y: u64 }
impl Pair { pub const fn new() -> Pair { Pair { x: 1, y: 2 } } }
pub const SIZE: usize = core::mem::size_of::<Pair>();
pub fn largest<T: Copy + PartialOrd>(a: T, b: T) -> T { if a < b { b } else { a } }' > "$work/a.rt"
echo 'pub use a as it;
pub const TWICE: usize = 2 * a::SIZE;
pub static FIRST: u8 = a::Pair::new().x;' > "$work/b.rt"

# Takes the crate's name, its root, and then its dependencies. Each program reads what the other one wrote.
both() {
  local program other options
  for program in rattle checker; do
    [ $program = rattle ] && other=checker || other=rattle
    options=(--crate-name "$1" --library-crates core)
    for dependency in "${@:3}"; do
      options+=(--interface "$work/$other/$dependency.rti" --codegen-interface "$work/$other/$dependency.rtc")
    done
    "${!program}" interface "${options[@]}" --output "$work/$program/$1.rti" --codegen-output "$work/$program/$1.rtc" "$2"
  done
  cmp "$work"/{rattle,checker}/"$1.rti"
  cmp "$work"/{rattle,checker}/"$1.rtc"
}

both core library/core/src/lib.rt
both a "$work/a.rt" core
both b "$work/b.rt" core a

for step in object bodies verdict; do
  if "$checker" $step --crate-name core --library-crates core --output "$work/none" library/core/src/lib.rt 2> "$work/errors" ||
    ! grep -qF "the proof checker doesn't have this step" "$work/errors"; then
    echo "the checker didn't refuse the step $step"
    cat "$work/errors"
    exit 1
  fi
done
