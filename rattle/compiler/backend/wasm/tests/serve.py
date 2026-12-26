#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Drives `rattle build --serve` as a host would, and compares its modules with those of fresh builds.

    serve.py COMPILER [FOLDER]

It checks the answers, the errors' places, cancelling, that nothing outside the sources' folder is read, that a failed or
cancelled build leaves the last module, and two processes that share a cache folder."""

import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time

is_windows = os.name == "nt"
compiler = os.path.abspath(sys.argv[1])
here = os.path.dirname(os.path.abspath(__file__))
library = os.environ.get("RATTLE_LIBRARY") or os.path.normpath(os.path.join(here, "..", "..", "..", "..", "library"))
folder = os.path.realpath(sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp())
if is_windows:  # These go into sources too, where `\` would start an escape. Paths with `\` have checks of their own.
    folder, library = folder.replace("\\", "/"), library.replace("\\", "/")
names = "core os access heap global alloc std".split()
threads = os.environ.get("THREADS", "4")
listed, below = [], []
for name in names:
    listed.append(",".join([f"{name}={library}/{name}/src/lib.rt", *below]))
    below.append(name)
checks, wrong = 0, 0


def check(what, holds, more=""):
    global checks, wrong
    checks += 1
    if not holds:
        wrong += 1
        print(f"WRONG: {what} {more}", flush=True)


class Service:
    def __init__(self, cache="cache", more=()):
        self.id = 0
        self.process = subprocess.Popen(
            [compiler, "build", "--serve", "--unproved", "--target", "wasm32", "--cache", f"{folder}/{cache}",
             "--threads", threads, "--library-crates", ",".join(names), *listed, *more],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(f"{folder}/stderr", "a"), cwd=folder)
        self.lines = queue.Queue()
        threading.Thread(target=self.listen, daemon=True).start()
        self.hello = self.answer(900)

    def listen(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def send(self, request):
        text = request if isinstance(request, str) else json.dumps(request)
        self.process.stdin.write(text.encode() + b"\n")
        self.process.stdin.flush()

    def answer(self, limit=300):
        try:
            line = self.lines.get(timeout=limit)
        except queue.Empty:
            sys.exit("no answer")
        if line is None:
            sys.exit(f"the process ended: {self.process.wait()}")
        return json.loads(line)

    def request(self, where, **more):
        self.id += 1
        return {"id": self.id, "do": "build", "sources": f"{folder}/{where}", "output": f"{folder}/out.wasm",
                "level": "dev", "kind": "program", "main": "game",
                "crates": [{"name": "constants", "root": "constants/lib.rt", "uses": []},
                           {"name": "game", "root": "game/main.rt", "uses": ["constants"]}], **more}

    def build(self, where, **more):
        self.send(self.request(where, **more))
        return self.answer()

    def end(self):
        self.process.stdin.close()
        return self.process.wait(60)


def write(sources, files):
    for path, text in files.items():
        path = f"{folder}/{sources}/{path}"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)


def read(path):
    try:
        with open(path, "rb") as file:
            return file.read()
    except FileNotFoundError:
        return None


def fresh(sources, *options, output="fresh.wasm", root="game/main.rt"):
    """With the same paths as the service has: relative to the folder."""
    output = f"{folder}/{output}"
    done = subprocess.run(
        [compiler, "build", "--unproved", "--target", "wasm32", "--threads", threads, *options, "--library-crates",
         ",".join(names), "--crate-name", "game", "--output", output, *listed,
         ",".join(["constants=constants/lib.rt", *below]), ",".join([f"game={root}", *below, "constants"])],
        cwd=f"{folder}/{sources}", env={**os.environ, "RATTLE_CACHE": f"{folder}/cache"}, capture_output=True, text=True)
    return read(output) if done.returncode == 0 else done.stderr


CONSTANTS = "#![dialect(Rust)]\npub const SPEED: u64 = 7;\n"
MAIN = """#![dialect(Rust)]
mod ship;

