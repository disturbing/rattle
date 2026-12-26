#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""prove.py [--service URL] [--root FOLDER] [--compiler C] [--tests] [--again] CRATE...: proves crates on the service, with all crates below them.

A crate is a folder or a label such as //tools/remote/jobs. The person's key comes from PROOF_KEY, and the address from
PROOF_SERVICE if there is no --service. It passes only if each crate, and each below it, is proved.

The service has to have the compiler that the checkout pins (sources.py says where it looks). --compiler names another one,
by its commit or the SHA-256 of the program.
"""
import argparse
import os
import re
import sys
import time

from common import Away, Client, Refused, pack, sha256
from sources import Checkout, pinned


def pieces(them, most):
    return [them[at : at + most] for at in range(0, len(them), most)]


def send(client, content):
    names = sorted(content)
    lacks = [name for some in pieces(names, 1000) for name in client.ask("/lacks", {"names": some})["lacks"]]
    group, size = {}, 0
    for name in lacks:
        if group and size + len(content[name]) > 8 << 20:
            client.ask("/keep", {"files": pack(group)})
            group, size = {}, 0
        group[name] = content[name]
        size += len(content[name])
    if group:
        client.ask("/keep", {"files": pack(group)})


def same_compiler(wanted, has):
    """The SHA-256 of the service's compiler `has`, if it is the one that `wanted` pins. Each pin is a commit or a SHA-256."""
    if not has:
        raise SystemExit("this service doesn't say which compiler it has: it is older than this command, or its settings lack `compiler`")
    for pin in wanted:
        if not (pin == has["sha256"] if len(pin) == 64 else (has["commit"] or "").startswith(pin)):
            text = f"it has the compiler of commit {has['commit'] or 'unknown'} (SHA-256 {has['sha256']}), and this checkout needs {' with '.join(wanted)}"
            raise SystemExit(f"NOTHING WAS PROVED: {text}. Use a service with that one: a result of another compiler says nothing here")
    return has["sha256"]


def prove(client, specs, content, again=False, tell=lambda name, end: None, wait=lambda left: None, compiler=None):
    """Gives how each job ended, by its place in `specs`. It can go on after anything stops and starts again.

    `compiler` is a SHA-256. Without it, this takes the one that the service has now, to the end.
    """
    compiler = compiler or (client.ask("/state", {})["compiler"] or {}).get("sha256")
    if any(sha256(data) != name for name, data in content.items()):
        raise ValueError("a source has a wrong name")
    ends, place, left = {}, {}, {}

    def ended(key, end):
        for at in place[key]:
            ends[at] = end
            tell(specs[at]["crate"], end)
        left.pop(key, None)

    def ask(some, again=False):
        for group in pieces(some, 200):
            answer = client.ask("/prove", {"specs": [specs[at] for at in group], "again": again, "compiler": compiler})
            for at, key in zip(group, answer["keys"]):
                if at not in place.setdefault(key, []):
                    place[key].append(at)
                    left.setdefault(key, 0)
            for key, entries in answer["passed"].items():
                if key in left:
                    ended(key, {"state": "passed", "bad": None, "entries": entries, "stored": True})

    send(client, content)
    ask(list(range(len(specs))), again)
    while left:
        found = client.ask("/ends", {"keys": list(left)[:5000], "wait": 20.0})
        redo = list(found["unknown"])
        for key, end in found["ended"].items():
            # A source was lost or damaged in the store. We have it.
            if end["state"] == "lacks" and left[key] < 3:
                left[key] += 1
                redo.append(key)
            else:
                ended(key, end)
        if redo:
            send(client, content)
            ask([at for key in redo for at in place[key]])
        elif not found["ended"]:
            wait(len(left))
        time.sleep(0.1)
    return [ends[at] for at in range(len(specs))]


