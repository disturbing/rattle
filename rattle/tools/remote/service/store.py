# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Where sources and results are kept: a folder, or a bucket with Amazon's S3 interface, such as Cloudflare R2.

One setting picks it: `file:/some/folder`, `http://HOST` for a server that takes GET, HEAD, PUT and DELETE and needs no key
(in Cloudflare's container that is the Worker, which has the bucket), or `s3://BUCKET/PREFIX?endpoint=https://ACCOUNT.r2.cloudflarestorage.com`.
The bucket's key comes from the environment: PROOF_STORE_KEY_ID and PROOF_STORE_SECRET. Only fronts have it.

**Nothing here is trusted.** Whoever reads a source compares its hash, and whoever reads a result its signature.
"""
import datetime
import hashlib
import hmac
import http.client
import os
from pathlib import Path
import threading
import urllib.parse

from common import Away


class Folder:
    def __init__(self, folder):
        self.folder = Path(folder)

    def path(self, name):
        kind, _, key = name.partition("/")
        return self.folder / kind / key[:2] / key

    def get(self, name):
        try:
            return self.path(name).read_bytes()
        except FileNotFoundError:
            return None

    def has(self, name):
        return self.path(name).is_file()

    def put(self, name, data):
        path = self.path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        # A file appears whole or not at all.
        new = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}")
        new.write_bytes(data)
        new.replace(path)

    def drop(self, name):
        self.path(name).unlink(missing_ok=True)


def signature(secret, date, region, text):
    key = b"AWS4" + secret.encode()
    for part in (date, region, "s3", "aws4_request", text):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    return key.hex()


def authorization(method, path, headers, digest, key_id, secret, region):
    """Amazon's signature, version 4. `headers` has all that are signed, in lower case."""
    names = ";".join(sorted(headers))
    lines = "".join(f"{name}:{headers[name]}\n" for name in sorted(headers))
    asked = "\n".join([method, urllib.parse.quote(path), "", lines, names, digest])
    stamp = headers["x-amz-date"]
    scope = f"{stamp[:8]}/{region}/s3/aws4_request"
    text = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(asked.encode()).hexdigest()])
    return f"AWS4-HMAC-SHA256 Credential={key_id}/{scope},SignedHeaders={names},Signature={signature(secret, stamp[:8], region, text)}"


class Bucket:
    def __init__(self, address, key_id, secret):
        parts = urllib.parse.urlsplit(address)
        asked = dict(urllib.parse.parse_qsl(parts.query))
        self.endpoint, self.region = urllib.parse.urlsplit(asked.pop("endpoint")), asked.pop("region", "auto")
        if asked or self.endpoint.scheme not in ("http", "https") or not parts.netloc:
            raise SystemExit("the store has to be like s3://BUCKET/PREFIX?endpoint=https://HOST")
        if not key_id or not secret:
            raise SystemExit("PROOF_STORE_KEY_ID and PROOF_STORE_SECRET have to be set for this store")
        self.base = "/" + "/".join(it for it in (parts.netloc, parts.path.strip("/")) if it)
        self.key_id, self.secret, self.mine = key_id, secret, threading.local()

    def headers(self, method, path, data):
        digest = hashlib.sha256(data).hexdigest()
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        headers = {"host": self.endpoint.netloc, "x-amz-content-sha256": digest, "x-amz-date": stamp}
        return headers | {"authorization": authorization(method, path, headers, digest, self.key_id, self.secret, self.region)}

    def ask(self, method, name, data=b""):
        path = f"{self.base}/{name}"
        for last in (False, True):
            headers = self.headers(method, path, data)
            link = getattr(self.mine, "link", None)
            if link is None:
                kind = http.client.HTTPSConnection if self.endpoint.scheme == "https" else http.client.HTTPConnection
                link = self.mine.link = kind(self.endpoint.netloc, timeout=30)
            try:
                link.request(method, urllib.parse.quote(path), data, headers)
                answer = link.getresponse()
                body = answer.read()
            except (OSError, http.client.HTTPException) as error:
                link.close()
                self.mine.link = None
                if last:
                    raise Away(f"the store doesn't answer: {error}") from None
                continue
            if answer.status >= 500 and not last:
                continue
            return answer.status, body
        raise AssertionError

    def good(self, method, name, data=b"", missing=False):
        status, body = self.ask(method, name, data)
        if status == 404 and missing:
            return None
        if status not in (200, 204):
            raise Away(f"the store answered {status} to {method}: {body[:200].decode(errors='replace')}")
        return body

    def get(self, name):
        return self.good("GET", name, missing=True)

    def has(self, name):
        return self.good("HEAD", name, missing=True) is not None

    def put(self, name, data):
        self.good("PUT", name, data)

    def drop(self, name):
        self.good("DELETE", name, missing=True)


class Plain(Bucket):
    """The same requests without a signature."""

    def __init__(self, address):
        self.endpoint, self.base, self.mine = urllib.parse.urlsplit(address), "", threading.local()

    def headers(self, method, path, data):
        return {}


def open_store(address):
    if address.startswith("http://"):
        return Plain(address)
    if address.startswith("file:"):
        return Folder(address.removeprefix("file:"))
    if address.startswith("s3://"):
        return Bucket(address, os.environ.get("PROOF_STORE_KEY_ID"), os.environ.get("PROOF_STORE_SECRET"))
    raise SystemExit("the store has to start with file:, http:// or s3://")
