#!/bin/bash
# run-bazel.sh TITLE EVENTS ARGUMENT..: runs `bazel test` in rattle/, and puts its counts into the run's summary.

set -euo pipefail
cd "$(dirname "$0")/../../rattle"

title=$1 events=$2
shift 2
command -v bazel > /dev/null || { echo "bazel (bazelisk) is required on battleship-16core" >&2; exit 1; }
[ -f user.bazelrc ] || { echo "run bazel-cache.sh first" >&2; exit 1; }
df -h . "$RUNNER_TEMP" # A full disk kills the runner without a log.

log=$RUNNER_TEMP/bazel.log
status=0
# With TEST_TMPDIR set, Bazel takes itself for a test of Bazel.
env -u TEST_TMPDIR bazel --output_user_root="$BAZEL_OUTPUT_USER_ROOT" \
  test --build_event_json_file="$events" "$@" 2>&1 | tee "$log" || status=$?

# "N processes: C remote cache hit, ..." says how much came from the cache.
{
  echo "**$title**: $([ $status = 0 ] && echo passed || echo "failed, with status $status")"
  echo '```'
  grep -E '^(INFO: (Analyzed|Elapsed|[0-9]+ process)|Executed [0-9]+ out of)' "$log" || echo "Bazel ended before it counted."
  echo '```'
} >> "$GITHUB_STEP_SUMMARY"
exit "$status"