fn main() {
    let v = [1u64, 2, 3];
    println!("{} {}", ship::fly(constants::SPEED), v[(constants::SPEED % 3) as usize]);
}
"""
SHIP = """pub fn fly(speed: u64) -> u64 {
    speed * 3
}
"""
GAME = {"constants/lib.rt": CONSTANTS, "game/main.rt": MAIN, "game/ship.rt": SHIP}
out = f"{folder}/out.wasm"

write("a", GAME)
service = Service()
check("the first line", service.hello.get("protocol") == 1 and service.hello.get("ready") is True, service.hello)

# ---- Builds, and another folder with the same files
answer = service.build("a")
check("a build", answer["result"] == "ok" and not answer["unchanged"], answer)
check("its hash and size", answer["sha256"] == hashlib.sha256(read(out)).hexdigest() and answer["bytes"] == len(read(out)))
check("its bytes", read(out) == fresh("a"))
write("b", GAME)
shutil.rmtree(f"{folder}/a")
answer = service.build("b")
check("the same files elsewhere", answer["result"] == "ok" and answer["unchanged"], answer)
write("c", {**GAME, "game/ship.rt": SHIP.replace("* 3", "* 4"), "constants/lib.rt": CONSTANTS.replace("7", "8")})
answer = service.build("c")
check("an edit", answer["result"] == "ok" and not answer["unchanged"] and read(out) == fresh("c"), answer)
write("c", {"game/ship.rt": SHIP + "\nmod wing;\npub fn wings() -> u64 { wing::COUNT }\n",
            "game/ship/wing.rt": "pub const COUNT: u64 = 2;\n"})
answer = service.build("c")
check("a new module", answer["result"] == "ok" and read(out) == fresh("c"), answer)
print("times of an edit:", answer.get("milliseconds"), flush=True)

# ---- Checks for a crate in Rattle's own dialect, which another list turns on and off in the same session
write("checks", {"constants/lib.rt": "pub const SPEED: u64 = 7;\npub fn at(all: &[u64], index: usize) -> u64 { all[index] }\n",
                 "game/main.rt": MAIN.replace("v[(constants::SPEED % 3) as usize]", "constants::at(&v, 2)"),
                 "game/ship.rt": SHIP})
modules = {}
for given, options in [([], []), (["constants"], ["--checks", "constants"]), (["all"], ["--checks", "all"]), ([], [])]:
    answer = service.build("checks", checks=given)
    modules[" ".join(given)] = read(out)
    check(f"checks {given}", answer["result"] == "ok" and read(out) == fresh("checks", *options), answer)
check("the checks are there", modules["all"] == modules["constants"] != modules[""])
answer = service.build("checks", checks=["nobody"])
check("checks for no crate of the build", answer["result"] == "failed" and "nobody" in answer["errors"][0]["text"], answer)
answer = service.build("checks", checks="all")
check("checks that are no list", answer["result"] == "refused", answer)
for given, options in [(["constants"], ["--callers", "constants"]), (["all"], ["--callers", "all"]), ([], [])]:
    answer = service.build("checks", checks=["all"], callers=given)
    modules["for " + " ".join(given)] = read(out)
    check(f"callers {given}", answer["result"] == "ok" and read(out) == fresh("checks", "--checks", "all", *options), answer)
check("the callers are there", modules["for all"] == modules["for constants"] != modules["for "] == modules["all"])
answer = service.build("checks", callers=["nobody"])
check("callers for no crate of the build", answer["result"] == "failed" and "nobody" in answer["errors"][0]["text"], answer)
answer = service.build("checks", callers=["core"])
check("callers for the library", answer["result"] == "failed" and "`core`" in answer["errors"][0]["text"], answer)
write("rust", {"constants/lib.rt": "#![dialect(Rust)]\npub fn at(all: &[u64], index: usize) -> u64 { all[index] }\n",
               "game/main.rt": MAIN.replace("v[(constants::SPEED % 3) as usize]", "constants::at(&v, 2)").replace("constants::SPEED", "7"),
               "game/ship.rt": SHIP})
for given, options in [(["all"], ["--callers", "all"]), (["all", "constants"], ["--callers", "all", "--callers", "constants"]),
                       (["all"], ["--callers", "all"]), (["constants"], ["--callers", "constants"]), ([], [])]:
    answer = service.build("rust", callers=given)
    modules["rust " + " ".join(given)] = read(out)
    check(f"callers {given} in the dialect of Rust", answer["result"] == "ok" and read(out) == fresh("rust", *options), answer)
check("only the name covers it", modules["rust "] == modules["rust all"] != modules["rust constants"] == modules["rust all constants"])
service.build("c")

# ---- Errors
last = read(out)
write("d", {**GAME, "game/main.rt": MAIN.replace("[1u64, 2, 3]", "[1u64, true, 3]"),
            "game/ship.rt": "pub fn fly(speed: u64) -> u64 {\n    /* é */ missing(speed)\n}\n"})
answer = service.build("d")
check("two errors", answer["result"] == "failed" and answer["error_count"] == 2, answer)
found = {(it["file"], it["line"], it["column"], it["end_line"], it["end_column"], it["code"]) for it in answer["errors"]}
check("their places", found == {("game/main.rt", 5, 20, 5, 24, "type"), ("game/ship.rt", 2, 14, 2, 21, "resolve")}, found)
check("the last module stays", read(out) == last)
write("d", {"constants/lib.rt": "pub const SPEED: u64 = ;\n"})
answer = service.build("d")
check("an error below", answer["result"] == "failed" and answer["errors"][0]["file"] == "constants/lib.rt", answer)
answer = service.build("c")
check("back to one that works", answer["result"] == "ok" and answer["unchanged"], answer)
write("d", {**GAME, "game/main.rt": MAIN.replace("println!", "std::thread::spawn(|| ()); println!")})
answer = service.build("d")
check("what can't be compiled", answer["result"] == "failed" and answer["errors"][0]["code"] == "build"
      and answer["errors"][0]["file"] == "game/main.rt" and answer["errors"][0]["line"] == 6, answer)
answer = service.build("nowhere")
check("no folder", answer["result"] == "failed", answer)
answer = service.build("c", output=f"{folder}/nowhere/out.wasm")
check("an output that can't be written", answer["result"] == "failed", answer)

# ---- Requests that it refuses, by name
for change, name in [({"colour": 1}, "colour"), ({"level": "o4"}, "o4"), ({"module": {"stack": 1}}, "module"), ({"kind": "library", "module": {"heap": 1}}, "heap"), ({"main": "x"}, "main"),
                     ({"crates": [{"name": "game", "root": "game/main.rt", "stack": 1}]}, "stack"),
                     ({"crates": [{"name": "ga me", "root": "game/main.rt"}]}, "ga me"),
                     ({"crates": [{"name": "game", "root": "game/main.rt,core"}]}, "comma"), ({"sources": 5}, "sources")]:
    answer = service.build("c", **change)
    check(f"refuses {change}", answer["result"] == "refused" and name in answer["text"] and answer["id"] == service.id, answer)
for line in ["{", "[]", '{"id":1}', "nonsense", '{"id":1e3,"do":"build"}', '{"id":999999,"do":"dance"}', "[" * 5000]:
    service.send(line)
    check(f"refuses {line[:30]}", service.answer()["result"] == "refused")
service.id = 1000000

# ---- Nothing outside the folder is read
write("outside", {"secret.rs": "pub const COUNT: u64 = 5;\n", "secret.rt": "pub const COUNT: u64 = 5;\n", "text": "secret words",
                  "lib/lib.rt": CONSTANTS})
SECRET = MAIN.replace("mod ship;", "mod ship;\nmod secret;")


def link_to(target, path, junction=False):
    if junction:
        subprocess.run(["cmd", "/c", "mklink", "/J", path.replace("/", "\\"), target.replace("/", "\\")], check=True, stdout=subprocess.DEVNULL)
    else:
        os.symlink(target, path)


def escapes(what, files, link=None, crates=None, junction=False):
    shutil.rmtree(f"{folder}/e", ignore_errors=True)
    write("e", {**GAME, **files})
    if link:
        os.makedirs(os.path.dirname(f"{folder}/e/{link[0]}"), exist_ok=True)
        if os.path.lexists(f"{folder}/e/{link[0]}"):
            os.remove(f"{folder}/e/{link[0]}")
        link_to(link[1], f"{folder}/e/{link[0]}", junction)
    before = read(out)
    answer = service.build("e", **({"crates": crates} if crates else {}))
    texts = [answer.get("text", "")] + [it["text"] for it in answer.get("errors", [])]
    check(f"no way out by {what}", answer["result"] in ("failed", "refused") and any(texts) and "secret words" not in str(answer)
          and read(out) == before, answer)
    print(f"   by {what}: {' | '.join(it for it in texts if it)[:150]}")


def own(root):
    return [{"name": "constants", "root": "constants/lib.rt", "uses": []}, {"name": "game", "root": root, "uses": ["constants"]}]


escapes("a root with ..", {}, crates=own("../outside/secret.rt"))
escapes("a root with .. inside", {}, crates=own("game/../../outside/secret.rt"))
escapes("an absolute root", {}, crates=own(f"{folder}/outside/secret.rt"))
if is_windows:
    for root in ("game/.. /.. /outside/secret.rt", "game/../secret.rt.", "game/main.rt::$DATA", "game/..../lib.rt"):
        escapes(f"a root {root}", {}, crates=own(root))
escapes("a root that is a link", {}, ("game/other.rt", f"{folder}/outside/secret.rt"), own("game/other.rt"))
escapes("a mod whose file is a link", {"game/main.rt": SECRET}, ("game/secret.rt", f"{folder}/outside/secret.rt"))
escapes("a relative link", {"game/main.rt": SECRET}, ("game/secret.rt", "../../outside/secret.rt"))
escapes("a mod in a folder that is a link", {"game/ship.rt": SHIP + "mod secret;\n"}, ("game/ship", f"{folder}/outside"))
if is_windows:
    escapes("a mod in a folder that is a junction", {"game/ship.rt": SHIP + "mod secret;\n"}, ("game/ship", f"{folder}/outside"), junction=True)
for written in ["../../outside/secret.rs", f"{folder}/outside/secret.rs", "../outside/secret.rs"]:
    text = MAIN.split("\n", 1)[1].replace("mod ship;", f'mod ship;\n#[path = "{written}"]\nmod secret;')
    escapes(f"#[path] {written[:12]}", {"game/main.rs": text}, crates=own("game/main.rs"))
escapes("#[path] to a link", {"game/main.rs": MAIN.split("\n", 1)[1].replace("mod ship;", 'mod ship;\n#[path = "x.rs"]\nmod secret;')},
        ("game/x.rs", f"{folder}/outside/secret.rs"), own("game/main.rs"))
for written in ["../../outside/text", f"{folder}/outside/text"]:
    escapes(f"include_str! {written[:12]}", {"game/ship.rt": SHIP + f'pub const T: &str = include_str!("{written}");\n'})
escapes("include_str! of a link", {"game/ship.rt": SHIP + 'pub const T: &str = include_str!("t");\n'}, ("game/t", f"{folder}/outside/text"))
shutil.rmtree(f"{folder}/e", ignore_errors=True)
if is_windows:
    # No file system there has pipes in a folder, but a device has its name in each.
    write("e", GAME)
    answer = service.build("e", crates=own("game/NUL.rt"))
    check("a device isn't read", answer["result"] == "failed" and answer["errors"], answer)
else:
    write("e", {**GAME, "game/main.rt": SECRET})
    os.mkfifo(f"{folder}/e/game/secret.rt")
    answer = service.build("e")
    check("a pipe isn't read", answer["result"] == "failed" and answer["errors"][0]["file"] == "game/secret.rt", answer)
shutil.rmtree(f"{folder}/e")
write("e", GAME)
os.makedirs(f"{folder}/links", exist_ok=True)
for junction in (False, True) if is_windows else (False,):
    link = "links/junction" if junction else "links/c"
    if not os.path.lexists(f"{folder}/{link}"):
        link_to(f"{folder}/c", f"{folder}/{link}", junction)
    answer = service.build(link)
    check(f"the folder itself may be a {'junction' if junction else 'link'}", answer["result"] == "ok", answer)

# ---- A root at the top of the folder, and one with parts that say nothing: its modules and included files are asked for as `./ship.rt`
NAMED = MAIN.replace("fn main() {", 'const TITLE: &str = include_str!("title");\nfn main() {\n    println!("{TITLE}");')
write("top", {"constants/lib.rt": CONSTANTS, "main.rt": NAMED, "ship.rt": SHIP + "mod wing;\n", "ship/wing.rt": "", "title": "top words",
              "game/main.rt": NAMED, "game/ship.rt": SHIP, "game/title": "other words"})
for root, words in (("main.rt", b"top words"), ("./main.rt", b"top words"), ("./game/main.rt", b"other words"), ("game/./main.rt", b"other words")):
    answer = service.build("top", crates=own(root))
    check(f"the root {root}", answer["result"] == "ok" and words in read(out) and read(out) == fresh("top", root=root), answer)
service.build("c")

# ---- Paths as Windows spells them, and a line that ends as there
if is_windows:
    native = folder.replace("/", "\\")
    for start in ("", "\\\\?\\"):
        answer = service.build("c", sources=f"{start}{native}\\c", output=f"{start}{native}\\native.wasm")
        check(f"paths that start with {start or 'a drive'}", answer["result"] == "ok" and read(f"{folder}/native.wasm") == fresh("c"), answer)
    listed_before, listed[:] = listed[:], [it.replace("/", "\\") for it in listed]
    other = Service(cache="native\\cache")
    listed[:] = listed_before
    answer = other.build("c", output=f"{folder}/native.wasm")
    check("a library and a cache folder with \\", answer["result"] == "ok" and read(f"{folder}/native.wasm") == fresh("c"), answer)
    check("the cache folder is used", len(os.listdir(f"{folder}/native/cache")) == 1)
    check("its end", other.end() == 0)
service.send(json.dumps(service.request("c")) + "\r")
check("a line that ends with CR LF", service.answer()["result"] == "ok")

# ---- Cancelling
first, second = service.request("c"), service.request("b")
service.send(first)
service.send(second)
answers = {it["id"]: it for it in (service.answer(), service.answer())}
check("a newer build cancels", answers[first["id"]]["result"] in ("cancelled", "ok") and answers[second["id"]]["result"] == "ok", answers)
check("and gives its own module", read(out) == fresh("b"))
requests = [service.request("c") for _ in range(20)] + [service.request("b", after=True)]
for request in requests:
    service.send(request)
answers = [service.answer() for _ in requests]
check("one answer each", sorted(it["id"] for it in answers) == [it["id"] for it in requests], answers)
check("many at once", sum(it["result"] == "cancelled" for it in answers) >= 1 and answers[-1]["result"] == "ok"
      and answers[-1]["id"] == requests[-1]["id"] and all(it["result"] in ("ok", "cancelled") for it in answers), answers)
check("the last module", read(out) == fresh("b"))
service.id += 1
service.send({"id": service.id, "do": "cancel", "build": 1})
check("a cancel of nothing", service.answer() == {"id": service.id, "result": "ok"})

# ---- -O3, and a dev build that doesn't wait for it
answer = service.build("b", level="o3", output=f"{folder}/o3.wasm")
check("-O3", answer["result"] == "ok" and answer["level"] == "o3" and read(f"{folder}/o3.wasm") == fresh("b", "-O3"), answer)
slow = answer["milliseconds"]["all"]
optimized = service.request("c", level="o3", output=f"{folder}/o3.wasm")
service.send(optimized)
time.sleep(0.05)
start = time.time()
answer = service.build("c")
check("-O3 is cancelled at once", answer == {"id": optimized["id"], "result": "cancelled"}, answer)
answer = service.answer()
check("a dev build during -O3", answer["result"] == "ok" and answer["level"] == "dev" and read(out) == fresh("c"), answer)
print(f"-O3 took {slow} ms; the dev build beside it {1000 * (time.time() - start):.0f} ms", flush=True)
answer = service.build("d", level="o3", output=f"{folder}/o3.wasm")
check("an error with -O3", answer["result"] == "failed" and answer["errors"], answer)
time.sleep(1)
check("no partial file is left", not [it for it in os.listdir(folder) if it.endswith(".partial")], os.listdir(folder))

# ---- A module whose host calls its exports
LIBRARY = """#![dialect(Rust)]
static mut_free: [u64; 4] = [3, 1, 4, 1];

