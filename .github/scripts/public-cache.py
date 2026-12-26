#!/usr/bin/env python3
"""Copies what a full run on main took from the shared Bazel cache or put there into the public one, for anyone to use.

public-cache.py find REPOSITORY         prints the number and the commit of the newest full run on main that was good and
                                        tested something, as step outputs
public-cache.py actions LOG.. FILE      writes the names of the actions in Bazel's compact execution logs into FILE
public-cache.py publish FILE HOST COMMIT
                                        sends those actions' results, and all of their outputs, that the public cache
                                        lacks. Then its `bazelrc` says how to use them: HOST is the file that run-full.sh
                                        wrote, with what CI's machine is called in each result's name

The public cache is a Worker of Battleship's (packages/public-bazel-cache there), and Bazel reads it like the shared
one. It takes writes only from public-cache.yml on main, which GitHub's token for the job proves. So there is no password.

An action's result goes there after its outputs, so that a reader never gets one whose outputs are missing.

GH_TOKEN                for find
PUBLIC_BAZEL_CACHE      https://HOST/OWNER/REPOSITORY
BATTLESHIP_BAZEL_CACHE  the shared cache's address, as http://HOST:PORT
"""

import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HASH = re.compile(r"[0-9a-f]{64}")
# The Worker answers for at most so many names at once.
NAMES = 500
# Cloudflare takes 100 MB a request. R2 wants all parts but the last of the same size.
PART = 64 << 20
# Most of the time goes to waiting.
WORKERS = 64
CHUNK = 1 << 20
TRIES = 5
# Cloudflare turns away what calls itself Python-urllib.
AGENT = "rattle-public-cache"
ARTIFACT = "failures-full"
EMPTY = hashlib.sha256().hexdigest()


def number(data, at):
    value = shift = 0
    while True:
        byte = data[at]
        at += 1
        value |= (byte & 127) << shift
        shift += 7
        if byte < 128:
            return value, at


def fields(data):
    """The number and the value of each field of a Protocol Buffers message."""
    at = 0
    while at < len(data):
        key, at = number(data, at)
        kind = key & 7
        if kind == 0:
            value, at = number(data, at)
        else:
            if kind == 2:
                size, at = number(data, at)
            elif kind in (1, 5):
                size = 8 if kind == 1 else 4
            else:
                raise ValueError(f"wire type {kind}")
            value = data[at : at + size]
            if len(value) != size:
                raise ValueError("the message ends too early")
            at += size
        yield key >> 3, value


def digest(message):
    """The hash in a Digest message."""
    name = dict(fields(message))[1].decode()
    if not HASH.fullmatch(name):
        raise ValueError(f"not a SHA-256: {name}")
    return name


def actions(log):
    """The names of the actions in an execution log (ExecLogEntry in Bazel's spawn.proto) that a cache may have."""
    at = 0
    while at < len(log):
        size, at = number(log, at)
        for field, value in fields(log[at : at + size]):
            if field == 7:  # spawn
                yield from (digest(it) for number_, it in fields(value) if number_ == 16)
        at += size


def outputs(result):
    """The files and the trees of an ActionResult (remote_execution.proto)."""
    files, trees = set(), set()
    for field, value in fields(result):
        if field == 2:
            files |= {digest(it) for number_, it in fields(value) if number_ == 2}
        elif field == 3:
            trees |= {digest(it) for number_, it in fields(value) if number_ == 3}
        elif field in (6, 8):  # stdout, stderr
            files.add(digest(value))
    return files, trees


def leaves(tree):
    """The files of a Tree: of its root, and of each folder below."""
    for field, folder in fields(tree):
        if field in (1, 2):
            for number_, file in fields(folder):
                if number_ == 1:
                    yield from (digest(it) for inner, it in fields(file) if inner == 2)


