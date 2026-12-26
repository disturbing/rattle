#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""board.py SETTINGS: the queue. It knows which jobs wait, who runs which, and how each ended.

One process with one SQLite file, so a restart loses nothing. Only fronts talk to it. It hands a job to one worker at a
time, under a word that changes each time (`lease`), and takes an end only under that word. jobs/src/lib.rt proves the
same rule for a simpler queue. It doesn't judge results: fronts check signatures before and after.
"""
import hmac
import json
import secrets
import sqlite3
import sys
import threading
import time

from common import Refused, Server, settings

TABLES = """
create table if not exists jobs (
  n integer primary key, key text unique not null, spec text not null, state text not null, worker text, lease text,
  began real, beat real, tries integer not null default 0, bad text, entries text not null default '[]', by text not null default ',');
create index if not exists waiting on jobs (state, n);
create table if not exists workers (name text primary key, seen real not null, done integer not null default 0);
"""


class Board:
    def __init__(self, path, lease=15.0, limit=600.0, confirm=2, tries=3):
        self.lease, self.limit, self.confirm, self.tries = lease, limit, confirm, tries
        self.changed = threading.Condition()
        self.base = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.base.execute("pragma journal_mode = wal")
        self.base.execute("pragma synchronous = normal")
        self.base.executescript(TABLES)

    def add(self, jobs):
        """Adds what isn't there. One that is waiting or running is left alone, so two who ask share it.

        A front asks for a job only if the store has no valid result, so one that ended starts over, whatever its end was.
        """
        with self.changed, self.base:
            self.base.execute("begin immediate")
            for key, spec in jobs.items():
                self.base.execute(
                    "insert into jobs (key, spec, state) values (?, ?, 'waiting') on conflict (key) do update set"
                    " state = 'waiting', tries = 0, bad = null, entries = '[]', by = ',' where state not in ('waiting', 'running')",
                    (key, json.dumps(spec)),
                )
            self.changed.notify_all()
        return {}

    def free(self, now):
        """Takes jobs back from workers that are gone, and from those that run far too long."""
        gone = "state = 'running' and (beat < ? or began < ?)"
        times = (now - self.lease, now - self.limit - 2 * self.lease)
        self.base.execute(
            f"update jobs set state = 'error', bad = 'no worker brought it to an end in ' || tries || ' tries' where {gone} and tries >= ?",
            (*times, self.tries),
        )
        self.base.execute(f"update jobs set state = 'waiting', lease = null where {gone}", times)

    def take(self, worker, wait):
        until = time.monotonic() + min(wait, 25.0)
        with self.changed:
            while True:
                now = time.time()
                with self.base:
                    self.base.execute("begin immediate")
                    self.base.execute("insert into workers (name, seen) values (?, ?) on conflict (name) do update set seen = excluded.seen", (worker, now))
                    self.free(now)
                    found = self.base.execute("select key, spec from jobs where state = 'waiting' and not instr(by, ?) order by n limit 1", (f",{worker},",)).fetchone()
                    if found:
                        lease = secrets.token_hex(16)
                        self.base.execute(
                            "update jobs set state = 'running', worker = ?, lease = ?, began = ?, beat = ?, tries = tries + 1 where key = ?",
                            (worker, lease, now, now, found[0]),
                        )
                        return {"key": found[0], "spec": json.loads(found[1]), "lease": lease, "limit": self.limit, "beat": self.lease / 3}
                left = until - time.monotonic()
                if left <= 0:
                    return {}
                self.changed.wait(min(left, 1.0))

    def beat(self, key, worker, lease):
        with self.changed, self.base:
            now = time.time()
            self.base.execute("update workers set seen = ? where name = ?", (now, worker))
            mine = self.base.execute("update jobs set beat = ? where key = ? and state = 'running' and lease = ?", (now, key, lease))
            return {"mine": mine.rowcount == 1}

    def finish(self, key, worker, lease, state, bad, entry):
        """Passed, failed, late (it ran for longer than the limit), large (it took too much memory) and lacks (a source is missing) are final.

        A job has passed once `confirm` different workers proved it. Until then it waits for a worker that hasn't.
        If one of them says that it fails, it failed, and `bad` says that they don't agree.

        `waiting` gives it back without counting the try. `error`, when the compiler crashed, gives it back until the last try.
        """
        if state not in ("passed", "failed", "late", "large", "lacks", "error", "waiting"):
            raise Refused(400, "no such state")
        with self.changed, self.base:
            self.base.execute("begin immediate")
            job = self.base.execute("select tries, entries, by from jobs where key = ? and state = 'running' and lease = ?", (key, lease)).fetchone()
            if not job:
                return {"mine": False}
            tries, entries, by = job[0], json.loads(job[1]), job[2]
            if state == "waiting":
                tries -= 1
            elif state == "error" and tries < self.tries:
                state = "waiting"
            elif state == "passed":
                entries, by, tries = [*entries, entry], f"{by}{worker},", 0
                state = "passed" if len(entries) >= self.confirm else "waiting"
            elif state == "failed" and entries:
                bad = f"THE WORKERS DON'T AGREE: {by.strip(',')} proved it, and {worker} refused it. One of them is wrong or lies.\n{bad}"
            self.base.execute(
                "update jobs set state = ?, tries = ?, bad = ?, entries = ?, by = ?, lease = null where key = ?",
                (state, tries, bad, json.dumps(entries), by, key),
            )
            self.base.execute("update workers set done = done + 1 where name = ?", (worker,))
            self.changed.notify_all()
            return {"mine": True} | ({"entries": entries} if state == "passed" else {})

    def ends(self, keys, wait):
        """How each of these jobs ended, and which are under way. It answers at once if one has ended, or after `wait`."""
        until = time.monotonic() + min(wait, 25.0)
        with self.changed:
            while True:
                ended, there = {}, set()
                self.free(time.time())
                for at in range(0, len(keys), 500):
                    some = keys[at : at + 500]
                    for key, state, bad, entries in self.base.execute(
                        f"select key, state, bad, entries from jobs where key in ({','.join('?' * len(some))})", some
                    ):
                        there.add(key)
                        if state not in ("waiting", "running"):
                            ended[key] = {"state": state, "bad": bad, "entries": json.loads(entries) if state == "passed" else []}
                left = until - time.monotonic()
                unknown = [key for key in keys if key not in there]
                if ended or unknown or left <= 0:
                    return {"ended": ended, "unknown": unknown}
                self.changed.wait(min(left, 1.0))

    def state(self):
        with self.changed:
            now = time.time()
            running = "select worker, json_extract(spec, '$.crate'), began from jobs where state = 'running' order by began limit 100"
            return {
                "confirm": self.confirm,
                "running": [{"worker": w, "crate": c, "seconds": round(now - b, 1)} for w, c, b in self.base.execute(running)],
                "jobs": dict(self.base.execute("select state, count(*) from jobs group by state")),
                "workers": {n: {"seen": round(now - s, 1), "done": d} for n, s, d in self.base.execute("select name, seen, done from workers") if now - s < 60},
            }


def serve(it, base=None):
    board = base or Board(it["board_file"], it.get("lease", 15.0), it.get("limit", 600.0), it.get("confirm", 2))
    word = it["keys"]["board"]

    def answer(path, password, value):
        if not hmac.compare_digest(password.encode(), word.encode()):
            raise Refused(401, "only a front may ask")
        call = {"/add": board.add, "/take": board.take, "/beat": board.beat, "/finish": board.finish, "/ends": board.ends, "/state": board.state}.get(path)
        if call is None:
            raise Refused(404, "not here")
        return call(**value)

    return Server(it["board_listen"], answer)


if __name__ == "__main__":
    serve(settings(sys.argv[1])).serve_forever()
