#!/bin/bash
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
SCRATCH=$(cd "${SCRATCH:?set SCRATCH to a scratch folder outside any repo}" && pwd)
if git -C "$SCRATCH" rev-parse --git-dir >/dev/null 2>&1; then
  echo "Choose a scratch folder outside Git." >&2
  exit 1
fi
mkdir -p "$HERE/raw" "$HERE/transcripts"
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
export ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_AUTO_MEMORY=1

for prompt in "$HERE"/prompts/*.txt; do
  name=$(basename "$prompt" .txt)
  for k in 1 2 3; do
    sample="${name}_s$k"
    out="$HERE/raw/$sample.txt"
    # Even an empty answer counts.
    [ -e "$out" ] && continue
    dir=$(mktemp -d "$SCRATCH/w-XXXXXX")
    log="$HERE/transcripts/$sample"
    echo "Starting $sample"
    status=0
    (cd "$dir" && timeout 600 claude -p --model claude-sonnet-5-5 --tools "" \
        --strict-mcp-config --no-session-persistence --output-format json \
        --setting-sources project,local --disable-slash-commands < "$prompt") \
        > "$log.json" 2> "$log.err" || status=$?

    python3 - "$log.json" "$out" "$status" <<'PY'
import json, re, sys
from pathlib import Path

log, out, status = sys.argv[1:]
reply = json.loads(Path(log).read_bytes())
answer = reply.get("result")
if status != "0" or reply["is_error"] or re.match(
    r"(?i)^(?:you.ve hit your|usage limit|rate limit|claude usage limit)", answer or ""
):
    sys.exit("Writer stopped. Check the transcript before resuming.")
models = set(reply.get("modelUsage", {}))
if reply.get("model"):
    models.add(reply["model"])
if models != {"claude-sonnet-5-5"}:
    sys.exit("Unexpected or missing writer model.")
if reply.get("tool_schema_build_detail", {}).get("tools", 0):
    sys.exit("Tools were available.")
with open(out, "xb") as raw:
    raw.write(answer.encode("utf-8"))
PY
    echo "Saved $sample"
  done
done
