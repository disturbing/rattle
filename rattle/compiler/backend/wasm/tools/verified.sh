#!/bin/bash
# verified.sh [NAME…]: builds the benchmark set, bench/NAME (plain Rattle, verified), as vNAME (default:
# all of collatz fib sieve sort mandel trees). For each:
#   1. verifies it with the stock Rattle checkout beside this repository: a full `bazel build` of a
#      `rattle_binary` crate NAME (main.rt as src/main.rt, with its specs/ and proofs/, which name
#      the crate) in package vNAME of a Bazel module in out/verified/module, which checks the
#      proofs and gives a verdict;
#   2. runs that build's own verdict step again with `--mir`, which writes the MIR that the verdict
#      verified (out/verified/vNAME.mir) in place of an executable;
#   3. compiles that MIR with `MIR=… OPTIMIZE=1 tools/wasm.sh vNAME`, so the crates that the backend
#      compiles are the ones verified (the theorem takes IsVerified of them as a hypothesis);
#   4. builds the x86-64 reference and runs the interpreter (tools/reference.sh vNAME).
# The build downloads every output (--remote_download_outputs=all), because step 2 runs the verdict
# action's own inputs again, which a build served from a cache would otherwise leave unmaterialized.
# Then `tools/compare.sh vNAME` checks agreement, and `bench/run.sh 5` times them all. Run it through
# `heavy mid 3`; JOBS and JOB_MEMORY go to tools/wasm.sh. Needs bazel, and python3 for the aquery.
set -euo pipefail
here=$(cd "$(dirname "$(realpath "$0")")/.." && pwd)
R=${RATTLE:-$(cd "$here/.." && pwd)/ext/rattle/rattle}
R=$(realpath "$R")
module=$here/out/verified/module
mkdir -p "$module"
step() { echo "$*  ($SECONDS s)" >&2; }

# The module: the same settings as Rattle's own, as any module that uses the checkout needs.
cat > "$module/MODULE.bazel" << END
module(name = "rattle_wasm_verified")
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

for b in ${@:-collatz fib sieve sort mandel trees}; do
  v=v$b src=$here/bench/$b pkg=$module/v$b
  rm -rf "$pkg"; mkdir -p "$pkg/src"
  cp "$src/main.rt" "$pkg/src/main.rt"
  cp -r "$src/proofs" "$pkg/"
  [ ! -d "$src/specs" ] || cp -r "$src/specs" "$pkg/"
  printf 'load("@rattle//bazel:rules.bzl", "rattle_binary")\n\nrattle_binary(\n    name = "%s",\n    deps = ["@rattle//library/std"],\n)\n' "$b" > "$pkg/BUILD.bazel"

  step "$v: verifying (bazel build //$v:$b)"
  (cd "$module" && bazel build --remote_download_outputs=all "//$v:$b") > "$here/out/verified/$v.build.log" 2>&1 ||
    { grep -v '^DEBUG' "$here/out/verified/$v.build.log" | tail -30 >&2; exit 1; }
  grep -E 'Build completed|up-to-date|bazel-bin' "$here/out/verified/$v.build.log" | sed "s/^/$v: /" >&2

  step "$v: the verdict again, with --mir"
  (cd "$module" && bazel aquery "mnemonic(RattleVerdict, //$v:$b)" --output=jsonproto) > "$here/out/verified/$v.aquery.json" 2>/dev/null
  execroot=$(cd "$module" && bazel info execution_root 2>/dev/null)
  python3 - "$here/out/verified/$v.aquery.json" "$execroot" "$here/out/verified/$v.mir" << 'END'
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
sys.stderr.write(r.stdout[-2000:] + r.stderr[-2000:])
if r.returncode or not os.path.getsize(out):
    sys.exit(f'the verdict with --mir failed: exit {r.returncode}')
END
  echo "$v: $(wc -c < "$here/out/verified/$v.mir") bytes of verified MIR in out/verified/$v.mir" >&2

  step "$v: module"
  MIR=$here/out/verified/$v.mir OPTIMIZE=1 "$here/tools/wasm.sh" "$v" "$pkg/src/main.rt" 2>&1 | tail -3 >&2
  step "$v: reference"
  "$here/tools/reference.sh" "$v" "$pkg/src/main.rt" < /dev/null
  echo "$v: x86-64 $(cat "$here/out/reference/$v/x86.ending"), $(head -c 80 "$here/out/reference/$v/x86.stdout")" >&2
done
