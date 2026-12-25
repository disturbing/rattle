#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks `--checks`: a program in the Rust dialect breaks each `requires` of a crate in Rattle's own dialect, and the
# program stops with the text and the place of the operation, at each level, in a kept session and by the steps. The
# option changes nothing for a crate that it doesn't name. A step that makes or checks a proof refuses it. It runs the
# programs, so it needs a sandbox.
set -euo pipefail

rattle=$(realpath "$RATTLE")
library=$(realpath "$(dirname "$0")/../../library")
mkdir -p "$1"
cd "$1"
export RATTLE_CACHE=$PWD/kept

names=core,os,access,heap,global,alloc,std
listed=()
below=
for name in core os access heap global alloc std; do
    listed+=("$name=$library/$name/src/lib.rt$below")
    below+=",$name"
done

# Proofs would show that no call breaks a `requires`. The marks say what stops the call, and are where it happens.
mkdir -p rules
cat > rules/lib.rt << 'END'
pub fn sum(a: u32, b: u32) -> u32
    requires { a + b < 2 ^ 32 }
{
    a + b // 0: attempt to add with overflow
}

pub fn less(a: u32, b: u32) -> u32
    requires { b ≤ a }
{
    a - b // 1: attempt to subtract with overflow
}

pub fn half(a: i32, by: i32) -> i32
    requires { by ≢ 0 }
{
    a / by // 2: attempt to divide by zero
}

pub fn at(all: &[u64], index: usize) -> u64
    requires { index < length all.now }
{
    all[index] // 3: index out of bounds: the len is 3 but the index is 7
}

pub fn put(all: &mut [u64], index: usize)
    requires { index < length all.old }
{
    all[index] = 1; // 4: index out of bounds: the len is 3 but the index is 9
}

pub fn front(all: &[u64], count: usize) -> &[u64]
    requires { count ≤ length all.now }
{
    &all[..count] // 5: range
}

pub fn moved(a: u32, by: u32) -> u32
    requires { by < 32 }
{
    a << by // 6: attempt to shift left with overflow
}

pub fn opposite(a: i32) -> i32
    requires { a ≢ -2147483648 }
{
    -a // 7: attempt to negate with overflow
}

pub fn first(all: &[u64]) -> u64
    requires { 0 < length all.now }
{
    *all.first().unwrap() // 8: called `Option::unwrap()` on a `None` value
}

pub fn small(a: u64) -> u8
    requires { a < 256 }
{
    u8::try_from(a).expect("a small number") // 9: a small number
}

pub fn rest(a: i32, by: i32) -> i32
    requires { by ≢ 0 }
{
    a % by // 10: attempt to calculate the remainder with a divisor of zero
}

pub fn low(a: u32) -> u8
    requires { a < 256 }
{
    a as u8 // 11: the number doesn't fit in the type that `as` gives it
}

pub fn natural(a: i64) -> usize
    requires { 0 ≤ a }
{
    a as usize // 12: the number doesn't fit in the type that `as` gives it
}

pub fn signed(a: u64) -> i64
    requires { a < 2 ^ 63 }
{
    a as i64 // 13: the number doesn't fit in the type that `as` gives it
}

pub fn letter(a: char) -> u8 {
    a as u8 // 14: the number doesn't fit in the type that `as` gives it
}

pub fn wide(a: i32) -> u128
    requires { 0 ≤ a }
{
    a as u128 // 15: the number doesn't fit in the type that `as` gives it
}

pub fn lower(a: u128) -> i64
    requires { a < 2 ^ 63 }
{
    a as i64 // 16: the number doesn't fit in the type that `as` gives it
}

/// All of these fit.
pub fn casts() -> u64 {
    let (a, b, c) = (hint(-5i8), hint(200u8), hint(4_000_000_000u32));
    let same = a as i64 == -5 && a as i128 == -5 && (a as i32) as i8 == a && b as i16 == 200 && c as i64 == 4_000_000_000
        && c as usize as u32 == c && b as char as u32 == 200 && hint(i64::MAX) as u64 as i64 == i64::MAX
        && hint(-1i64) as i8 == -1 && hint(u64::MAX) as u128 as u64 == u64::MAX && hint(127u128) as i8 == 127
        && hint(-7i128) as i64 == -7 && hint(7i64) as u128 as i32 == 7 && hint(i64::MIN) as i128 as i64 == i64::MIN;
    if same { 1 } else { 0 }
}

