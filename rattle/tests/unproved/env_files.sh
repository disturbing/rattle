#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# `std::env` has a file for each target of ARM64 and for Intel Macs, for the sake of its constants. Checks that each is env.rt but for
# those. After an edit of env.rt, `env_files.sh --write` makes them again.
set -euo pipefail

source=$(dirname "$0")/../../library/std/src

# expected ARCH OS DLL_EXTENSION SYSTEM
expected() {
    sed -e '1a\
// Modified by the Open Rattle contributors, 2026.
' -e "s|^/// What is the same for every program, since Linux on x86-64 is the only host\.\$|/// What is the same for every program for $4.|" \
        -e "s|\(const ARCH: &str = \)\"x86_64\"|\1\"$1\"|" -e "s|\(const OS: &str = \)\"linux\"|\1\"$2\"|" \
        -e "s|\(const DLL_EXTENSION: &str = \)\"so\"|\1\"$3\"|" -e "s|\(const DLL_SUFFIX: &str = \)\"\.so\"|\1\".$3\"|" \
        "$source/env.rt"
}

# check TARGET ARCH OS DLL_EXTENSION SYSTEM
check() {
    local file=$source/env.$1.rt
    if [[ $write == true ]]; then
        expected "${@:2}" > "$file"
    elif ! expected "${@:2}" | diff - "$file"; then
        echo "library/std/src/env.$1.rt isn't env.rt with the constants of $5"
        exit 1
    fi
    # Each constant is there once, so none was missed.
    for line in "ARCH: &str = \"$2\"" "OS: &str = \"$3\"" "DLL_EXTENSION: &str = \"$4\"" "DLL_SUFFIX: &str = \".$4\""; do
        [[ $(grep -cF "pub const $line;" "$file") == 1 ]] || { echo "env.$1.rt lacks $line"; exit 1; }
    done
}

write=false
if [[ ${1:-} == --write ]]; then write=true; fi

check aarch64-linux aarch64 linux so "ARM64 Linux"
check arm64-macos aarch64 macos dylib "macOS on Apple silicon"
check x86_64-macos x86_64 macos dylib "macOS on Intel processors"
