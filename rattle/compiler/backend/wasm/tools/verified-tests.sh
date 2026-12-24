#!/bin/bash
# verified-tests.sh [--verify-only] [NAME…]: verifies and builds the test programs in plain Rattle,
# tests/wasm/NAME (default: each such folder that has a main.rt). Each is a `rattle_binary` crate NAME:
# its main.rt, with its proofs/ and any specs/. As tools/verified.sh does for bench:
#   1. verifies them all with the stock Rattle checkout beside this repository, in one `bazel build`
#      of package tNAME of a Bazel module in out/tests/module, which checks the proofs and gives a
#      verdict for each;
#   2. runs each build's verdict step again with `--mir`, which writes the MIR that the verdict
#      verified (out/tests/NAME.mir) in place of an executable.
# With --verify-only it stops there. Otherwise, for each, it builds the x86-64 reference and runs the
# interpreter (tools/reference.sh NAME), then compiles the verified MIR with tools/wasm.sh, first plain
# and then with OPTIMIZE=1, and after each runs tools/compare.sh NAME. Its last lines sum that up.
# Run it through `heavy mid 4`; JOBS and JOB_MEMORY go to tools/wasm.sh. Needs bazel, and python3.
set -uo pipefail
here=$(cd "$(dirname "$(realpath "$0")")/.." && pwd)
R=${RATTLE:-$(cd "$here/.." && pwd)/ext/rattle/rattle}
R=$(realpath "$R")
export RATTLE=$R
verify_only=; [ "${1:-}" = --verify-only ] && { verify_only=1; shift; }
names=("$@")
[ ${#names[@]} -gt 0 ] || for d in "$here"/tests/wasm/*/main.rt; do names+=("$(basename "$(dirname "$d")")"); done
module=$here/out/tests/module
mkdir -p "$module"
step() { echo "$*  ($SECONDS s)" >&2; }

# The module: the same settings as Rattle's own, as any module that uses the checkout needs.
cat > "$module/MODULE.bazel" << END
module(name = "rattle_wasm_tests")
bazel_dep(name = "rattle")
local_path_override(module_name = "rattle", path = "$R")
bazel_dep(name = "rules_rust", version = "0.74.0")
bazel_dep(name = "rules_shell", version = "0.8.0")
rust = use_extension("@rules_rust//rust:extensions.bzl", "rust", dev_dependency = True)
rust.toolchain(
    edition = "2024",
    extra_exec_rustc_flags = ["-Clink-arg=-fuse-ld=bfd"],
    extra_rustc_flags = ["-Copt-level=3", "-Clink-arg=-fuse-ld=bfd", "-Clink-arg=-Wl,--build-id=sha1"],
    versions = ["nightly/2026-08-15"],
)
use_repo(rust, "rust_toolchains")
register_toolchains("@rust_toolchains//:all", dev_dependency = True)
END
cp "$R/.bazelversion" "$module/.bazelversion" 2>/dev/null || echo 9.3.1 > "$module/.bazelversion"
cat > "$module/.bazelrc" << END
build --@rules_rust//rust/toolchain/channel=nightly
build --incompatible_strict_action_env
build --sandbox_default_allow_network=false
build --disk_cache=$HOME/.cache/bazel-disk
startup --max_idle_secs=300
END

targets=()
for n in "${names[@]}"; do
  src=$here/tests/wasm/$n pkg=$module/t$n
  [ -f "$src/main.rt" ] || { echo "no $src/main.rt" >&2; exit 2; }
  rm -rf "$pkg"; mkdir -p "$pkg/src"
  cp "$src/main.rt" "$pkg/src/main.rt"
  [ ! -d "$src/proofs" ] || cp -r "$src/proofs" "$pkg/"
  [ ! -d "$src/specs" ] || cp -r "$src/specs" "$pkg/"
  printf 'load("@rattle//bazel:rules.bzl", "rattle_binary")\n\nrattle_binary(\n    name = "%s",\n    deps = ["@rattle//library/std"],\n)\n' "$n" > "$pkg/BUILD.bazel"
  targets+=("//t$n:$n")
done

step "verifying ${names[*]}"
(cd "$module" && bazel build --keep_going --remote_download_outputs=all "${targets[@]}") > "$here/out/tests/build.log" 2>&1
grep -v '^DEBUG' "$here/out/tests/build.log" | grep -E 'ERROR|error|Build completed|FAILED|axiom' | head -60 >&2
execroot=$(cd "$module" && bazel info execution_root 2>/dev/null)
verified=()
for n in "${names[@]}"; do
  (cd "$module" && bazel aquery "mnemonic(RattleVerdict, //t$n:$n)" --output=jsonproto) > "$here/out/tests/$n.aquery.json" 2>/dev/null
  rm -f "$here/out/tests/$n.mir"
  python3 - "$here/out/tests/$n.aquery.json" "$execroot" "$here/out/tests/$n.mir" << 'END' || { echo "$n: not verified" >&2; continue; }
# Runs the verdict action as Bazel ran it, with `--mir` and its output moved to OUT.
import json, os, subprocess, sys
data, execroot, out = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3]
frags = {f['id']: f for f in data.get('pathFragments', [])}
def path(fid):
    parts = []
    while fid:
        f = frags[fid]; parts.append(f['label']); fid = f.get('parentId')
    return '/'.join(reversed(parts))
arts = {a['id']: path(a['pathFragmentId']) for a in data['artifacts']}
[act] = [a for a in data['actions'] if a['mnemonic'] == 'RattleVerdict']
outs = {arts[i] for i in act.get('outputIds', [])}
args = [out if x in outs else x for x in act['arguments']]
step = args.index('verdict')
args.insert(step + 1, '--mir')
env = {e['key']: e['value'] for e in act.get('environmentVariables', [])}
env.setdefault('PATH', os.environ['PATH']); env['HOME'] = os.environ['HOME']
r = subprocess.run(args, cwd=execroot, env=env, capture_output=True, text=True)
if r.returncode or not os.path.exists(out) or not os.path.getsize(out):
    sys.stderr.write(r.stdout[-3000:] + r.stderr[-3000:])
    sys.exit(f'the verdict with --mir failed: exit {r.returncode}')
END
  echo "$n: verified, $(wc -c < "$here/out/tests/$n.mir") bytes of MIR in out/tests/$n.mir" >&2
  verified+=("$n")
done
[ -z "$verify_only" ] || { echo "verified: ${verified[*]}"; exit 0; }

summary=()
for n in "${verified[@]}"; do
  file=$here/tests/wasm/$n/main.rt
  step "$n: reference"
  "$here/tools/reference.sh" "$n" "$file" < /dev/null || { summary+=("$n: the reference failed"); continue; }
  for opt in 0 1; do
    step "$n: module, OPTIMIZE=$opt"
    MIR=$here/out/tests/$n.mir OPTIMIZE=$opt "$here/tools/wasm.sh" "$n" "$file" > "$here/out/tests/$n.wasm$opt.log" 2>&1 ||
      { tail -5 "$here/out/tests/$n.wasm$opt.log" >&2; summary+=("$n OPTIMIZE=$opt: the module failed"); continue; }
    summary+=("OPTIMIZE=$opt $("$here/tools/compare.sh" "$n" 2>&1 | tr '\n' ' ')")
  done
done
printf '%s\n' "${summary[@]}"
