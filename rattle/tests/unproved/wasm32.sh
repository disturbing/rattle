#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks what `--target wasm32` refuses, and that a refused build leaves no file. The form of these checks is that of
# refusals.sh and targets.sh. Running the modules is up to compiler/backend/wasm/tests.
set -euo pipefail

rattle=$(realpath "$RATTLE")
library=$(realpath "$(dirname "$0")/../../library")
mkdir -p "$1"
cd "$1"

names=core,os,access,heap,global,alloc,std
listed=()
below=
for name in core os access heap global alloc std; do
    listed+=("$name=$library/$name/src/lib.rt$below")
    below+=",$name"
done

# build ARGUMENT...: builds app.rt.
build() {
    rm -f app.wasm
    "$rattle" build --target wasm32 --library-crates $names --crate-name app --output app.wasm "$@" \
        "${listed[@]}" "app=app.rt$below" 2> errors
}

# refuses MESSAGE ARGUMENT...
refuses() {
    if build "${@:2}" || ! grep -qF -e "$1" errors || [[ -e app.wasm ]]; then
        echo "a build with ${*:2} should say: $1"
        cat errors
        exit 1
    fi
}

echo 'fn main() { }' > app.rt
refuses 'needs `--unproved`'
for level in "" --baseline -O3; do
    build --unproved $level
    [[ $(head -c 8 app.wasm | od -An -tx1 | tr -d ' \n') == 0061736d01000000 ]]
    grep -q 'no theorem covers' errors
done

# It has no use for these.
for option in "--image x.dylib" --incremental "--stack-size 1048576" "--fuel 3"; do
    # shellcheck disable=SC2086
    refuses "doesn't take \`${option%% *}\`" --unproved $option
done
refuses 'is only supported on ARM64' --unproved --cpu armv8.0-a

# No other step takes the target, and least of all one about proofs.
for step in interface codegen-interface mir bodies logic contracts theorem typing verdict object export; do
    if "$rattle" $step --target wasm32 --crate-name app --output app.$step app.rt 2> errors ||
        ! grep -qF 'only `build --unproved` takes `--target wasm32`' errors || [[ -e app.$step ]]; then
        echo "$step should refuse the target"
        cat errors
        exit 1
    fi
done

# There are no threads, and a program that may start one is told so, not made to fail as it runs.
cat > app.rt << 'END'
#[unconfined]
fn main() {
    std::thread::spawn(|| ()).join();
}
END
refuses 'has no threads' --unproved

# A function that the backend can't compile is an error if `main` reaches it.
cat > app.rt << 'END'
#[unconfined]
fn main() {
    println!("{}", std::hint::black_box(2.0f64).mul_add(3.0, 4.0));
}
END
refuses "can't compile yet" --unproved