fn hint<T>(it: T) -> T {
    core::hint::black_box(it)
}

/// It needs nothing.
pub fn wrapped(a: u32) -> u32 {
    a.wrapping_add(1)
}
END
cat > app.rt << 'END'
#![dialect(Rust)]
use std::hint::black_box;

fn main() {
    let which: u32 = std::env::args().nth(1).unwrap().parse().unwrap();
    let mut all = black_box([1u64, 2, 3]);
    let shown = match which {
        0 => rules::sum(black_box(4_000_000_000), black_box(4_000_000_000)) as u64,
        1 => rules::less(black_box(1), black_box(2)) as u64,
        2 => rules::half(black_box(1), black_box(0)) as u64,
        3 => rules::at(&all, black_box(7)),
        4 => { rules::put(&mut all, black_box(9)); 0 }
        5 => rules::front(&all, black_box(4)).len() as u64,
        6 => rules::moved(black_box(1), black_box(32)) as u64,
        7 => rules::opposite(black_box(i32::MIN)) as u64,
        8 => rules::first(&all[black_box(3)..]),
        9 => rules::small(black_box(256)) as u64,
        10 => rules::rest(black_box(1), black_box(0)) as u64,
        11 => rules::low(black_box(300)) as u64,
        12 => rules::natural(black_box(-1)) as u64,
        13 => rules::signed(black_box(u64::MAX)) as u64,
        14 => rules::letter(black_box('\u{141}')) as u64,
        15 => rules::wide(black_box(-1)) as u64,
        16 => rules::lower(black_box(u128::MAX)) as u64,
        _ if black_box(300u32) as u8 != 44 => 0, // The dialect of Rust keeps the low bits, whatever `--checks` says.
        _ => rules::casts() - 1 + rules::at(&all, 2) + rules::sum(1, 2) as u64 + rules::wrapped(black_box(u32::MAX)) as u64,
    };
    println!("{shown}");
}
END

# stops PROGRAM: it does for each mark.
stops() {
    [[ $("./$1" 99) == 6 ]] || { echo "$1 has another answer where nothing is wrong"; exit 1; }
    for which in 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16; do
        if "./$1" $which > /dev/null 2> said; then echo "$1 goes on after $which"; exit 1; fi
        mark=$(grep -n "// $which: " rules/lib.rt)
        for part in "rules/lib.rt:${mark%%:*}:" "${mark#*// "$which": }"; do
            grep -qF -- "$part" said || { echo "$1, for $which, should say: $part"; cat said; exit 1; }
        done
    done
}

# build OUTPUT OPTION...
build() {
    "$rattle" build --unproved --library-crates $names --crate-name app --output "$@" "${listed[@]}" \
        "rules=rules/lib.rt$below" "app=app.rt$below,rules" 2> errors || { cat errors; exit 1; }
}

for level in "" --baseline -O3; do
    build "named$level" --checks rules $level
    stops "named$level"
done
build all --checks all
stops all
echo | "$rattle" build --unproved --incremental --checks all --library-crates $names --crate-name app --output again \
    "${listed[@]}" "rules=rules/lib.rt$below" "app=app.rt$below,rules" > /dev/null
stops again

# The dialect has checks already, so the option changes nothing there.
build without
build other --checks app
cmp without other
if cmp -s without all; then echo '`--checks all` changes nothing'; exit 1; fi

# refuses MESSAGE STEP OPTION...: the step fails with that message.
refuses() {
    if "$rattle" "${@:2}" 2> errors; then
        echo "rattle ${*:2} doesn't fail"
        exit 1
    fi
    grep -q -- "$1" errors || { echo "rattle $2 fails with another message:"; cat errors; exit 1; }
}
refuses "isn't a crate of this build" build --unproved --checks rule --crate-name app --output x app=app.rt
for step in logic contracts theorem typing verdict; do
    refuses "takes no \`--checks\`" $step --checks app --crate-name app --output x app.rt
done
