#!/bin/sh
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
#
# Installs a prebuilt, native Rattle compiler with its standard library.
#
#   curl -fsSL https://github.com/disturbing/rattle/releases/latest/download/install.sh | sh
#
# RATTLE_HOME       the folder to install into (default: ~/.rattle)
# RATTLE_BIN        the folder that gets the `rattle` command (default: ~/.local/bin)
# RATTLE_PROOFS     if 1, also install the recorded proofs of the standard library, which are larger
# RATTLE_DOWNLOADS  another place to download from, such as file:///some/folder
#
# It needs curl, tar and a SHA-256 tool, which macOS has. It runs nothing in a container, needs no root and changes
# no shell settings. bootstrap/release/package.py fills in the version and the checksums below.
set -eu

version=@VERSION@

# The checksum of the archive for a system. A system that isn't here has no release. To add one, give its row in
# package.py and make `find_system` print its name. A processor that lacks a feature gets x86_64-linux-baseline.
checksum_for() {
  case $1 in
@CHECKSUMS@
    *) return 1 ;;
  esac
}

die() {
  printf 'rattle: %s\n' "$*" >&2
  exit 1
}

# Prints the name of this system, as in the names of the archives.
find_system() {
  os=$(uname -s) processor=$(uname -m)

  # A shell that Rosetta translates says x86_64 on Apple silicon.
  if [ "$os" = Darwin ] && [ "$(sysctl -n sysctl.proc_translated 2>/dev/null)" = 1 ]; then
    processor=arm64
  fi
  case $os-$processor in
    Darwin-arm64) echo arm64-macos ;;
    Darwin-x86_64) echo x86_64-macos ;;
    Linux-x86_64) echo x86_64-linux ;;
    Linux-aarch64 | Linux-arm64) echo arm64-linux ;;
    MINGW*-x86_64 | MSYS*-x86_64 | CYGWIN*-x86_64) echo x86_64-windows ;;
    *) echo "$os-$processor" ;;
  esac
}

# Ends with an error if this machine can't run the archive for its system.
check_machine() {
  case $1 in
    arm64-macos)
      release=$(sw_vers -productVersion)
      [ "${release%%.*}" -ge 15 ] || die "Rattle needs macOS 15 or later, and this is macOS $release" ;;
  esac
}

# Prints what this processor lacks of the features that the usual x86-64 build uses. It leaves LZCNT to the compiler,
# which checks them all as it starts: under Rosetta, Linux doesn't list it (as abm), though it works.
missing_features() {
  flags=" $(sed -n 's/^flags[[:space:]]*://p' /proc/cpuinfo | sed -n 1p) "
  for flag in avx2 bmi1 bmi2 fma popcnt sse4_2; do
    case $flags in
      *" $flag "*) ;;
      *) printf ' %s' "$flag" ;;
    esac
  done
}

sha256() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d ' ' -f 1
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | cut -d ' ' -f 1
  else
    die "please install sha256sum or shasum first"
  fi
}

# Unpacks an archive below $new, once its checksum is right.
fetch() {
  echo "Downloading $1.tar.xz"
  curl -fL --retry 3 --progress-bar -o "$new/archive" "$downloads/$1.tar.xz" ||
    die "couldn't download $downloads/$1.tar.xz"
  [ "$(sha256 "$new/archive")" = "$2" ] || die "$1.tar.xz has the wrong checksum, so nothing was installed"
  tar -xJf "$new/archive" -C "$new" || die "couldn't unpack $1.tar.xz. On Linux, tar needs xz (xz-utils)"
  rm "$new/archive"
}