def packed(answer, name):
    """The file of this hash, as gzip: Bazel reads zstd too, but Cloudflare drops the header that says so."""
    packer, found, parts = zlib.compressobj(wbits=31), hashlib.sha256(), []
    while chunk := answer.read(CHUNK):
        found.update(chunk)
        parts.append(packer.compress(chunk))
    # Python doesn't tell if the connection ended too early.
    if found.hexdigest() != name:
        raise ConnectionError(f"the file has the hash {found.hexdigest()}")
    return b"".join([*parts, packer.flush()])


def whole(answer, name):
    data = answer.read()
    if hashlib.sha256(data).hexdigest() != name:
        raise ConnectionError("the file has another hash")
    return data


def ask(url, *, method="GET", data=None, headers=None, read=lambda answer: answer.read()):
    """The body of the answer, or None if there is no such thing. Tries again if the server has trouble."""
    for attempt in range(TRIES):
        try:
            request = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": AGENT, **(headers or {})})
            with urllib.request.urlopen(request, timeout=300) as answer:
                return read(answer)
        except urllib.error.HTTPError as error:
            with error:
                if error.code == 404 and method == "GET":
                    return None
                trouble = f"status {error.code}: {error.read(300).decode(errors='replace').strip()}"
            if error.code < 500 and error.code != 429:
                break
        except (OSError, http.client.HTTPException) as error:
            trouble = str(error) or type(error).__name__
        if attempt + 1 < TRIES:
            time.sleep(2**attempt)
    raise SystemExit(f"{method} {url}: {trouble}")


class Token:
    """GitHub's word for who this job is. It holds for some minutes, so a new one is asked for in time."""

    def __init__(self, audience):
        self.url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=" + urllib.parse.quote(audience, safe="")
        self.lock, self.until, self.value = threading.Lock(), 0, ""

    def header(self):
        with self.lock:
            if time.monotonic() >= self.until:
                body = ask(self.url, headers={"Authorization": f"Bearer {os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"})
                self.value, self.until = json.loads(body)["value"], time.monotonic() + 120
            return {"Authorization": f"Bearer {self.value}"}


