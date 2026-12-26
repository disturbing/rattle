#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Compares the module that the Rattle backend (`codegen`) made with what the AnTT backend (`backend`) computes.

    compare.py [--path plain|sunk|checked] [--main ID] [--depth N] [--memory SIZE] [--survey]
               ANTT LISTING LAYOUT MODULE WORK

LISTING has the program's MIR as terms, as `tools/listing/terms.rt` prints them; LAYOUT the layout that the Rattle
backend picked, as a term; WORK is a new folder. It needs Python, awk and antt, and no compiled proof: the AnTT
backend is computed (`antt nf`) by AnTT's own evaluator. So a match says that both backends agree on this program
only. Nothing here is trusted by a proof, and nothing here runs when a user builds a program.

It exits with 0 only if both modules have the same bytes. An empty module, which is what the AnTT backend gives
for a layout that it refuses, is a failure.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time

here = os.path.dirname(os.path.abspath(__file__))
backend = os.path.normpath(os.path.join(here, "..", "backend"))
rattle = os.path.normpath(os.path.join(here, "..", "..", "..", ".."))

INDICES = {
    "plain": "with_inputs indices",
    "sunk": "sunk_indices (with_inputs indices)",
    "checked": "checked_indices (sunk_indices (with_inputs indices))",
}

WHOLE = """from Build.Indices use value as indices
from Prim.Native.Nat use ℕ
from RattleLanguage.Limits use CompilationConfig
from RattleMini.Index use source_of
from RattleMini.Source use Source
from WasmBackend.Loading use with_inputs
from WasmBackend.Sinking use sunk_indices
from WasmBackend.Checks use checked_indices

abbrev pub limits : CompilationConfig
limits = record {{ max_type_depth = {depth} }}

abbrev pub main : ℕ
main = {main}

abbrev pub value : Source
value = source_of limits ({indices}) main
"""


def write_project(work):
    with open(os.path.join(backend, "antt-project.json"), encoding="utf-8") as file:
        own = json.load(file)
    mounts = {name: os.path.normpath(os.path.join(backend, at)) for name, at in own["mounts"].items()}
    mounts["WasmBackend"] = backend
    mounts["RattleGenerated"] = os.path.join(rattle, "logic", "generated")
    missing = [f"{name} ({at})" for name, at in sorted(mounts.items()) if not os.path.isdir(at)]
    if missing:
        sys.exit("error: no folder for the mounts " + ", ".join(missing))
    project = {"name": "Build", "mounts": dict(sorted(mounts.items())), "native-extensions": own["native-extensions"]}
    with open(os.path.join(work, "antt-project.json"), "w", encoding="utf-8") as file:
        json.dump(project, file, indent=2)


