#!/bin/bash
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Checks that codegen's system calls are those of the x86-64 runtime, whose proof ties them to the logic's `allowed`.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
entries() { sed -nE 's/^    \(("[a-z0-9_]+", [0-9]+)(, [0-9]+)?\),$/\1/p' "$1"; }
own=$(entries "$here/../codegen/src/calls.rt")
[[ $(wc -l <<< "$own") -gt 300 ]]
diff <(echo "$own") <(entries "$here/../../runtime/src/calls.rt")
