#!/usr/bin/env python3
"""affected.py PUBLISHED OWN BASE [HEAD]: writes two Bazel queries, for the tests of a pull request that changes the compiler.
affected.py --wasm BASE [HEAD]: prints whether the change reaches the wasm32 backend's own AnTT project (wasm-check.sh).

Every action has the compiler as an input, so when that changes, Bazel's cache has no result for any test or proof.
All of them take hours. So the light check of a pull request, and of the train, has two parts:

- PUBLISHED runs with the compiler that main published last, so what hasn't changed comes from the cache. It has the
  tests and the proofs of each package of the compiler and the library that the change touches, and the tests, without
  proofs, of the crates that name one.
- OWN runs with the compiler that the change makes. It has SMOKE, a small fixed suite, and the tests in each other
  package that the change touches.

full.yml runs all the others on main, within the hour. When the compiler is the published one, ci.yml doesn't use this:
it asks for every test and proof, and Bazel runs those whose inputs changed.
"""

import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]

# The first three run the whole compiler on small programs, so Bazel knows of no crate that they test: what it has to
# reject, and the code that it makes. The last is a proof. A program that has one would bring in all of std's too.
SMOKE = [
    "//compiler/backend/tests/...",
    "//tests/errors/...",
    "//tests/unproved/...",
    "//library/core:core_test",
]
SOURCES = ["compiler", "library"]
# Each needs the theorem of every crate below it, so it proves the whole compiler. That is for full.yml: the crates
# themselves have a test each.
WHOLE = ["//compiler/cli/bootstrap:bootstrap_verdict_test", "//compiler/cli/rattle:rattle_verdict_test"]
# Its targets take files only from other packages. A deeper file that has no package of its own is in no target.
WITHOUT_FILES = "compiler"
# These have no package of this workspace (rattle/REPO.bazel), or no package at all.
OUTSIDE = ["third_party/couplet/cases", "third_party/couplet/examples", "tests/outside"]


def changed(base, head, root=ROOT):
    # A renamed file counts in both of its places.
    words = ["git", "-C", root, "diff", "--name-only", "--no-renames", "-z", base, head]
    listed = subprocess.run(words, check=True, capture_output=True).stdout
    return [it for it in listed.decode("utf-8", "surrogateescape").split("\0") if it]


def package(path, rattle):
    """The package of a file, or None."""
    for folder in PurePosixPath(path).parents:
        if any(folder.is_relative_to(it) for it in OUTSIDE):
            return None
        if (rattle / folder / "BUILD.bazel").is_file():
            if str(folder) == WITHOUT_FILES and PurePosixPath(path).parent != folder:
                return None
            return "" if str(folder) == "." else str(folder)
    return None


def packages(files, rattle):
    inside = [it.removeprefix("rattle/") for it in files if it.startswith("rattle/")]
    # The top package has only the compiler itself.
    return sorted({it for it in (package(path, rattle) for path in inside) if it})


def reaches_wasm(files):
    """Whether it changes the project itself. It mounts libraries from all over the tree too: full.yml checks it with those."""
    roots = ("rattle/compiler/backend/wasm/", "rattle/bootstrap/mounts/", ".github/scripts/wasm-check.sh")
    return any(it.startswith(roots) and (it.endswith((".antt", ".sh", "antt-project.json")) or "/mounts/" in it) for it in files)


def without_manual(targets):
    # A query lists these, though `bazel test //...` skips them. Some need gigabytes, or a processor that the
    # machine may lack. The compiler's proofs have the tag too, and //compiler:proved lists those.
    return f"(tests({targets}) except attr(tags, '\\bmanual\\b', tests({targets})))"


def inside(names):
    runs = f"({without_manual('//...')} union tests(//compiler:proved))"
    return f"(({runs} intersect ({' union '.join(f'//{it}:*' for it in names)})) except set({' '.join(WHOLE)}))"


def queries(names):
    """For the published compiler, and for the change's own. The first is None if there is nothing to ask for."""
    sources = [it for it in names if it.split("/")[0] in SOURCES]
    others = [it for it in names if it not in sources]
    published = [inside(sources)] if sources else []
    for top in SOURCES:
        touched = " union ".join(f"//{it}:*" for it in sources if it.split("/")[0] == top)
        if touched:
            # Two steps: the crate that names this one, and that crate's test.
            near = f"({without_manual('//...')} intersect rdeps(//{top}/..., {touched}, 2))"
            published.append(f"({near} except kind('_(theorem|verdict)_test rule', {near}))")
    own = [without_manual(it) for it in SMOKE] + ([inside(others)] if others else [])
    return " union ".join(published) or None, " union ".join(own)


if __name__ == "__main__":
    only_wasm = sys.argv[1:2] == ["--wasm"]
    outputs, commits = ([], sys.argv[2:]) if only_wasm else (sys.argv[1:3], sys.argv[3:])
    if len(commits) not in (1, 2):
        sys.exit(__doc__)
    files = changed(*(commits if len(commits) == 2 else [*commits, "HEAD"]))
    if only_wasm:
        print("true" if reaches_wasm(files) else "false")
        sys.exit()
    found = packages(files, ROOT / "rattle")
    print(f"Changed packages: {' '.join('//' + it for it in found) or 'none'}", file=sys.stderr)
    for path, text in zip(outputs, queries(found), strict=True):
        # `set()` is the query for nothing.
        Path(path).write_text((text or "set()") + "\n", encoding="utf-8")
