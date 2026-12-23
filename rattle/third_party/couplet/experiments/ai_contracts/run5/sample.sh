#!/bin/bash
# Run 5 writer: 3 fresh Codex sessions per function, each in its own empty folder, each seeing only
# prompts/<name>.txt on stdin. Saves the raw last message (raw/<name>_s<k>.txt) and the full
# session output (transcripts/<name>_s<k>.log) without changing either. Skips answers already saved.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
SCRATCH=${SCRATCH:?set SCRATCH to an empty scratch folder outside any repo}
mkdir -p "$HERE/raw" "$HERE/transcripts"
for prompt in "$HERE"/prompts/*.txt; do
  name=$(basename "$prompt" .txt)
  for k in 1 2 3; do
    out="$HERE/raw/${name}_s$k.txt"
    [ -s "$out" ] && continue
    dir=$(mktemp -d "$SCRATCH/w-XXXXXX")
    (cd "$dir" && timeout 600 codex exec --ephemeral --ignore-user-config --sandbox read-only \
        --skip-git-repo-check -m gpt-6.3-astra -c model_reasoning_effort='"high"' \
        -o "$out" - < "$prompt") > "$HERE/transcripts/${name}_s$k.log" 2>&1
    echo "$name s$k: exit $? $(wc -c < "$out" 2>/dev/null || echo 0) bytes"
  done
done
