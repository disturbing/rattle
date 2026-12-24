#!/bin/bash
# build.sh: links this copy of `listing` against the crates of Rattle's last bootstrap stage
# (build/stage4), unproved, as `bootstrap/steps.sh` links the compiler, and with the compiler's image
# of AnTT. Writes ext/tools/listing. It reads the Rattle checkout and writes only under this repository.
set -euo pipefail
cd "$(dirname "$0")/../.."
R=${RATTLE:-$(cd .. && pwd)/ext/rattle/rattle} S=ext/stage4 L=out/listing
mkdir -p $S ext/exports ext/tools $L
# The stage's files under the names that the steps expect, and the exports that a link needs.
for c in $(ls $R/build/stage4 | grep '\.interface$' | sed 's/\.interface$//'); do
  ln -sf $R/build/stage4/$c.interface $S/$c.rti; ln -sf $R/build/stage4/$c.codegen-interface $S/$c.rtc
  ln -sf $R/build/stage4/$c.bodies $S/$c.rtb; ln -sf $R/build/stage4/$c.object $S/$c.rto
  [ -s ext/exports/$c.rtg ] || $R/build/rattle export --crate-name $c --output ext/exports/$c.rtg $S/$c.rtb
  ln -sf ../exports/$c.rtg $S/$c.rtg
done
# The crates that listing needs, also indirectly.
need="pruned recursion pruning static_loads recursion_outcome recurred beside folded specializer_rules resume inlined hooks mir_optimizer apply rewrite profile antt mir_library codegen object base cli driver files encoding engine limits mir pool quote resolve std core os access heap global alloc accepted goal_lemmas parallel std_lemmas foreign layout memo stack walk types assembler adapters runtime hosted table_listings table_linking recipes tables x64_refinement x64_backend wide_run machine x64 x64_support parts x64_theory x64_performs x86_processor assembler_theory o3_interface ids wide_limits mid o3_graph link linux runtime_theory x64_linking link_prune link_versions file_header compiler_source sparse_file elaborate lower syntax traits field_order expansion body known borrowck held typeck interpreter lang_items"
I=() E=() O=()
for c in $need; do I+=(--interface $S/$c.rti --codegen-interface $S/$c.rtc); E+=($S/$c.rtg); O+=($S/$c.rto); done
LC=(--library-crates core,os,access,heap,global,alloc,std)
$R/build/rattle bodies --crate-name listing --output $L/listing.rtb --export-output $L/listing.rtg "${LC[@]}" "${I[@]}" tools/listing/main.rt
$R/build/rattle object --threads 4 --crate-name listing --output $L/listing.rto "${LC[@]}" $L/listing.rtb "${E[@]}" 2>&1 | grep -v 'no theorem' >&2 || :
$R/build/rattle link --unproved --crate-name listing --output ext/tools/listing   --image $R/build/cargo/x86_64-unknown-linux-musl/release/image "${LC[@]}" "${I[@]}" "${O[@]}" $L/listing.rto 2>&1 | grep -v 'no theorem' >&2 || :
chmod +x ext/tools/listing
