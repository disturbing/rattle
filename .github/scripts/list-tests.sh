#!/bin/bash
# list-tests.sh QUERY_FILE: prints the targets that a query of affected.py names.

set -euo pipefail
query=$(realpath "$1")
cd "$(dirname "$0")/../../rattle"
# With TEST_TMPDIR set, Bazel takes itself for a test of Bazel.
env -u TEST_TMPDIR bazel --output_user_root="$BAZEL_OUTPUT_USER_ROOT" query --noshow_progress --query_file="$query"
