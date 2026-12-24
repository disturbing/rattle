#!/usr/bin/env bash
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0
#
# End-to-end verification of `--target aarch64-linux` dynamic linking in `linux/arm64` Docker.
# Exercises:
#   - Static-PIE regression check (zero PT_INTERP / PT_DYNAMIC)
#   - Dynamic-PIE custom C `.so` + libc.so.6 (IFUNC strlen) + libm.so.6 + libpthread.so.0
#   - Full Linux AAPCS64 FFI ABI (11/12-arg 8-byte stack stride, f32/f64, HFAs, Wide >16B, u128)
#   - 8-thread pthread_create + glibc malloc/free + unique pthread_self + Rattle #[thread_local]
#   - `extern "C" fn` pointers in each direction, with ../c_pointers (its dlsym.rt is for macOS)
#   - Both baseline and `-O3 --whole-program --no-fallback`
#   - ARMv8.0-A zero-LSE `.text` check

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/../../../../.." && pwd)"
RATTLE="${RATTLE:-$REPO_DIR/build/rattle}"
LIB="$REPO_DIR/rattle/library"
IMAGE="${DOCKER_IMAGE:-rust:1-slim@sha256:bdf548b9314415469f081d13981d641e7720fb716ca288af2006993cdf8fd819}"

if [ ! -x "$RATTLE" ]; then
  echo "error: compiler not found at $RATTLE (set RATTLE=/path/to/rattle)" >&2
  exit 1
fi

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/rattle-aarch64-dyn-XXXXXX")"
trap 'rm -rf "$TMP_DIR"' EXIT

echo "=== 1. Compile libdyn_test.so inside linux/arm64 Docker ($IMAGE) ==="
docker run --rm --platform linux/arm64 \
  -v "$SCRIPT_DIR:/src:ro" -v "$TMP_DIR:/out" "$IMAGE" \
  sh -eu -c 'gcc -shared -fPIC -O2 -Wall -Wextra -o /out/libdyn_test.so /src/libdyn_test.c'
docker run --rm --platform linux/arm64 \
  -v "$SCRIPT_DIR/../c_pointers:/src:ro" -v "$TMP_DIR:/out" "$IMAGE" \
  sh -eu -c 'gcc -shared -fPIC -O2 -Wall -Wextra -Werror -pthread -o /out/libabi.so /src/abi.c'

STD_ARGS=(
  --library-crates core,os,access,heap,global,alloc,std
  "core=$LIB/core/src/lib.rt"
  "os=$LIB/os/src/lib.rt,core"
  "global=$LIB/global/src/lib.rt,core"
  "access=$LIB/access/src/lib.rt,core,os"
  "alloc=$LIB/alloc/src/lib.rt,core,global"
  "heap=$LIB/heap/src/lib.rt,core,os,access,alloc"
  "std=$LIB/std/src/lib.rt,core,os,access,heap,global,alloc"
)

echo "=== 2. Build static-PIE hello + dynamic-PIE dyn_suite (baseline & -O3) ==="
"$RATTLE" build --unproved --target aarch64-linux --crate-name hello \
  --output "$TMP_DIR/hello_static" --threads 8 \
  "${STD_ARGS[@]}" \
  "hello=$REPO_DIR/rattle/tests/programs/hello/src/main.rt,core,os,std"

"$RATTLE" build --unproved --target aarch64-linux --crate-name dyn_suite \
  --image '$ORIGIN/libdyn_test.so' \
  --output "$TMP_DIR/dyn_suite_arm64" --threads 8 \
  "${STD_ARGS[@]}" \
  "dyn_suite=$SCRIPT_DIR/src/main.rt,core,os,std"

"$RATTLE" build --unproved --target aarch64-linux --crate-name dyn_suite \
  --image './libdyn_test.so' \
  --output "$TMP_DIR/dyn_suite_rel" --threads 8 \
  "${STD_ARGS[@]}" \
  "dyn_suite=$SCRIPT_DIR/src/main.rt,core,os,std"

