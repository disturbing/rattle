#!/bin/bash
# chrome.sh: opens page.html in Playwright's own headless Chrome for Testing, never a user's browser,
# and prints what the page found.
cd "$(dirname "$0")" || exit 1
C=$(find ~/.cache/ms-playwright -path "*chromium_headless_shell*" -name chrome-headless-shell -type f | sort | tail -1)
[ -x "$C" ] || { echo "no Chrome for Testing in ~/.cache/ms-playwright"; exit 1; }
node serve.mjs >/dev/null 2>&1 & server=$!; trap 'kill $server' EXIT; sleep 1
"$C" --headless --no-sandbox --disable-gpu --user-data-dir="$PWD/../out/chrome-profile" --virtual-time-budget=5000 \
  --dump-dom http://127.0.0.1:18788/page.html 2>/dev/null | grep -o '<pre id="out">[^<]*' | cut -d'>' -f2
