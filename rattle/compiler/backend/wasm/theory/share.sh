#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# share.sh OUT FILE...: writes a module of OUT for each FILE of these libraries, with the names that modules have in
# the crate `wasm_theory`. It changes nothing else.
#
#   bootstrap/backend/src/              RattleMini     OUT/Mini
#   compiler/backend/wasm/backend/src/  WasmBackend    OUT/Backend, without its proofs
#   compiler/backend/runtime/specs/     RattleListing  OUT/Listing, with bootstrap/mounts/listing/
#
# share.sh, alone, writes them all in this folder's specs/, for tools that don't read Bazel's outputs. Git ignores them.
# Bazel runs it from share.bzl. It has to work with GNU's sed and with macOS's.
set -euo pipefail

if [[ $# == 0 ]]; then
    cd "$(dirname "$0")"
    rm -rf specs/{Mini,Backend,Listing}{,.antt}
    rattle=../../../..
    files=()
    while read -r it; do files+=("$it"); done < <(
        find $rattle/bootstrap/backend/src $rattle/compiler/backend/wasm/backend/src -name '*.antt' \
            -not -path '*/wasm/backend/src/Proof*' | sort)
    for it in Inputs Launch Routines Vdso; do files+=("$rattle/compiler/backend/runtime/specs/$it.antt"); done
    exec bash share.sh specs "${files[@]}" $rattle/bootstrap/mounts/listing/Listing.antt
fi

out=$1
shift
listed=()
for file; do
    listing=()
    case $file in
    *bootstrap/backend/src/*) to=Mini/${file##*bootstrap/backend/src/} ;;
    *wasm/backend/src/*) to=Backend/${file##*wasm/backend/src/} ;;
    *runtime/specs/* | *mounts/listing/*)
        to=Listing/${file##*/}
        listed+=("${to:8:${#to}-13}")
        # As bootstrap/mounts/generate.sh does.
        listing=(-e 's/Rattle\.assembler\.specs\.Assembler([^A-Za-z0-9_]|$)/RattleListing.Listing\1/'
            -e 's/Rattle\.runtime\.specs\./RattleListing./')
        ;;
    *) echo "share.sh: $file is in none of the libraries" >&2 && exit 1 ;;
    esac
    [[ $to != */Lib.antt ]] || to=${to%/Lib.antt}.antt
    mkdir -p "$(dirname "$out/$to")"
    sed -E ${listing[@]+"${listing[@]}"} \
        -e 's/(^|[^A-Za-z0-9_.])RattleMini\./\1Rattle.wasm_theory.specs.Mini./g' \
        -e 's/(^|[^A-Za-z0-9_.])WasmBackend\./\1Rattle.wasm_theory.specs.Backend./g' \
        -e 's/(^|[^A-Za-z0-9_.])RattleListing\./\1Rattle.wasm_theory.specs.Listing./g' \
        -e '/^pub mod Proof$/d' "$file" > "$out/$to"
done
[[ ${#listed[@]} == 0 ]] || printf 'pub mod %s\n' "${listed[@]}" | LC_ALL=C sort > "$out/Listing.antt"
