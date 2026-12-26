#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""local.py FOLDER TOOLCHAIN.json [--fronts N] [--workers N]: the whole service on this machine, each part its own process.

For a trial. It writes new keys and settings into FOLDER, starts the queue, the fronts, a balancer if there are several fronts, and the
workers, prints how to use it, and stops all of them on Ctrl-C. Everything listens on 127.0.0.1 only.
"""
import argparse
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time
import urllib.request

from toolchain import Toolchain

HERE = Path(__file__).resolve().parent


def free_port():
    with socket.socket() as it:
        it.bind(("127.0.0.1", 0))
        return it.getsockname()[1]


class Local:
    """The parts by name: `board`, `front0`, `balance`, `w0`… Each can be killed and started again."""

    def __init__(self, folder, toolchain_files, fronts=1, digest=None, workers=16, **more):
        self.folder, self.parts, self.commands = Path(folder).resolve(), {}, {}
        self.folder.mkdir(parents=True, exist_ok=True)
        self.keys = {
            "board": secrets.token_hex(32),
            "people": {"me": secrets.token_hex(32), "other": secrets.token_hex(32)},
            "workers": {f"w{at}": secrets.token_hex(32) for at in range(workers)},
        }
        ports = [free_port() for _ in range(fronts + 2)]
        at = lambda port: f"127.0.0.1:{port}"
        self.address = f"http://{at(ports[1] if fronts > 1 else ports[2])}"
        self.settings = {
            "toolchain": digest or Toolchain(toolchain_files).digest(), "compiler": Toolchain(toolchain_files).compiler(), "toolchain_files": str(Path(toolchain_files).resolve()),
            "keys": "keys.json", "store": f"file:{self.folder / 'store'}", "board": f"http://{at(ports[0])}",
            "board_listen": at(ports[0]), "board_file": str(self.folder / "board.sqlite"), "listen": at(ports[2]), "front": self.address, "confirm": 1,
        } | more  # fmt: skip
        self.write("keys.json", self.keys)
        self.write("settings.json", self.settings)
        self.commands["board"] = ["board.py", self.folder / "settings.json"]
        for it in range(fronts):
            self.commands[f"front{it}"] = ["front.py", self.folder / "settings.json", at(ports[2 + it])]
        if fronts > 1:
            self.commands["balance"] = ["balance.py", at(ports[1]), *(at(port) for port in ports[2:])]

    def write(self, name, value):
        path = self.folder / name
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
            json.dump(value, file, indent=1)

    def start(self, name, settings="settings.json"):
        command = self.commands.get(name) or ["worker.py", self.folder / settings, name, self.folder / name]
        with (self.folder / f"{name}.log").open("ab") as log:
            self.parts[name] = subprocess.Popen([sys.executable, "-B", HERE / command[0], *command[1:]], stdout=log, stderr=log, start_new_session=True)
        return self.parts[name]

    def up(self):
        for name in self.commands:
            self.start(name)
        self.wait(f"{self.settings['board']}/health")
        for name, command in self.commands.items():
            if name.startswith("front"):
                self.wait(f"http://{command[2]}/health")
        self.wait(f"{self.address}/health")
        return self

    @staticmethod
    def wait(address):
        for _ in range(600):
            try:
                with urllib.request.urlopen(address, timeout=5):
                    return
            except OSError:
                time.sleep(0.1)
        raise SystemExit(f"{address} didn't start")

    def kill(self, name, how=signal.SIGKILL):
        part = self.parts.pop(name)
        part.send_signal(how)
        part.wait()

    def down(self):
        for name in sorted(self.parts, key=lambda it: it in self.commands):
            self.parts[name].terminate()
            try:
                self.parts[name].wait(20)
            except subprocess.TimeoutExpired:
                self.parts[name].kill()
                self.parts[name].wait()
        self.parts.clear()


def main():
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("folder")
    ask.add_argument("toolchain")
    ask.add_argument("--fronts", type=int, default=1)
    ask.add_argument("--workers", type=int, default=2)
    ask.add_argument("--confirm", type=int, default=1, help="how many workers have to prove each crate (a real service has 2)")
    it = ask.parse_args()
    local = Local(it.folder, it.toolchain, it.fronts, confirm=it.confirm, workers=max(16, it.workers)).up()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    try:
        for at in range(it.workers):
            local.start(f"w{at}")
        print(f"export PROOF_SERVICE={local.address} PROOF_KEY={local.keys['people']['me']}")
        print(f"one more worker: {HERE / 'worker.py'} {local.folder / 'settings.json'} w{it.workers} {local.folder / f'w{it.workers}'}", flush=True)
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        pass
    finally:
        for it in (signal.SIGTERM, signal.SIGINT):
            signal.signal(it, signal.SIG_IGN)
        local.down()


if __name__ == "__main__":
    main()
