#!/bin/bash
# run-bazel.sh [--all] TITLE EVENTS ARGUMENT..: runs `bazel test` in rattle/, and puts its counts into the run's summary.
#
# It passes if nothing failed but what .github/known-failures.json lists (known_failures.py), and writes that report beside
# EVENTS, as report.json. Beside it, profile.gz has the time of each step, for chrome://tracing. With --all, the arguments name every test and proof.

set -euo pipefail
cd "$(dirname "$0")/../../rattle"

all=()
if [ "$1" = --all ]; then all=(--all); shift; fi
title=$1 events=$2
shift 2
command -v bazel > /dev/null || { echo "bazel (bazelisk) is required on battleship-16core" >&2; exit 1; }
[ -f user.bazelrc ] || { echo "run bazel-cache.sh first" >&2; exit 1; }
df -h . "$RUNNER_TEMP" # A full disk kills the runner without a log.

log=$RUNNER_TEMP/bazel.log
status=0
# With TEST_TMPDIR set, Bazel takes itself for a test of Bazel.
env -u TEST_TMPDIR bazel --output_user_root="$BAZEL_OUTPUT_USER_ROOT" \
  test --build_event_json_file="$events" --profile="$(dirname "$events")/profile.gz" "$@" 2>&1 | tee "$log" || status=$?

# "N processes: C remote cache hit, ..." says how much came from the cache.
{
  echo "**$title**: Bazel ended with status $status"
  echo '```'
  grep -E '^(INFO: (Analyzed|Elapsed|[0-9]+ process)|Executed [0-9]+ out of)' "$log" || echo "Bazel ended before it counted."
  echo '```'
} >> "$GITHUB_STEP_SUMMARY"
# Bazel's status is among the events, and a run without them isn't good.
exec python3 -I ../.github/scripts/known_failures.py judge "$events" "$(dirname "$events")/report.json" ${all[@]+"${all[@]}"}
