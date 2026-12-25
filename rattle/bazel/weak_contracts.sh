#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# weak_contracts.sh REPORT ACCEPTED: what NAME.weak_contracts_test runs. It fails for a warning that isn't
# accepted, a question that failed, an accepted warning that isn't given any more, and a report that it can't read.
# Each line of ACCEPTED is a warning's key, a tab and why it is accepted.
set -euo pipefail
report=$1 accepted=$2

# What it found is shown even when it passes, with the questions that antt gave up on and what wasn't asked.
cat "$report"
if [ "$(head -n 1 "$report")" != 'weak-contracts report 1' ]; then
  echo "error: this test can't read the report"
  exit 1
fi

# listed KEY FILE [KIND]: whether a line of the file has this key, after its kind if one is given.
listed() {
  key=$1 kind=${3:-} awk -F'\t' '
    ENVIRON["kind"] == "" && $1 == ENVIRON["key"] { found = 1 }
    ENVIRON["kind"] != "" && $1 == ENVIRON["kind"] && $2 == ENVIRON["key"] { found = 1 }
    END { exit !found }' "$2"
}

status=0
while IFS=$'\t' read -r kind key place _; do
  case $kind in
    warned)
      if ! listed "$key" "$accepted"; then
        echo "error: $place: a contract is weak: $key"
        status=1
      fi
      ;;
    failed)
      echo "error: $place: a question failed: $key"
      status=1
      ;;
  esac
done < <(tail -n +2 "$report")

while IFS=$'\t' read -r key _; do
  if ! listed "$key" "$report" warned; then
    echo "error: it is accepted, but no warning has this key: $key"
    status=1
  fi
done < "$accepted"

if [ $status != 0 ]; then
  echo "A warning is mended in the contract. One that is meant goes in the crate's \`weak_contracts\`, with why."
fi
exit $status