"$RATTLE" build --unproved --target aarch64-linux -O3 --whole-program --no-fallback \
  --crate-name dyn_suite --image '$ORIGIN/libdyn_test.so' \
  --output "$TMP_DIR/dyn_suite_arm64_o3" --threads 8 \
  "${STD_ARGS[@]}" \
  "dyn_suite=$SCRIPT_DIR/src/main.rt,core,os,std"

build_c_pointers() {
  local level="$1" name image
  shift
  for name in qsort own panic main threads late; do
    image=()
    case "$name" in main|threads|late) image=(--image '$ORIGIN/libabi.so') ;; esac
    "$RATTLE" build --unproved --target aarch64-linux "$@" --crate-name app \
      ${image[@]+"${image[@]}"} --output "$TMP_DIR/c_$name.$level" --threads 8 \
      "${STD_ARGS[@]}" "app=$SCRIPT_DIR/../c_pointers/src/$name.rt,core,os,std"
  done
}
build_c_pointers baseline --baseline
build_c_pointers o3 -O3 --whole-program --no-fallback

echo "=== 3. Verify ELF hygiene, 0-LSE .text, and execute inside linux/arm64 Docker ==="
docker run --rm --platform linux/arm64 -v "$TMP_DIR:/t:ro" "$IMAGE" sh -eu -c '
  ! readelf -lW /t/hello_static | grep -qE "INTERP|DYNAMIC"
  test "$(/t/hello_static)" = "hello"

  readelf -n /t/dyn_suite_arm64 | grep -q "NT_GNU_BUILD_ID"
  ldd /t/dyn_suite_arm64 | grep -q "libdyn_test.so => /t/libdyn_test.so"
  # Relative --image paths must emit $ORIGIN only (never `.` or CWD in DT_RUNPATH)
  readelf -d /t/dyn_suite_rel | grep -F "Library runpath: [\$ORIGIN]" >/dev/null
  ! readelf -d /t/dyn_suite_rel | grep -F ":.]" >/dev/null

  for bin in /t/dyn_suite_arm64 /t/dyn_suite_arm64_o3; do
    RATTLE_DYN_ENV=dynamic_ok "$bin" dynarg
    TEXT_RANGE=$(readelf -lW "$bin" | awk "/LOAD.*R E/ {print \$2, \$5}")
    set -- $TEXT_RANGE
    OFF=$1; LEN=$2
    STOP=$(printf 0x%x $((OFF + LEN)))
    LSE=$(objdump -D -b binary -m aarch64 --start-address="$OFF" --stop-address="$STOP" "$bin" | grep -Eic "[[:space:]](cas|ldadd|swp|ldset|ldclr|ldeor|stadd|stset|stclr|steor)[abhl]*[[:space:]]" || true)
    LLSC=$(objdump -D -b binary -m aarch64 --start-address="$OFF" --stop-address="$STOP" "$bin" | grep -Eic "[[:space:]](ldaxr|stlxr)[bh]?[[:space:]]" || true)
    echo "$bin .text: LSE=$LSE LLSC=$LLSC"
    test "$LSE" -eq 0 && test "$LLSC" -gt 0
  done
'
echo "=== 4. C function pointers ==="
docker run --rm --platform linux/arm64 -v "$TMP_DIR:/t:ro" "$IMAGE" sh -eu -c '
  ends_with() {
    expected=$1; shift
    status=0; "$@" || status=$?
    echo "$1: $status"; test "$status" -eq "$expected"
  }
  for level in baseline o3; do
    test "$(/t/c_qsort.$level)" = "1 2 3 4"
    test "$(/t/c_own.$level)" = "42"
    ends_with 132 /t/c_panic.$level
    ends_with 42 /t/c_main.$level
    ends_with 42 /t/c_threads.$level
    ends_with 42 /t/c_late.$level
  done
'
echo "ALL AARCH64-LINUX DYNAMIC LINKING DOCKER CHECKS PASSED!"
