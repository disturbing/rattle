#!/usr/bin/env python3
"""Names a compiler by the files that it is built from, and finds the one that main published under that name.

toolchain.py key                      the name of this commit's compiler
toolchain.py antt-key                 the name of its AnTT
toolchain.py checker-key              the name of its proof checker, which has fewer sources (rattle/compiler/cli/checker)
toolchain.py image-key SHIMS IMPORTS  the name of the image that `rattle link --image` joins the compiler to
toolchain.py pack COMMIT FOLDER       makes the files of a release from rattle/build, as build-rattle.sh leaves it
toolchain.py find REPOSITORY FOLDER [--may-be-missing]
                                      writes the release's manifest into FOLDER, and prints step outputs
toolchain.py fetch REPOSITORY TAG MANIFEST_SHA256 FOLDER
                                      downloads that release's files into FOLDER, and checks each sum

Only full.yml on main publishes, once a compiler has built itself twice to the same bytes. It is always a prerelease,
and its notes say what has passed with it since. `find` has GitHub check who published: the manifest
needs an attestation that full.yml signed at refs/heads/main. The manifest has the sum of every other file.
"""

import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]
# Change this when the meaning of a key changes.
FORMAT = 1
PREFIX = "compiler-"
WORKFLOW = ".github/workflows/full.yml"

# What bootstrap.sh reads when it is given a compiler. bazel/ and logic/ are here for the hashes that it computes.
COMPILER = [
    "antt",
    "rattle/antt",
    "rattle/bazel",
    "rattle/bootstrap",
    "rattle/bootstrap.sh",
    "rattle/compiler",
    "rattle/library",
    "rattle/logic",
    "x86-model",
]
ANTT = [
    "antt",
    "rattle/bazel/rust.bzl",
    "rattle/bootstrap/for-musl.sh",
    "rattle/bootstrap/image",
    "rattle/bootstrap/steps.sh",
]
IMAGE = ANTT + ["rattle/compiler/antt-facade"]
CRATES = ["compiler/cli/bootstrap", "compiler/cli/rattle", "compiler/cli/checker", "compiler/antt"]
CHECKER = "compiler/cli/checker"
# What the checker is built from under rattle/compiler/, beside the crates below it: the libraries that the listings of
# tables are computed from (generate_sources in rattle/bootstrap/steps.sh), what the image has, and the optimizer's profile.
CHECKER_ALSO = [
    "rattle/compiler/antt-facade",
    "rattle/compiler/backend/abi/tables",
    "rattle/compiler/cli/rattle/profile.txt",
    "rattle/compiler/cli/source-hash",
    "rattle/compiler/proving/logic-hashes",
]

# Each file of a release, with what it is unpacked and where the build leaves it, under rattle/.
FILES = {
    "rattle-linux-x86_64.gz": ("rattle", "build/rattle"),
    "rattle-checker-linux-x86_64.gz": ("rattle-checker", "build/rattle-checker"),
    "antt-linux-x86_64.gz": ("antt", "build/cargo/release/antt"),
    "image-linux-x86_64.gz": ("image", "build/cargo/x86_64-unknown-linux-musl/release/image"),
}


class Wrong(Exception):
    """An error for the person who reads the log."""


def is_unread(path):
    """Whether no step that compiles reads this file, so that a change of only proofs or tests keeps the compiler.

    A crate's code is compiled from its src/ alone: //bazel:rules.bzl gives those steps only `srcs` and interfaces,
    and Bazel's sandbox would hide any other file. Its contracts and proofs are read when it is proved.
    """
    parts = PurePosixPath(path).parts
    if parts[:2] == ("antt", "crates"):
        # Cargo compiles a crate's tests/ only for `cargo test`.
        return parts[3:4] == ("tests",)
    if parts[:2] == ("rattle", "bootstrap"):
        # Each of these folders builds something else out of the finished compiler.
        return path.endswith(".md") or parts[2] in ["linux-arm64", "macos", "release"]
    if parts[:2] not in [("rattle", "compiler"), ("rattle", "library"), ("rattle", "logic")]:
        return False
    if "src" in parts:
        parts = parts[: parts.index("src")]
        return "tests" in parts
    is_proof = path.endswith(".antt") and not {"specs", "lemmas", "proofs"}.isdisjoint(parts)
    return "tests" in parts or path.endswith(".md") or (is_proof and parts[1] != "logic")


