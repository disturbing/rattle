#!/usr/bin/env python3
# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""keys.py FOLDER --people NAME... --workers NAME...: makes the secrets of a new service. It prints none of them.

FOLDER gets `front/keys.json` for the machine with the front and the queue, `workers/NAME/keys.json` for each worker, with
nothing but its own secret, and `people/NAME.key` for each person. Run again with new names, it adds those and changes
nothing else. To take a key back, delete its line from `front/keys.json` there and restart the front.
"""
import argparse
import json
import os
from pathlib import Path
import secrets

from common import NAME


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    new = path.with_suffix(".new")
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
        file.write(text)
    new.replace(path)


def main():
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("folder", type=Path)
    ask.add_argument("--people", nargs="*", default=[])
    ask.add_argument("--workers", nargs="*", default=[])
    it = ask.parse_args()
    if any(not NAME.fullmatch(name) for name in it.people + it.workers):
        raise SystemExit("a name has letters, digits and _, and doesn't start with a digit")
    front = it.folder / "front/keys.json"
    keys = json.loads(front.read_text()) if front.exists() else {"board": secrets.token_hex(32), "people": {}, "workers": {}}
    for name in it.people:
        if name not in keys["people"]:
            keys["people"][name] = secrets.token_hex(32)
            write(it.folder / f"people/{name}.key", keys["people"][name])
    for name in it.workers:
        if name not in keys["workers"]:
            keys["workers"][name] = secrets.token_hex(32)
            write(it.folder / f"workers/{name}/keys.json", json.dumps({"workers": {name: keys["workers"][name]}}))
    write(front, json.dumps(keys, indent=1))
    print(f"{front} has {len(keys['people'])} people and {len(keys['workers'])} workers")


if __name__ == "__main__":
    main()
