#!/bin/bash
# run-full.sh FOLDER: runs every test and proof with rattle/build/rattle, and writes FOLDER/report.json.
#
# The compiler's proofs come first and the rest second, on one machine. With nothing in the shared cache, both together
# have filled a disk of 117 GB, and each alone fits. So if the room is short in between, what the proofs left is thrown
# away. What the rest needs of it comes back from the cache, where the writer has put it.
#
# FOLDER/failures gets what failed tests and actions printed, both reports, both profiles, and for public-cache.yml
# the names of all actions and of this machine.

set -euo pipefail
scripts=$(cd "$(dirname "$0")" && pwd)
folder=$1
# The rest needs about 100 GB.
wanted=${WANTED_GB:-150}
mkdir -p "$folder/failures"

# part NAME TITLE TARGET..
part() {
  local name=$1 title=$2
  shift 2
  mkdir -p "$folder/$name"
  # The report says what is good. `combine` reads it.
  "$scripts/run-bazel.sh" "$title" "$folder/$name/events.json" --define checked=off \
    --execution_log_compact_file="$folder/$name/actions.zst" "$@" || true
  # Now, since the outputs may be gone after the next step.
  python3 -I "$scripts/keep-failures.py" "$folder/$name/events.json" "$folder/failures" || true
  cp "$folder/$name/report.json" "$folder/failures/$name.report.json" || true
  cp "$folder/$name/profile.gz" "$folder/failures/$name.profile.gz" || true
  cp "$folder/$name/actions.zst" "$folder/failures/$name.actions.zst" || true
}

# Only this line: another has the cache's password.
grep --only-matching --max-count=1 'host=[0-9a-f]*$' "$scripts/../../rattle/user.bazelrc" > "$folder/failures/host"

part proofs "The compiler's proofs" //compiler:proved //compiler:verdicts

free=$(df --output=avail --block-size=1G "$BAZEL_OUTPUT_USER_ROOT" | tail -1 | tr -d ' ')
echo "$free GB are free"
if [ "$free" -lt "$wanted" ]; then
  echo "Throwing away what the proofs left"
  (cd "$scripts/../../rattle" && env -u TEST_TMPDIR bazel --output_user_root="$BAZEL_OUTPUT_USER_ROOT" clean --expunge)
fi

part tests "Every other test and proof" //...

status=0
python3 -I "$scripts/known_failures.py" combine "$folder/report.json" "$folder/proofs/report.json" "$folder/tests/report.json" || status=$?
cp "$folder/report.json" "$folder/failures/report.json"
exit "$status"