#[unsafe(no_mangle)]
pub extern "C" fn step(frame: &mut [u64], control: u64) -> u64 {
    frame[0] = control * constants::SPEED + mut_free[(control % 4) as usize];
    frame.len() as u64
}

#[unsafe(no_mangle)]
pub extern "C" fn half(x: f32) -> f32 {
    x / 2.0
}
"""


def library_of(sources, *options):
    output = f"{folder}/fresh_library.wasm"
    done = subprocess.run(
        [compiler, "build", "--unproved", "--target", "wasm32", "--threads", threads, "--wasm-library", "--wasm-frame", "4096",
         "--wasm-canonical-nans", *options, "--library-crates", ",".join(names), "--crate-name", "game", "--output", output, *listed,
         ",".join(["constants=constants/lib.rt", *below]), ",".join(["game=game/lib.rt", *below, "constants"])],
        cwd=f"{folder}/{sources}", env={**os.environ, "RATTLE_CACHE": f"{folder}/cache"}, capture_output=True, text=True)
    return read(output) if done.returncode == 0 else done.stderr


library = {"kind": "library", "module": {"frame": 4096}, "output": f"{folder}/library.wasm",
           "crates": [{"name": "constants", "root": "constants/lib.rt"}, {"name": "game", "root": "game/lib.rt", "uses": ["constants"]}]}
write("l", {"constants/lib.rt": CONSTANTS, "game/lib.rt": LIBRARY})
answer = service.build("l", **library)
check("a library module", answer["result"] == "ok" and read(f"{folder}/library.wasm") == library_of("l"), answer)
# The first line names the fields that a request may have: this one has each of them, and no other.
full = {**library, "after": True, "checks": [], "callers": []}
fields = service.hello.get("fields", [])
check("the fields of the first line", sorted(fields) == sorted(service.request("l", **full)), service.hello)
answer = service.build("l", **full)
check("a request with each of them", answer["result"] == "ok" and answer["unchanged"], answer)
check("its exports", answer.get("exports") == [
    {"name": "half", "parameters": [{"type": "f32"}], "result": "f32"},
    {"name": "step", "parameters": [{"slice": {"element_bytes": 8, "mutable": True}}, {"type": "i64"}], "result": "i64"}], answer)
check("its frame and pages", answer.get("frame", {}).get("bytes") == 4096 and answer.get("pages", 0) > 0, answer)
write("l", {"constants/lib.rt": CONSTANTS.replace("7", "70"), "game/lib.rt": LIBRARY.replace("[3, 1, 4, 1]", "[3, 1, 4, 100]")})
answer = service.build("l", **library)
check("an edit of it", answer["result"] == "ok" and not answer["unchanged"] and read(f"{folder}/library.wasm") == library_of("l"), answer)
print("times of an edit of a library:", answer.get("milliseconds"), flush=True)
answer = service.build("l", **{**library, "module": {"frame": 8192, "stack": 131072, "canonical_nans": False}})
check("other options", answer["result"] == "ok" and answer["frame"]["bytes"] == 8192, answer)
answer = service.build("l", **{**library, "level": "o3"})
check("a library with -O3", answer["result"] == "ok" and answer.get("exports") and read(f"{folder}/library.wasm") == library_of("l", "-O3"), answer)
answer = service.build("l", **{**library, "module": {"stack": 5}})
check("a stack that can't be", answer["result"] == "failed" and "multiple of 16" in answer["errors"][0]["text"], answer)
PRINTING = LIBRARY.replace("frame.len() as u64", 'println!("x");\n    frame.len() as u64')


def LIBRARY_LINE(number):
    return ([""] + PRINTING.split("\n"))[number]


write("l", {"game/lib.rt": PRINTING})
answer = service.build("l", **library)
it = answer.get("errors", [{}])[0]
check("a system call in a library", answer["result"] == "failed" and it.get("code") == "build" and it.get("file") == "game/lib.rt"
      and LIBRARY_LINE(it.get("line", 0)).startswith("    println!("), answer)
print("   ", it, flush=True)
for options, level in ([], "dev"), (["-O3"], "o3"):
    done = subprocess.run(
        [compiler, "build", "--unproved", "--target", "wasm32", "--threads", threads, "--wasm-library", "--diagnostic-format", "json", *options,
         "--library-crates", ",".join(names), "--crate-name", "game", "--output", f"{folder}/none.wasm", *listed,
         ",".join(["constants=constants/lib.rt", *below]), ",".join(["game=game/lib.rt", *below, "constants"])],
        cwd=f"{folder}/l", env={**os.environ, "RATTLE_CACHE": f"{folder}/cache"}, capture_output=True, text=True)
    report = json.loads(done.stdout)
    place = (report["diagnostics"][0].get("location") or {})
    check(f"the place in a single build's report, {level}", done.returncode != 0 and report["error_count"] == 1
          and report["diagnostics"][0]["kind"] == "build" and place.get("file") == "game/lib.rt"
          and PRINTING.encode()[place["start_byte"]:place["end_byte"]].startswith(b"println!"), report)
# A module has no threads, so this stays refused when the compiler learns more operations.
write("l", {"game/ship.rt": """#![dialect(Rust)]
use std::thread::Builder; pub struct Ship { pub x: f64 }
impl Ship {
    pub fn place(&self) -> f64 {
        let near = |by: f64| {
            Builder::new()
                .spawn(move || by)
                .is_ok()
        };
        if near(self.x) { 1.0 } else { 0.0 }
    }
}
pub trait Shown { fn show(&self) -> u64; }
impl Shown for Ship { fn show(&self) -> u64 { Builder::new().spawn(|| 1u8).is_ok() as u64 } }
""", "game/lib.rt": LIBRARY.replace("static mut_free", "mod ship;\nuse ship::Shown;\nstatic mut_free").replace(
    "frame.len() as u64", "let s = ship::Ship { x: 1.5 };\n    let b: &dyn Shown = &s;\n    frame.len() as u64 + s.place() as u64 + b.show()")})
for level in ("dev", "o3"):
    answer = service.build("l", **{**library, "level": level})
    places = {(it.get("file"), it.get("line"), it.get("column")) for it in answer.get("errors", [])}
    check(f"the places of threads, {level}", answer["result"] == "failed" and ("game/ship.rt", 7, 18) in places
          and ("game/ship.rt", 14, 62) in places, answer)
write("l", {"constants/lib.rt": CONSTANTS, "game/lib.rt": LIBRARY.replace("frame.len() as u64", 'println!("x"); frame.len() as u64')})
answer = service.build("b")
check("a program after it", answer["result"] == "ok" and "exports" not in answer and read(out) == fresh("b"), answer)
time.sleep(0.5)
check("no file of its own is left", not [it for it in os.listdir(folder) if "partial" in it], os.listdir(folder))

# ---- Its end
service.send(service.request("b"))
check("ends with its input", service.end() == 0)
host = subprocess.Popen([sys.executable, "-c", "import subprocess,sys,time\np=subprocess.Popen(sys.argv[1:],stdin=subprocess.PIPE,"
                         "stdout=subprocess.PIPE)\nprint(p.pid,flush=True)\np.stdout.readline()\nprint('up',flush=True)\ntime.sleep(600)",
                         compiler, "build", "--serve", "--unproved", "--target", "wasm32", "--cache", f"{folder}/cache",
                         "--library-crates", ",".join(names), *listed], stdout=subprocess.PIPE, text=True)
child = int(host.stdout.readline())
host.stdout.readline()
host.kill()
host.wait()


def is_running(process):
    if is_windows:  # `os.kill` would end it.
        return f'"{process}"' in subprocess.run(["tasklist", "/FO", "CSV", "/NH", "/FI", f"PID eq {process}"], capture_output=True, text=True).stdout
    try:
        os.kill(process, 0)
        return True
    except ProcessLookupError:
        return False


for _ in range(100):
    time.sleep(0.05)
    if not is_running(child):
        break
else:
    check("ends when its host is killed", False)

# ---- Two at once on a new cache folder
starting = [subprocess.Popen([compiler, "build", "--serve", "--unproved", "--target", "wasm32", "--cache", f"{folder}/shared", "--threads",
                              threads, "--library-crates", ",".join(names), *listed], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL) for _ in range(2)]
results = []
for number, process in enumerate(starting):
    process.stdin.write(json.dumps({**service.request("b"), "output": f"{folder}/two{number}.wasm"}).encode() + b"\n")
    process.stdin.flush()
for process in starting:
    process.stdout.readline()
    results.append(json.loads(process.stdout.readline()))
    process.stdin.close()
    process.wait(60)
check("two processes, one cache folder", all(it["result"] == "ok" for it in results) and results[0]["sha256"] == results[1]["sha256"]
      and read(f"{folder}/two0.wasm") == fresh("b"), results)
entries = os.listdir(f"{folder}/shared")
check("one entry in it", len(entries) == 1, entries)

# ---- The library as files that are made already, for a program and for a library module
USING = LIBRARY.replace("frame.len() as u64", "let all: Vec<u64> = (0..control).collect(); frame.len() as u64 + all.iter().sum::<u64>()")
write("made", {**GAME, "constants/lib.rt": CONSTANTS, "game/lib.rt": USING})
quiet = {"constants/lib.rt": CONSTANTS, "game/lib.rt": LIBRARY, "game/main.rt": "#![dialect(Rust)]\nfn main() {}\n"}
write("quiet", quiet)
kinds = {"program": {}, "library": library}
from_sources, made_files, given = {}, {}, list(listed)
for kind, options in kinds.items():
    service = Service(cache=f"made_{kind}")
    for sources in ("made", "quiet"):
        answer = service.build(sources, **options)
        from_sources[kind, sources] = answer["result"] == "ok" and read(answer["output"])
    service.end()
    [entry] = os.listdir(f"{folder}/made_{kind}")
    made_files[kind] = f"{folder}/made_{kind}/{entry}"


def take(files):
    """Gives these as the library, in place of its sources. `files` has each crate's folder."""
    listed[:] = [",".join([f"{name}={files[name]}/{name}.rti", *names[:index]]) for index, name in enumerate(names)]


