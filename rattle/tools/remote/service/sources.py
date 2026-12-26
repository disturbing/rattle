# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Reads crates from their BUILD files, for the service. It refuses what it doesn't know, as that could change the proof."""
from pathlib import Path
import re

from common import sha256

KNOWN = {"name", "deps", "test_deps", "const_eval", "visibility", "o3"}
LIBRARY = ("//library/", "@rattle//library/")


def pinned(root):
    """The compiler that a checkout pins, as a commit, a SHA-256 or both, from the files in its top folder and in tools/.

    There it finds `…/releases/download/toolchain-COMMIT` and a line `compiler_sha=SHA256`.
    """
    commits, hashes = set(), set()
    for file in sorted(it for top in (Path(root), Path(root) / "tools") if top.is_dir() for it in top.iterdir() if it.is_file()):
        if file.stat().st_size < 1 << 20:
            text = file.read_text(errors="replace")
            commits |= set(re.findall(r"/releases/download/toolchain-([0-9a-f]{9,40})\b", text))
            hashes |= set(re.findall(r"(?m)^compiler_sha=([0-9a-f]{64})$", text))
    longest = max(commits, key=len, default="")
    if len(hashes) > 1 or not all(longest.startswith(it) for it in commits):
        raise SystemExit(f"this checkout names several compilers: {', '.join(sorted(commits | hashes))}. Choose one with --compiler")
    return [it for it in (longest, *hashes) if it]


class Checkout:
    def __init__(self, root):
        self.root, self.crates, self.content = Path(root).resolve(), {}, {}

    def crate(self, label):
        """The name of the crate that a label or a folder names."""
        if not label.startswith("//"):
            label = "//" + str(Path(label).resolve().relative_to(self.root))
        path, _, name = label.removeprefix("//").partition(":")
        at = self.root / path
        text = re.sub(r"(?m)^\s*#.*$", "", (at / "BUILD.bazel").read_text())
        found = {}
        for kind, body in re.findall(r"^rattle_(library|binary)\((.*?)^\)", text, re.M | re.S):
            found[re.search(r'^    name = "(\w+)"', body, re.M)[1]] = (kind, body)
        libraries = [it for it in found if found[it][0] == "library"]
        name = name or next((it for it in (at.name, *libraries[:1], *found) if it in found), "")
        if name not in found or (":" not in label and at.name not in found and len(libraries or found) != 1):
            raise SystemExit(f"{label} doesn't name one crate")
        kind, body = found[name]
        more = set(re.findall(r"^    (\w+) =", body, re.M)) - KNOWN
        if more:
            raise SystemExit(f"{label} has {', '.join(sorted(more))}, which this can't send yet")
        if name in self.crates:
            if self.crates[name]["at"] != at:
                raise SystemExit(f"two crates are named {name}")
            return name
        one = self.crates[name] = {"at": at, "kind": kind, "const_eval": bool(re.search(r"^    const_eval = True", body, re.M))}
        here = f"//{at.relative_to(self.root)}"
        for listed in ("deps", "test_deps"):
            labels = re.search(rf"^    {listed} = (?:\[([^\]]*)\],?$)?", body, re.M)
            if labels and labels[1] is None:
                raise SystemExit(f"{label}: `{listed}` has to be a plain list")
            labels = re.findall(r'"([^"]+)"', labels[1]) if labels else []
            one[listed] = [self.crate(here + it if it.startswith(":") else it) for it in labels if not it.startswith(LIBRARY)]
        one["files"] = {}
        for top, end in (("src", "*.rt"), ("specs", "*.antt"), ("proofs", "*.antt")):
            for file in sorted((at / top).rglob(end)):
                data = file.read_bytes()
                one["files"][str(file.relative_to(at))] = sha256(data)
                self.content[sha256(data)] = data
        return name

    def below(self, name, seen):
        for dep in self.crates[name]["deps"]:
            self.below(dep, seen)
        if name not in seen:
            seen.append(name)
        return seen

    def spec(self, name, tests=False):
        order = []
        for dep in self.crates[name]["test_deps"] if tests else []:
            self.below(dep, order)
        if name in order:
            raise SystemExit(f"{name} is below its own tests' crates, which this can't send yet")
        self.below(name, order)
        crates = [{"name": it} | {key: self.crates[it][key] for key in ("kind", "const_eval", "deps", "files")} for it in order]
        return {"crate": name, "tests": tests, "crates": crates}

    def specs(self, labels, tests=False):
        """The job of each of these crates, and those of all crates below, as a proof relies on what they promise."""
        named, wanted = [self.crate(label) for label in labels], []
        for name in named:
            self.below(name, wanted)
            for dep in self.crates[name]["test_deps"] if tests else []:
                self.below(dep, wanted)
        return [self.spec(name, tests and name in named) for name in wanted]
