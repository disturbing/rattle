#!/usr/bin/env python3
"""Counts which real functions couplet can check, without building anything. Prints the reach table."""
import collections, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from couplet import ROOT, read_crate

reasons, checkable, crates = collections.Counter(), [], 0
for top in ["tests/programs", "examples", "tests/first_programs"]:
    for build in sorted((ROOT / top).rglob("BUILD.bazel")):
        d = build.parent
        root = next((r for r in (d / "src/lib.rt", d / "src/main.rt") if r.exists()), None)
        if not root or not re.search(r"(rattle_library|rattle_binary|program_test)\(\s*name", build.read_text()):
            continue
        crates += 1
        for f in read_crate(d, root):
            why = f.skip or "checkable"
            why = re.sub(r"parameter \S+: .*? is", "a parameter is", why)
            why = re.sub(r"result type .*? is", "the result is", why)
            reasons[why] += 1
            if not f.skip:
                checkable.append(f"{d.relative_to(ROOT)}:{f.name}")
print(f"{crates} crates, {sum(reasons.values())} pub fns at the top level or in an impl block of each module file")
for why, n in reasons.most_common():
    print(f"| {n} | {why} |")
print("checkable:", " ".join(checkable))
