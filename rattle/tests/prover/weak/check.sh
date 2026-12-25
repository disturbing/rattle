#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# check.sh SCRIPT REPORT: what NAME.weak_contracts_test passes and fails, on the report of this crate.
set -eu
script=$1 report=$2
key='below: any result'

# expects pass|fail REPORT ACCEPTED_KEY... -- LINE: the outcome, and a line that it prints.
expects() {
  local wanted=$1 asked=$2 found=pass line
  shift 2
  : > "$TEST_TMPDIR/accepted"
  while [ "$1" != -- ]; do
    printf '%s\t%s\n' "$1" 'why' >> "$TEST_TMPDIR/accepted"
    shift
  done
  line=$2
  "./$script" "$asked" "$TEST_TMPDIR/accepted" > "$TEST_TMPDIR/log" 2>&1 || found=fail
  if [ "$found" != "$wanted" ] || ! grep -qF -- "$line" "$TEST_TMPDIR/log"; then
    cat "$TEST_TMPDIR/log"
    echo "expected to $wanted, saying: $line"
    exit 1
  fi
}

expects pass "$report" "$key" -- 'weak-contracts report 1'
expects fail "$report" -- "a contract is weak: $key"
expects fail "$report" "$key" 'kept: any result' -- 'no warning has this key: kept: any result'
# A key is matched whole.
expects fail "$report" 'below: any' -- "a contract is weak: $key"

printf 'weak-contracts report 1\nfailed\tf: any result\ta.rt:1\twhy\n' > "$TEST_TMPDIR/failed"
expects fail "$TEST_TMPDIR/failed" -- 'a question failed: f: any result'
printf 'weak-contracts report 1\nat-a-limit\tf: any result\ta.rt:1\n' > "$TEST_TMPDIR/limit"
expects pass "$TEST_TMPDIR/limit" -- 'at-a-limit'
printf 'weak-contracts report 2\n' > "$TEST_TMPDIR/newer"
expects fail "$TEST_TMPDIR/newer" -- "this test can't read the report"
