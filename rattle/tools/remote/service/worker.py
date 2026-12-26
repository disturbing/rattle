#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""worker.py SETTINGS NAME FOLDER: takes one job after another, proves it with the pinned toolchain and signs the result.

Start as many as you like, on any machine that reaches a front, and stop them at any time. A worker that is told to stop
gives its job back at once. One that dies is missed after `lease` seconds, and then another gets its job.

It keeps the contracts that it made itself, and may share them with the other workers of this machine. It reads results of
nobody else.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import resource
import shutil
import signal
import subprocess
import sys
import threading
import time

from common import Away, Client, Refused, canonical, check_spec, job_key, pass_word, settings, sha256, signed, unpack
from small import job as small_job
from sandbox import Sandbox
from toolchain import Toolchain


LARGEST_FILE = 4 << 30
# What the contracts of one crate may take on the disk. Most take under 500 MB, as each has those of the library in it.
ROOM = 500 * 10**6


class Over(Exception):
    """The job ends here, in this state."""

    def __init__(self, state, bad=None):
        super().__init__(bad)
        self.state, self.bad = state, bad


def used(group):
    """The memory, in MB, of all processes of a group, and their numbers."""
    if sys.platform != "linux":
        lines = subprocess.run(["ps", "-Ao", "pgid=,pid=,rss="], capture_output=True, text=True).stdout.splitlines()
        mine = [line.split() for line in lines if line.split()[0] == str(group)]
        return sum(int(it[2]) for it in mine) // 1000, [int(it[1]) for it in mine]
    pages, numbers = 0, []
    for at in Path("/proc").iterdir():
        try:
            # The name before the last `)` may have spaces.
            it = (at / "stat").read_text().rpartition(")")[2].split() if at.name.isdigit() else None
        except OSError:
            continue
        if it and int(it[2]) == group:
            pages += int(it[21])
            numbers.append(int(at.name))
    return pages * resource.getpagesize() // 10**6, numbers