def status(client):
    state = client.ask("/state", {})
    print("jobs: " + (", ".join(f"{count} {name}" for name, count in sorted(state["jobs"].items())) or "none"))
    if state.get("compiler"):
        print(f"compiler: commit {state['compiler']['commit'] or 'unknown'}, SHA-256 {state['compiler']['sha256']}")
    for name, text in sorted(state["about"].items()):
        print(f"{name}: {text}")
    if state["closed"]:
        print(f"IT TAKES NO JOBS: {state['closed']}")
    print(f"workers: {len(state['workers'])}; each proof needs {state['confirm']}")
    now = {it["worker"]: it for it in state["running"]}
    for name, it in sorted(state["workers"].items()):
        does = f"proves {now[name]['crate']} for {now[name]['seconds']} s" if name in now else "waits"
        print(f"  {name}: {does}; {it['done']} jobs done; seen {it['seen']} s ago")


def main():
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--service", default=os.environ.get("PROOF_SERVICE", "http://127.0.0.1:8470"))
    ask.add_argument("--root", default=".")
    ask.add_argument("--compiler", type=str.lower, help="the commit or the SHA-256 of the compiler, instead of the pinned one")
    ask.add_argument("--tests", action="store_true", help="prove the named crates with their tests")
    ask.add_argument("--again", action="store_true", help="prove even what is proved already")
    ask.add_argument("--status", action="store_true", help="say what the service does now")
    ask.add_argument("crates", nargs="*")
    it = ask.parse_args()
    if not os.environ.get("PROOF_KEY"):
        raise SystemExit("PROOF_KEY has to be set to your key")
    client = Client(it.service, os.environ["PROOF_KEY"], 300.0)
    if it.status:
        try:
            return status(Client(it.service, os.environ["PROOF_KEY"]))
        except (Away, Refused) as error:
            raise SystemExit(f"the service doesn't answer: {error}") from None
    if not it.crates:
        ask.error("no crate is named")
    if it.compiler and not re.fullmatch("[0-9a-f]{9,40}|[0-9a-f]{64}", it.compiler):
        ask.error("--compiler takes 9 to 40 digits of a commit, or a SHA-256")
    wanted = [it.compiler] if it.compiler else pinned(it.root)
    if not wanted:
        raise SystemExit("this checkout doesn't pin a compiler where sources.py looks, so name it with --compiler")
    try:
        compiler = same_compiler(wanted, client.ask("/state", {}).get("compiler"))
    except (Away, Refused) as error:
        raise SystemExit(f"the service doesn't answer: {error}") from None
    checkout = Checkout(it.root)
    specs = checkout.specs(it.crates, it.tests)

    def tell(name, end):
        how = " and ".join(f"by {it['record']['worker']} in {it['record']['seconds']:.1f} s" for it in end["entries"])
        print(f"{end['state'].upper()} {name} {how}{' (stored)' if end.get('stored') else ''}".rstrip(), flush=True)
        if end["bad"]:
            print(end["bad"], flush=True)

    def wait(left):
        state = client.ask("/state", {})
        workers = f"{len(state['workers'])} workers are up" if state["workers"] else "NO WORKER IS UP"
        if 0 < len(state["workers"]) < state["confirm"]:
            workers += f", AND A PROOF NEEDS {state['confirm']}"
        print(f"still waiting for {left} crates; {workers}, and {state['jobs'].get('waiting', 0)} jobs wait in all", flush=True)

    try:
        ends = prove(client, specs, checkout.content, it.again, tell, wait, compiler)
    except Refused as error:
        raise SystemExit(f"refused: {error}") from None
    except Away as error:
        raise SystemExit(f"the service is away: {error}") from None
    good = sum(end["state"] == "passed" for end in ends)
    note = client.ask("/state", {})["about"].get("note")
    if note:
        print(f"note: {note}")
    print(f"{good} of {len(ends)} crates proved")
    sys.exit(good != len(ends))


if __name__ == "__main__":
    main()
