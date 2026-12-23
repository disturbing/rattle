#!/bin/bash
# Run from your CI workspace. Keep couplet.json as a build artifact.
set -eu
status=0
"$(dirname "$0")/../couplet" check --json --no-witness "$@" > couplet.json || status=$?

python3 - "$status" <<'PY' || exit 2
import json
import sys

with open("couplet.json") as report:
    data = json.load(report)
if data["schema_version"] != 1 or data["exit_code"] != int(sys.argv[1]):
    sys.exit("Unexpected Couplet report")
for crate in data["crates"]:
    for problem in ("error", "skipped"):
        if problem in crate:
            print(crate["crate"], crate[problem])
    if crate.get("unread_public"):
        print(crate["crate"], crate["unread_public"], "public functions not read")
    for fn in crate["functions"]:
        if fn["verdict"] not in ("tight", "accepted"):
            print(f"{crate['crate']}::{fn['function']}", fn["verdict"], fn.get("why", fn.get("counterexample", "")))
PY

exit "$status"
