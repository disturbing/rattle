#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# link_dump.sh RATTLE IMAGE OUTPUT: builds tests/dump, which `all.sh` needs, on x86-64 Linux.
#
# The dump has the crate antt below it, which calls AnTT's own code. There `rattle build` makes no such program (on macOS
# it does, see build_dump.py), so this takes the steps of bootstrap.sh, and joins the program to the compiler's own image.
# The generated sources have to be there (bootstrap/macos/generate_sources.py, on every host).
set -euo pipefail

[ $# = 3 ] || { echo "usage: link_dump.sh RATTLE IMAGE OUTPUT" >&2; exit 2; }
rattle=$(realpath "$1") given_image=$(realpath "$2") output=$(realpath "$3")
cd "$(dirname "$0")/../../../.."
# steps.sh is made for this folder, and names its own image.
source bootstrap/steps.sh

crate=compiler/backend/wasm/tests/dump
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
compile "$rattle" "$work" $crate
link "$rattle" "$work" dump --image "$given_image"
mv "$work/dump" "$output"
