#!/bin/bash
# runtimes.sh RUNTIME PROGRAM.wasm STDIN OUT: runs a compiled program in one runtime and writes
# OUT.stdout, OUT.stderr and OUT.ending. RUNTIME is node, wasmtime, workerd or chrome. Chrome is
# Playwright's own headless Chrome for Testing, never a user's browser.
set -uo pipefail
here=$(cd "$(dirname "$(realpath "$0")")" && pwd) root=$(cd "$(dirname "$(realpath "$0")")/.." && pwd)
runtime=$1 program=$(realpath "$2") stdin=$(realpath "$3") out=$4
from_json() {  # a report in JSON to the three files
  node -e '
    const r = JSON.parse(require("fs").readFileSync(0, "utf8"));
    const fs = require("fs"), out = process.argv[1];
    fs.writeFileSync(out + ".stdout", Buffer.from(r.stdout, "base64"));
    fs.writeFileSync(out + ".stderr", Buffer.from(r.stderr, "base64"));
    fs.writeFileSync(out + ".ending", r.outcome + "\n");' "$out"
}
case $runtime in
  node)
    node "$here/run.mjs" "$program" < "$stdin" > "$out.stdout" 2> "$out.stderr"
    tail -1 "$out.stderr" > "$out.ending"; sed -i '$d' "$out.stderr" ;;
  wasmtime)
    entry=$("$root/ext/wabt/wabt-1.0.42/bin/wasm-objdump" -x -j Export "$program" | grep -oE '"f[0-9]+"' | tr -d '"f' | sort -n | tail -1)
    "$root/ext/wasmtime/wasmtime-v52.0.0-x86_64-linux/wasmtime" run --preload host="$here/host.wasm" \
      --invoke "f$entry" "$program" < "$stdin" > "$out.stdout" 2> "$out.stderr"
    # After a panic or an overflow the host traps, and Wasmtime prints the trap after the host's
    # last line: the ending is that line, and the trap is left out.
    sed -i '/^Error: failed to run main module/,$d' "$out.stderr"
    tail -1 "$out.stderr" > "$out.ending"; sed -i '$d' "$out.stderr" ;;
  workerd)
    work=$(mktemp -d)
    cp "$here/program-worker.mjs" "$here/host.mjs" "$work/"; cp "$program" "$work/program.wasm"
    port=$((18800 + RANDOM % 100))
    cat > "$work/config.capnp" << END
using Workerd = import "/workerd/workerd.capnp";
const config :Workerd.Config = (
  services = [(name = "main", worker = (
    modules = [
      (name = "worker.mjs", esModule = embed "program-worker.mjs"),
      (name = "host.mjs", esModule = embed "host.mjs"),
      (name = "program.wasm", wasm = embed "program.wasm")],
    compatibilityDate = "2025-06-01"))],
  sockets = [(name = "http", address = "127.0.0.1:$port", http = (), service = "main")]);
END
    "${WORKERD:-$HOME/Code/rattle-builds/node_modules/@cloudflare/workerd-linux-64/bin/workerd}" serve "$work/config.capnp" > "$work/log" 2>&1 & server=$!
    for _ in $(seq 50); do (echo > "/dev/tcp/127.0.0.1/$port") 2> /dev/null && break; sleep 0.1; done
    curl -s --max-time 60 --data-binary "@$stdin" "http://127.0.0.1:$port/" | from_json
    kill $server; rm -rf "$work" ;;
  chrome)
    C=$(find ~/.cache/ms-playwright -path "*chromium_headless_shell*" -name chrome-headless-shell -type f | sort | tail -1)
    port=$((18900 + RANDOM % 100))
    node "$here/serve-program.mjs" "$program" "$stdin" "$port" > "$out.report" & server=$!
    sleep 0.5
    # The browser stays open until the page has posted its report; the server ends then, or after
    # a minute without one.
    "$C" --headless --no-sandbox --disable-gpu --user-data-dir="$root/out/chrome-profile" \
      "http://127.0.0.1:$port/program-page.html" > /dev/null 2>&1 & browser=$!
    wait $server; kill $browser 2> /dev/null; wait $browser 2> /dev/null
    if [ -s "$out.report" ]; then from_json < "$out.report"
    else : > "$out.stdout"; : > "$out.stderr"; echo "no report" > "$out.ending"; fi
    rm -f "$out.report" ;;
esac
