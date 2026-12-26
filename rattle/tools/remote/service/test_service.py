#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""test_service.py: the service's parts as separate processes, with a stand-in for the compiler, and what may go wrong.

The stand-in reads the crate's root file: `sleep N` takes N seconds, `false` is refused, `crash` ends it with a signal,
`hog` takes 400 MB of memory.
Set PROOF_TOOLCHAIN to a toolchain's JSON to also run the last test, with that real compiler.
"""
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True

from common import Client, Refused, Server, canonical, check_spec, job_key, pass_word, settings, sha256, signed
from local import Local
from prove import prove, same_compiler
from small import job
from sources import pinned
import store
from toolchain import Toolchain

COMPILER = """#!/bin/sh
step=$1; for root; do :; done
while [ $# -gt 0 ]; do [ "$1" = --output ] && out=$2; shift; done
echo "$step $root" >> "$(dirname "$0")/ran"
if [ $step = typing ]; then cp "$root" "$out"; exit; fi
grep -q crash "$root" && kill -9 $$
grep -q hog "$root" && python3 -c 'import time; x = b"x" * (400 << 20); time.sleep(100)'
s=$(sed -n 's/.*sleep \\([0-9.]*\\).*/\\1/p' "$root"); [ -z "$s" ] || sleep "$s"
grep -q false "$root" && { echo "error: goal ret"; exit 1; }
echo done > "$out"
"""


def crate(text, name="tiny"):
    data = text.encode()
    one = {"name": name, "kind": "library", "const_eval": False, "deps": [], "files": {"src/lib.rt": sha256(data)}}
    return {"crate": name, "tests": False, "crates": [one]}, {sha256(data): data}


def many(texts):
    specs, content = [], {}
    for text in texts:
        spec, files = crate(text)
        specs.append(spec)
        content |= files
    return specs, content


class Later(threading.Thread):
    """Runs something meanwhile, and gives its result."""

    def __init__(self, call, *args):
        super().__init__(daemon=True)
        self.call, self.args, self.value, self.error = call, args, None, None
        self.start()

    def run(self):
        try:
            self.value = self.call(*self.args)
        except BaseException as error:
            self.error = error

    def get(self, timeout=400):
        self.join(timeout)
        if self.is_alive():
            raise AssertionError("it didn't end")
        if self.error:
            raise self.error
        return self.value


class FakeBucket(BaseHTTPRequestHandler):
    """A small stand-in for a bucket. It works out each signature by itself, from the request that arrived."""

    protocol_version = "HTTP/1.1"
    kept, refused = {}, []

    def serve(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        given = dict(part.split("=", 1) for part in self.headers["Authorization"].split(" ", 1)[1].split(","))
        names, scope = given["SignedHeaders"].split(";"), given["Credential"].split("/", 1)[1]
        lines = "".join(f"{name}:{self.headers[name]}\n" for name in names)
        asked = "\n".join([self.command, self.path, "", lines, ";".join(names), self.headers["x-amz-content-sha256"]])
        text = "\n".join(["AWS4-HMAC-SHA256", self.headers["x-amz-date"], scope, hashlib.sha256(asked.encode()).hexdigest()])
        key = b"AWS4the secret"
        for part in [*scope.split("/"), text]:
            key = hmac.new(key, part.encode(), hashlib.sha256).digest()
        code, answer = 200, b""
        if key.hex() != given["Signature"] or hashlib.sha256(body).hexdigest() != self.headers["x-amz-content-sha256"]:
            self.refused.append(self.path)
            code = 403
        elif self.command == "PUT":
            self.kept[self.path] = body
        elif self.command == "DELETE":
            code = 204
            self.kept.pop(self.path, None)
        elif self.path in self.kept:
            answer = self.kept[self.path]
        else:
            code = 404
        self.send_response(code)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(answer)

    do_GET = do_PUT = do_HEAD = do_DELETE = serve

    def log_message(self, *_):
        pass


class Service(unittest.TestCase):
    def up(self, workers=1, fronts=1, **more):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.at = Path(folder.name)
        for name in ("checked", "logic", "std"):
            (self.at / name).mkdir()
        for name in ("hashes", "checked/a", "logic/a", *(f"std/core.contracts{it}" for it in ("", ".below", ".layouts", ".records")), "std/core.rti", "std/core.rtc"):
            (self.at / name).write_text(name)
        (self.at / "rattle").write_text(COMPILER)
        (self.at / "rattle").chmod(0o755)
        files = self.at / "toolchain.json"
        files.write_text(json.dumps({"rattle": "rattle", "hashes": "hashes", "checked": "checked", "logic": [["a", "logic"]], "std": "std", "all": ["core"], "read": ["core"]}))
        self.local = Local(self.at / "service", files, fronts, **{"lease": 4.0, "limit": 120.0, "sandbox": "none", "trial": False} | more)
        self.addCleanup(self.local.down)
        self.local.up()
        for at in range(workers):
            self.local.start(f"w{at}")
        self.toolchain = self.local.settings["toolchain"]
        self.me, self.other = (Client(self.local.address, self.local.keys["people"][who], 120.0) for who in ("me", "other"))

    def ran(self, text=None):
        ran = self.at / "ran"
        return [it for it in ran.read_text().splitlines() if it.startswith(text or "theorem")] if ran.exists() else []

    def until(self, true, seconds=200):
        end = time.monotonic() + seconds
        while not true():
            self.assertLess(time.monotonic(), end, "it didn't happen")
            time.sleep(0.02)

    def one(self, text, client=None, **more):
        spec, content = crate(text)
        return prove(client or self.me, [spec], content, **more)[0]

    def only(self, spec, content):
        return prove(self.me, [spec], content)[0]

    def result_file(self, text):
        return store.Folder(self.at / "service/store").path(f"result/{job_key(self.toolchain, crate(text)[0])}")

    def test_passes_refuses_and_remembers(self):
        self.up()
        self.assertEqual(self.one("good")["state"], "passed")
        again = self.one("good")
        self.assertTrue(again["stored"])
        self.assertEqual(len(self.ran()), 1)
        self.assertFalse(self.one("good", again=True).get("stored"))
        self.assertEqual(len(self.ran()), 2)
        bad = self.one("false")
        self.assertEqual((bad["state"], bad["entries"]), ("failed", []))
        self.assertIn("goal ret", bad["bad"])

    def test_workers_join_and_leave(self):
        self.up(workers=2)
        specs, content = many([f"sleep 0.2 // {at}" for at in range(60)])
        run = Later(prove, self.me, specs, content)
        self.until(lambda: len(self.ran()) > 8)
        self.local.start("w2")
        self.local.start("w3")
        self.local.kill("w0", signal.SIGTERM)
        ends = run.get()
        self.assertEqual({end["state"] for end in ends}, {"passed"})
        self.assertTrue({"w1", "w2", "w3"} <= {end["entries"][0]["record"]["worker"] for end in ends})

    def test_leaving_gives_the_job_back_at_once(self):
        self.up(lease=3000.0)
        run = Later(self.one, "sleep 3")
        self.until(self.ran)
        self.local.kill("w0", signal.SIGTERM)
        self.local.start("w1")
        self.assertEqual(run.get()["entries"][0]["record"]["worker"], "w1")

    def test_worker_killed_in_a_job(self):
        self.up()
        run = Later(self.one, "sleep 1.5")
        self.until(self.ran)
        self.local.kill("w0")
        self.local.start("w1")
        end = run.get()
        self.assertEqual((end["state"], end["entries"][0]["record"]["worker"]), ("passed", "w1"))
        self.assertEqual(len(self.ran()), 2)

    def test_stopped_worker_that_comes_back_late(self):
        self.up()
        run = Later(self.one, "sleep 1")
        self.until(self.ran)
        self.local.parts["w0"].send_signal(signal.SIGSTOP)
        self.local.start("w1")
        self.assertEqual(run.get()["entries"][0]["record"]["worker"], "w1")
        self.local.parts["w0"].send_signal(signal.SIGCONT)
        self.assertEqual(self.one("good")["state"], "passed")

    def test_forged_and_damaged_results(self):
        self.up()
        good = self.one("good")["entries"][0]
        key = job_key(self.toolchain, crate("false")[0])
        record = good["record"] | {"key": key}
        path = self.result_file("false")
        path.parent.mkdir(parents=True, exist_ok=True)
        forged = {
            "another job's": good,
            "another job's, with this key": {"record": record, "mac": good["mac"]},
            "signed with a wrong secret": signed("guess", record),
            "signed with what a worker logs in with": signed(pass_word(self.local.keys["workers"]["w0"]), record),
            "of an unknown worker": signed("", record | {"worker": "nobody"}),
            "of another toolchain": signed(self.local.keys["workers"]["w0"], record | {"toolchain": "0" * 64}),
            "signed, but not passed": signed(self.local.keys["workers"]["w0"], record | {"outcome": "failed"}),
            "twice nothing": [], "a number": 1, "nothing": None, "no record": {"mac": ""},
        }  # fmt: skip
        for what, entry in forged.items():
            with self.subTest(what):
                path.write_bytes(canonical(entry if what == "a number" else [entry]))
                self.assertEqual(self.one("false")["state"], "failed")
        with self.subTest("cut short"):
            path = self.result_file("good")
            whole = path.read_bytes()
            path.write_bytes(whole[:-9])
            self.assertEqual(self.one("good")["state"], "passed")
            # The queue has the signed result still, and that repairs the store.
            self.assertEqual(path.read_bytes(), whole)
        with self.subTest("cut short, and the queue knows nothing"):
            ran = len(self.ran())
            path.write_bytes(whole[:-9])
            base = sqlite3.connect(self.at / "service/board.sqlite", timeout=10, isolation_level=None)
            base.execute("delete from jobs")
            base.close()
            self.assertEqual(self.one("good")["state"], "passed")
            self.assertEqual(len(self.ran()), ran + 1)

    def test_queue_that_lies(self):
        self.up(workers=0)
        spec, content = crate("false")
        key = job_key(self.toolchain, spec)
        run = Later(self.only, spec, content)
        self.until(lambda: self.me.ask("/state", {})["jobs"].get("waiting") == 1)
        base = sqlite3.connect(self.at / "service/board.sqlite", timeout=10)
        entry = signed("guess", {"key": key, "toolchain": self.toolchain, "outcome": "passed", "worker": "w0"})
        base.execute("update jobs set state = 'passed', entries = ?", (json.dumps([entry]),))
        base.commit()
        base.close()
        self.assertEqual(run.get()["state"], "error")

    def test_who_may_say_passed(self):
        self.up(workers=0)
        spec, content = crate("false")
        run = Later(self.only, spec, content)
        w0 = Client(self.local.address, pass_word(self.local.keys["workers"]["w0"]), 60.0)
        with self.assertRaisesRegex(Refused, "only results of the toolchain"):
            w0.ask("/take", {"toolchain": "0" * 64})
        job = {}
        while not job:
            job = w0.ask("/take", {"toolchain": self.toolchain, "wait": 5.0})
        record = {"key": job["key"], "toolchain": self.toolchain, "outcome": "passed", "worker": "w0"}
        entries = [None, signed("guess", record), signed(self.local.keys["workers"]["w1"], record | {"worker": "w1"})]
        for entry in entries:
            with self.assertRaisesRegex(Refused, "signature"):
                w0.ask("/finish", {"key": job["key"], "lease": job["lease"], "state": "passed", "entry": entry})
        for path, client in (("/take", self.me), ("/finish", self.me), ("/prove", w0), ("/keep", Client(self.local.address, "")), ("/ends", Client(self.local.address, "guess"))):
            with self.assertRaises(Refused) as refused:
                client.ask(path, {})
            self.assertEqual(refused.exception.code, 401)
        self.assertFalse(self.result_file("false").exists())
        self.assertFalse(w0.ask("/finish", {"key": job["key"], "lease": "guess", "state": "failed"})["mine"])
        self.assertTrue(w0.ask("/finish", {"key": job["key"], "lease": job["lease"], "state": "failed", "bad": "no"})["mine"])
        self.assertEqual(run.get()["state"], "failed")

    def test_two_workers_have_to_agree(self):
        self.up(confirm=2)
        run = Later(self.one, "good")
        self.until(lambda: self.me.ask("/state", {})["workers"].get("w0", {}).get("done") == 1)
        time.sleep(1)
        self.assertEqual(self.me.ask("/state", {})["jobs"], {"waiting": 1})
        self.assertFalse(self.result_file("good").exists())
        self.local.start("w1")
        self.assertEqual({it["record"]["worker"] for it in run.get()["entries"]}, {"w0", "w1"})
        entries = json.loads(self.result_file("good").read_text())
        self.assertTrue(self.one("good")["stored"])
        # One worker's word isn't enough, not even twice.
        self.result_file("good").write_bytes(canonical([entries[0], entries[0]]))
        self.assertEqual(self.one("good")["state"], "passed")
        self.assertEqual({it["record"]["worker"] for it in json.loads(self.result_file("good").read_text())}, {"w0", "w1"})

    def test_known_worker_that_lies(self):
        self.up(workers=0, confirm=2)
        run = Later(self.one, "false")
        liar = Client(self.local.address, pass_word(self.local.keys["workers"]["w0"]), 60.0)
        job = {}
        while not job:
            job = liar.ask("/take", {"toolchain": self.toolchain, "wait": 5.0})
        record = {"key": job["key"], "toolchain": self.toolchain, "outcome": "passed", "worker": "w0", "crate": "tiny", "seconds": 0.0}
        lie = signed(self.local.keys["workers"]["w0"], record)
        self.assertTrue(liar.ask("/finish", {"key": job["key"], "lease": job["lease"], "state": "passed", "entry": lie})["mine"])
        # It doesn't get the same job again.
        self.assertEqual(liar.ask("/take", {"toolchain": self.toolchain}), {})
        self.assertFalse(self.result_file("false").exists())
        self.local.start("w1")
        end = run.get()
        self.assertEqual(end["state"], "failed")
        self.assertIn("DON'T AGREE: w0 proved it, and w1 refused", end["bad"])
        self.assertFalse(self.result_file("false").exists())

    def test_sandbox(self):
        self.up(workers=0)
        from sandbox import Sandbox
        from toolchain import Toolchain

        tools = Toolchain(self.at / "toolchain.json")
        keys = self.at / "service/keys.json"
        # Bubblewrap needs more than some machines allow. test_image.py tries both.
        box = Sandbox("landlock" if sys.platform == "linux" else None, tools)
        box.check(keys, self.folder("job"))
        for name in ("tried", "keys.json.tried"):
            self.assertFalse((self.at / "service" / name).exists())
        with self.assertRaisesRegex(SystemExit, "read the keys"):
            box.check(keys, self.at / "service")
        box.words = lambda command, writes: command
        with self.assertRaisesRegex(SystemExit, "read the keys"):
            box.check(keys, self.folder("job"))

    def folder(self, name):
        (self.at / name).mkdir(exist_ok=True)
        return self.at / name

    def test_worker_with_a_broken_compiler(self):
        self.up(workers=0, trial=True)
        # The stand-in proves everything that isn't called false, and so also the crate that has to be refused.
        self.assertNotEqual(self.local.start("w0").wait(200), 0)
        self.assertIn("ended with passed and not failed", (self.at / "service/w0.log").read_text())

    def test_worker_with_another_compiler(self):
        self.up(workers=0)
        with (self.at / "rattle").open("a") as file:
            file.write("exit 0\n")
        self.assertNotEqual(self.local.start("w0").wait(200), 0)
        self.assertIn("the settings pin", (self.at / "service/w0.log").read_text())

    def test_worker_that_is_no_longer_known(self):
        self.up()
        self.one("good")
        keys = self.local.keys | {"workers": {"w1": self.local.keys["workers"]["w1"]}}
        self.local.write("keys.json", keys)
        for name in ("w0", "front0"):
            self.local.kill(name)
        self.local.start("front0")
        self.local.start("w1")
        end = self.one("good")
        self.assertEqual((end.get("stored"), end["entries"][0]["record"]["worker"]), (None, "w1"))

    def test_job_without_an_end(self):
        self.up(limit=12.0)
        end = self.one("sleep 500")
        self.assertEqual(end["state"], "late")
        self.assertEqual(self.one("good")["state"], "passed")
        self.assertEqual(len(self.ran()), 2)
        self.assertEqual(subprocess.run(["pgrep", "-f", f"{self.at}/rattle"], capture_output=True).stdout, b"")

    def test_job_that_takes_too_much_memory(self):
        self.up(memory_mb=200)
        end = self.one("hog")
        self.assertEqual(end["state"], "large")
        self.assertIn("more than the 200 MB", end["bad"])
        self.assertEqual(self.one("good")["state"], "passed")
        self.assertEqual(len(self.ran()), 2)

    def test_another_compiler_shares_no_result(self):
        self.up()
        spec, content = crate("good")
        mine = self.me.ask("/state", {})["compiler"]
        self.assertEqual(self.one("good")["state"], "passed")
        for compiler in ("0" * 64, None):
            with self.assertRaisesRegex(Refused, "proves with the compiler"):
                self.me.ask("/prove", {"specs": [spec], "again": False, "compiler": compiler})
        with self.assertRaisesRegex(Refused, "proves with the compiler"):
            prove(self.me, [spec], content, compiler="0" * 64)
        # Another compiler with the same store and the same keys: it has to prove anew, and the first one's result stays.
        self.local.down()
        with (self.at / "rattle").open("a") as file:
            file.write("\n# another one\n")
        tools = Toolchain(self.at / "toolchain.json")
        first = json.loads((self.at / "service/settings.json").read_text())
        self.local.write("settings.json", first | {"toolchain": tools.digest(), "compiler": tools.compiler()})
        self.assertNotEqual(tools.digest(), first["toolchain"])
        self.local.up().start("w0")
        self.assertNotEqual(self.me.ask("/state", {})["compiler"], mine)
        self.assertIsNone(self.one("good").get("stored"))
        self.assertEqual(len(self.ran()), 2)
        self.assertTrue(self.one("good")["stored"])
        self.assertTrue(self.result_file("good").exists(), "the first compiler's result")

    def test_pinned_compiler(self):
        has = {"commit": "abcdef012" + "3" * 31, "sha256": "4" * 64}
        cases = (
            ("get https://x.org/releases/download/toolchain-abcdef012/a\ncompiler_sha=" + "4" * 64 + "\n", ["abcdef012", "4" * 64], True),
            ("get https://x.org/releases/download/toolchain-abcdef012/a\ncompiler_sha=" + "5" * 64 + "\n", ["abcdef012", "5" * 64], False),
            ("get https://x.org/releases/download/toolchain-abcdef013/a\n", ["abcdef013"], False),
            ("compiler_sha=" + "4" * 64 + "\n", ["4" * 64], True),
        )
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(pinned(folder), [])
            tools = Path(folder) / "tools"
            tools.mkdir()
            for text, wanted, fits in cases:
                (tools / "get.sh").write_text(text)
                self.assertEqual(pinned(folder), wanted)
                if fits:
                    self.assertEqual(same_compiler(wanted, has), "4" * 64)
                else:
                    with self.assertRaisesRegex(SystemExit, "NOTHING WAS PROVED"):
                        same_compiler(wanted, has)
            (tools / "get.sh").write_text(cases[0][0])
            (Path(folder) / "other.sh").write_text("https://x.org/releases/download/toolchain-999999999/a")
            with self.assertRaisesRegex(SystemExit, "several compilers"):
                pinned(folder)
        with self.assertRaisesRegex(SystemExit, "doesn't say which compiler"):
            same_compiler(["abcdef012"], None)

    def test_releases_are_pinned(self):
        for name, it in json.loads((Path(__file__).resolve().parent / "toolchains.json").read_text()).items():
            self.assertRegex(it["commit"], f"^{name}[0-9a-f]{{31}}$")
            self.assertTrue(it["files"])
            for sum in it["files"].values():
                self.assertRegex(sum, "^[0-9a-f]{64}$")

    def test_service_that_takes_no_jobs(self):
        self.up(workers=0, closed="no sandbox", about={"note": "a trial"})
        with self.assertRaisesRegex(Refused, "takes no jobs: no sandbox"):
            self.one("good")
        state = self.me.ask("/state", {})
        self.assertEqual((state["about"], state["closed"]), ({"note": "a trial"}, "no sandbox"))

    def test_compiler_that_crashes(self):
        self.up()
        end = self.one("crash")
        self.assertEqual(end["state"], "error")
        self.assertEqual(len(self.ran()), 3)

    def test_front_and_queue_restarted(self):
        self.up(workers=2)
        specs, content = many([f"sleep 0.2 // {at}" for at in range(40)])
        run = Later(prove, self.me, specs, content)
        for name in ("front0", "board", "front0", "board"):
            before = len(self.ran())
            self.until(lambda: len(self.ran()) > before + 2)
            self.local.kill(name)
            time.sleep(0.5)
            self.local.start(name)
        self.assertEqual({end["state"] for end in run.get()}, {"passed"})

    def test_queue_that_lost_everything(self):
        self.up(workers=0)
        run = Later(self.one, "good")
        self.until(lambda: self.me.ask("/state", {})["jobs"].get("waiting") == 1)
        self.local.kill("board")
        for file in (self.at / "service").glob("board.sqlite*"):
            file.unlink()
        self.local.start("board")
        self.local.start("w0")
        self.assertEqual(run.get()["state"], "passed")

    def test_two_people_at_once(self):
        self.up(workers=2)
        runs = [Later(self.one, "sleep 1", who) for who in (self.me, self.other, self.me, self.other)]
        ends = [run.get() for run in runs]
        self.assertEqual({end["state"] for end in ends}, {"passed"})
        self.assertEqual(len(self.ran()), 1)

    def test_command(self):
        self.up()
        tree = self.at / "tree"
        for name, text, deps in (("low", "low", ""), ("top", "top", '"//low", "//library/std"'), ("bad", "false", '":low_too"')):
            (tree / name / "src").mkdir(parents=True)
            (tree / name / "src/lib.rt").write_text(text)
            (tree / name / "BUILD.bazel").write_text(f'rattle_library(\n    name = "{name}",\n    deps = [{deps}],\n)\n')
        with (tree / "bad/BUILD.bazel").open("a") as file:
            file.write('\nrattle_library(\n    name = "low_too",\n    deps = [],\n)\n')

        def run(*words):
            env = os.environ | {"PROOF_KEY": self.local.keys["people"]["me"], "PROOF_SERVICE": self.local.address}
            done = subprocess.run([sys.executable, "-B", HERE / "prove.py", "--root", tree, *words], env=env, capture_output=True, text=True)
            return done.returncode, done.stdout + done.stderr

        for pin, says in (("", "doesn't pin a compiler"), (f"compiler_sha={'0' * 64}\n", "NOTHING WAS PROVED")):
            (tree / "tools.sh").write_text(pin)
            code, text = run("//top")
            self.assertEqual((code, says in text, self.ran()), (1, True, []), text)
        own = self.local.settings["compiler"]["sha256"]
        code, text = run("--compiler", own, "//low")
        self.assertEqual((code, "1 of 1" in text), (0, True), text)
        (tree / "tools.sh").write_text(f"compiler_sha={own}\n")
        code, text = run("//top")
        self.assertEqual((code, "PASSED low" in text, "PASSED top" in text, "2 of 2" in text), (0, True, True, True), text)
        code, text = run("//top", "//bad")
        self.assertEqual((code, "FAILED bad" in text, "2 of 4 crates proved" in text), (1, True, True), text)
        with (tree / "top/BUILD.bazel").open("a") as file:
            file.write('\nrattle_library(\n    name = "odd",\n    axioms = ["x"],\n)\n')
        code, text = run("//top:odd")
        self.assertEqual((code, "axioms" in text), (1, True), text)
        code, text = run("//none")
        self.assertNotEqual(code, 0)

    def test_damaged_source(self):
        self.up(workers=0)
        spec, content = crate("good")
        run = Later(self.only, spec, content)
        self.until(lambda: self.me.ask("/state", {})["jobs"].get("waiting") == 1)
        store.Folder(self.at / "service/store").path(f"source/{next(iter(content))}").write_bytes(b"false")
        self.local.start("w0")
        self.assertEqual(run.get()["state"], "passed")
        self.assertIn("dropped the damaged source", (self.at / "service/front0.log").read_text())
        with self.assertRaisesRegex(Refused, "hash"):
            self.me.ask("/keep", {"files": {sha256(b"a"): "Yg=="}})

    def test_crates_below(self):
        self.up()
        low, content = crate("low", "low")
        top, more = crate("top", "top")
        top["crates"][0]["deps"] = ["low"]
        spec = {"crate": "top", "tests": False, "crates": low["crates"] + top["crates"]}
        ends = prove(self.me, [low, spec], content | more)
        self.assertEqual({end["state"] for end in ends}, {"passed"})
        changed = json.loads(json.dumps(spec))
        changed["crates"][1]["files"]["specs/Lib.antt"] = sha256(b"spec")
        prove(self.me, [changed], content | more | {sha256(b"spec"): b"spec"})
        self.assertEqual(len(self.ran("contracts")), 1)
        self.assertNotEqual(job_key(self.toolchain, spec), job_key(self.toolchain, changed))

    def test_contracts_that_a_worker_keeps_are_limited(self):
        self.up(keep_gb=0)
        low, content = crate("low", "low")
        top, more = crate("top", "top")
        top["crates"][0]["deps"] = ["low"]
        self.assertEqual(prove(self.me, [{"crate": "top", "tests": False, "crates": low["crates"] + top["crates"]}], content | more)[0]["state"], "passed")
        self.until(lambda: not self.kept())

    def kept(self, folder="service/w0/built"):
        return [it for it in (self.at / folder).iterdir() if it.is_dir()]

    def test_workers_that_share_contracts(self):
        self.up(workers=0)
        shared = self.folder("contracts")
        self.local.down()
        self.up(workers=2, contracts=str(shared))
        low, content = crate("low", "low")
        specs = [low]
        for at in range(6):
            top, more = crate(f"sleep 0.5 // {at}", f"top_{at}")
            top["crates"][0]["deps"] = ["low"]
            specs.append({"crate": f"top_{at}", "tests": False, "crates": low["crates"] + top["crates"]})
            content |= more
        self.assertEqual({end["state"] for end in prove(self.me, specs, content)}, {"passed"})
        self.assertEqual(len([it for it in shared.iterdir() if it.is_dir()]), 1)
        # Both may make them at once. After that nobody does.
        self.assertIn(len(self.ran("contracts")), (1, 2))

    def test_contracts_in_use_stay(self):
        self.up(workers=0)
        from sandbox import Sandbox
        from toolchain import Toolchain
        from worker import Prover

        tools, shared = Toolchain(self.at / "toolchain.json"), self.folder("contracts")
        one, two = (Prover(tools, "x", self.folder(name), 1, Sandbox("none", tools), built=shared, keep=250) for name in ("a", "b"))
        for at, name in enumerate(("old", "used", "new")):
            (shared / name).mkdir()
            (shared / name / "file").write_text("x" * 100)
            os.utime(shared / name, (at, at))
        names = lambda: {it.name for it in self.kept("contracts")}
        two.tidy(["used"])
        self.assertEqual(names(), {"used", "new"})
        one.keep = two.keep = 0
        one.tidy(["new"])
        self.assertEqual(names(), {"used", "new"})
        two.tidy([])
        self.assertEqual(names(), {"new"})
        one.tidy([])
        self.assertEqual(names(), set())

    def test_fronts_behind_one_address(self):
        self.up(workers=2, fronts=2)
        specs, content = many([f"sleep 0.2 // {at}" for at in range(40)])
        runs = [Later(prove, who, specs, content) for who in (self.me, self.other)]
        self.until(lambda: len(self.ran()) > 6)
        self.local.kill("front1")
        self.until(lambda: len(self.ran()) > 15)
        self.local.start("front1")
        time.sleep(1)
        self.local.kill("front0")
        for run in runs:
            self.assertEqual({end["state"] for end in run.get()}, {"passed"})
        self.assertEqual(len(self.ran()), 40)

    def test_bucket(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeBucket)
        FakeBucket.kept, FakeBucket.refused = {}, []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        os.environ.update(PROOF_STORE_KEY_ID="id", PROOF_STORE_SECRET="the secret")
        self.addCleanup(lambda: [os.environ.pop(name) for name in ("PROOF_STORE_KEY_ID", "PROOF_STORE_SECRET")])
        address = f"s3://proofs/one?endpoint=http://127.0.0.1:{server.server_port}"
        self.up(store=address)
        self.assertEqual(self.one("good")["state"], "passed")
        self.assertTrue(self.one("good")["stored"])
        self.assertEqual(self.one("false")["state"], "failed")
        name = f"/proofs/one/result/{job_key(self.toolchain, crate('good')[0])}"
        self.assertEqual({it.split("/")[3] for it in FakeBucket.kept}, {"source", "result"})
        FakeBucket.kept[name] = b"{}"
        self.assertEqual(self.one("good")["state"], "passed")
        self.assertNotEqual(FakeBucket.kept[name], b"{}")
        self.assertEqual(FakeBucket.refused, [])
        wrong = store.Bucket(address, "id", "another secret")
        with self.assertRaisesRegex(store.Away, "403"):
            wrong.put("result/x", b"")


class Alone(unittest.TestCase):
    def test_never_on_a_public_address(self):
        for listen in ("0.0.0.0:0", "8.8.8.8:0", "[::]:0"):
            with self.subTest(listen), self.assertRaisesRegex(SystemExit, "open to the internet"):
                Server(listen, None)
        Server("127.0.0.1:0", None).server_close()

    def test_keys_that_others_can_read(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "keys.json").write_text("{}")
            Path(folder, "settings.json").write_text(json.dumps({"toolchain": "0" * 64, "keys": "keys.json"}))
            Path(folder, "keys.json").chmod(0o644)
            with self.assertRaisesRegex(SystemExit, "chmod 600"):
                settings(Path(folder, "settings.json"))

    def test_amazons_own_example_of_a_signature(self):
        empty = hashlib.sha256(b"").hexdigest()
        headers = {"host": "examplebucket.s3.amazonaws.com", "range": "bytes=0-9", "x-amz-content-sha256": empty, "x-amz-date": "20130524T000000Z"}
        found = store.authorization("GET", "/test.txt", headers, empty, "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1")
        self.assertTrue(found.endswith("Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"))

    def test_jobs_that_are_refused(self):
        good = crate("good")[0]
        check_spec(good)
        for path in ("../lib.rt", "src/../../x", "/etc/passwd", "src/.hidden", "src//x", "other/x", "src/a\nb", "src"):
            bad = json.loads(json.dumps(good))
            bad["crates"][0]["files"][path] = "0" * 64
            with self.subTest(path), self.assertRaises(Refused):
                check_spec(bad)
        for change in ({"name": "../x"}, {"name": "--axiom"}, {"deps": ["none"]}, {"kind": "axiom"}, {"options": []}, {"files": {}}):
            bad = json.loads(json.dumps(good))
            bad["crates"][0] |= change
            with self.subTest(change), self.assertRaises(Refused):
                check_spec(bad)


@unittest.skipUnless(os.environ.get("PROOF_TOOLCHAIN"), "no PROOF_TOOLCHAIN")
class Real(unittest.TestCase):
    def test_real_compiler(self):
        specs, content = [], {}
        for at in (149, 150):
            spec, files = job(at)
            specs.append(spec)
            content |= files
        with tempfile.TemporaryDirectory() as folder:
            local = Local(folder, os.environ["PROOF_TOOLCHAIN"]).up()
            try:
                local.start("w0")
                me = Client(local.address, local.keys["people"]["me"], 60.0)
                ends = prove(me, specs, content)
            finally:
                local.down()
        self.assertEqual([end["state"] for end in ends], ["passed", "failed"])
        self.assertIn("goal", ends[1]["bad"])


if __name__ == "__main__":
    unittest.main(warnings="ignore")