main() {
  home=${RATTLE_HOME:-$HOME/.rattle}
  bin=${RATTLE_BIN:-$HOME/.local/bin}
  downloads=${RATTLE_DOWNLOADS:-https://github.com/disturbing/rattle/releases/download/toolchain-$version}

  system=$(find_system) missing=
  if [ "$system" = x86_64-linux ]; then
    missing=$(missing_features)
    [ -z "$missing" ] || system=x86_64-linux-baseline
  fi
  hint="A virtual machine may be hiding them: with QEMU, start it with \`-cpu host\`"
  if ! expected=$(checksum_for "$system"); then
    [ -z "$missing" ] || die "this processor lacks:$missing. A build for such processors isn't published yet." \
      "Nothing was installed. $hint"
    die "there is no Rattle $version for $system. It is released for: @SYSTEMS@"
  fi
  [ -z "$missing" ] || echo "This processor lacks:$missing. Installing the build that doesn't use them. $hint"
  check_machine "$system"
  for tool in curl tar; do
    command -v "$tool" >/dev/null 2>&1 || die "please install $tool first"
  done
  case $home$bin in
    *[[:space:]\'\"\\]*) die "RATTLE_HOME and RATTLE_BIN can't have spaces, quotes or backslashes" ;;
  esac
  case $home in /*) ;; *) die "RATTLE_HOME has to start with /" ;; esac
  case $bin in /*) ;; *) die "RATTLE_BIN has to start with /" ;; esac
  if [ -e "$bin/rattle" ] && ! grep -qs 'Written by the d-rattle installer' "$bin/rattle"; then
    die "$bin/rattle belongs to something else, so nothing was installed. Set RATTLE_BIN to another folder"
  fi

  name=rattle-$version-$system
  folder=$home/$name
  wants_proofs=
  if [ "${RATTLE_PROOFS:-0}" = 1 ] && [ ! -e "$folder/proofs" ]; then
    wants_proofs=$(checksum_for "$system-proofs") || die "Rattle $version has no recorded proofs for $system"
  fi
  if [ -e "$folder" ] && [ ! -e "$folder/installed" ]; then
    die "$folder exists but isn't a finished install. Move it away and try again"
  fi

  if [ ! -e "$folder" ] || [ -n "$wants_proofs" ]; then
    mkdir -p "$home"
    new=$(mktemp -d "$home/new.XXXXXX")
    trap 'rm -rf "$new"' EXIT
    trap 'exit 1' HUP INT TERM
  fi
  if [ -n "$wants_proofs" ]; then
    fetch "$name-proofs" "$wants_proofs"
  fi
  if [ -e "$folder" ]; then
    echo "Rattle $version is already in $folder"
    if [ -n "$wants_proofs" ]; then
      mv "$new/$name/checked" "$folder/checked"
      mv "$new/$name/proofs" "$folder/proofs"
    fi
  else
    fetch "$name" "$expected"
    "$new/$name/bin/rattle" --help >/dev/null || die "the compiler doesn't start here, so nothing was installed"
    write_words "$new/$name" "$folder"
    : > "$new/$name/installed"
    mv "$new/$name" "$folder"
  fi

  mkdir -p "$bin"
  {
    echo '#!/bin/sh'
    echo '# Written by the d-rattle installer'
    echo "exec '$folder/bin/rattle' \"\$@\""
  } > "$bin/rattle.new"
  chmod 755 "$bin/rattle.new"
  mv "$bin/rattle.new" "$bin/rattle"

  echo
  echo "Rattle $version is ready: $bin/rattle"
  case :$PATH: in
    *":$bin:"*) ;;
    *) echo "Add it to your PATH:  export PATH=\"$bin:\$PATH\"" ;;
  esac
  echo "To build hello.rt with the standard library:"
  echo "  rattle build --unproved --target $(target_of "$system") --crate-name hello --output hello \\"
  echo "    \$(cat $folder/lib/$(target_of "$system")/std.crates) hello=hello.rt,core,std"
}

# Writes the words that give a build the compiled standard library, and those that give a proof its logic. $1 is where
# the files are now, and $2 where they will be. A crate comes after its dependencies.
write_words() {
  for target in $(ls "$1/lib"); do
    words='--library-crates core,os,access,global,alloc,heap,std'
    for crate in core os access global alloc heap std; do
      words="$words $crate=$2/lib/$target/$crate.rti"
    done
    echo "$words" > "$1/lib/$target/std.crates"
  done
  # WebAssembly is made from the same files as a program for x86-64 Linux.
  mkdir "$1/lib/wasm32"
  cp "$1/lib/x86_64-linux/std.crates" "$1/lib/wasm32/std.crates"

  words="--logic-hashes $2/logic.hashes"
  while read -r library _; do
    words="$words --logic $library=$2/logic/$library"
  done < "$1/logic.hashes"
  echo "$words" > "$1/logic.words"
}

# Prints the compiler's name for the target that is this system.
target_of() {
  case $1 in
    x86_64-linux*) echo x86_64-linux ;;
    arm64-linux) echo aarch64-linux ;;
    *) echo "$1" ;;
  esac
}

main "$@"