class Prover:
    """Runs the compiler's steps, as bazel/proofs.bzl has them, for one job at a time."""

    def __init__(self, tools, digest, folder, threads, sandbox, most=None, built=None, keep=20 * 10**9):
        self.tools, self.digest, self.folder = tools, digest, Path(folder).resolve()
        self.lock, self.child, self.over, self.sandbox = threading.Lock(), None, None, sandbox
        self.most, self.peak, self.keep = most, 0, keep
        self.built = Path(built).resolve() if built else self.folder / "built"
        self.built.mkdir(parents=True, exist_ok=True)
        self.using = self.built / f"using.{sha256(str(self.folder).encode())[:16]}"
        with self.locked():
            self.using.write_text("[]")
        self.common = ["--checked-logic", tools.checked, "--logic-hashes", tools.hashes, "--threads", threads]
        self.common += [word for name, at in tools.logic for word in ("--logic", f"{name}={at}")]
        for old in ("job", "new"):
            shutil.rmtree(self.folder / old, ignore_errors=True)
            (self.folder / old).mkdir(parents=True)

    def stop(self, over):
        """Ends the job from another thread, with all processes that it started."""
        with self.lock:
            self.over = self.over or over
            if self.child:
                try:
                    os.killpg(self.child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def run(self, step, words, home):
        with self.lock:
            if self.over:
                raise self.over
            # It gets no secrets from the environment.
            self.child = subprocess.Popen(
                self.sandbox.words([str(self.tools.rattle), step, *map(str, words)], [self.folder / "job", self.folder / "new"], [self.built]), cwd=home, env=self.tools.env | {"PATH": "/usr/bin:/bin", "TMPDIR": str(home)},
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True,
            )  # fmt: skip
        ended = threading.Event()
        watch = threading.Thread(target=self.weigh, args=(self.child.pid, ended))
        watch.start()
        text = self.child.communicate()[0].decode(errors="replace")
        ended.set()
        watch.join()
        with self.lock:
            code, self.child = self.child.returncode, None
            if self.over:
                raise self.over
        if code < 0 or code > 1:
            raise Over("error", f"the {step} step crashed with {code}: {text[-2000:]}")
        if code and ("os error 28" in text or "No space left" in text):
            raise Over("large", f"the disk here is too small for it: {text[:500]}")
        if code:
            raise Over("failed", f"{step}: {text[:8000]}")

    def weigh(self, group, ended):
        """Stops a step that takes more memory than it may, before the whole machine runs out of it."""
        pause, marked = (0.2 if sys.platform == "linux" else 2.0), set()
        while not ended.wait(pause):
            megabytes, numbers = used(group)
            self.peak = max(self.peak, megabytes)
            if sys.platform == "linux":
                # If it does run out, the system ends the compiler, and not the queue.
                for number in set(numbers) - marked:
                    marked.add(number)
                    try:
                        Path(f"/proc/{number}/oom_score_adj").write_text("1000")
                        resource.prlimit(number, resource.RLIMIT_FSIZE, (LARGEST_FILE, LARGEST_FILE))
                    except OSError:
                        pass
            if self.most and megabytes > self.most:
                self.stop(Over("large", f"it needs more than the {self.most} MB of memory that a job may take here. Prove it on a larger machine"))

    def crate(self, one, before, sources, step, home, out, tests=False):
        """One step of one crate. `before` has the folders of the contracts of the crates before it, by name."""
        for path, name in one["files"].items():
            file = home / one["name"] / path
            if not file.exists():
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(sources[name])
        at, std, name = home / one["name"], self.tools.std, one["name"]
        crates = [(std / it, it) for it in self.tools.read] + [(folder / it, it) for it, folder in before.items()]
        words = ["--crate-name", name, "--untracked"] + [w for file, _ in crates for w in ("--interface", f"{file}.rti")]
        codegen = [w for file, _ in crates for w in ("--codegen-interface", f"{file}.rtc")]
        contracts = [w for it in self.tools.all for w in ("--contracts", std / f"{it}.contracts")]
        contracts += [w for it, folder in before.items() for w in ("--contracts", folder / f"{it}.contracts")]
        root = at / "src" / ("main.rt" if one["kind"] == "binary" else "lib.rt")
        read = lambda option, top: [w for p in sorted(one["files"]) if p.startswith(f"{top}/") for w in (option, f"{p[len(top) + 1 :]}={at / p}")]
        if step == "interface":
            return self.run(step, [*words, *codegen, "--output", out / f"{name}.rti", "--codegen-output", out / f"{name}.rtc", root], home)
        words += [*(codegen if one["const_eval"] else []), *self.common, *contracts]
        if step == "contracts":
            impls = [w for p in sorted(one["files"]) if p == "proofs/Impls.antt" or p.startswith("proofs/Impls/") for w in ("--antt", f"../{p}={at / p}")]
            return self.run(step, [*words, "--output", out / f"{name}.contracts", *read("--antt", "specs"), *impls, root], home)
        theorem = out / f"{name}.theorem"
        self.run("theorem", [*words, *(["--tests"] if tests else []), "--output", theorem, *read("--spec", "specs"), *read("--antt", "proofs"), root], home)
        # Without this a library isn't proved.
        return self.run("typing", ["--crate-name", name, *self.common, *contracts, "--output", out / f"{name}.typed", theorem], home)

    def prove(self, spec, sources):
        """Returns if the crate is proved from its sources and the contracts of the crates before it. Otherwise raises Over."""
        self.peak = 0
        home, new = self.folder / "job", self.folder / "new"
        self.empty(home)
        (home / "out").mkdir()
        before, below, chain = {}, [], self.digest
        for one in spec["crates"][:-1]:
            chain = sha256(canonical([chain, one]))
            below.append((one, chain))
        self.tidy([chain for _, chain in below])
        for one, chain in below:
            made = self.built / chain
            if not made.is_dir():
                self.empty(new)
                (new / chain).mkdir()
                for step in ("interface", "contracts"):
                    self.crate(one, before, sources, step, home, new / chain)
                shutil.rmtree(new / chain / f"{one['name']}.contracts.cache", ignore_errors=True)
                try:
                    (new / chain).rename(made)
                except OSError:
                    # Another worker was faster. Its files come from the same sources.
                    if not made.is_dir():
                        raise
            os.utime(made)
            before[one["name"]] = made
        self.crate(spec["crates"][-1], before, sources, "theorem", home, home / "out", spec["tests"])
        self.empty(home)

    @staticmethod
    def empty(folder):
        for it in folder.iterdir():
            shutil.rmtree(it) if it.is_dir() and not it.is_symlink() else it.unlink()

    @contextmanager
    def locked(self):
        with (self.built / "lock").open("a") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield

    def tidy(self, wanted):
        """Makes room for the contracts in `wanted`, which stay until this is called again. Those that weren't used for longest go first."""
        with self.locked():
            self.using.write_text(json.dumps(wanted))
            used = {name for file in self.built.glob("using.*") for name in json.loads(file.read_text())}
            kept = sorted((it for it in self.built.iterdir() if it.is_dir()), key=lambda it: it.stat().st_mtime, reverse=True)
            left = self.keep - sum(ROOM for name in wanted if not (self.built / name).is_dir())
            for at in sorted(kept, key=lambda it: it.name not in used):
                left -= sum(file.stat().st_size for file in at.iterdir())
                if left < 0 and at.name not in used:
                    shutil.rmtree(at)


class Worker:
    def __init__(self, it, name, folder):
        tools = Toolchain(Path(it["at"]) / it["toolchain_files"])
        self.name, self.secret, self.toolchain = name, it["keys"]["workers"][name], tools.digest()
        if self.toolchain != it["toolchain"]:
            raise SystemExit(f"this machine has the toolchain {self.toolchain}, and the settings pin {it['toolchain']}")
        self.client = Client(it["front"], pass_word(self.secret), it.get("patience", 120.0))
        # Whoever sends a crate chooses what the compiler reads. So it can't see keys, or reach a network.
        sandbox = Sandbox(it.get("sandbox"), tools)
        sandbox.check(it["keys_file"], folder)
        self.prover = Prover(tools, self.toolchain, folder, it.get("threads", 2), sandbox, it.get("memory_mb"), it.get("contracts"), it.get("keep_gb", 20) * 10**9)
        if it.get("trial", True):
            self.trial()
        self.leaving = threading.Event()

    def trial(self):
        """Proves a crate that is right and refuses one that isn't, or else ends: something here is broken."""
        for at, right in ((49, "passed"), (50, "failed")):
            spec, sources = small_job(at)
            try:
                self.prover.prove(spec, sources)
                state, bad = "passed", ""
            except Over as over:
                state, bad = over.state, over.bad
            if state != right or (right == "failed" and "goal" not in bad):
                raise SystemExit(f"this worker's own trial ended with {state} and not {right}, so it doesn't start: {bad[:2000]}")

    def leave(self, *_):
        self.leaving.set()
        # Not on this thread, which may hold the lock.
        threading.Thread(target=self.prover.stop, args=(Over("waiting"),)).start()

    def watch(self, job, done):
        """Says that the job is alive, and ends it if it runs for too long or isn't ours any more."""
        until = time.monotonic() + job["limit"]
        while not done.wait(min(job["beat"], max(0.0, until - time.monotonic()) + 0.01)):
            if time.monotonic() >= until:
                return self.prover.stop(Over("late", f"it ran for more than {job['limit']:g} s"))
            try:
                if not self.client.ask("/beat", {"key": job["key"], "lease": job["lease"]})["mine"]:
                    return self.prover.stop(Over("lost"))
            except (Away, Refused) as error:
                print(f"{self.name}: {error}", file=sys.stderr, flush=True)
        return None

    def work(self, job):
        self.prover.over = Over("waiting") if self.leaving.is_set() else None
        done, began = threading.Event(), time.time()
        watch = threading.Thread(target=self.watch, args=(job, done))
        watch.start()
        entry = None
        try:
            spec = check_spec(job["spec"])
            if job_key(self.toolchain, spec) != job["key"]:
                raise Over("failed", "this isn't the job that its key names")
            names = sorted({name for one in spec["crates"] for name in one["files"].values()})
            sources = unpack(self.client.ask("/files", {"names": names})["files"])
            if set(names) - set(sources):
                raise Over("lacks", f"{len(set(names) - set(sources))} sources are missing")
            self.prover.prove(spec, sources)
            entry = signed(self.secret, {
                "key": job["key"], "toolchain": self.toolchain, "outcome": "passed", "worker": self.name, "crate": spec["crate"],
                "began": round(began, 3), "seconds": round(time.time() - began, 3), "megabytes": self.prover.peak,
            })  # fmt: skip
            state, bad = "passed", None
        except Over as over:
            state, bad = over.state, over.bad
        except Refused as error:
            state, bad = "error", str(error)
        finally:
            done.set()
            watch.join()
        print(f"{self.name}: {job['spec']['crate']} {state} in {time.time() - began:.1f} s, {self.prover.peak} MB", flush=True)
        if state != "lost":
            self.client.ask("/finish", {"key": job["key"], "lease": job["lease"], "state": state, "bad": bad, "entry": entry})

    def serve(self):
        while not self.leaving.is_set():
            try:
                job = self.client.ask("/take", {"toolchain": self.toolchain, "wait": 5.0})
                if job:
                    self.work(job)
                    self.prover.tidy([])
            except Away as error:
                # The queue gives the job to somebody, us included, when the lease ends.
                print(f"{self.name}: {error}", file=sys.stderr, flush=True)
                self.leaving.wait(1.0)


def main():
    it = settings(sys.argv[1]) | {"at": str(Path(sys.argv[1]).resolve().parent)}
    folder = Path(sys.argv[3])
    folder.mkdir(parents=True, exist_ok=True)
    worker = Worker(it, sys.argv[2], folder)
    signal.signal(signal.SIGTERM, worker.leave)
    signal.signal(signal.SIGINT, worker.leave)
    print(f"{worker.name}: ready", flush=True)
    worker.serve()


if __name__ == "__main__":
    main()