def write_modules(work, options):
    with open(options.listing, encoding="utf-8") as file:
        crates = re.findall(r'^"(Quoted-[0-9]+\.code)"', file.read(), re.M)
    if not crates:
        sys.exit("error: the listing has no crate")
    with open(os.path.join(rattle, "bootstrap", "recheck", "Terms.antt"), encoding="utf-8") as file:
        terms = file.read()
    source = os.path.join(work, "src")
    with open(os.path.join(source, "Terms.antt"), "w", encoding="utf-8") as file:
        file.write(terms)
    with open(os.path.join(source, "Lib.antt"), "w", encoding="utf-8") as file:
        file.write("pub mod Terms\npub mod Whole\npub mod Indices\npub mod Laid\npub mod Bytes\n")
    quote = os.path.join(rattle, "bootstrap", "recheck", "quote.awk")
    words = ["awk", "-v", "crates=" + " ".join(crates), "-v", "terms=RattleGenerated.Terms", "-f", quote]
    environment = dict(os.environ, LC_ALL="C")
    subprocess.run(words + [os.path.abspath(options.listing)], cwd=work, env=environment, check=True)
    # quote.awk doesn't bring in the name that a coroutine's term has.
    for name in os.listdir(source):
        path = os.path.join(source, name)
        with open(path, encoding="utf-8") as file:
            text = file.read()
        if name.startswith("Mir") and re.search(r"\bresumed\b", text):
            with open(path, "w", encoding="utf-8") as file:
                file.write("from RattleDenotation.Coroutine use resumed\n" + text)
    with open(os.path.join(source, "Whole.antt"), "w", encoding="utf-8") as file:
        file.write(WHOLE.format(depth=options.depth, main=options.main, indices=INDICES[options.path]))
    with open(os.path.join(rattle, "bootstrap", "imports"), encoding="utf-8") as file:
        imports = file.read() + "from WasmBackend.Program use Layout, bytes_in_pieces\n"
    with open(options.layout, encoding="utf-8") as file:
        layout = file.read().strip()
    # What the choices of a layout are made of (`codegen/src/listing.rt`).
    choices = ("from Rattle.assembler.specs.Instructions use Bits16, Bits32, Bits64, Bits8\n"
               "from WasmBackend.Bodies use as_stub, own_choice, with_homes\nfrom std.Bool use false, true\n")
    with open(os.path.join(source, "Laid.antt"), "w", encoding="utf-8") as file:
        file.write(f"{imports}{choices}abbrev pub value : Layout\nvalue = {layout}\n")
    with open(os.path.join(source, "Bytes.antt"), "w", encoding="utf-8") as file:
        file.write(imports + "from Build.Whole use value as Whole\nfrom Build.Laid use value as Laid\n")
        file.write("abbrev pub value : List (List ℕ)\nvalue = bytes_in_pieces Whole Laid\n")


