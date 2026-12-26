#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks `--callers`: a panic in a crate of Rattle's own dialect says first which line of the program called into it, and
# then, for an operator, where that is. It does so through functions that the crate calls itself, and at each level. A
# crate in the Rust dialect needs its name for that: `all` leaves it out, as it does the program. It runs the programs, so
# it needs a sandbox.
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

mkdir -p rules
cat > rules/lib.rt << 'END'
pub fn sum(a: u32, b: u32) -> u32 {
    a + b // sum
}

pub fn at(all: &[u64], index: usize) -> u64 {
    all[index]
}

pub fn first(it: Option<u64>) -> u64 {
    it.unwrap()
}

pub fn deep(a: u32) -> u32 {
    helper(a, 1)
}

fn helper(a: u32, b: u32) -> u32 {
    a + b // helper
}

#[derive(Drop)]
pub struct Counter(pub u32);

impl Counter {
    pub fn next(&self) -> u32 {
        self.0 + 1 // next
    }
}

pub trait Grow {
    fn grow(&self) -> u32;
}

impl Grow for Counter {
    fn grow(&self) -> u32 {
        self.0 + 2 // grow
    }
}

pub fn low(a: u32) -> u8 {
    a as u8
}

pub fn twice<T: Copy>(it: T, f: fn(T, T) -> u32) -> u32 {
    f(it, it)
}
END
cat > app.rt << 'END'
#![dialect(Rust)]
use rules::{Counter, Grow};
use std::hint::black_box;

fn main() {
    let which: u32 = std::env::args().nth(1).unwrap().parse().unwrap();
    let (large, all) = (black_box(u32::MAX), [1u64, 2, 3]);
    let shown = match which {
        0 => rules::sum(large, 1) as u64,        // 0 sum
        1 => rules::at(&all, black_box(3)),      // 1
        2 => rules::first(black_box(None)),      // 2
        3 => rules::deep(large) as u64,          // 3 helper
        4 => Counter(large).next() as u64,       // 4 next
        5 => rules::low(large) as u64,           // 5
        6 => Counter(large).grow() as u64,       // Not this line, but the method's own.
        7 => rules::twice(large, rules::sum) as u64,
        8 => own(large) as u64,                  // 8
        _ => rules::sum(1, 2) as u64 + rules::at(&all, 2) + rules::deep(1) as u64 + rules::twice(1u32, rules::sum) as u64,
    };
    println!("{shown}");
}

fn own(a: u32) -> u32 {
    a + 1 // own
}
END

# line FILE MARK: the number of the line that ends so.
line() {
    grep -n "// $2\$" "$1" | cut -d: -f1
}

# says PROGRAM CASE TEXT...: it panics, and says these in this order, where its first line begins with the first.
says() {
    if "./$1" ${2:+"$2"} > /dev/null 2> said; then echo "$1 goes on after $2"; exit 1; fi
    local at=0 found
    for part in "${@:3}"; do
        found=$(grep -nF -- "$part" said | head -1 | cut -d: -f1)
        [[ -n $found && $found -gt $at ]] || { echo "$1, for $2, should say then: $part"; cat said; exit 1; }
        at=$found
    done
}

# build OUTPUT OPTION...
build() {
    "$rattle" build --unproved --library-crates $names --crate-name app --output "$@" "${listed[@]}" \
        "rules=rules/lib.rt$below" "app=app.rt$below,rules" 2> errors || { cat errors; exit 1; }
}

