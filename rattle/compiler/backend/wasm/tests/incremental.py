#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Edits a program of three crates at random, and compares each module of an incremental build with a fresh build's.

    incremental.py COMPILER [--seed N] [--edits N] [--watch] [--fresh OTHER_COMPILER] [--folder FOLDER]

It changes, adds, removes and moves functions, constants, statics, types, impls and generic arguments, in the last crate
and in those below it, and breaks and repairs the program. Constants are lengths, const arguments, patterns and parts of
statics and of other constants. A failed build has to fail in both, and to leave no module.
With --fresh, another compiler makes the fresh builds. It needs no other tool, and keeps its files in FOLDER."""

import argparse
import copy
import os
import random
import select
import shutil
import subprocess
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
library = os.path.normpath(os.path.join(here, "..", "..", "..", "..", "library"))
names = "core os access heap global alloc std".split()
WORDS = ["u8", "u16", "u32", "u64", "i32", "i64", "usize"]


class Model:
    """The program. Whatever is left out of it is left out of all that uses it, so that it stays a valid one."""

    def __init__(self, rng):
        self.rng, self.count = rng, 0
        self.crates = {"low": [], "mid": [], "app": []}
        for krate in self.crates:
            for kind in ["type", "type", "enum", "static", "const", "size", "size", "sum", "row", "table"] + ["fn"] * 7 + ["generic", "impl"]:
                self.add(krate, kind)

    def add(self, krate, kind=None):
        rng = self.rng
        kind = kind or rng.choice(["fn"] * 6 + ["type", "enum", "static", "const", "size", "sum", "row", "table", "generic", "impl"])
        self.count += 1
        it = {"kind": kind, "name": f"{kind[0]}{self.count}", "n": rng.randrange(1000), "seed": rng.randrange(1 << 30),
              "extra": 0, "fields": [rng.choice(WORDS) for _ in range(rng.randrange(1, 4))], "inline": rng.randrange(3)}
        items = self.crates[krate]
        items.insert(rng.randrange(len(items) + 1), it)
        return it

    def edit(self):
        """Says what it did."""
        rng = self.rng
        krate = rng.choices(["low", "mid", "app"], [2, 2, 5])[0]
        items = self.crates[krate]
        what = rng.choice(["n", "n", "n", "seed", "seed", "extra", "fields", "add", "add", "remove", "move", "inline"])
        if rng.random() < 0.25:
            # A number that others may use as a length, in a pattern or in another constant.
            numbers = [x for x in items if x["kind"] in ("const", "size", "sum")]
            if numbers:
                it = rng.choice(numbers)
                it["n"] = rng.randrange(100000)
                return f"the value of {krate}::{it['name']}"
        if what == "add":
            return f"add {krate}::{self.add(krate)['name']}"
        if not items:
            return "nothing"
        it = rng.choice(items)
        if what == "remove":
            items.remove(it)
        elif what == "move":
            items.remove(it)
            items.insert(rng.randrange(len(items) + 1), it)
        elif what == "fields":
            of = [x for x in items if x["kind"] in ("type", "enum", "impl", "generic")] or [it]
            it = rng.choice(of)
            it["fields"] = [rng.choice(WORDS) for _ in range(rng.randrange(1, 5))]
        elif what == "extra":
            it["extra"] = rng.randrange(3)
        elif what == "inline":
            it["inline"] = rng.randrange(3)
        else:
            it[what] = rng.randrange(1 << 30 if what == "seed" else 100000)
        return f"{what} of {krate}::{it['name']}"

    def visible(self, krate, kind):
        """Those that code of the crate can name, with their paths. A function calls only what comes before by number."""
        found = []
        for other, items in self.crates.items():
            path = "" if other == krate else f"{other}::"
            found += [(path + it["name"], it) for it in items if it["kind"] == kind]
            if other == krate:
                break
        return found

    def render(self, krate):
        out = ["#![dialect(Rust)]", "pub trait Shape%s { fn area(&self) -> u64; fn twice(&self) -> u64 { self.area() * 2 } }"
               % krate]
        for it in self.crates[krate]:
            out.append(getattr(self, "render_" + it["kind"])(krate, it))
        if krate == "app":
            calls = "".join(f'    t = t.wrapping_mul(31).wrapping_add({p}(t % 97{", 1" * f["extra"]}));\n'
                            for p, f in self.visible("app", "fn") if f["n"] % 3)
            out.append(f'fn main() {{\n    let mut t = 1u64;\n{calls}    println!("{{t}}");\n}}')
        return "\n".join(out) + "\n"

    def render_const(self, krate, it):
        return f"pub const {it['name'].upper()}: u64 = {it['n']} * {it['extra'] + 1};"

    def before(self, krate, kinds, it):
        """Constants that this one can use, as they were made before it."""
        found = []
        for kind in kinds:
            for path, x in self.visible(krate, kind):
                if int(x["name"][1:]) < int(it["name"][1:]):
                    head, _, last = path.rpartition("::")
                    found.append((head + "::" if head else "") + last.upper())
        return sorted(found)

    def render_size(self, krate, it):
        """For lengths, const arguments and patterns."""
        return f"pub const {it['name'].upper()}: usize = {it['n'] % 7 + 1};"

    def render_sum(self, krate, it):
        """A constant made of others."""
        rng = random.Random(it["seed"])
        of = self.before(krate, ["const", "sum"], it) + [f"{x} as u64" for x in self.before(krate, ["size"], it)]
        parts = [rng.choice(of) for _ in range(rng.randrange(1, 4))] if of else []
        return f"pub const {it['name'].upper()}: u64 = {' + '.join([str(it['n'])] + [f'({x}) % 1000' for x in parts])};"

    def render_row(self, krate, it):
        """A static whose length and contents are constants."""
        rng = random.Random(it["seed"])
        sizes, numbers = self.before(krate, ["size"], it), self.before(krate, ["const", "sum"], it)
        size = rng.choice(sizes) if sizes else "3"
        number = f"({rng.choice(numbers)} % 250) as u8" if numbers else str(it["n"] % 250)
        return f"pub static {it['name'].upper()}: [u8; {size}] = [{number}; {size}];"

    def render_static(self, krate, it):
        values = ", ".join(str((it["n"] * (i + 1)) % 250) for i in range(it["extra"] + len(it["fields"])))
        return f"pub static {it['name'].upper()}: [u8; {it['extra'] + len(it['fields'])}] = [{values}];"

    def render_table(self, krate, it):
        """A static that points to functions and to another static."""
        own = [p for p, f in self.visible(krate, "fn") if f["extra"] == 0]
        rng = random.Random(it["seed"])
        picked = [rng.choice(own) for _ in range(len(it["fields"]))] if own else []
        text = f"pub static {it['name'].upper()}: [fn(u64) -> u64; {len(picked)}] = [{', '.join(picked)}];"
        statics = self.visible(krate, "static")
        if statics:
            path, _ = rng.choice(statics)
            head, _, last = path.rpartition("::")
            path = (head + "::" if head else "") + last.upper()
            text += f"\npub static {it['name'].upper()}_AT: &[u8] = &{path};"
        return text

    def render_type(self, krate, it):
        name = it["name"].upper()
        fields = "".join(f"pub f{i}: {ty}, " for i, ty in enumerate(it["fields"]))
        total = " + ".join(f"self.f{i} as u64" for i in range(len(it["fields"])))
        return (f"#[derive(Clone, Copy)] pub struct {name} {{ {fields}}}\n"
                f"impl Shape{krate} for {name} {{ fn area(&self) -> u64 {{ ({total}) ^ {it['n']} }} }}")

    def render_enum(self, krate, it):
        name = it["name"].upper()
        cases = "".join(f"V{i}({ty}), " for i, ty in enumerate(it["fields"]))
        arms = "".join(f"{name}::V{i}(x) => *x as u64 + {i + it['extra']}, " for i in range(len(it["fields"])))
        return (f"pub enum {name} {{ {cases}Empty }}\n"
                f"impl Shape{krate} for {name} {{ fn area(&self) -> u64 {{ match self {{ {arms}{name}::Empty => {it['n']} }} }} }}")

    def render_impl(self, krate, it):
        """A generic type with an impl that needs one of its argument."""
        name = it["name"].upper()
        return (f"pub struct {name}<T> {{ pub inner: T, pub more: [{it['fields'][0]}; {it['extra'] + 1}] }}\n"
                f"impl<T: Shape{krate}> Shape{krate} for {name}<T> {{ fn area(&self) -> u64 "
                f"{{ self.inner.area() + self.more[0] as u64 + {it['n']} }} }}")

    def render_generic(self, krate, it):
        return (f"pub fn {it['name']}<T: Clone, const N: usize>(x: T, n: u64) -> Vec<T> {{ let mut v = vec![x.clone(); N]; "
                f"if n > {it['n']} {{ v.push(x); }} v }}")

    def value(self, rng, krate):
        """An expression of a type of the crate that has an area."""
        picks = [it for it in self.crates[krate] if it["kind"] in ("type", "enum")]
        if not picks:
            return None
        it = rng.choice(picks)
        name = it["name"].upper()
        if it["kind"] == "type":
            text = f"{name} {{ " + ", ".join(f"f{i}: a as {ty}" for i, ty in enumerate(it["fields"])) + " }"
        else:
            i = rng.randrange(len(it["fields"]) + 1)
            text = f"{name}::V{i}(a as {it['fields'][i]})" if i < len(it["fields"]) else f"{name}::Empty"
        wraps = [x for x in self.crates[krate] if x["kind"] == "impl"]
        if wraps and rng.random() < 0.5:
            wrap = rng.choice(wraps)
            text = f"{wrap['name'].upper()} {{ inner: {text}, more: [1; {wrap['extra'] + 1}] }}"
        return text

    def render_fn(self, krate, it):
        rng = random.Random(it["seed"])
        body = [f"let mut t = a % 1000 + {it['n']};"]
        body += [f"t += b{i};" for i in range(it["extra"])]
        before = [(p, f) for p, f in self.visible(krate, "fn") if int(f["name"][1:]) < int(it["name"][1:])]
        for _ in range(rng.randrange(1, 5)):
            pick = rng.randrange(14)
            if pick < 3 and before:
                p, f = rng.choice(before)
                body.append(f"t = t.wrapping_add({p}(t % 50{', 2' * f['extra']}));")
            elif pick == 3 and (value := self.value(rng, krate)):
                body.append(f"{{ let x = {value}; t ^= x.area() + x.twice(); }}")
            elif pick == 4 and (value := self.value(rng, krate)):
                body.append(f"{{ let x: Box<dyn Shape{krate}> = Box::new({value}); t ^= x.twice(); }}")
            elif pick == 5 and (all := self.visible(krate, "generic")):
                p, _ = rng.choice(all)
                body.append(f"t += {p}::<{rng.choice(WORDS)}, {rng.randrange(1, 9)}>(3, t).len() as u64;")
            elif pick == 6 and (all := self.visible(krate, "const") + self.visible(krate, "static")):
                p, x = rng.choice(all)
                head, _, last = p.rpartition("::")
                p = (head + "::" if head else "") + last.upper()
                body.append(f"t ^= {p}{'[0] as u64' if x['kind'] == 'static' else ''};")
            elif pick == 7 and (all := self.visible(krate, "table")):
                p, x = rng.choice(all)
                head, _, last = p.rpartition("::")
                # The functions that it holds may call this one, so it isn't called.
                body.append(f"t += {(head + '::' if head else '') + last.upper()}.len() as u64;")
            elif pick in (9, 10) and (sizes := self.visible(krate, "size")):
                p, _ = rng.choice(sizes)
                head, _, last = p.rpartition("::")
                p = (head + "::" if head else "") + last.upper()
                generics = self.visible(krate, "generic")
                how = rng.randrange(4)
                if how == 0:
                    body.append(f"{{ let v = [t as u8; {p}]; t += v.len() as u64 + v[0] as u64; }}")
                elif how == 1:
                    body.append(f"t += match (t % 9) as usize {{ {p} => {rng.randrange(1000)}, _ => 1 }};")
                elif how == 2 and generics:
                    body.append(f"t += {rng.choice(generics)[0]}::<u16, {{ {p} }}>(3, t).len() as u64;")
                else:
                    body.append(f"t += std::mem::size_of::<[u32; {p}]>() as u64;")
            elif pick == 11 and (sums := self.visible(krate, "sum") + self.visible(krate, "row")):
                p, x = rng.choice(sums)
                head, _, last = p.rpartition("::")
                p = (head + "::" if head else "") + last.upper()
                body.append(f"t ^= {p}{'[0] as u64' if x['kind'] == 'row' else ''};")
            elif pick == 8:
                body.append(f"let k = {rng.randrange(99)}u64; let f = move |x: u64| x ^ k ^ {rng.randrange(9)}; t = (0..5u64).map(f).sum::<u64>() + t;")
            else:
                body.append(f't += format!("{{}}-{rng.randrange(99)}", t % {rng.randrange(1, 99)}).len() as u64;')
        head = ["", "#[inline] ", "#[inline(never)] "][it["inline"]]
        parameters = "".join(f", b{i}: u64" for i in range(it["extra"]))
        return f"{head}pub fn {it['name']}(a: u64{parameters}) -> u64 {{ {' '.join(body)} t }}"


BREAKS = [("(", ""), ("{", ""), ("u64", "missing"), ("t % 97", "t % \"a\""), ("pub ", ""), ("let mut t", "let t"), ("+", "+ zz +")]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("compiler")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--edits", type=int, default=40)
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--names", action="store_true")
    parser.add_argument("--fresh")
    parser.add_argument("--folder")
    options = parser.parse_args()
    folder = os.path.abspath(options.folder or tempfile.mkdtemp())
    os.makedirs(folder, exist_ok=True)
    rng = random.Random(options.seed)
    model = Model(rng)
    environment = {"RATTLE_CACHE": os.path.join(folder, "cache"), **os.environ}

    def command(compiler, output, extra):
        listed, below = [], []
        for name in names:
            listed.append(",".join([f"{name}={library}/{name}/src/lib.rt", *below]))
            below.append(name)
        for name in ["low", "mid", "app"]:
            listed.append(",".join([f"{name}={folder}/{name}.rt", *below]))
            below.append(name)
        return [os.path.abspath(compiler), "build", "--unproved", "--target", "wasm32", "--threads", "4",
                *(["--wasm-names"] if options.names else []), *extra,
                "--library-crates", ",".join(names), "--crate-name", "app", "--output", output, *listed]

    def write(texts):
        """At most one file changes, so that a watching build can't start between two."""
        for name, text in texts.items():
            path = f"{folder}/{name}.rt"
            if not os.path.exists(path) or open(path, encoding="utf-8").read() != text:
                with open(path + ".new", "w", encoding="utf-8") as file:
                    file.write(text)
                os.replace(path + ".new", path)

    def read(path):
        if not os.path.exists(path):
            return None
        with open(path, "rb") as file:
            return file.read()

    write({name: model.render(name) for name in model.crates})
    again, fresh = f"{folder}/again.wasm", f"{folder}/fresh.wasm"
    log = open(f"{folder}/log", "w", encoding="utf-8")
    process = subprocess.Popen(command(options.compiler, again, ["--watch" if options.watch else "--incremental"]),
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=environment)
    wrong, failed, times = 0, 0, []

    def check(what):
        nonlocal wrong, failed
        started = time.time()
        if not select.select([process.stdout], [], [], 600)[0]:
            sys.exit(f"seed {options.seed}: no answer after {what}")
        answer = process.stdout.readline().decode().strip()
        times.append(time.time() - started)
        got = read(again)
        if os.path.exists(fresh):
            os.remove(fresh)
        done = subprocess.run(command(options.fresh or options.compiler, fresh, []), env=environment,
                              capture_output=True, text=True)
        failed += done.returncode != 0
        if (answer == "ok") != (done.returncode == 0) or got != read(fresh) or (answer == "ok") != (got is not None):
            wrong += 1
            print(f"seed {options.seed}: DIFFERENT after {what}: {answer}, fresh {done.returncode} {done.stderr[-300:]}")
            shutil.copytree(folder, f"{folder}-wrong-{options.seed}-{len(times)}", dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("cache"))

    check("the start")
    kept, step = [], 0
    while step < options.edits:
        step += 1
        earlier = copy.deepcopy(model.crates)
        texts = {name: read(f"{folder}/{name}.rt").decode() for name in model.crates}
        if rng.random() < 0.12:
            # Broken somewhere, which may also leave it valid. The next edits repair it.
            name, (old, new) = rng.choice(list(model.crates)), rng.choice(BREAKS)
            places = [i for i in range(len(texts[name])) if texts[name].startswith(old, i)]
            if not places:
                continue
            at = rng.choice(places)
            broken = texts[name][:at] + new + texts[name][at + len(old):]
            todo = [(f"breaking {name}: {old!r} at {at}", {name: broken}), ("repairing it", texts)]
        elif kept and rng.random() < 0.1:
            model.crates = copy.deepcopy(rng.choice(kept))
            todo = [("going back", {name: model.render(name) for name in model.crates})]
        else:
            what = model.edit()
            todo = [(what, {name: model.render(name) for name in model.crates})]
            if rng.random() < 0.2:
                kept.append(earlier)
        for what, new in todo:
            if options.watch:
                # One file at a time, each with its answer: those between may fail.
                for name, text in new.items():
                    if read(f"{folder}/{name}.rt").decode() != text:
                        time.sleep(0.02)
                        write({name: text})
                        check(f"{what} ({name})")
            else:
                write(new)
                process.stdin.write(b"\n")
                process.stdin.flush()
                check(what)
    process.stdin.close()
    if options.watch:
        process.terminate()
    process.wait()
    times = sorted(times[1:])
    print(f"seed {options.seed}: {len(times)} builds after the first, {failed} of all failed as they should, "
          f"{wrong} different, median {times[len(times) // 2] * 1000:.0f} ms")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
