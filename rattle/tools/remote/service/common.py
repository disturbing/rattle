# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What all parts of the proof service share: settings, names of jobs, signatures and small HTTP."""
import base64
import hashlib
import hmac
import http.client
import ipaddress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import socket
import sys
import threading
import time
import traceback
import urllib.parse

HASH = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# A file's path in a crate. It can't leave the crate's folder, and no part starts with a dot.
FILE = re.compile(r"(?:src|specs|proofs)(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)+")
# Change this when a job's meaning changes, so that no old result counts for it.
FORMAT = 1
LARGEST = 64 << 20


class Refused(Exception):
    """An answer that says no. `code` is HTTP's."""

    def __init__(self, code, text):
        super().__init__(text)
        self.code = code


class Away(Exception):
    """Nobody answers there now. Try again."""


def settings(path):
    path = Path(path).resolve()
    found = json.loads(path.read_text())
    if not HASH.fullmatch(found.get("toolchain", "")):
        raise SystemExit(f"{path}: `toolchain` has to be the digest that toolchain.py prints")
    found["keys_file"] = path.parent / found["keys"]
    if found["keys_file"].stat().st_mode & 0o077:
        raise SystemExit(f"{found['keys_file']}: others can read it. Use chmod 600")
    found["keys"] = json.loads(found["keys_file"].read_text())
    return found


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def check_spec(spec):
    """Refuses a job that names a file outside its crates, or has something that this version doesn't know."""
    if not isinstance(spec, dict) or set(spec) != {"crate", "tests", "crates"} or not isinstance(spec["tests"], bool):
        raise Refused(400, "a job has `crate`, `tests` and `crates`, and nothing else")
    seen = []
    for one in spec["crates"]:
        if set(one) != {"name", "kind", "const_eval", "deps", "files"} or one["kind"] not in ("library", "binary"):
            raise Refused(400, "a crate has `name`, `kind`, `const_eval`, `deps` and `files`, and nothing else")
        if not isinstance(one["const_eval"], bool) or not NAME.fullmatch(one["name"]) or one["name"] in seen:
            raise Refused(400, f"a crate can't be named {one['name']!r} here")
        if any(dep not in seen for dep in one["deps"]):
            raise Refused(400, f"{one['name']} has to come after the crates that it uses")
        if not all(FILE.fullmatch(path) and HASH.fullmatch(name) for path, name in one["files"].items()):
            raise Refused(400, f"{one['name']} has a file that isn't under src/, specs/ or proofs/, or a wrong hash")
        if f"src/{'main' if one['kind'] == 'binary' else 'lib'}.rt" not in one["files"]:
            raise Refused(400, f"{one['name']} has no root file")
        seen.append(one["name"])
    if not seen or seen[-1] != spec["crate"]:
        raise Refused(400, "the crate to prove has to be the last of `crates`")
    return spec


def job_key(toolchain, spec):
    """The job's name: a hash of the compiler with its library and logic, of all sources and of the options."""
    return sha256(canonical({"format": FORMAT, "toolchain": toolchain, "spec": spec}))


def signed(secret, record):
    return {"record": record, "mac": hmac.new(secret.encode(), canonical(record), hashlib.sha256).hexdigest()}


def is_proof(entry, key, toolchain, workers):
    """Whether a worker that we know signed that it proved this very job with this very toolchain."""
    try:
        record = entry["record"]
        secret = workers[record["worker"]]
        good = hmac.compare_digest(signed(secret, record)["mac"], entry["mac"])
        return good and (record["key"], record["toolchain"], record["outcome"]) == (key, toolchain, "passed")
    except (KeyError, TypeError, AttributeError, ValueError):
        return False


def agreed(entries, key, toolchain, workers, confirm):
    """Those of the entries that are proofs, one for each worker, if there are at least `confirm`. Otherwise nothing."""
    if not isinstance(entries, list):
        return None
    good = {it["record"]["worker"]: it for it in entries if is_proof(it, key, toolchain, workers)}
    return list(good.values()) if len(good) >= confirm else None


def pass_word(secret):
    """What a worker shows to log in. The secret itself signs, and never leaves its machine."""
    return hmac.new(secret.encode(), b"log in", hashlib.sha256).hexdigest()


def pack(files):
    return {name: base64.b64encode(data).decode() for name, data in files.items()}