for level in "" --baseline -O3; do
    build "named$level" --checks all --callers rules $level
    [[ $("./named$level" 99) == 10 ]] || { echo "named$level has another answer where nothing is wrong"; exit 1; }
    for case in "0 sum" "3 helper" "4 next"; do
        says "named$level" "${case% *}" "panicked at app.rt:$(line app.rt "$case"):" overflow \
            "at rules/lib.rt:$(line rules/lib.rt "${case#* }"):"
    done
    says "named$level" 1 "panicked at app.rt:$(line app.rt 1):" "index out of bounds"
    says "named$level" 2 "panicked at app.rt:$(line app.rt 2):" unwrap
    says "named$level" 5 "panicked at app.rt:$(line app.rt 5):" "doesn't fit"
    says "named$level" 6 "panicked at rules/lib.rt:$(line rules/lib.rt grow):" overflow
    says "named$level" 7 "panicked at " overflow
    says "named$level" 8 "panicked at app.rt:$(line app.rt own):" overflow
done
build all --checks all --callers all
cmp named all

build without
build itself --checks all --callers app
says itself 8 "panicked at app.rt:$(line app.rt 8):" overflow "at app.rt:$(line app.rt own):"

# A program that something else starts, with helpers that are in the Rust dialect too.
mkdir -p helpers game
cat > helpers/lib.rt << 'END'
#![dialect(Rust)]
pub fn share(a: u64, b: u64) -> u64 {
    a / b // share
}

pub fn at(all: &[u64], index: usize) -> u64 {
    all[index] // at
}

pub const fn half(a: u64, b: u64) -> u64 {
    share_of(a, b)
}

const fn share_of(a: u64, b: u64) -> u64 {
    a / b // half
}

pub fn tenth(a: u64) -> u64 {
    share(100, a)
}

pub fn apply<F: Fn(u64) -> u64>(f: F, a: u64) -> u64 {
    f(a)
}
END
cat > game/lib.rt << 'END'
#![dialect(Rust)]
use helpers::{apply, at, half, share, tenth};

const HALF: u64 = half(10, 2);
static TABLE: [u64; half(8, 2) as usize] = [HALF; 4];

pub fn play(which: u64, zero: u64) -> u64 {
    let numbers = [1u64, 2];
    let (one, two): (fn(u64) -> u64, fn(u64) -> u64) = (
        tenth, // one
        tenth, // two
    );
    match which {
        0 => share(7, zero),                    // divides
        1 => at(&numbers, 5 - zero as usize),   // indexes
        2 => own(&numbers, 5 - zero as usize),
        3 => half(7, zero),                     // halves
        4 => one(zero),
        5 => two(zero),
        6 => apply(tenth, zero),                // applies
        _ => one(10) + two(20) + apply(tenth, 50) + TABLE[3] + HALF,
    }
}

fn own(all: &[u64], index: usize) -> u64 {
    all[index] // itself
}
END
cat > entry.rt << 'END'
#![dialect(Rust)]
fn main() {
    let which: u64 = std::env::args().nth(1).unwrap().parse().unwrap();
    println!("{}", game::play(which, std::hint::black_box(0))); // entry
}
END

# start OUTPUT OPTION...
start() {
    "$rattle" build --unproved --library-crates $names --crate-name entry --output "$@" "${listed[@]}" \
        "helpers=helpers/lib.rt$below" "game=game/lib.rt$below,helpers" "entry=entry.rt$below,helpers,game" 2> errors || { cat errors; exit 1; }
}

game() { echo "panicked at game/lib.rt:$(line game/lib.rt "$1"):"; }
helpers() { echo "helpers/lib.rt:$(line helpers/lib.rt "$1"):"; }

for level in "" -O3; do
    # The first line is the game's, and never what starts the game. If `all` had the game's files too, all three would say
    # `entry.rt`.
    start "covered$level" --callers all --callers helpers $level
    [[ $("./covered$level" 99) == 27 ]] || { echo "covered$level has another answer where nothing is wrong"; exit 1; }
    says "covered$level" 0 "$(game divides)" "divide by zero" "at $(helpers share)"
    says "covered$level" 1 "$(game indexes)" "index out of bounds"
    says "covered$level" 2 "$(game itself)" "index out of bounds"
    says "covered$level" 3 "$(game halves)" "divide by zero" "at $(helpers half)"
    # A function that is a value has the place where it is named, so these two pointers to one function differ in it.
    says "covered$level" 4 "$(game one)" "divide by zero" "at $(helpers share)"
    says "covered$level" 5 "$(game two)" "divide by zero" "at $(helpers share)"
    says "covered$level" 6 "$(game applies)" "divide by zero" "at $(helpers share)"

    start "every$level" --callers all $level
    says "every$level" 0 "panicked at $(helpers share)" "divide by zero"
    says "every$level" 1 "panicked at $(helpers at)" "index out of bounds"
    says "every$level" 2 "$(game itself)" "index out of bounds"
    start "plain$level" $level
    cmp "plain$level" "every$level"
done
# What the reference warns of.
start whole --callers helpers --callers game
says whole 2 "panicked at entry.rt:$(line entry.rt entry):" "index out of bounds"

if "$rattle" build --unproved --library-crates $names --callers core --crate-name app --output x "${listed[@]}" \
    "app=app.rt$below" 2> errors; then echo "it takes a crate of the library"; exit 1; fi
grep -q "can't name \`core\`" errors || { cat errors; exit 1; }

# A program all in Rattle's own dialect. Its `main`, and what defines a function that another crate declares, have a
# signature that isn't theirs to change.
cat > low.rt << 'END'
unsafe extern "Rattle" {
    pub safe fn next(value: u32) -> u32;
}

pub fn after(value: u32) -> u32 {
    next(value)
}
END
cat > own.rt << 'END'
#[unsafe(defines(low::next))]
fn next(value: u32) -> u32 {
    rules::sum(value, 1) // defines
}

fn main() {
    let large = std::hint::black_box(u32::MAX);
    if std::env::args().len() == 1 {
        rules::sum(large, 1); // main
    }
    low::after(large);
}
END
echo 'fn main() {}' > least.rt

# own CRATE OUTPUT OPTION...
own() {
    "$rattle" build --unproved --library-crates $names --crate-name "$1" --output "${@:2}" "${listed[@]}" \
        "rules=rules/lib.rt$below" "low=low.rt$below" "$1=$1.rt$below,rules,low" 2> errors || { cat errors; exit 1; }
}

for target in x86_64-linux arm64-macos wasm32; do
    for given in all least; do own least least-$target --target $target --callers $given; done
    own own own-$target --target $target --checks all --callers all
done
for level in "" -O3; do
    own own "own$level" --checks all --callers all $level
    says "own$level" "" "panicked at own.rt:$(line own.rt main):" overflow "at rules/lib.rt:$(line rules/lib.rt sum):"
    says "own$level" 1 "panicked at own.rt:$(line own.rt defines):" overflow "at rules/lib.rt:$(line rules/lib.rt sum):"
done

if "$rattle" theorem --callers app --crate-name app --output x app.rt 2> errors; then echo "a proof takes --callers"; exit 1; fi
grep -q "takes no \`--callers\`" errors || { cat errors; exit 1; }
