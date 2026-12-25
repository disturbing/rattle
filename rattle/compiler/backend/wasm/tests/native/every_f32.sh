#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# every_f32.sh RATTLE WORK [TARGET]: compares the `f32` functions of the wasm32 library with those of every other target, for
# each of the 2^32 inputs. TARGET is that of this machine (default: arm64-macos). WORK is a new folder.
#
# Both are built as native programs, from two copies of the library: in one, the files `narrow/*.wasm32.rt` take the place of
# those beside them. So this says nothing of WebAssembly's own arithmetic, which `elementary.rt` compares on samples.
# `powf` and `atan2` have two arguments, so only samples of them are compared, there too.
#
# It took 16 minutes on a busy 18-core Mac, with 16 threads. Run it after any change to `narrow`.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
rattle=$(realpath "$1") target=${3:-arm64-macos}
python3 "$here/narrow.py" --check
mkdir "$2"
cd "$2"
for version in exact plain; do
    mkdir $version
    cp -RL "$here/../../../../../library" $version/library
    chmod -R u+w $version/library
done
narrow=plain/library/core/src/num/elementary/narrow
for file in "$narrow"/*.wasm32.rt; do
    mv "$file" "${file%.wasm32.rt}.rt"
done
# This has `plain` too. The exact `mul_add` stays the processor's.
cat >> plain/library/core/src/num/fused.rt << 'END'

#[inline]
pub(in crate::num) const fn plain(a: super::MaybeNan<f64>, b: super::MaybeNan<f64>, c: super::MaybeNan<f64>) -> super::MaybeNan<f64> {
    a * b + c
}
END
for version in exact plain; do
    below='' listed=()
    for crate in core os access heap global alloc std; do
        listed+=("$crate=$version/library/$crate/src/lib.rt$below")
        below+=",$crate"
    done
    cp "$here/every_f32.rt" main.rt
    "$rattle" build --unproved --target "$target" -O3 --whole-program --crate-name every --output $version.program \
        --library-crates core,os,access,heap,global,alloc,std "${listed[@]}" "every=main.rt$below"
done
time ./plain.program > plain.txt
time ./exact.program > exact.txt
cmp plain.txt exact.txt
echo "$(wc -l < exact.txt) functions give the same bits for every f32"