def normal_form(work, options, name):
    words = [options.antt, "nf", "--whole", "-j", "2", "--step-limit", "400000000000", "--memory-limit", options.memory]
    environment = dict(os.environ)
    environment.setdefault("ANTT_CACHE_DIR", os.path.join(work, "cache"))
    done = subprocess.run(
        words + [os.path.join("src", name + ".antt"), "value"],
        cwd=work, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
    with open(os.path.join(work, name + ".log"), "w", encoding="utf-8") as file:
        file.write(done.stderr)
    with open(os.path.join(work, name + ".out"), "w", encoding="utf-8") as file:
        file.write(done.stdout)
    if done.returncode != 0:
        sys.exit(f"error: antt ended with {done.returncode}: {done.stderr[-3000:]}")
    return done.stdout.split("=", 1)[-1]


def computed(work, options):
    text = normal_form(work, options, "Bytes")
    if re.search(r"[A-Za-z_]", text):
        sys.exit("error: the value isn't a list of numbers: " + text[:300])
    numbers = [int(n) for n in re.findall(r"[0-9]+", text)]
    if any(n > 255 for n in numbers):
        sys.exit("error: the value isn't a list of bytes: " + text[:300])
    return bytes(numbers)


def surveyed(work, options):
    """The layout as `tools/wasm.sh` finds it, by rounds of by77er's survey, but with the statics of the listing."""
    with open(os.path.join(rattle, "bootstrap", "imports"), encoding="utf-8") as file:
        imports = file.read()

    def lines_of(name, term):
        with open(os.path.join(work, "src", "Lib.antt"), "a", encoding="utf-8") as file:
            file.write(f"pub mod {name}\n")
        with open(os.path.join(work, "src", name + ".antt"), "w", encoding="utf-8") as file:
            file.write(f"{imports}from Build.Whole use value as Whole\n")
            file.write(f"abbrev pub value : List String\nvalue = {term}\n")
        text = normal_form(work, options, name).replace(";", "\n")
        return re.findall(r'(?:needs|code|stub|missing|constant|data|zeros|local) [^"\n]*[^"\n ]', text)

    with open(os.path.join(work, "statics"), encoding="utf-8") as file:
        statics = file.read().split() + ["2000", "2002", "2001"]
    lines = lines_of("SurveyMain", "first_need Whole")
    lines += ["needs static_item " + it for it in statics]
    seen, found = set(), set()
    while True:
        new = sorted({it[len("needs "):] for it in lines if it.startswith("needs ")} - seen)
        found.update(it for it in lines if not it.startswith("needs "))
        if not new:
            break
        seen.update(new)
        lines = []
        for start in range(0, len(new), 300):
            batch = ", ".join(new[start:start + 300])
            lines += lines_of(f"Survey{len(seen)}_{start}", f"survey Whole [ {batch} ]")
    # Each has its kind, hash, size, alignment, count of pointers, and item.
    items = sorted((it.split(" ", 5) for it in found), key=lambda it: int(it[1]))
    missing = [it[5] for it in items if it[0] == "missing"]
    if missing:
        sys.exit("error: the survey lacks " + "; ".join(missing))
    first = f"callee {options.main} C.no_args"
    code = [it[5][len("function_item "):] for it in items if it[0] in ("code", "stub")]
    datums = [it[5] for it in items if it[0] in ("data", "constant", "zeros", "local")]
    # The hash decides the order, but only if no two are the same.
    if len({it[1] for it in items}) != len(items):
        sys.exit("error: two items have the same hash")
    terms = lambda them: "".join(f"({it}) ∷ " for it in them) + "[]"
    callees = [first] + [it for it in code if it not in (first, f"({first})")]
    callees = [it[1:-1] if it.startswith("(") else it for it in callees]
    return (f"record {{ callees = {terms(callees)}; datums = {terms(datums)}; "
            f"statics = {' ∷ '.join(statics + ['[]'])} }}"), len(callees), len(datums)


def without_choices(layout):
    """The choices are the Rattle backend's own, and no survey has them."""
    return re.sub(r"; choices = .*", " }", layout, flags=re.S)


def compare_layouts(work, options):
    theirs, callees, datums = surveyed(work, options)
    with open(os.path.join(work, "survey.layout"), "w", encoding="utf-8") as file:
        file.write(theirs)
    with open(options.layout, encoding="utf-8") as file:
        ours = without_choices(file.read().strip())
    if ours != theirs:
        first = next((i for i in range(min(len(ours), len(theirs))) if ours[i] != theirs[i]), 0)
        at = max(first - 80, 0)
        sys.exit(f"DIFFERENT layouts:\n  here {ours[at:first + 160]}\n  antt {theirs[at:first + 160]}")
    print(f"same layout: {callees} functions and {datums} other items")


def arguments(about, *, has_survey=False):
    parser = argparse.ArgumentParser(description=about.split("\n", 1)[0])
    parser.add_argument("--path", choices=sorted(INDICES), default="plain")
    parser.add_argument("--main", required=True)
    parser.add_argument("--depth", type=int, default=128)
    parser.add_argument("--memory", default="8GiB")
    if has_survey:
        parser.add_argument("--survey", action="store_true",
                            help="also compare LAYOUT with the one that the AnTT backend's own survey finds")
    for name in ["antt", "listing", "layout", "module", "work"]:
        parser.add_argument(name)
    return parser.parse_args()


def main():
    options = arguments(__doc__, has_survey=True)
    options.antt = os.path.abspath(options.antt)
    work = os.path.abspath(options.work)
    os.makedirs(os.path.join(work, "src"))
    write_project(work)
    write_modules(work, options)
    if options.survey:
        compare_layouts(work, options)
    start = time.monotonic()
    theirs = computed(work, options)
    took = time.monotonic() - start
    with open(os.path.join(work, "antt.wasm"), "wb") as file:
        file.write(theirs)
    with open(options.module, "rb") as file:
        ours = file.read()
    if not theirs:
        sys.exit("error: the AnTT backend refuses this layout or program")
    if ours == theirs:
        print(f"same: {len(ours)} bytes, computed by antt in {took:.1f} s")
        return
    count = min(len(ours), len(theirs))
    first = next((i for i in range(count) if ours[i] != theirs[i]), count)
    print(f"DIFFERENT: {len(ours)} bytes here, {len(theirs)} from antt, first at byte {first}")
    print(f"  here {ours[first:first + 24].hex(' ')}")
    print(f"  antt {theirs[first:first + 24].hex(' ')}")
    sys.exit(1)


if __name__ == "__main__":
    main()
