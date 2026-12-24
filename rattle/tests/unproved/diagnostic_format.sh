#!/bin/bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Checks that `rattle build --diagnostic-format json` writes one JSON report to
# stdout for a single build, refuses the flag on other steps, and keeps terminal
# diagnostics on stderr.
set -euo pipefail

rattle=$(realpath -s "$RATTLE")
core=$(realpath -s "$(dirname "$0")/../../library/core/src/lib.rt")
mkdir -p "$1"
cd "$1"

json_field() {
    python3 -c 'import json,sys; print(json.load(sys.stdin)'"$1"')'
}

refuses() {
    local message=$1
    shift
    ! "$rattle" "$@" --crate-name app --output app.out 2> errors >/dev/null \
        && grep -qF "$message" errors || { echo "should say: $message"; cat errors; exit 1; }
}

echo 'fn main() -> u8 { 7 }' > app.rt
echo 'fn main() -> u8 { ;;; }' > broken.rt

refuses 'takes text or json' build --unproved --diagnostic-format xml "core=$core" app=app.rt,core
refuses 'needs a single build' interface --diagnostic-format json "$core"
refuses 'needs a single build' build --unproved --incremental --diagnostic-format json "core=$core" app=app.rt,core

"$rattle" build --unproved --library-crates core --diagnostic-format json --crate-name app --output ok \
    "core=$core" app=app.rt,core > ok.json 2> ok.err
[[ "$(json_field '["error_count"]' < ok.json)" == 0 ]]
[[ "$(json_field '["version"]' < ok.json)" == 1 ]]
[[ "$(json_field '["diagnostics"]' < ok.json)" == [] ]]
[[ -x ok ]]

! "$rattle" build --unproved --library-crates core --diagnostic-format json --crate-name app --output broken \
    "core=$core" app=broken.rt,core > broken.json 2> broken.err
[[ "$(json_field '["error_count"]' < broken.json)" != 0 ]]
[[ "$(json_field '["diagnostics"][0]["severity"]' < broken.json)" == error ]]
python3 -c 'import json,sys; json.load(sys.stdin)' < broken.json
grep -q 'error:' broken.err
[[ ! -x broken ]]
