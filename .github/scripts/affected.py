#!/usr/bin/env python3
"""affected.py BASE [HEAD]: prints a Bazel query for the tests that a changed compiler has to pass in a pull request.
affected.py --wasm BASE [HEAD]: prints whether the change reaches the wasm32 backend's own AnTT project (wasm-check.sh).

Every action has the compiler as an input, so when that changes, Bazel's cache has no result for any test or proof.
All of them take hours. This picks:

- SMOKE, a fixed suite,
- the tests and the compiler's proofs in each Bazel package that the change touches,
- for a package of the compiler or the library, those of the crates that name it, since they rely on its contracts, and
- all of the compiler's proofs, if the change is in what checks proofs. A tactic that proves less breaks any crate.

full.yml runs the others on main, within the hour. When the compiler is the published one, ci.yml doesn't use this:
it asks for every test and proof, and Bazel runs those whose inputs changed.
"""

import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]

# What it accepts and proves, what it has to reject, and the code that it makes, at every level.
SMOKE = [
    "//library/core/...",
    "//tests/errors/...",
    "//tests/first_programs/...",
    "//tests/language/...",
    "//tests/programs/cat/...",
    "//tests/programs/hello/...",
    "//tests/runner/...",
    # These run the whole compiler on small programs, so Bazel knows of no crate that they test.
    "//compiler/backend/tests/...",
    "//tests/unproved/...",
]
# What checks each crate's proofs. The other crates of AnTT are its command line and its language server.
PROVING = ["antt/crates", "antt/kernels", "antt/lib", "rattle/logic"]
NOT_PROVING = ["antt/crates/antt-cli", "antt/crates/antt-lsp"]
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


def is_proving(files):
    """Whether one of them may change what counts as a proof, or what a tactic finds."""
    def under(path, folders):
        return any(PurePosixPath(path).is_relative_to(it) for it in folders)

    return any(under(it, PROVING) and not under(it, NOT_PROVING) and "tests" not in PurePosixPath(it).parts
               and not it.endswith(".md") for it in files)


def reaches_wasm(files, rattle):
    """It mounts libraries from all over the tree, so any AnTT file of rattle/ counts, and what its mounts are made from."""
    made_from, folder = set(), {}
    for line in (rattle / "bootstrap/mounts/sources").read_text(encoding="utf-8").splitlines():
        crate, kind, path, *_ = line.split()
        if kind == "folder":
            folder[crate] = path
        else:
            made_from.add(f"rattle/{folder[crate]}/{path}")
    roots = ("rattle/compiler/backend/wasm/", "rattle/bootstrap/mounts/", "rattle/bootstrap/macos/generate_mounts.py",
             "antt/Cargo", "antt/rust-toolchain.toml", ".github/scripts/wasm-check.sh")
    return is_proving(files) or any(
        it.startswith(roots) or it in made_from or it.endswith("/antt-project.json")
        or (it.startswith("rattle/") and it.endswith(".antt")) for it in files)


def query(names, proving=False):
    def without_manual(targets):
        # A query lists these, though `bazel test //...` skips them. Some need gigabytes, or a processor that the
        # machine may lack. The compiler's proofs have the tag too, and //compiler:proved lists those.
        return f"(tests({targets}) except attr(tags, '\\bmanual\\b', tests({targets})))"

    runs = f"({without_manual('//...')} union tests(//compiler:proved))"
    parts = [without_manual(it) for it in SMOKE]
    if names:
        parts.append(f"(({runs} intersect ({' union '.join(f'//{it}:*' for it in names)})) except set({' '.join(WHOLE)}))")
    for top in ["compiler", "library"]:
        touched = [it for it in names if it.split("/")[0] == top]
        if touched:
            # Two steps: the crate that names this one, and that crate's test.
            targets = " union ".join(f"//{it}:*" for it in touched)
            parts.append(f"(({runs} intersect rdeps(//{top}/..., {targets}, 2)) except set({' '.join(WHOLE)}))")
    if proving:
        parts.append(f"(tests(//compiler:proved) except set({' '.join(WHOLE)}))")
    return " union ".join(parts)


if __name__ == "__main__":
    only_wasm = sys.argv[1:2] == ["--wasm"]
    commits = sys.argv[2:] if only_wasm else sys.argv[1:]
    if len(commits) not in (1, 2):
        sys.exit(__doc__)
    files = changed(*(commits if len(commits) == 2 else [*commits, "HEAD"]))
    if only_wasm:
        print("true" if reaches_wasm(files, ROOT / "rattle") else "false")
        sys.exit()
    found, proving = packages(files, ROOT / "rattle"), is_proving(files)
    print(f"Changed packages: {' '.join('//' + it for it in found) or 'none'}", file=sys.stderr)
    if proving:
        print("It changes what checks proofs, so all of the compiler's proofs run.", file=sys.stderr)
    print(query(found, proving))
