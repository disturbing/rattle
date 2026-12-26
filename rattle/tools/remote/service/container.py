#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""container.py: the whole service in one container: the queue, one front and two workers.

Its environment:
  PROOF_KEY          what people log in with
  PROOF_SIGNING_KEY  the workers' secrets come from it. With another one, no older result counts
  PROOF_STORE        where sources and results are kept, if not at http://store.internal (see cloudflare/worker.js)
  PROOF_SANDBOX      bwrap, bwrap-root, namespaces or landlock, to try only that one

Two workers in one container are one machine. So one proof is enough here, and the results are for development.
The disk is empty after each start. Whoever waits for a job sends it again, and results are in the store.
"""
import hashlib
import hmac
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit

from sandbox import AS_ROOT, CONFINE, LINUX, PYTHON, Sandbox, facts
from toolchain import Toolchain
from worker import Prover, trial

HERE = Path(__file__).resolve().parent
TOOLCHAIN = Path("/toolchain/toolchain.json")
WORK = Path("/work")
WORKERS = ["w0", "w1"]
MEMORY = 5000  # MB for one job
NOTE = "FOR DEVELOPMENT ONLY. One machine checked each proof, once. Don't put these results where a merge relies on them"


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        json.dump(value, file)


def say(text):
    print(f"container: {text}", flush=True)


def find_sandbox(secret, store):
    """The first kind that keeps its promises here, or none with the reasons."""
    given, reasons = os.environ.get("PROOF_SANDBOX"), []
    tools = Toolchain(TOOLCHAIN)
    for kind in [given] if given else LINUX:
        if kind not in LINUX:
            raise SystemExit(f"PROOF_SANDBOX has to be one of {', '.join(LINUX)}")
        folder = WORK / "trial"
        folder.mkdir(exist_ok=True)
        try:
            box = Sandbox(kind, tools)
            box.check(secret, folder, urlsplit(store).netloc)
            # The compiler has to work in it, too.
            trial(Prover(tools, "trial", folder, 2, box, MEMORY))
        except (SystemExit, OSError, subprocess.SubprocessError) as error:
            reasons.append(f"{kind}: {error}")
            say(f"NO {kind}: {error}")
            continue
        say(f"the sandbox is {kind}")
        return kind, reasons
    return None, reasons


def settle():
    person, signing = os.environ.get("PROOF_KEY", ""), os.environ.get("PROOF_SIGNING_KEY", "")
    if len(person) < 32 or len(signing) < 32 or person == signing:
        raise SystemExit("PROOF_KEY and PROOF_SIGNING_KEY have to be set, differ, and have 32 characters or more")
    secret = lambda what: hmac.new(signing.encode(), what.encode(), hashlib.sha256).hexdigest()
    keys = {"board": secret("board"), "people": {"person": person}, "workers": {name: secret(f"worker {name}") for name in WORKERS}}
    write(WORK / "keys.json", keys)
    store = os.environ.get("PROOF_STORE", "http://store.internal")
    kind, reasons = find_sandbox(WORK / "keys.json", store)
    machine = facts()
    for name, text in machine.items():
        say(f"{name}: {text}")
    common = {
        "toolchain": Path("/toolchain/DIGEST").read_text().strip(), "compiler": Toolchain(TOOLCHAIN).compiler(), "toolchain_files": str(TOOLCHAIN), "keys": "keys.json",
        "store": store, "confirm": 1, "limit": 900,
        "board": "http://127.0.0.1:8081", "board_listen": "127.0.0.1:8081", "board_file": str(WORK / "board.sqlite"),
        # The container has no address of its own on the internet. Only the Worker reaches this port.
        "listen": "0.0.0.0:8080", "anywhere": True, "front": "http://127.0.0.1:8080",
        "about": {"note": NOTE, "sandbox": kind or "NONE", "started": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())} | {f"machine, {name}": text for name, text in machine.items()} | {f"refused, {at}": text for at, text in enumerate(reasons, 1)},
    }  # fmt: skip
    if not kind:
        common["closed"] = "the compiler can't be kept from keys and network here. " + "; ".join(reasons)
    write(WORK / "settings.json", common)
    # 12 GB in all: two compilers with 5, and the rest for everything else. Of 20 GB of disk the image takes 1.3, and
    # the contracts that both workers share 10.
    mine = {"sandbox": kind, "threads": 2, "memory_mb": MEMORY, "keep_gb": 10, "trial": False, "contracts": str(WORK / "contracts")}
    for name in WORKERS:
        write(WORK / name / "keys.json", {"workers": {name: keys["workers"][name]}})
        write(WORK / name / "settings.json", {it: common[it] for it in ("toolchain", "toolchain_files", "keys", "front")} | mine)
    return kind


class Parts:
    """Runs the parts, starts one again that ends, and stops them in order."""

    def __init__(self, commands, keep=()):
        """Those in `keep` keep the capabilities that this process has."""
        self.keep = keep
        self.commands, self.running, self.stopping = commands, {}, False

    def start(self, name):
        environment = {it: os.environ[it] for it in ("PATH", "HOME") if it in os.environ}
        before = [] if name in self.keep else [*PYTHON, CONFINE, "drop", "--"]
        self.running[subprocess.Popen([*before, sys.executable, "-B", *map(str, self.commands[name])], env=environment).pid] = name

    def reap(self, wait):
        """The part that ended, if one did. As the first process here, this also has to take up what others left behind."""
        try:
            pid, code = os.waitpid(-1, 0 if wait else os.WNOHANG)
        except ChildProcessError:
            return None
        name = self.running.pop(pid, None)
        if name:
            say(f"{name} ended with {os.waitstatus_to_exitcode(code)}")
        return name

    def run(self):
        for name in self.commands:
            self.start(name)
        again = {}
        while not self.stopping:
            name = self.reap(False)
            if name:
                again[name] = time.monotonic() + 3
            for name in [it for it, at in again.items() if at < time.monotonic()]:
                del again[name]
                self.start(name)
            time.sleep(0.2)
        # Workers first, as they give their jobs back through the front.
        for group in (WORKERS, ["front"], ["board"]):
            for pid in [pid for pid, name in self.running.items() if name in group]:
                os.kill(pid, signal.SIGTERM)
            until = time.monotonic() + 8
            while set(self.running.values()) & set(group) and time.monotonic() < until:
                self.reap(False)
                time.sleep(0.05)
        say("stopped")

    def stop(self, *_):
        self.stopping = True


def main():
    kind = settle()
    commands = {"board": [HERE / "board.py", WORK / "settings.json"], "front": [HERE / "front.py", WORK / "settings.json"]}
    if kind:
        commands |= {name: [HERE / "worker.py", WORK / name / "settings.json", name, WORK / name / "work"] for name in WORKERS}
    parts = Parts(commands, WORKERS if kind in AS_ROOT else ())
    signal.signal(signal.SIGTERM, parts.stop)
    signal.signal(signal.SIGINT, parts.stop)
    parts.run()


if __name__ == "__main__":
    main()