def unpack(files):
    try:
        found = {name: base64.b64decode(text, validate=True) for name, text in files.items()}
    except (ValueError, TypeError, AttributeError):
        raise Refused(400, "a file isn't base64") from None
    for name, data in found.items():
        if sha256(data) != name:
            raise Refused(400, f"a file doesn't have the hash {name}")
    return found


class Client:
    """Asks a server for JSON. Each thread keeps one connection."""

    def __init__(self, address, password, patience=0.0):
        self.parts, self.password, self.patience = urllib.parse.urlsplit(address), password, patience
        self.mine = threading.local()

    def ask(self, path, value, timeout=60.0):
        """Sends it again for `patience` seconds while nobody answers. So every request has to be safe to repeat."""
        until, pause = time.monotonic() + self.patience, 0.05
        while True:
            try:
                return self.once(path, canonical(value), timeout)
            except Away as error:
                if time.monotonic() + pause > until:
                    raise
                if pause == 1.6:
                    print(f"no answer yet, trying for {self.patience:g} s: {error}", file=sys.stderr, flush=True)
                time.sleep(pause)
                pause = min(pause * 2, 2.0)

    def once(self, path, body, timeout):
        link = getattr(self.mine, "link", None)
        self.mine.link = None
        for fresh in (False, True):
            if link is None:
                kind = http.client.HTTPSConnection if self.parts.scheme == "https" else http.client.HTTPConnection
                link, fresh = kind(self.parts.netloc, timeout=timeout), True
            try:
                if link.sock is None:
                    link.connect()
                    link.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                link.sock.settimeout(timeout)
                link.request("POST", self.parts.path + path, body, {"Authorization": f"Bearer {self.password}", "Content-Type": "application/json"})
                answer = link.getresponse()
                data = answer.read()
                break
            except (OSError, http.client.HTTPException) as error:
                link.close()
                link = None
                # A kept connection may have ended while nobody used it.
                if fresh:
                    raise Away(f"{self.parts.netloc}: {error}") from None
        if answer.status in (502, 503, 504):
            link.close()
            raise Away(f"{self.parts.netloc}: {data[:200].decode(errors='replace')}")
        self.mine.link = link
        try:
            value = json.loads(data)
        except ValueError:
            raise Away(f"{self.parts.netloc} didn't answer in JSON") from None
        if answer.status != 200:
            raise Refused(answer.status, value.get("error", "refused"))
        return value


class Server(ThreadingHTTPServer):
    """`answer(path, password, value)` gives each request's answer, or raises Refused or Away."""

    daemon_threads = True
    request_queue_size = 256

    def __init__(self, listen, answer, anywhere=False):
        host, _, port = listen.rpartition(":")
        at = ipaddress.ip_address(host.strip("[]"))
        if (at.is_global or at.is_unspecified or at.is_multicast) and not anywhere:
            raise SystemExit(f"{listen} may be open to the internet. Listen on 127.0.0.1 or on a private address")
        self.answer = answer
        super().__init__((host, int(port)), Handler)

    def handle_error(self, request, client_address):
        # When the other end goes away, that is no fault here.
        if not isinstance(sys.exception(), OSError):
            traceback.print_exc()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    wbufsize = -1
    timeout = 120

    def do_GET(self):
        self.say(200, {"ok": True}) if self.path == "/health" else self.say(404, {"error": "not here"})

    def do_POST(self):
        size = self.headers.get("Content-Length", "")
        if not size.isdigit() or int(size) > LARGEST:
            self.close_connection = True
            return self.say(413, {"error": "too large, or without a length"})
        body = self.rfile.read(int(size))
        if len(body) < int(size):
            self.close_connection = True
            return None
        try:
            value = json.loads(body)
            if not isinstance(value, dict):
                raise ValueError
        except ValueError:
            return self.say(400, {"error": "not a JSON object"})
        try:
            return self.say(200, self.server.answer(self.path, self.headers.get("Authorization", "").removeprefix("Bearer "), value))
        except Refused as error:
            return self.say(error.code, {"error": str(error)})
        except Away as error:
            return self.say(503, {"error": str(error)})
        except (KeyError, TypeError, AttributeError) as error:
            return self.say(400, {"error": f"a wrong or missing field: {error}"})

    def say(self, code, value):
        data = canonical(value)
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass
