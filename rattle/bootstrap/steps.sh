# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# The steps of ../bootstrap.sh. A crate is named by its Bazel label, without the leading slashes.
#
# Each compiler runs under $RUN_UNDER, if that is set. That has to let it write only to its stage's folder,
# and end all of its processes before it returns.

# Cargo's part, whose text is in the names of the published AnTT and image (.github/scripts/toolchain.py).
source bootstrap/cargo.sh
# These would choose another antt, or other limits than the compiler's.
unset ANTT TIME MAX_TYPE_DEPTH SEARCH_DEPTH MAX_MACRO_DEPTH

name() {
  echo "${1##*[/:]}"
}

# The file of a crate's root module. A generated one is under build/.
root() {
  ls "${1%:*}"/src/{lib,main}.rt "build/${1%:*}/src/lib.rt" 2> /dev/null || true
}

# A crate in a folder `refused` stands for the one in the folder above, in the programs that get a verdict.
# The compiler that is built here gets none, so it has the crate itself.
#
# TARGET=x86_64-windows (windows.sh) adds what a crate lists in `windows.deps` beside its BUILD.bazel: one crate a line.
# Bazel does not read the file, and a Linux build never sets TARGET.
dependencies() {
  [ "$1" = library/core ] || echo library/core
  sed -En 's|^ *(deps = \[)?"//([^"]*).*|\2|p' "${1%:*}/BUILD.bazel" | sed 's|/refused:|:|'
  if [ "${TARGET:-}" = x86_64-windows ] && [ -f "${1%:*}/windows.deps" ]; then cat "${1%:*}/windows.deps"; fi
}

# Lists a crate and all those below it, each after its dependencies.
crates() (
  declare -A seen
  visit() {
    local dependency
    seen[$1]=yes
    for dependency in $(dependencies "$1"); do
      [ "${seen[$dependency]:-}" ] || visit "$dependency"
    done
    echo "$1"
  }
  visit "$1"
)

# Writes the three crates that are computed from other sources. Their build files do the same.
generate_sources() {
  mkdir -p build/compiler/{backend/abi/tables/listings,proving/logic-hashes,cli/source-hash}/src
  {
    cat compiler/backend/abi/tables/listings/line.rt
    antt nf --whole --no-cache compiler/backend/abi/tables/assembly/src/Print.antt text | tr -d '"'
  } > build/compiler/backend/abi/tables/listings/src/lib.rt
  hash_logic | compiler/proving/logic-hashes/quote.sh > build/compiler/proving/logic-hashes/src/lib.rt
  hash_compiler | compiler/cli/source-hash/quote.sh > build/compiler/cli/source-hash/src/lib.rt
}

# Every stage puts this hash in the files that it writes.
hash_compiler() {
  local crate folders=()
  for crate in $(crates compiler/cli/rattle | grep -v cli/source-hash); do
    folders+=("$(dirname "$(root "$crate")")")
    [ ! -d "${crate%:*}/refused" ] || folders+=("${crate%:*}/refused/src")
  done
  bazel/hash_sources.sh $(find "${folders[@]}" -name '*.rt')
}

# The license header of a file of the model of x86, if it has one. The locks' sums leave it out, so it has only comments.
model_header() {
  awk '(NR == 1 && !/^-- Copyright /) || !/^--( [^\r]*)?$/ { exit }
    { header = header $0 "\n" }
    /^-- (SPDX-License-Identifier: |Modified by )/ { printf "%s", header; exit }' "${X86_MODEL:-../x86-model}/$1"
}

model_body() {
  tail -n +$(($(model_header "$1" | wc -l) + 1)) "${X86_MODEL:-../x86-model}/$1"
}