class Copy:
    def __init__(self, shared, public):
        self.shared, self.public = shared, public
        self.token = Token("{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(public)))
        self.sent = 0

    def missing(self, names):
        body = ask(f"{self.public}/missing", method="POST", data=json.dumps(names).encode(), headers=self.token.header())
        return json.loads(body)

    def send(self, name, data):
        url = f"{self.public}/{name}"
        if len(data) <= PART:
            ask(url, method="PUT", data=data, headers=self.token.header())
        else:
            upload = json.loads(ask(f"{url}?uploads", method="POST", data=b"", headers=self.token.header()))["upload"]
            to = f"{url}?upload={urllib.parse.quote(upload, safe='')}"
            parts = [
                json.loads(ask(f"{to}&part={i + 1}", method="PUT", data=data[at : at + PART], headers=self.token.header()))
                for i, at in enumerate(range(0, len(data), PART))
            ]
            ask(to, method="POST", data=json.dumps(parts).encode(), headers=self.token.header())
        self.sent += len(data)

    def result(self, action):
        """An action's result with the names of all its outputs. None if the shared cache has none, as of what failed."""
        found = ask(f"{self.shared}/ac/{action}")
        if found is None:
            return None
        files, trees = outputs(found)
        for tree in trees:
            held = ask(f"{self.shared}/cas/{tree}", read=lambda answer, name=tree: whole(answer, name))
            if held is None:
                return None
            files |= {tree, *leaves(held)}
        return action, found, files - {EMPTY}

    def output(self, name):
        """Sends an output, packed. False if the shared cache has thrown it away."""
        data = ask(f"{self.shared}/{name}", read=lambda answer: packed(answer, name.removeprefix("cas/")))
        if data is None:
            return False
        self.send(name, data)
        return True

    def run(self, names):
        with ThreadPoolExecutor(WORKERS) as pool:
            def lacking(wanted):
                wanted = sorted(wanted)
                groups = [wanted[i : i + NAMES] for i in range(0, len(wanted), NAMES)]
                return {it for group in pool.map(self.missing, groups) for it in group}

            results = [it for it in pool.map(self.result, names) if it]
            files = lacking({f"cas/{it}" for _, _, held in results for it in held})
            arrived = dict(zip(files, pool.map(self.output, files)))
            gone = {name.removeprefix("cas/") for name, good in arrived.items() if not good}
            complete = {f"ac/{action}": data for action, data, held in results if not held & gone}
            records = lacking(complete)
            list(pool.map(lambda name: self.send(name, complete[name]), records))
        return (
            f"{len(names)} actions: the public cache has the results of {len(complete)}. Sent {len(records)} results and "
            f"{len(files) - len(gone)} outputs, {self.sent / 1e9:.2f} GB. The shared cache lacked {len(names) - len(complete)}."
        )


def newest(runs, repository, artifacts):
    """The newest good run that tested something. `artifacts` gives a run's artifacts.

    An hour without a new commit has a run too, which is good and has none. And a pull request can bring a workflow of
    any name, so its runs don't count."""
    for run in sorted(runs, key=lambda it: it["id"], reverse=True):
        if (
            run["conclusion"] == "success" and run["head_branch"] == "main"
            and run["head_repository"]["full_name"] == repository and run["event"] in ("push", "schedule", "workflow_dispatch")
            and any(it["name"] == ARTIFACT and not it["expired"] for it in artifacts(run["id"]))
        ):
            return run
    raise SystemExit(f"none of the last good full runs on main still has the artifact {ARTIFACT}")


def options(public, host, commit):
    """The file that a reader takes as rattle/user.bazelrc."""
    if not re.fullmatch(r"host=[0-9a-f]{64}", host) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit(f"no machine and commit: {host} {commit}")
    return f"""\
# Takes what rattle's CI has built, tested and proved, last at commit {commit}.
# It trusts that CI: a proof whose result is taken isn't checked again. Without this file, everything is.
build --remote_cache={public}
build --remote_upload_local_results=false
build --remote_download_outputs=minimal
# CI's machine. It is a part of each result's name, whatever machine this is.
build --remote_default_exec_properties={host}
"""


def main(command, *arguments):
    if command == "find" and len(arguments) == 1:
        api = f"https://api.github.com/repos/{arguments[0]}/actions"

        def get(path):
            found = ask(f"{api}/{path}", headers={"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json"})
            if found is None:
                raise SystemExit(f"GitHub has no {path}")
            return json.loads(found)

        runs = get("workflows/full.yml/runs?branch=main&status=success&per_page=100")["workflow_runs"]
        run = newest(runs, arguments[0], lambda number_: get(f"runs/{number_}/artifacts")["artifacts"])
        print(f"run={run['id']}\ncommit={run['head_sha']}")
    elif command == "actions" and len(arguments) >= 2:
        *logs, out = arguments
        found = set()
        for log in logs:
            found |= set(actions(subprocess.run(["zstd", "--decompress", "--stdout", log], check=True, stdout=subprocess.PIPE).stdout))
        if not found:
            raise SystemExit("the logs name no action")
        Path(out).write_text("".join(f"{it}\n" for it in sorted(found)), encoding="ascii")
        print(f"{len(found)} actions")
    elif command == "publish" and len(arguments) == 3:
        names = Path(arguments[0]).read_text(encoding="ascii").split()
        if not names or not all(map(HASH.fullmatch, names)):
            raise SystemExit(f"{arguments[0]} isn't a list of actions")
        copy = Copy(os.environ["BATTLESHIP_BAZEL_CACHE"], os.environ["PUBLIC_BAZEL_CACHE"])
        bazelrc = options(copy.public, Path(arguments[1]).read_text(encoding="ascii").strip(), arguments[2])
        print(copy.run(names))
        copy.send("bazelrc", bazelrc.encode())
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(*sys.argv[1:] or [""])
