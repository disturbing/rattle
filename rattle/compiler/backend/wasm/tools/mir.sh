#!/bin/bash
# mir.sh NAME FILE OUTPUT: writes the whole-program MIR of a one-file program, with the standard library,
# as bootstrap/recheck/mir.sh does, using this repository's copy of `listing` (see listing/build.sh).
R=${RATTLE:-$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)/ext/rattle/rattle}
words="core=library/core/src/lib.rt os=library/os/src/lib.rt,core access=library/access/src/lib.rt,core,os heap=library/heap/src/lib.rt,core,os global=library/global/src/lib.rt,core alloc=library/alloc/src/lib.rt,core,global std=library/std/src/lib.rt,core,os,access,heap,global,alloc"
d=$(mktemp -d); mkdir -p $d/app; cp "$2" $d/app/main.rt
( cd $R && find library -name '*.rt' | tar c --format=ustar --dereference --hard-dereference -T - ) > $d/src.tar
( cd $d && tar rf src.tar app/main.rt )
start=$SECONDS
/usr/bin/env -C $d "$(dirname "$(realpath "$0")")/../ext/tools/listing" mir --threads 2 --library-crates core,os,access,heap,global,alloc,std $words "$1=app/main.rt,core,std" < $d/src.tar > $d/out.mir; echo "exit $? in $((SECONDS - start)) s"
mv $d/out.mir "$3"; rm -rf $d