def tree(root):
    """Each file of the commit, with its mode and its hash."""
    listed = subprocess.run(["git", "-C", root, "ls-tree", "-r", "-z", "HEAD"], check=True, capture_output=True).stdout
    files = {}
    for line in listed.decode("utf-8", "surrogateescape").split("\0"):
        if line:
            about, path = line.split("\t", 1)
            mode, _, blob = about.split(" ")
            files[path] = (mode, blob)
    return files


def selected(files, roots, leaving_out, read_link):
    """The files under these roots, and all that a link among them leads to."""
    missing = [root for root in roots if not any(it == root or it.startswith(root + "/") for it in files)]
    if missing:
        raise Wrong(f"these are gone, so toolchain.py needs a review: {' '.join(missing)}")

    def under(root):
        return [it for it in files if it == root or it.startswith(root + "/")]

    found = {it for root in roots for it in under(root) if not leaving_out(it)}
    waiting = sorted(found)
    while waiting:
        path = waiting.pop()
        if files[path][0] != "120000":
            continue
        target = os.path.normpath(os.path.join(os.path.dirname(path), read_link(path)))
        reached = under(target)
        if not reached:
            # A link may lead through another one, as in antt/lib/std.
            parents = [str(it) for it in PurePosixPath(target).parents if files.get(str(it), ("",))[0] == "120000"]
            if not parents:
                raise Wrong(f"{path} links to {target}, which the commit lacks")
            reached = parents
        # The link says that its target is read, whatever the target's folder is called.
        new = set(reached) - found
        found |= new
        waiting += new
    return sorted(found)


def dependencies(rattle, crate):
    """Like the function of this name in rattle/bootstrap/steps.sh."""
    text = (rattle / crate.partition(":")[0] / "BUILD.bazel").read_text(encoding="utf-8")
    core = [] if crate == "library/core" else ["library/core"]
    return core + re.findall(r'^ *(?:deps = \[)?"//([^"]*)', text, re.MULTILINE)


def crates_below(root, crates):
    waiting, seen = list(crates), set()
    while waiting:
        crate = waiting.pop()
        if crate not in seen:
            seen.add(crate)
            waiting += dependencies(root / "rattle", crate)
    return seen


def check_crates(root, leaving_out):
    """Fails if the compiler has a crate whose sources the key would leave out."""
    for crate in sorted(crates_below(root, CRATES)):
        folder = "rattle/" + crate.partition(":")[0]
        if not any(folder.startswith(it + "/") for it in COMPILER) or leaving_out(folder + "/src/lib.rt"):
            raise Wrong(f"the compiler has the crate //{crate}, whose sources toolchain.py leaves out")


def key(roots, leaving_out=lambda path: False, more=(), root=ROOT):
    files = tree(root)
    lines = [f"format {FORMAT}", *more]
    for path in selected(files, roots, leaving_out, lambda it: os.readlink(root / it)):
        mode, blob = files[path]
        lines.append(f"{mode} {blob} {path}")
    return hashlib.sha256("\n".join(lines).encode("utf-8", "surrogateescape")).hexdigest()


def compiler_key(root=ROOT):
    check_crates(root, is_unread)
    return key(COMPILER, is_unread, root=root)


def checker_key(root=ROOT):
    """Of rattle/compiler/ it has only what the checker is built from. The rest is as in the compiler's key."""
    crates = {"rattle/" + it.partition(":")[0] for it in crates_below(root, [CHECKER])}

    def leaving_out(path):
        if is_unread(path):
            return True
        if not path.startswith("rattle/compiler/") or any(path == it or path.startswith(it + "/") for it in CHECKER_ALSO):
            return False
        return not any(path == f"{it}/BUILD.bazel" or path.startswith(f"{it}/src/") for it in crates)

    return key(COMPILER, leaving_out, more=["checker"], root=root)


def image_key(shims, imports, root=ROOT):
    return key(IMAGE, is_unread, more=[f"shims {sum_of(shims)}", f"imports {sum_of(imports)}"], root=root)


def sum_of(path):
    total = hashlib.sha256()
    with open(path, "rb") as file:
        while part := file.read(1 << 20):
            total.update(part)
    return total.hexdigest()