# write_call_table FOLDER. It has to write the same modules as logic/linux/table/call_table.bzl,
# so it keeps their license headers beside that folder, in HEADERS.
write_call_table() {
  local sum file module parent part
  while read -r sum file; do
    module=${file#*/*/*/}
    mkdir -p "$(dirname "$1/$module")"
    { echo "$module:"; model_header "$file"; echo; } >> "$1/../HEADERS"
    model_body "$file" > "$1/$module"
    echo "$sum  $1/$module" | sha256sum --check --status ||
      { echo "$file in the model of x86 differs from logic/linux/table/model.lock" >&2; exit 1; }
    sed -Ei 's/\bX86(User)?\.([A-Z])/RattleCallTable.\2/g' "$1/$module"
  done < logic/linux/table/model.lock

  for module in $(cut -d / -f 4- logic/linux/table/model.lock); do
    parent=$1
    for part in $(tr / ' ' <<< "${module%.antt}"); do
      [ -e "$parent.antt" ] || grep -qsx "pub mod $part" "$parent/Lib.antt" || echo "pub mod $part" >> "$parent/Lib.antt"
      parent+=/$part
    done
  done
}

# Lists the libraries of //bazel:stated_logic with their hashes. It fails if it finds none.
hash_logic() {
  rm -rf build/call-table
  write_call_table build/call-table/src

  sed -En '/name = "(compiler|stated)_logic"/,/^\)/ s|.*"//(.*)": "(.*)",|\1 \2|p' bazel/BUILD.bazel | grep . |
    sed 's|^antt:std|antt/lib|; s|^antt:native|antt/lib/native|; s|^antt:reals|antt/lib/reals|; s|^antt:|antt/port/|' |
    sed 's|^logic/linux/table|build/call-table|' |
    while read -r folder library; do
      files=$(find -L "$folder/src" -name '*.antt' -printf '%P\n' | sort)
      bash bazel/hash_library.sh "$library" "$folder/src" $files
    done
}

# compile_with_antt OUTPUT. Each job takes up to 4 GiB.
compile_with_antt() {
  local crate dependency fit
  for crate in $(crates compiler/cli/bootstrap); do
    echo "$(name "$crate") $PWD/$(root "$crate")" $(for dependency in $(dependencies "$crate"); do name "$dependency"; done)
  done > "$1.crates"

  fit=$(awk '/^MemAvailable/ { print ($2 < 4.3e6 ? 1 : int($2 / 4.3e6)) }' /proc/meminfo)
  JOBS=${JOBS:-$((fit < $(nproc) ? fit : $(nproc)))} WORK=$PWD/$1.work SKIPPED=$PWD/bootstrap/skipped UNCOMPILED=$PWD/bootstrap/uncompiled \
    reference/stage0/stage0.sh --unproved "$1.crates" "$1"
}

# step COMPILER FOLDER CRATE STEP ARGUMENT..
step() {
  ${RUN_UNDER:-} "$1" "$4" --library-crates core,os,access,heap,global,alloc,std \
    --crate-name "$(name "$3")" --output "$2/$(name "$3").$4" "${@:5}"
}

# source_step COMPILER FOLDER CRATE STEP
# These steps prove nothing, so an `as` has to keep the low bits of a number that doesn't fit, as in `rattle build`.
# A compiler that is older than --lossy-casts refuses it, so the caller then sets WITHOUT_LOSSY_CASTS.
source_step() {
  local dependency options=()
  [ "${WITHOUT_LOSSY_CASTS:-}" ] || options+=(--lossy-casts "$(name "$3")")
  for dependency in $(dependencies "$3"); do
    dependency=$2/$(name "$dependency")
    options+=(--interface "$dependency.interface" --codegen-interface "$dependency.codegen-interface")
  done
  [ "$4" != object ] || options+=(--baseline)
  step "$@" "${options[@]}" "$(root "$3")"
}

# compile COMPILER FOLDER CRATE [STEP]. Each crate waits only for the interfaces of those before it.
compile() {
  local crate job jobs=()
  for crate in $(crates "$3"); do
    echo "  $(name "$crate")"
    source_step "$1" "$2" "$crate" "${4:-object}" &
    jobs+=($!)
    source_step "$1" "$2" "$crate" interface &
    source_step "$1" "$2" "$crate" codegen-interface
    wait $!
  done
  for job in "${jobs[@]}"; do wait "$job"; done
}

# write_shims COMPILER FOLDER. Writes FOLDER/antt.shims, the Rust source that the image's functions come from.
# The interfaces of compiler/antt and of the crates below it have to be in FOLDER already.
write_shims() {
  source_step "$@" compiler/antt shims
}

# write_shims_alone COMPILER FOLDER. The same, for a host that has no stage 2 and only wants the shims, as a Windows
# build of the image does. It makes just those interfaces, which is a small part of what stage 2 makes.
write_shims_alone() {
  local crate
  for crate in $(crates compiler/antt); do
    source_step "$1" "$2" "$crate" interface &
    source_step "$1" "$2" "$crate" codegen-interface
    wait $!
  done
  write_shims "$@"
}

# compile_with_prover COMPILER FOLDER. It also writes the two files that the image needs.
compile_with_prover() {
  compile "$@" compiler/cli/rattle
  write_shims "$@"
  step "$@" rattle imports "$2"/*.object
}

# optimize COMPILER FOLDER [-O3]. It compiles the whole compiler, by default as a dev build.
optimize() {
  local crate job jobs=()
  compile "$1" "$2" compiler/cli/rattle bodies

  for crate in $(crates compiler/cli/rattle); do
    [ ${#jobs[@]} -lt "$(nproc)" ] || { wait "${jobs[0]}"; jobs=("${jobs[@]:1}"); }
    optimize_crate "$1" "$2" "$crate" "${@:3}" &
    jobs+=($!)
  done
  for job in "${jobs[@]}"; do wait "$job"; done
}

# optimize_crate COMPILER FOLDER CRATE [-O3]. A crate may inline any function below it.
optimize_crate() {
  local below inputs=() own=$2/$(name "$3")
  for below in $(crates "$3" | sed '$d'); do
    inputs+=("$2/$(name "$below").bodies")
  done
  step "$1" "$2" "$3" object "${@:4}" "$own.bodies" "${inputs[@]}" 2>&1 | sed '/no theorem covers it/d' >&2
}

# The same image from the same sources, hardly optimized: a minute or two instead of twelve, and its antt is slow.
# It is for compilers that only compile, beside build_image, which waits for one core most of the time.
quick_image=build/cargo/quick/$musl/release/image
build_quick_image() {
  local workspace=build/cargo/quick-image CARGO_TARGET_DIR=$PWD/build/cargo/quick
  build_image --config 'profile.release.lto=false' --config 'profile.release.codegen-units=16'
}

# link COMPILER FOLDER NAME OPTION..
link() {
  step "$1" "$2" "$3" link --unproved "${@:4}" "$2"/*.object
  require_plain_files "$2/$3.link"
  mv --no-target-directory "$2/$3.link" "$2/$3"
  chmod +x "$2/$3"
}
