#!/bin/bash
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

# Makes the compiler for x86-64 processors without AVX2, after ../bootstrap.sh and from what that left:
#
#   build/x64_v1/bin/rattle   compiler/cli/rattle_x64_v1, with stage 3's objects and image
#   build/x64_v1/lib          the standard library for its dev builds
#
# It changes nothing of the usual build. No theorem covers this compiler, or the programs that it builds for such a
# processor. What it proves, and the executables with a verdict that it writes, are the same as those of build/rattle.
# It is scanned, and one instruction that such a processor lacks is an error. That needs Python and objdump.

set -euo pipefail

cd "$(dirname "$0")/.."
source bootstrap/steps.sh

compiler=build/rattle
crate=compiler/cli/rattle_x64_v1
out=build/x64_v1
objects=$out/objects
library=(core os access heap global alloc std)
require_plain_files $compiler $image build/stage3/rattle.object
rm -rf $out
mkdir -p $objects $out/{bin,lib}

# Stage 3 has dev objects of all but a few crates. The link knows no others but those of `object --baseline`.
cp build/stage3/*.{interface,codegen-interface,bodies,object} $objects
rm $objects/rattle.*
for each in $(crates $crate | grep -vxFf <(crates compiler/cli/rattle)); do
  echo "  $(name "$each")"
  for step in interface codegen-interface bodies; do
    source_step $compiler $objects "$each" $step
  done
  optimize_crate $compiler $objects "$each"
done

# The first one needs AVX2, and links itself.
link $compiler $objects rattle_x64_v1 --image $image
mv $objects/rattle_x64_v1 $out/first
$out/first link --unproved --library-crates core,os,access,heap,global,alloc,std \
  --crate-name rattle_x64_v1 --image $image --output $out/bin/rattle $objects/*.object
python3 compiler/backend/x64_v1/tests/scan_executable.py $out/bin/rattle

for each in "${library[@]}"; do
  $compiler export --crate-name $each --output $out/lib/$each.rtg $objects/$each.bodies
  install -m 644 $objects/$each.interface $out/lib/$each.rti
  install -m 644 $objects/$each.codegen-interface $out/lib/$each.rtc
  install -m 644 $objects/$each.object $out/lib/$each.rts
done
rm -r $objects $out/first
sha256sum $out/bin/rattle
