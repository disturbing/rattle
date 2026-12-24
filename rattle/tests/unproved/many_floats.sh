#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that -O3 finds spill slots for thousands of floats at once, a few of which end before most
# of them live. The compiler took a tag for a part of a slot there, and read 32 GiB below an array.
# So it crashed, or it refused its own code and said so in a note. That shows only in a compiler that
# was itself built for x86-64 at -O3. The test runs the program, so it needs a sandbox.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../library/core/core")
mkdir -p "$1"
cd "$1"

# `turn` moves an array through locals: `many` that live until its end, and `few` that are written
# back after `middle` of those are read. `main` gives 0 if each number is where it belongs.
many=3001 few=30 middle=2000
{
    echo "#[inline(never)]"
    echo "fn turn(a: &mut [f64; $((many + few))]) {"
    for ((j = 0; j < few; j++)); do echo "let w$j = a[$((many + j))];"; done
    for ((i = 0; i < many; i++)); do
        echo "let v$i = a[$i];"
        ((i != middle)) || for ((j = 0; j < few; j++)); do
            echo "a[$((many + (j * 7 + 3) % few))] = w$j;"
        done
    done
    for ((i = many - 1; i >= 0; i--)); do echo "a[$(((i * 7 + 3) % many))] = v$i;"; done
    cat << END
}

fn main() -> u8 {
    let mut a = [0f64; $((many + few))];
    for i in 0..$((many + few))usize { a[i] = i as f64; }
    turn(core::hint::black_box(&mut a));
    for i in 0..${many}usize {
        if a[(i * 7 + 3) % $many] != i as f64 { return 1; }
    }
    for j in 0..${few}usize {
        if a[$many + (j * 7 + 3) % $few] != ($many + j) as f64 { return 2; }
    }
    0
}
END
} > app.rs

for options in -O3 "-O3 --whole-program"; do
    status=0
    "$rattle" build --unproved $options --crate-name app --output app \
        "core=$core.rti" app=app.rs,core 2> notes || status=$?
    [[ $status == 0 ]] || { echo "build $options ends with $status:"; cat notes; exit 1; }
    # A function that falls back is named in a note.
    if grep -E 'simplified|baseline generator|plain frame|register allocation' notes; then
        echo "build $options gives up on some of the code"
        exit 1
    fi
    ./app || { echo "the program of build $options ends with $?"; exit 1; }
done
