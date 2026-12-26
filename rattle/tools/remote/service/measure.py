#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""measure.py FOLDER TOOLCHAIN.json WORKERS:JOBS...: how many small proofs a second the service does on this machine.

Each job is a crate of its own with one function, whose bound differs from job to job. So each has its own sources, its
own key and a proof that the compiler really checks. Every WORKERS:JOBS starts a new service with an empty store, waits
until all workers are ready, proves the jobs, and asks for them once more. One in 100 promises too much and has to be refused.
"""
import os
from pathlib import Path
import sys
import time

from common import Client
from local import Local
from prove import prove
from small import job
from toolchain import Toolchain

def main():
    folder, tools, digest = Path(sys.argv[1]), sys.argv[2], Toolchain(sys.argv[2]).digest()
    for at, asked in enumerate(sys.argv[3:]):
        workers, jobs = map(int, asked.split(":"))
        local = Local(folder / f"run{at}", tools, digest=digest, workers=workers, threads=1).up()
        try:
            for name in local.keys["workers"]:
                local.start(name)
            while not all("ready" in (local.folder / f"{name}.log").read_text() for name in local.keys["workers"]):
                time.sleep(0.1)
            pairs = [job(it) for it in range(jobs)]
            specs, content = [spec for spec, _ in pairs], {name: data for _, files in pairs for name, data in files.items()}
            me = Client(local.address, local.keys["people"]["me"], 60.0)
            load, began = os.getloadavg()[0], time.monotonic()
            ends = prove(me, specs, content)
            seconds = time.monotonic() - began
            wrong = [spec["crate"] for it, (spec, end) in enumerate(zip(specs, ends)) if end["state"] != ("failed" if it % 100 == 50 else "passed")]
            own = sorted(end["entries"][0]["record"]["seconds"] for end in ends if end["entries"])
            print(f"{workers} workers, {jobs} jobs: {seconds:.1f} s, {jobs / seconds:.2f} a second; a proof takes {own[len(own) // 2]:.1f} s (median)"
                  f"; load {load:.0f} to {os.getloadavg()[0]:.0f}; {len(own)} passed, {jobs - len(own)} refused, wrong: {wrong or 'none'}", flush=True)  # fmt: skip
            good = [spec for spec, end in zip(specs, ends) if end["state"] == "passed"]
            began = time.monotonic()
            ends = prove(me, good, content)
            seconds = time.monotonic() - began
            stored = sum(end.get("stored", False) for end in ends)
            print(f"  once more: {len(good)} jobs in {seconds:.2f} s, {len(good) / seconds:.0f} a second, {stored} from the store", flush=True)
        finally:
            local.down()


if __name__ == "__main__":
    main()
