#!/bin/bash
# terms.sh MIR OUTPUT: writes every item of a file of MIR as AnTT terms of RattleLanguage.Syntax, as
# `listing terms` prints them for bootstrap/recheck.
set -euo pipefail
listing="$(dirname "$(realpath "$0")")/../ext/tools/listing"
"$listing" ids < "$1" > "$2.crates"
"$listing" terms "$2.crates" < "$1" > "$2"