for made in kinds:
    take({name: made_files[made] for name in names})
    for kind, options in kinds.items():
        service = Service(cache="unused")
        for sources in ("made", "quiet"):
            for level in ("dev", "o3"):
                answer = service.build(sources, **{**options, "level": level})
                what = f"the library's files for a {made} in a {kind}, {sources}, {level}"
                if made != kind:
                    text = answer["errors"][0]["text"] if answer["result"] == "failed" else ""
                    check(what, "was compiled for a WebAssembly" in text and "but this step needs a file for" in text, answer)
                elif level == "dev":
                    check(what, answer["result"] == "ok" and read(answer["output"]) == from_sources[kind, sources], answer)
                else:
                    check(what, answer["result"] == "ok", answer)
        service.end()
check("nothing is compiled into the cache", not os.path.exists(f"{folder}/unused") or not os.listdir(f"{folder}/unused"))
# The files of one crate are of the other kind, all of them or only the interfaces.
mixed = f"{folder}/mixed"
os.makedirs(mixed, exist_ok=True)
for what, endings in (("files", ("rti", "rtc", "rtb")), ("interfaces", ("rti", "rtc"))):
    for ending in ("rti", "rtc", "rtb"):
        shutil.copy(f"{made_files['program' if ending in endings else 'library']}/heap.{ending}", f"{mixed}/heap.{ending}")
    take({name: mixed if name == "heap" else made_files["library"] for name in names})
    service = Service(cache="unused")
    answer = service.build("quiet", **library)
    check(f"one crate's {what} are of the other kind", answer["result"] == "failed", answer)
    print("   ", answer.get("errors"), flush=True)
    service.end()
listed[:] = given

print(f"{checks} checks, {wrong} wrong")
sys.exit(1 if wrong else 0)
