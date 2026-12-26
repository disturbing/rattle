# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# What Cargo builds for the compiler: antt, and the image that `rattle link` joins the compiler to. steps.sh has the rest.
#
# CI takes the published ones if .github/scripts/toolchain.py computes the same name for them. The name has this file, and
# not steps.sh. So all that decides what Cargo makes has to be here or in that script's lists ANTT and IMAGE: an input that
# they lack would leave an old antt or image in use, and nothing would fail. This file must source no other, and call
# no function of another.

export LC_ALL=C PATH=$PWD/build/cargo/release:$PATH CARGO_TARGET_DIR=$PWD/build/cargo
RUSTFLAGS=$(grep -o -- '-C[^"]*' bazel/rust.bzl | xargs)
export RUSTFLAGS RUSTC_WRAPPER=$PWD/bootstrap/for-musl.sh
unset CARGO_ENCODED_RUSTFLAGS
musl=x86_64-unknown-linux-musl
workspace=build/cargo/image
image=build/cargo/$musl/release/image

# Options for an antt that has little to do, as with a compiler given. It isn't worth optimizing fully then.
fast_antt=(--config profile.release.lto=false --config profile.release.codegen-units=16)

# Fails if Cargo has put into this lock file a crate from outside that antt's lacks.
require_same_crates() {
  awk 'NR == FNR { known[$0]; next } /^(source|checksum) / && !($0 in known) { print; found = 1 } END { exit found }' \
    ../antt/Cargo.lock "$1" >&2 || { echo "error: $1 has crates that antt's lock file lacks" >&2; exit 1; }
}

# build_antt OPTION... Cargo runs in antt's folder, which chooses the toolchain.
# Its copy of antt's lock file changes only in the allocator.
build_antt() {
  install -D -m 644 ../antt/Cargo.lock build/cargo/antt/Cargo.lock
  env -C ../antt cargo build --release --package antt --target $musl "$@" \
    --config "resolver.lockfile-path='$PWD/build/cargo/antt/Cargo.lock'" \
    --config "patch.crates-io.mimalloc.path='$PWD/bootstrap/image/for-antt'"
  require_same_crates build/cargo/antt/Cargo.lock
  install -D build/cargo/$musl/release/antt build/cargo/release/antt
}

# A compiler may be hostile, so a link or a folder that it left is never moved, copied or followed.
require_plain_files() {
  local file
  for file; do
    [ -f "$file" ] && [ ! -L "$file" ] || { echo "error: $file is not a plain file" >&2; exit 1; }
  done
}

# Cargo hashes a crate's path into its symbols, and that path is relative only inside the workspace.
# So this links antt into one. The lock file gives it the same versions of crates as antt has.
lay_out_image() {
  mkdir -p $workspace
  install -m 644 bootstrap/image/{Cargo.toml,*.rs} ../antt/Cargo.lock $workspace
  ln -sfn ../../../../antt $workspace/antt
  ln -sfn ../../../compiler/antt-facade $workspace/facade
}

# build_image OPTION... From stage 2 on they share one image. So that everyone's is the same, it gets none of the
# caller's variables. Cargo still reads its configuration files.
build_image() {
  lay_out_image
  require_plain_files build/stage2/{antt.shims,rattle.imports}
  cp build/stage2/{antt.shims,rattle.imports} $workspace
  env -i -C ../antt PATH="$PATH" HOME="$HOME" ${CARGO_HOME:+"CARGO_HOME=$CARGO_HOME"} ${RUSTUP_HOME:+"RUSTUP_HOME=$RUSTUP_HOME"} \
    RUSTFLAGS="$RUSTFLAGS" RUSTC_WRAPPER="$RUSTC_WRAPPER" \
    cargo rustc --release --offline --target $musl --target-dir "$CARGO_TARGET_DIR" \
    --manifest-path "$PWD/$workspace/Cargo.toml" --bin image "$@" -- -Lnative=. -Clink-arg=--build-id=sha1 -Clink-arg=--entry=rattle_entry
  require_same_crates $workspace/Cargo.lock
}