def pack(commit, folder, root=ROOT):
    build = root / "rattle/build"
    folder.mkdir(parents=True)
    sums = {}
    for name, (_, place) in FILES.items():
        source = root / "rattle" / place
        with source.open("rb") as plain, (folder / name).open("wb") as raw:
            # Without a name and a time, equal files give equal archives.
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as packed:
                shutil.copyfileobj(plain, packed)
        sums[name] = {"sha256": sum_of(folder / name), "unpacked": sum_of(source)}
    manifest = {
        "format": FORMAT,
        "commit": commit,
        "compiler_key": compiler_key(root),
        "checker_key": checker_key(root),
        "antt_key": key(ANTT, is_unread, root=root),
        "image_key": image_key(build / "stage2/antt.shims", build / "stage2/rattle.imports", root),
        "files": sums,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    names = [*FILES, "manifest.json"]
    lines = [f"{sum_of(folder / it)}  {it}\n" for it in names]
    (folder / "SHA256SUMS").write_text("".join(lines), encoding="utf-8")


def tag_of(name):
    return PREFIX + name[:16]


def gh(*arguments):
    done = subprocess.run(["gh", *arguments], capture_output=True, text=True, check=False)
    if done.returncode:
        raise Wrong(f"gh {' '.join(arguments[:3])} failed: {done.stderr.strip()}")
    return done.stdout


def find(repository, folder, wanted, run=gh):
    """The tag of the release for this key, or else of the newest one. None if there is no release at all."""
    listed = run("api", "--paginate", f"repos/{repository}/releases?per_page=100",
                 "--jq", ".[] | select(.draft | not) | [.published_at, .tag_name] | @tsv")
    releases = sorted(line.split("\t") for line in listed.splitlines())
    releases = [tag for _, tag in releases if tag.startswith(PREFIX)]
    if not releases:
        return None
    tag = tag_of(wanted) if tag_of(wanted) in releases else releases[-1]

    folder.mkdir(parents=True, exist_ok=True)
    run("release", "download", tag, "--repo", repository, "--pattern", "manifest.json", "--dir", str(folder))
    run("attestation", "verify", str(folder / "manifest.json"), "--repo", repository,
        "--signer-workflow", f"{repository}/{WORKFLOW}", "--source-ref", "refs/heads/main", "--deny-self-hosted-runners")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if manifest["format"] != FORMAT or tag != tag_of(manifest["compiler_key"]):
        raise Wrong(f"the manifest of release {tag} is for another compiler")
    return tag


def download(url, path):
    with urllib.request.urlopen(url, timeout=60) as response, path.open("wb") as file:
        shutil.copyfileobj(response, file)


def fetch(repository, tag, manifest_sum, folder, get=download):
    folder.mkdir(parents=True, exist_ok=True)

    def take(name, wanted):
        get(f"https://github.com/{repository}/releases/download/{tag}/{name}", folder / name)
        if sum_of(folder / name) != wanted:
            raise Wrong(f"{name} of release {tag} hasn't the SHA-256 {wanted}")

    take("manifest.json", manifest_sum)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for name, sums in manifest["files"].items():
        # A release from before the proof checker was a program of its own has none, and keep-checker.sh says so.
        unpacked, _ = FILES[name]
        take(name, sums["sha256"])
        with gzip.open(folder / name) as packed, (folder / unpacked).open("wb") as plain:
            shutil.copyfileobj(packed, plain)
        if sum_of(folder / unpacked) != sums["unpacked"]:
            raise Wrong(f"{unpacked} of release {tag} hasn't the SHA-256 {sums['unpacked']}")
        (folder / unpacked).chmod(0o755)
        (folder / name).unlink()


def main(words):
    match words:
        case ["key"]:
            print(compiler_key())
        case ["checker-key"]:
            print(checker_key())
        case ["antt-key"]:
            print(key(ANTT, is_unread))
        case ["image-key", shims, imports]:
            print(image_key(shims, imports))
        case ["pack", commit, folder]:
            pack(commit, Path(folder))
        case ["find", repository, folder, *options] if options in ([], ["--may-be-missing"]):
            wanted = compiler_key()
            tag = find(repository, Path(folder), wanted)
            if not tag and not options:
                raise Wrong("no compiler is published yet. Start the workflow `full` on main by hand. "
                            "It builds the first one from the pinned seed, and publishes it before it runs the tests")
            print(f"key={wanted}")
            print(f"tag={tag or ''}")
            print(f"manifest_sha256={sum_of(Path(folder) / 'manifest.json') if tag else ''}")
            print(f"same={'true' if tag == tag_of(wanted) else 'false'}")
        case ["fetch", repository, tag, manifest_sum, folder]:
            fetch(repository, tag, manifest_sum, Path(folder))
        case _:
            raise Wrong(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Wrong as error:
        sys.exit(f"error: {error}")
