#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""front.py SETTINGS [LISTEN]: what people and workers talk to. It keeps nothing, so there can be any number of them.

It answers `passed` only if enough different known workers signed that they proved exactly these sources with the pinned
toolchain. The setting `confirm` says how many, and is 2 if it isn't there, so that one bad worker can't lie.
It checks that itself each time, and believes neither the store nor the queue.
"""
import hmac
import json
import sys
from concurrent.futures import ThreadPoolExecutor

from common import HASH, Away, Client, Refused, Server, agreed, canonical, check_spec, is_proof, job_key, pack, pass_word, settings, sha256, unpack
from store import open_store


class Front:
    def __init__(self, it):
        self.toolchain, self.store = it["toolchain"], open_store(it["store"])
        self.confirm, self.compiler = it.get("confirm", 2), it.get("compiler")
        self.people, self.workers = it["keys"]["people"], it["keys"]["workers"]
        self.board = Client(it["board"], it["keys"]["board"])
        # What people should know, and why this takes no jobs, if it doesn't.
        self.about, self.closed = it.get("about", {}), it.get("closed")
        self.many = ThreadPoolExecutor(it.get("store_threads", 16))
        self.calls = {
            "/lacks": (self.lacks, "people"), "/keep": (self.keep, "people"), "/prove": (self.prove, "people"),
            "/ends": (self.ends, "people"), "/state": (self.state, "people"),
            "/take": (self.take, "workers"), "/files": (self.files, "workers"), "/beat": (self.beat, "workers"), "/finish": (self.finish, "workers"),
        }  # fmt: skip

    def answer(self, path, password, value):
        call, who = self.calls.get(path, (None, None))
        if call is None:
            raise Refused(404, "not here")
        known = self.people if who == "people" else {name: pass_word(secret) for name, secret in self.workers.items()}
        name = next((name for name, word in known.items() if hmac.compare_digest(word.encode(), password.encode())), None)
        if name is None:
            raise Refused(401, "unknown key")
        return call(name, **value)

    # For people

    def lacks(self, _, names):
        self.hashes(names)
        there = self.many.map(lambda name: self.store.has(f"source/{name}"), names)
        return {"lacks": [name for name, has in zip(names, there) if not has]}

    def keep(self, _, files):
        list(self.many.map(lambda it: self.store.put(f"source/{it[0]}", it[1]), unpack(files).items()))
        return {}

    def prove(self, _, specs, again=False, compiler=None):
        """Gives each job's key, and queues those that nobody has proved. `again` proves all of them anew.

        `compiler` is the SHA-256 of the one that whoever asks expects. While they wait, another service may take this one's place.
        """
        if self.closed:
            raise Refused(409, f"this service takes no jobs: {self.closed}")
        if self.compiler and compiler != self.compiler["sha256"]:
            raise Refused(409, f"this service proves with the compiler {self.compiler['sha256']}, and you asked for {compiler or 'none'}")
        jobs = {job_key(self.toolchain, check_spec(spec)): spec for spec in specs}
        known = {} if again else {key: entries for key, entries in zip(jobs, self.many.map(self.proof, jobs)) if entries}
        new = {key: spec for key, spec in jobs.items() if key not in known}
        # A front may have stopped between the queue and the store.
        for key, end in self.ends(_, list(new))["ended"].items() if new and not again else ():
            if end["state"] == "passed":
                self.store.put(f"result/{key}", canonical(end["entries"]))
                known[key] = end["entries"]
                del new[key]
        if new:
            self.board.ask("/add", {"jobs": new})
        return {"keys": [job_key(self.toolchain, spec) for spec in specs], "passed": known}

    def ends(self, _, keys, wait=0.0):
        found = self.board.ask("/ends", {"keys": self.hashes(keys), "wait": wait})
        for key, end in found["ended"].items():
            if end["state"] != "passed":
                continue
            entries = agreed(end["entries"], key, self.toolchain, self.workers, self.confirm)
            if not entries:
                found["ended"][key] = {"state": "error", "bad": "the queue has a result that too few workers signed", "entries": []}
            else:
                end["entries"] = entries
        return found

    def state(self, _):
        return self.board.ask("/state", {}) | {"about": self.about, "closed": self.closed, "compiler": self.compiler}

    # For workers

    def take(self, worker, toolchain, wait=0.0):
        if toolchain != self.toolchain:
            raise Refused(403, f"this service takes only results of the toolchain {self.toolchain}")
        return self.board.ask("/take", {"worker": worker, "wait": wait})

    def files(self, _, names):
        """Sources by their hash. One that is damaged is dropped, so that whoever has it can send it again."""

        def read(name):
            data = self.store.get(f"source/{name}")
            if data is not None and sha256(data) != name:
                print(f"dropped the damaged source {name}", file=sys.stderr, flush=True)
                self.store.drop(f"source/{name}")
                return None
            return data

        found = {name: data for name, data in zip(names, self.many.map(read, self.hashes(names))) if data is not None}
        return {"files": pack(found)}

    def beat(self, worker, key, lease):
        return self.board.ask("/beat", {"key": key, "worker": worker, "lease": lease})

    def finish(self, worker, key, lease, state, bad=None, entry=None):
        if state == "passed":
            if not is_proof(entry, key, self.toolchain, self.workers) or entry["record"]["worker"] != worker:
                raise Refused(403, "a passed proof needs this worker's signature")
        else:
            entry = None
        end = self.board.ask("/finish", {"key": key, "worker": worker, "lease": lease, "state": state, "bad": bad, "entry": entry})
        entries = agreed(end.pop("entries", None), key, self.toolchain, self.workers, self.confirm)
        if entries:
            self.store.put(f"result/{key}", canonical(entries))
        return end

    # For both

    def proof(self, key):
        data = self.store.get(f"result/{key}")
        if data is None:
            return None
        try:
            entries = agreed(json.loads(data), key, self.toolchain, self.workers, self.confirm)
        except ValueError:
            entries = None
        if not entries:
            print(f"dropped the stored result of {key}: too few of our workers signed it", file=sys.stderr, flush=True)
            self.store.drop(f"result/{key}")
        return entries

    @staticmethod
    def hashes(names):
        if not all(isinstance(name, str) and HASH.fullmatch(name) for name in names):
            raise Refused(400, "not a hash")
        return names


def serve(it, listen=None):
    return Server(listen or it["listen"], Front(it).answer, it.get("anywhere", False))


if __name__ == "__main__":
    serve(settings(sys.argv[1]), *sys.argv[2:3]).serve_forever()
