#!/usr/bin/env python3
"""Tests what decides which compiler, tests and shared results CI takes: toolchain.py, affected.py, bazel-cache.sh,
workflow_rules.py, known_failures.py, issues.py, train.py, release_check.py, public-cache.py
and the last jobs of ci.yml and release-check.yml."""

import base64
import contextlib
import copy
import gzip
import hashlib
import http.server
import importlib.util
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


toolchain, affected, rules, known, issues, train, release, public = (
    load(it) for it in ["toolchain", "affected", "workflow_rules", "known_failures", "issues", "train", "release_check", "public-cache"])


class Tree(unittest.TestCase):
    """A repository of its own for each test."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.git("init", "--quiet")

    def git(self, *words):
        own = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
        who = ["-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
        done = subprocess.run(["git", "-C", self.root, *who, *words], check=True, capture_output=True, env=os.environ | own)
        return done.stdout.decode().strip()

    def write(self, files):
        for path, text in files.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")

    def commit(self, files):
        self.write(files)
        self.git("add", "--all")
        self.git("commit", "--quiet", "--message", "a change")
        return self.git("rev-parse", "HEAD")


class Keys(Tree):
    def setUp(self):
        super().setUp()
        deps = '    deps = ["//compiler/base"],\n'
        self.write({
            "antt/crates/a/src/lib.rs": "",
            "antt/lib/std/Bool.antt": "",
            "rattle/antt/BUILD.bazel": "",
            "rattle/bazel/rust.bzl": "",
            "rattle/bootstrap.sh": "",
            "rattle/bootstrap/cargo.sh": "",
            "rattle/bootstrap/for-musl.sh": "",
            "rattle/bootstrap/image/main.rs": "",
            "rattle/bootstrap/steps.sh": "",
            "rattle/compiler/antt/BUILD.bazel": "",
            "rattle/compiler/antt-facade/src/lib.rs": "",
            "rattle/compiler/base/BUILD.bazel": "",
            "rattle/compiler/base/src/lib.rt": "",
            "rattle/compiler/cli/bootstrap/BUILD.bazel": "",
            "rattle/compiler/cli/rattle/BUILD.bazel": deps,
            "rattle/library/core/BUILD.bazel": "",
            "rattle/logic/sep/src/Lib.antt": "",
            "rattle/third_party/one.rt": "",
            "x86-model/X86.antt": "",
        })
        os.symlink("../../../third_party/one.rt", self.root / "rattle/compiler/base/src/one.rt")
        os.symlink("../../antt/lib", self.root / "rattle/antt/lib")
        self.commit({})
        self.first = self.key()

    def key(self):
        return toolchain.compiler_key(self.root)

    def test_what_no_compiling_step_reads_keeps_the_key(self):
        for path in [
            "antt/crates/a/tests/new.rs",
            "rattle/bootstrap/macos/new.py",
            "rattle/compiler/base/README.md",
            "rattle/compiler/base/proofs/New.antt",
            "rattle/compiler/base/specs/New.antt",
            "rattle/compiler/base/tests/src/lib.rt",
            "rattle/library/core/lemmas/New.antt",
            "rattle/tests/new.rt",
            "rattle/third_party/two.rt",
            "README.md",
        ]:
            with self.subTest(path):
                self.commit({path: "new"})
                self.assertEqual(self.key(), self.first)

    def test_what_a_compiling_step_reads_changes_the_key(self):
        before = self.first
        for path in [
            "antt/crates/a/src/lib.rs",
            "antt/lib/std/Bool.antt",
            "rattle/bootstrap/cargo.sh",
            "rattle/bootstrap/image/windows/host.rs",
            "rattle/bootstrap/steps.sh",
            "rattle/compiler/base/BUILD.bazel",
            "rattle/compiler/base/src/lib.rt",
            "rattle/compiler/base/src/specs/triples.rt",
            "rattle/compiler/base/src/tests.rt",
            "rattle/compiler/cli/rattle/profile.txt",
            "rattle/logic/sep/src/Lib.antt",
            "rattle/logic/sep/specs/New.antt",
            "rattle/third_party/one.rt",
            "x86-model/X86.antt",
        ]:
            with self.subTest(path):
                self.commit({path: "new"})
                self.assertNotEqual(self.key(), before)
                before = self.key()

    def test_a_crate_that_the_key_leaves_out_is_an_error(self):
        self.commit({
            "rattle/compiler/cli/rattle/BUILD.bazel": '    deps = ["//compiler/base/tests/odd"],\n',
            "rattle/compiler/base/tests/odd/BUILD.bazel": "",
        })
        with self.assertRaisesRegex(toolchain.Wrong, "compiler/base/tests/odd"):
            self.key()

    def test_a_folder_that_is_gone_is_an_error(self):
        self.git("rm", "-r", "--quiet", "x86-model")
        self.commit({})
        with self.assertRaisesRegex(toolchain.Wrong, "x86-model"):
            self.key()

    def test_the_image_has_its_own_key(self):
        self.write({"shims": "a", "imports": "b"})
        first = toolchain.image_key(self.root / "shims", self.root / "imports", self.root)
        self.commit({"rattle/compiler/base/src/lib.rt": "new"})
        self.assertEqual(toolchain.image_key(self.root / "shims", self.root / "imports", self.root), first)
        self.write({"imports": "c"})
        self.assertNotEqual(toolchain.image_key(self.root / "shims", self.root / "imports", self.root), first)

    def test_the_keys_of_antt_and_the_image_have_what_cargo_reads(self):
        self.write({"shims": "a", "imports": "b"})

        def keys():
            antt = toolchain.key(toolchain.ANTT, toolchain.is_unread_by_cargo, root=self.root)
            return antt, toolchain.image_key(self.root / "shims", self.root / "imports", self.root)

        before = keys()
        for path, antt, image in [
            ("rattle/bootstrap/steps.sh", False, False),
            ("rattle/bootstrap/image/windows/host.rs", False, False),
            ("rattle/bootstrap/image/windows/.cargo/config.toml", False, False),
            ("antt/crates/a/tests/new.rs", False, False),
            ("rattle/compiler/base/src/lib.rt", False, False),
            ("rattle/compiler/antt-facade/src/lib.rs", False, True),
            ("rattle/bootstrap/cargo.sh", True, True),
            ("rattle/bootstrap/for-musl.sh", True, True),
            ("rattle/bootstrap/image/main.rs", True, True),
            ("rattle/bootstrap/image/windows.rs", True, True),
            ("rattle/bazel/rust.bzl", True, True),
            ("antt/crates/a/src/lib.rs", True, True),
            ("antt/.cargo/config.toml", True, True),
        ]:
            with self.subTest(path):
                self.commit({path: "changed"})
                after = keys()
                self.assertEqual((after[0] != before[0], after[1] != before[1]), (antt, image))
                before = after

    def release(self):
        for name, (_, place) in toolchain.FILES.items():
            self.write({f"rattle/{place}": f"the program in {name}"})
        self.write({"rattle/build/stage2/antt.shims": "", "rattle/build/stage2/rattle.imports": ""})
        folder = self.root / "release"
        toolchain.pack("c0ffee", folder, self.root)
        return folder

    def test_a_release_comes_back_as_it_was_packed(self):
        folder = self.release()
        subprocess.run(["shasum", "-a", "256", "--check", "SHA256SUMS"], cwd=folder, check=True, capture_output=True)

        def get(url, path):
            path.write_bytes((folder / url.rpartition("/")[2]).read_bytes())

        there, total = self.root / "there", toolchain.sum_of(folder / "manifest.json")
        toolchain.fetch("o/r", "compiler-1", total, there, get)
        self.assertEqual((there / "antt").read_text(), "the program in antt-linux-x86_64.gz")
        self.assertTrue(os.access(there / "rattle", os.X_OK))

        with self.assertRaisesRegex(toolchain.Wrong, "manifest.json"):
            toolchain.fetch("o/r", "compiler-1", "0" * 64, there, get)
        (folder / "rattle-linux-x86_64.gz").write_bytes(gzip.compress(b"forged"))
        with self.assertRaisesRegex(toolchain.Wrong, "rattle-linux-x86_64.gz"):
            toolchain.fetch("o/r", "compiler-1", total, there, get)


class Finding(unittest.TestCase):
    OLD, NEW = "a" * 64, "b" * 64

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.calls = []

    def find(self, wanted, listed, manifest_key=None, attested=True):
        def gh(*words):
            self.calls.append(words)
            if words[0] == "api":
                return listed
            if words[:2] == ("release", "download"):
                key = manifest_key or {toolchain.tag_of(it): it for it in (self.OLD, self.NEW)}[words[2]]
                manifest = {"format": toolchain.FORMAT, "compiler_key": key}
                (self.folder / "manifest.json").write_text(json.dumps(manifest))
            if words[0] == "attestation" and not attested:
                raise toolchain.Wrong("no attestation")
            return ""

        return toolchain.find("o/r", self.folder, wanted, gh)

    # GitHub may list them in any order.
    LISTED = (f"2026-12-02T00:00:00Z\tcompiler-{'b' * 16}\n2026-12-03T00:00:00Z\ttoolchain-1\n"
              f"2026-12-01T00:00:00Z\tcompiler-{'a' * 16}\n")

    def test_it_takes_the_one_for_these_sources_or_else_the_newest(self):
        self.assertEqual(self.find(self.OLD, self.LISTED), "compiler-" + "a" * 16)
        self.assertEqual(self.find("c" * 64, self.LISTED), "compiler-" + "b" * 16)
        self.assertIsNone(self.find(self.OLD, "2026-12-03T00:00:00Z\ttoolchain-1\n"))

    def test_it_takes_none_that_main_did_not_attest(self):
        self.find(self.OLD, self.LISTED)
        words = next(it for it in self.calls if it[0] == "attestation")
        for option, value in [("--source-ref", "refs/heads/main"), ("--signer-workflow", "o/r/.github/workflows/full.yml")]:
            self.assertEqual(words[words.index(option) + 1], value)
        self.assertIn("--deny-self-hosted-runners", words)
        with self.assertRaises(toolchain.Wrong):
            self.find(self.OLD, self.LISTED, attested=False)
        with self.assertRaisesRegex(toolchain.Wrong, "another compiler"):
            self.find(self.OLD, self.LISTED, manifest_key=self.NEW)


class Affected(Tree):
    def test_it_names_the_packages_of_changed_files(self):
        base = self.commit({
            "rattle/BUILD.bazel": "",
            "rattle/compiler/a/BUILD.bazel": "",
            "rattle/compiler/a/src/lib.rt": "text that git sees again after a rename",
            "rattle/compiler/b/BUILD.bazel": "",
            "rattle/tests/outside/BUILD.bazel": "",
        })
        self.git("mv", "rattle/compiler/a/src/lib.rt", "rattle/compiler/b/lib.rt")
        head = self.commit({"rattle/README.md": "", "rattle/tests/outside/BUILD.bazel": "new", "antt/lib.rs": ""})
        files = affected.changed(base, head, self.root)
        self.assertEqual(affected.packages(files, self.root / "rattle"), ["compiler/a", "compiler/b"])

    def test_a_file_in_no_target_picks_nothing(self):
        self.write({"rattle/compiler/BUILD.bazel": "", "rattle/compiler/a/BUILD.bazel": ""})
        files = ["rattle/compiler/wasm/proofs/A.antt", "rattle/compiler/a/src/deep/b.rt"]
        self.assertEqual(affected.packages(files, self.root / "rattle"), ["compiler/a"])
        self.assertEqual(affected.packages(["rattle/compiler/BUILD.bazel"], self.root / "rattle"), ["compiler"])

    def test_what_reaches_the_wasm_project(self):
        for path, wanted in [("rattle/compiler/backend/wasm/tools/a.sh", True), ("rattle/compiler/backend/wasm/backend/src/A.antt", True),
                             ("rattle/bootstrap/mounts/sources", True), ("rattle/compiler/backend/wasm/codegen/src/lib.rt", False),
                             ("rattle/compiler/a/specs/A.antt", False), ("antt/lib/std/Bool.antt", False), ("rattle/docs/a.md", False)]:
            self.assertEqual(affected.reaches_wasm([path]), wanted, path)

    def test_the_published_compiler_proves_only_what_changed(self):
        self.assertIsNone(affected.queries([])[0])
        self.assertIsNone(affected.queries(["tests/files"])[0])
        published, own = affected.queries(["compiler/a", "library/std", "tests/files"])
        self.assertIn("union tests(//compiler:proved)) intersect (//compiler/a:* union //library/std:*))", published)
        for near in ["rdeps(//compiler/..., //compiler/a:*, 2)", "rdeps(//library/..., //library/std:*, 2)"]:
            self.assertIn(near, published)
        self.assertEqual(published.count("except kind('_(theorem|verdict)_test rule'"), 2)
        self.assertNotIn("tests/files", published)
        self.assertIn("(//tests/files:*)", own)
        self.assertIn("rdeps(//..., //tests/files:*)", own)
        self.assertNotIn("compiler/a", own)
        self.assertNotIn("rdeps", affected.queries(["antt", "logic/specs"])[1], "all proofs depend on these")
        self.assertTrue(own.startswith(affected.queries([])[1]), "the suite runs for each change")

    def test_a_link_counts_where_it_is(self):
        self.write({"rattle/BUILD.bazel": "", "rattle/library/std/BUILD.bazel": "", "rattle/third_party/a/b.rt": "", "antt/lib/A.antt": ""})
        for link, target in [("rattle/library/std/direct.rt", "../../third_party/a/b.rt"), ("rattle/library/std/folder", "../../third_party/a"),
                             ("rattle/library/std/twice", "folder"), ("rattle/library/std/antt", "../../../antt/lib")]:
            (self.root / link).symlink_to(target)
        self.commit({})
        found = affected.through_links(["rattle/third_party/a/b.rt"], self.root)
        self.assertEqual(found, ["rattle/library/std/direct.rt", "rattle/library/std/folder", "rattle/library/std/twice", "rattle/third_party/a/b.rt"])
        self.assertEqual(affected.packages(found, self.root / "rattle"), ["library/std"])
        self.assertEqual(affected.through_links(["antt/lib/A.antt"], self.root), ["antt/lib/A.antt"], "that makes another compiler")

    def test_what_each_rule_can_read_asks_for_everything(self):
        for path in ["rattle/bazel/rules.bzl", "rattle/bazel/weak_contracts.sh", "rattle/tests/defs.bzl", "rattle/compiler/cli/defs.bzl",
                     "rattle/MODULE.bazel", "rattle/.bazelrc", "rattle/BUILD.bazel"]:
            self.assertEqual(affected.for_all(["AGENTS.md", path]), path)
        for path in ["AGENTS.md", "antt/lib/A.antt", "tools/a.bzl", "rattle/README.md", "rattle/docs/a.md", "rattle/tests/a/BUILD.bazel",
                     "rattle/tests/outside/a.bzl", "rattle/compiler/a/src/lib.rt"]:
            self.assertIsNone(affected.for_all([path]), path)

    def test_what_it_picks_for_each_kind_of_change(self):
        """The whole script, in a repository of its own: its two files, and the line for people."""
        base = self.commit({
            ".github/scripts/affected.py": (HERE / "affected.py").read_text(encoding="utf-8"), "AGENTS.md": "", "rattle/README.md": "",
            "rattle/BUILD.bazel": "", "rattle/compiler/a/BUILD.bazel": "", "rattle/compiler/a/src/lib.rt": "",
            "rattle/tests/BUILD.bazel": "", "rattle/tests/defs.bzl": "", "rattle/tests/unproved/BUILD.bazel": "", "rattle/tests/unproved/a.sh": "",
        })
        suite = affected.queries([])[1]
        for path, published, own, why in [
            ("rattle/tests/unproved/a.sh", None, "rdeps(//..., //tests/unproved:*)", "reach: //tests/unproved"),
            ("rattle/tests/defs.bzl", None, None, "Every test and proof, since rattle/tests/defs.bzl"),
            ("rattle/compiler/a/src/lib.rt", "//compiler/a:*", suite, "reach: //compiler/a"),
            ("AGENTS.md", None, suite, "reach: none"),
            ("rattle/README.md", None, suite, "reach: none"),
        ]:
            self.git("checkout", "--quiet", "--detach", base)
            head = self.commit({path: "new"})
            words = [sys.executable, "-I", ".github/scripts/affected.py", ".git/published", ".git/own", base, head]
            said = subprocess.run(words, check=True, capture_output=True, text=True, cwd=self.root).stdout
            texts = [(self.root / ".git" / it).read_text().strip() for it in ("published", "own")]
            self.assertIn(why, said, path)
            self.assertEqual(said.count("\n"), 1, "one line")
            self.assertIn(published or "set()", texts[0], path)
            if own is None:
                self.assertEqual(texts, ["set()", "everything"])
            else:
                self.assertTrue(texts[1].startswith(suite) and own in texts[1], path)

    def test_everything_is_listed_as_patterns(self):
        (self.root / "query").write_text("everything\n")
        done = subprocess.run([HERE / "list-tests.sh", self.root / "query"], check=True, capture_output=True, text=True)
        self.assertEqual(done.stdout.split(), ["//...", "//compiler:proved", "//compiler:verdicts"])

    def test_it_writes_both_queries(self):
        words = [sys.executable, "-I", str(HERE / "affected.py"), str(self.root / "published"), str(self.root / "own"), "HEAD", "HEAD"]
        subprocess.run(words, check=True, capture_output=True)
        self.assertEqual((self.root / "published").read_text(), "set()\n")
        self.assertEqual((self.root / "own").read_text(), affected.queries([])[1] + "\n")


class Cargo(unittest.TestCase):
    """The published antt and image are taken by a hash of the lists ANTT and IMAGE, so those have to be complete."""

    ROOT = HERE.parents[1]
    # The programs of the machine that cargo.sh may run. None of them reads a file that cargo.sh doesn't name.
    PROGRAMS = ["awk", "bash", "cp", "echo", "env", "grep", "install", "ln", "mkdir", "xargs"]
    BUILD = """set -euo pipefail
        source bootstrap/{0}
        build_antt "${{fast_antt[@]}}"
        mkdir -p build/stage2
        echo shims > build/stage2/antt.shims
        echo imports > build/stage2/rattle.imports
        build_image"""

    @classmethod
    def setUpClass(cls):
        cls.files = toolchain.tree(cls.ROOT)
        cls.image = cls.selected(toolchain.IMAGE, toolchain.is_unread_by_cargo)

    @classmethod
    def selected(cls, roots, leaving_out):
        return toolchain.selected(cls.files, roots, leaving_out, lambda it: os.readlink(cls.ROOT / it))

    def test_the_compilers_key_has_them_all(self):
        self.assertIn("rattle/bootstrap/cargo.sh", self.image)
        self.assertLessEqual(set(self.image), set(self.selected(toolchain.COMPILER, toolchain.is_unread)))

    def test_no_file_that_cargo_finds_by_itself_is_left_out(self):
        # Cargo runs in antt/, and reads the configuration of each folder above it too.
        self.assertEqual([it for it in self.files if it.startswith(".cargo/")], [])

    def test_nothing_leads_into_the_folder_that_is_left_out(self):
        for path in self.image:
            if path.startswith(("rattle/bootstrap/image/", "rattle/compiler/antt-facade/")) and self.files[path][0] != "120000":
                text = (self.ROOT / path).read_text(encoding="utf-8")
                self.assertNotRegex(text, r"windows/|mod windows\b", path)

    def test_cargo_sh_hides_no_failure(self):
        # The next test sees a file or a function that is missing only if the script fails without it.
        text = (self.ROOT / "rattle/bootstrap/cargo.sh").read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            if not line.startswith("#"):
                self.assertNotRegex(line, r"\|\| *(true|:)|2> */dev/null|(^|[;&|({]) *(source|eval|\.|command -v|declare -F) (?!\|)", f"line {number}")

    @unittest.skipUnless(sys.platform == "linux", "cargo.sh needs GNU's install")
    def test_it_builds_from_the_files_of_the_key_alone(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        top = Path(folder.name).resolve()
        for path in self.image:
            place = top / "tree" / path
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.ROOT / path, place, follow_symlinks=False)
            if not place.is_symlink():
                shutil.copymode(self.ROOT / path, place)
        (top / "bin").mkdir()
        for name in self.PROGRAMS:
            (top / "bin" / name).symlink_to(shutil.which(name))
        # It checks that all it is told to read is there, writes down how it is called, and leaves a file where Cargo would.
        (top / "bin/cargo").write_text(f"""#!{sys.executable} -I
import json, os, pathlib, re, sys
told = [os.environ["RUSTC_WRAPPER"], "rust-toolchain.toml", "Cargo.toml", *re.findall("path='([^']*)'", " ".join(sys.argv))]
if "--manifest-path" in sys.argv:
    manifest = pathlib.Path(sys.argv[sys.argv.index("--manifest-path") + 1])
    named = re.findall('path = "([^"]*)"', manifest.read_text())
    told += [manifest, *(manifest.parent / it for it in [*named, "antt.shims", "rattle.imports"])]
missing = [str(it) for it in told if not os.path.exists(it)]
if missing:
    sys.exit(f"Cargo lacks {{missing}}")
if "antt" in sys.argv:
    made = pathlib.Path(os.environ["CARGO_TARGET_DIR"], "x86_64-unknown-linux-musl/release/antt")
    made.parent.mkdir(parents=True, exist_ok=True)
    made.touch()
own = {{name: it for name, it in os.environ.items() if name not in ("_", "SHLVL", "LC_CTYPE")}}
with open({str(top / "calls")!r}, "a") as file:
    print(json.dumps([sys.argv[1:], os.getcwd(), own], sort_keys=True), file=file)
""", encoding="utf-8")
        (top / "bin/cargo").chmod(0o755)

        def build(script):
            (top / "calls").write_text("")
            shutil.rmtree(top / "tree/rattle/build", ignore_errors=True)
            done = subprocess.run(["bash", "-c", self.BUILD.format(script)], cwd=top / "tree/rattle", capture_output=True,
                                  text=True, check=False, env={"PATH": str(top / "bin"), "HOME": str(top)})
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            return (top / "calls").read_text().splitlines()

        alone = build("cargo.sh")
        self.assertEqual(len(alone), 2)
        # steps.sh isn't in the key, so it must not change what Cargo is told.
        shutil.copyfile(self.ROOT / "rattle/bootstrap/steps.sh", top / "tree/rattle/bootstrap/steps.sh")
        self.assertEqual(build("steps.sh"), alone)


class Store(http.server.BaseHTTPRequestHandler):
    """Like bazel-remote with a password for writing."""

    def do_GET(self):
        self.reply(200)

    def do_PUT(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        wanted = "Basic " + base64.b64encode(b"main:right").decode()
        self.reply(200 if self.server.is_open or self.headers.get("Authorization") == wanted else 401)

    def reply(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *words):
        pass


class Cache(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / ".github/scripts").mkdir(parents=True)
        (self.root / "rattle").mkdir()
        self.script = self.root / ".github/scripts/bazel-cache.sh"
        self.script.write_bytes((HERE / "bazel-cache.sh").read_bytes())
        # The machine that runs this test needs no compiler.
        tools = self.root / "tools"
        tools.mkdir()
        for name in ["gcc", "ld", "ldd"]:
            (tools / name).write_text(f"#!/bin/sh\necho {name} 1.0\n")
            (tools / name).chmod(0o755)
        self.path = f"{tools}:{os.environ['PATH']}"

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Store)
        self.server.is_open = False
        thread = threading.Thread(target=self.server.serve_forever)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def run_it(self, mode, url=None, writer=None):
        own = {"PATH": self.path, "BATTLESHIP_BAZEL_CACHE": self.url if url is None else url, "no_proxy": "*"}
        if writer is not None:
            own["BATTLESHIP_BAZEL_CACHE_WRITER"] = writer
        done = subprocess.run(["bash", self.script, mode], env=own, capture_output=True, text=True, check=False)
        file = self.root / "rattle/user.bazelrc"
        return done.returncode, done.stdout + done.stderr, file.read_text() if file.exists() else ""

    def test_a_reader_uploads_nothing(self):
        status, _, options = self.run_it("read")
        self.assertEqual(status, 0)
        self.assertIn(f"--remote_cache={self.url}\n", options)
        self.assertIn("--remote_upload_local_results=false\n", options)

    def test_a_writer_uploads_and_keeps_its_password_to_itself(self):
        status, printed, options = self.run_it("write", writer="main:right")
        self.assertEqual(status, 0, printed)
        self.assertIn(f"--remote_cache=http://main:right@127.0.0.1:{self.server.server_port}\n", options)
        self.assertIn("--remote_upload_local_results=true\n", options)
        self.assertNotIn("right", printed)
        self.assertEqual((self.root / "rattle/user.bazelrc").stat().st_mode & 0o777, 0o600)

    def test_it_fails_without_a_store_to_trust(self):
        cases = [
            ("is empty", {"mode": "read", "url": ""}),
            ("has to be like", {"mode": "read", "url": "http://main:right@127.0.0.1:1"}),
            ("only reads", {"mode": "read", "writer": "main:right"}),
            ("is empty", {"mode": "write"}),
            ("only letters", {"mode": "write", "writer": "main:p@ss"}),
            ("refused its writer", {"mode": "write", "writer": "main:wrong"}),
        ]
        for message, words in cases:
            with self.subTest(message, **words):
                status, printed, options = self.run_it(**words)
                self.assertNotEqual(status, 0)
                self.assertIn(message, printed)
                self.assertEqual(options, "")

    def test_it_fails_if_anyone_can_write(self):
        self.server.is_open = True
        status, printed, _ = self.run_it("read")
        self.assertNotEqual(status, 0)
        self.assertIn("let a stranger write", printed)


class Rules(unittest.TestCase):
    WORKFLOWS = HERE.parent / "workflows"

    def test_a_train_that_waited_starts_from_the_newest_main(self):
        jobs = rules.load(self.WORKFLOWS / "train.yml")["jobs"]
        found = {name: [it["with"]["ref"] for it in job["steps"] if it.get("uses", "").startswith("actions/checkout@")]
                 for name, job in jobs.items()}
        tested = ["${{ needs.board.outputs.main }}"]
        self.assertEqual(found, {"board": ["main"], "ride": tested, "next": [], "land": tested})
        self.assertEqual(jobs["board"]["outputs"]["main"], "${{ steps.board.outputs.main }}")

    def test_the_workflows_keep_them(self):
        self.assertEqual(rules.check(self.WORKFLOWS), [])

    def broken(self, name, change):
        workflow = copy.deepcopy(rules.load(self.WORKFLOWS / name))
        change(workflow, workflow["jobs"])
        return " ".join({rules.FULL: rules.full, rules.TRAIN: rules.train, rules.PUBLIC: rules.public}.get(name, rules.others)(name, workflow))

    def test_a_pull_request_cannot_take_what_main_has(self):
        secret = {"env": {"X": "${{ secrets.BATTLESHIP_BAZEL_CACHE_WRITER }}"}}
        for message, change in [
            ("must not take the secret", lambda _, jobs: jobs["rattle-tests"]["steps"].append(secret)),
            ("environment main-cache", lambda _, jobs: jobs["rattle-tests"].update(environment="main-cache")),
            ("environment main-cache", lambda _, jobs: jobs["rattle-tests"].update(environment={"name": "${{ vars.X }}"})),
            ("only read", lambda _, jobs: jobs["rattle-tests"]["steps"].append({"run": "bazel-cache.sh write"})),
            ("right to write", lambda _, jobs: jobs["rattle-tests"].update(permissions={"contents": "write"})),
            ("no job write by default", lambda it, _: it.update(permissions="write-all")),
            ("pull_request_target", lambda it, _: it["on"].update(pull_request_target=None)),
        ]:
            with self.subTest(message):
                self.assertIn(message, self.broken("ci.yml", change))

    def test_only_the_trains_last_job_may_write(self):
        for message, change in [
            ("job ride must not have a right", lambda _, jobs: jobs["ride"].update(permissions={"contents": "write"})),
            ("job ride must not take a secret", lambda _, jobs: jobs["ride"].update(environment="main-cache")),
            ("job land must need vars.TRAIN_LANDS", lambda _, jobs: jobs["land"].update({"if": rules.ON_MAIN})),
            ("job land must need vars.TRAIN_LANDS", lambda _, jobs: jobs["land"].update({"runs-on": "battleship-16core"})),
            ("must run nothing of the pull requests", lambda _, jobs: jobs["land"]["steps"].append({"run": "train.py ride"})),
            ("only by its schedule", lambda it, _: it["on"].update(pull_request=None)),
            ("after no workflow but ci", lambda it, _: it["on"]["workflow_run"].update(workflows=["ci", "antt"])),
            ("must not read its event", lambda _, jobs: jobs["ride"]["steps"].append({"run": "echo ${{ github.event.workflow_run.head_branch }}"})),
            ("job board must need", lambda _, jobs: jobs["board"].pop("if")),
        ]:
            with self.subTest(message):
                self.assertIn(message, self.broken("train.yml", change))

    def test_the_public_cache_is_written_only_by_a_job_that_builds_nothing(self):
        for message, change in [
            ("only by its schedule", lambda it, _: it["on"].update(pull_request=None)),
            ("job publish must need", lambda _, jobs: jobs["publish"].pop("if")),
            ("must not take a secret", lambda _, jobs: jobs["publish"].update(environment="main-cache")),
            ("must not have a right", lambda _, jobs: jobs["publish"]["permissions"].update({"contents": "write"})),
            ("must build and test nothing, but runs bazel", lambda _, jobs: jobs["publish"]["steps"].append({"run": "set -e\nbazel --batch test //..."})),
            ("must build and test nothing, but runs make", lambda _, jobs: jobs["publish"]["steps"].append({"run": "make test"})),
            *((f"must build and test nothing, but runs {it}", lambda _, jobs, line=line: jobs["publish"]["steps"].append({"run": line}))
              for it, line in [("make", "set -e; make test"), ("bazel", "cd rattle && bazel test //..."), ("make", "X=1 make test"),
                               ("bazel", "x=$(bazel info)"), ("sh", "echo hi | sh")]),
            ("must not use actions/cache", lambda _, jobs: jobs["publish"]["steps"].append({"uses": "actions/cache@" + "0" * 40})),
            ("must not call another workflow", lambda _, jobs: jobs.update(x={"if": rules.ON_MAIN, "uses": "a/b/.github/workflows/c.yml@main"})),
            ("unpinned", lambda _, jobs: jobs["publish"]["steps"].append({"uses": "actions/checkout@v4"})),
        ]:
            with self.subTest(message):
                self.assertIn(message, self.broken("public-cache.yml", change))

    def test_full_runs_only_on_main_and_parts_its_rights(self):
        for message, change in [
            ("only by a push to main", lambda it, _: it["on"].update(push=None)),
            ("only by a push to main", lambda it, _: it["on"].update(pull_request=None)),
            ("job check must need", lambda _, jobs: jobs["check"].update({"if": "always()"})),
            ("job check must need", lambda _, jobs: jobs["check"].update({"if": f"{rules.ON_MAIN} || true"})),
            ("job check must not have a right", lambda _, jobs: jobs["check"].update(permissions={"contents": "write"})),
            ("job build must not have a right", lambda _, jobs: jobs["build"].update(permissions={"contents": "write"})),
            ("job record must not have a right", lambda _, jobs: jobs["record"]["permissions"].update({"attestations": "write"})),
            ("job report must not have a right", lambda _, jobs: jobs["report"]["permissions"].update({"contents": "write"})),
            ("job build must not take a secret", lambda _, jobs: jobs["build"].update(environment="main-cache")),
            ("job publish must not take a secret", lambda _, jobs: jobs["publish"].update(environment="main-cache")),
            ("must run on ubuntu-latest", lambda _, jobs: jobs["publish"].update({"runs-on": "battleship-16core"})),
            ("unpinned", lambda _, jobs: jobs["check"]["steps"].append({"uses": "actions/checkout@v4"})),
        ]:
            with self.subTest(message):
                self.assertIn(message, self.broken("full.yml", change))


class Judging(unittest.TestCase):
    """The events are cut down from what Bazel 9.3.1 wrote for a target of each kind."""

    PROOF, TEST = ("//a:a", "RattleTheorem"), ("//t:red", "test")

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def file(self, name, text):
        if text is None:
            return {"name": "test.log", "uri": f"file://{self.folder}/gone"}
        name += str(len(list(self.folder.iterdir())))
        (self.folder / name).write_text(text)
        return {"name": "test.log", "uri": f"file://{self.folder}/{name}"}

    def proof(self, text="error: `f` has goals that proofs/ doesn't answer\n"):
        done = {"actionCompleted": {"label": "//a:a", "primaryOutput": "a.theorem"}}
        return [
            {"id": done, "action": {"exitCode": 1, "type": "RattleTheorem", "stderr": self.file("stderr", text)}},
            {"id": {"targetCompleted": {"label": "//a:a_test"}}, "children": [done], "completed": {}},
            {"id": {"targetCompleted": {"label": "//b:verdict_test"}}, "children": [done], "completed": {}},
        ]

    def red(self, text="error: two\n", status="FAILED", label="//t:red"):
        return [
            {"id": {"testResult": {"label": label}}, "testResult": {"status": status, "testActionOutput": [self.file("log", text)]}},
            {"id": {"testSummary": {"label": label}}, "testSummary": {"overallStatus": status}},
        ]

    def judge(self, *parts, listed=None, code=1, has_all=True):
        events = [*self.red("", "PASSED", "//t:green"), *(it for part in parts for it in part)]
        if code is not None:
            events.append({"id": {"buildFinished": {}}, "finished": {"exitCode": {"code": code} if code else {}}})
        return known.judge([json.dumps(it) for it in events], listed or {}, has_all)

    def test_a_run_is_good_if_only_listed_errors_occur(self):
        self.assertTrue(self.judge(code=0)["good"])
        self.assertFalse(self.judge(self.proof())["good"])
        self.assertFalse(self.judge(self.red())["good"])
        report = self.judge(self.proof(), self.red(), listed={self.PROOF: {"goals: f"}, self.TEST: {"two"}})
        self.assertTrue(report["good"])
        self.assertEqual(report["blocked"], ["//a:a_test", "//b:verdict_test"])
        self.assertEqual([it["seen_by"] for it in report["failures"]], ["//a:a_test", "//t:red"])
        self.assertTrue(self.judge(self.proof(), listed={self.PROOF: None})["good"])

    def test_a_known_failure_hides_no_other(self):
        both = "error: `f` has goals that proofs/ doesn't answer\nerror: `g` has goals that its tactic doesn't prove\nfound 2 errors\n"
        report = self.judge(self.proof(both), listed={self.PROOF: {"goals: f"}})
        self.assertFalse(report["good"])
        self.assertEqual(report["failures"][0]["new_errors"], ["goals: g"])
        for text in ["", None, "error: nothing named `f` is in scope\n", both.replace("found 2", "found 3")]:
            with self.subTest(text):
                self.assertFalse(self.judge(self.proof(text), listed={self.PROOF: {"goals: f", "goals: g"}})["good"])
        self.assertFalse(self.judge(self.red(status="TIMEOUT"), listed={self.TEST: {"two"}})["good"])
        self.assertFalse(self.judge(self.red(), listed={self.TEST: set()})["good"])
        self.assertTrue(self.judge(self.red("a diff"), listed={self.TEST: set()})["good"])

    def test_what_it_cannot_read_is_not_good(self):
        for code in [None, 2, 8, 37]:
            self.assertFalse(self.judge(code=code)["good"], code)
        self.assertFalse(known.judge([], {})["good"])
        self.assertFalse(known.judge(['{"id": {"buildFinished": {}}, "finished": {}}'], {})["good"], "nothing ran")
        unnamed = [{"id": {"targetCompleted": {"label": "//c:c"}}, "completed": {}}]
        self.assertFalse(self.judge(unnamed)["good"])
        aborted = [{"id": {"targetCompleted": {"label": "//c:c"}}, "aborted": {"reason": "ANALYSIS_FAILURE"}}]
        self.assertFalse(self.judge(aborted)["good"])
        aborted[0]["aborted"]["reason"] = "SKIPPED"
        self.assertTrue(self.judge(aborted)["good"])

    def test_it_says_which_entries_are_out_of_date(self):
        listed = {self.PROOF: {"goals: f", "goals: g"}, ("//b:b", "RattleTheorem"): None, ("//t:green", "test"): {"x"}}
        found = self.judge(self.proof(), listed=listed)
        self.assertTrue(found["good"])
        self.assertEqual([(it["target"], it["errors"]) for it in found["out_of_date"]],
                         [("//a:a", ["goals: g"]), ("//b:b", []), ("//t:green", ["x"])])
        part = self.judge(self.proof(), listed=listed, has_all=False)
        self.assertEqual([it["target"] for it in part["out_of_date"]], ["//a:a", "//t:green"])

    def test_a_proved_function_may_bring_another_into_view(self):
        def shown(names, count=None):
            return {f"goals: {it}" for it in names} | ({f"it reports {count} errors, and {len(names)} could be read"} if count else set())

        allowed = shown("abc", 5)  # Two more, d and e, are there and not named.
        for errors, is_known in [
            (shown("abc", 5), True), (shown("abc", 4), True), (shown("bcd", 4), True), (shown("cde"), True), (shown("de"), True), (set(), True),
            (shown("abc", 6), False), (shown("bcx", 5), False), (shown("abx", 5), False), (shown("wxyz"), False),
            (shown("bc") | {"expected type `A`"}, False),
        ]:
            with self.subTest(sorted(errors)):
                self.assertEqual(not known.beyond(errors, allowed), is_known)
        self.assertEqual(known.beyond(shown("abcd"), shown("abc")), {"goals: d"}, "all are named, so any other is new")
        self.assertEqual(list(known.shorter({self.PROOF: allowed}, {self.PROOF: shown("bcd", 4)})), [])
        self.assertEqual(len(list(known.shorter({self.PROOF: allowed}, {self.PROOF: shown("bcx", 5)}))), 1)
        entry = {"target": self.PROOF[0], "step": self.PROOF[1], "errors": sorted(allowed), "why": "w"}
        report = {"failures": [{"target": self.PROOF[0], "step": self.PROOF[1], "errors": sorted(shown("bcd", 4))}]}
        self.assertEqual(list(known.propose([entry], report))[0]["errors"], sorted(shown("bcd", 4)))

    def test_a_run_in_parts_is_judged_as_one(self):
        listed = {self.PROOF: {"goals: f"}, self.TEST: {"two"}, ("//b:b", "X"): {"goals: h"}}
        proofs, tests = self.judge(self.proof(), listed=listed, has_all=False), self.judge(self.red(), listed=listed, has_all=False)
        self.assertEqual(proofs["out_of_date"], [])
        both = known.combine([proofs, tests], listed)
        self.assertEqual((both["good"], both["all"], both["passed"], len(both["failures"])), (True, True, 2, 2))
        self.assertEqual([it["target"] for it in both["out_of_date"]], ["//b:b"])
        self.assertFalse(known.combine([proofs, self.judge(code=None)], listed)["complete"])
        self.assertFalse(known.combine([proofs, self.judge(self.red("error: three\n"), listed=listed)], listed)["good"])
        twice = known.combine([proofs, self.judge(self.proof("error: `g` has goals that\n"), listed=listed)], listed)
        self.assertEqual((twice["failures"][0]["errors"], twice["failures"][0]["new"]), (["goals: f", "goals: g"], True))

    def test_the_list_only_gets_shorter(self):
        old = {self.PROOF: {"goals: f", "goals: g"}, self.TEST: None}
        for new in [old, {}, {self.PROOF: {"goals: f"}}, {self.TEST: {"any"}}]:
            self.assertEqual(list(known.shorter(old, new)), [])
        for new in [{self.PROOF: {"goals: h"}}, {self.PROOF: None}, {("//n:n", "test"): set()}]:
            self.assertEqual(len(list(known.shorter(old, new))), 1)

    def test_the_list_can_be_read(self):
        self.assertIsInstance(known.read_list(known.LIST), dict)

    def test_a_run_proposes_the_list_that_it_needs(self):
        report = self.judge(self.proof(), self.red(), listed={self.PROOF: {"goals: f", "goals: g"}, self.TEST: None, ("//b:b", "X"): set()})
        before = [{"target": it[0], "step": it[1], "errors": errors, "why": "w"}
                  for it, errors in [(self.PROOF, ["goals: f", "goals: g"]), (self.TEST, "unlisted"), (("//b:b", "X"), [])]]
        after = list(known.propose(before, report))
        self.assertEqual([(it["target"], it["errors"]) for it in after], [("//a:a", ["goals: f"]), ("//t:red", ["two"])])

    def test_checks_outside_bazel_are_judged_the_same(self):
        name = ("wasm/backend", "wasm-check")
        bad, fine = ("wasm/backend", 1, "error: a hole\n"), ("wasm/model", 0, "")
        self.assertTrue(known.judge_checks([fine], {})["good"])
        report = known.judge_checks([fine, bad], {})
        self.assertEqual((report["good"], report["complete"], report["failures"][0]["new_errors"]), (False, True, ["a hole"]))
        self.assertTrue(known.judge_checks([fine, bad], {name: {"a hole"}, self.PROOF: {"goals: f"}})["good"])
        antt = "src/A.antt:2:9: Scope: `x` is not in scope\nsrc/A.antt: 0 declaration(s) admitted\n"
        failure = known.judge_checks([(*bad[:2], antt)], {})["failures"][0]
        self.assertEqual((failure["errors"], failure["tail"]), (["src/A.antt: Scope: `x` is not in scope"], antt.splitlines()[0]))
        gone = known.judge_checks([("wasm/backend", 0, "")], {name: {"a hole"}, self.PROOF: {"goals: f"}})
        self.assertEqual([it["target"] for it in gone["out_of_date"]], ["wasm/backend"])
        self.assertEqual(self.judge(listed={name: {"a hole"}}, code=0)["out_of_date"], [])

    def test_the_notes_keep_what_was_there_and_say_it_once(self):
        report = self.judge(self.proof(), listed={self.PROOF: {"goals: f"}})
        once = known.notes("A compiler.\r\n", report, "c0ffee", "https://run/1")
        self.assertTrue(once.startswith("A compiler.\n\n"))
        self.assertIn("Known failures: 1", once)
        self.assertEqual(known.notes(once, report, "c0ffee", "https://run/1"), once)


class Issues(unittest.TestCase):
    """A few full runs after each other, with the issues that GitHub would have."""

    def setUp(self):
        self.there = {}

    def failure(self, target="//a:a", errors=("goals: f",), new=True, step="RattleTheorem", tail="error: `f` has goals"):
        return {"target": target, "step": step, "errors": list(errors), "new": new, "new_errors": list(errors) if new else [],
                "unlisted": False, "tail": tail, "seen_by": target}

    def full(self, commit, *failures, complete=True, blocked=(), out_of_date=()):
        report = {"complete": complete, "good": complete and not any(it["new"] for it in failures), "all": True, "passed": 5,
                  "failures": list(failures), "blocked": list(blocked), "out_of_date": list(out_of_date)}
        return self.step(commit, report)

    def step(self, commit, report):
        actions = list(issues.plan(report, self.there, commit, "https://run", lambda good, bad: [f"{bad} by @someone (#7)"]))
        for action, name, _, text in actions:
            issue = self.there.setdefault(name, {"number": len(self.there) + 1})
            issue["open"] = action != "close"
            if action != "close":
                issue["body"], issue["data"] = text, issues.read_mark(text)
        return [(it[0], it[1]) for it in actions if it[1] != issues.STATE]

    A = "//a:a (RattleTheorem)"

    def test_one_failure_has_one_issue_until_it_passes(self):
        self.assertEqual(self.full("c1"), [])
        self.assertEqual(self.full("c2", self.failure()), [("open", self.A)])
        self.assertEqual(self.there[self.A]["data"]["since"], {"goals: f": ["c1", "c2"]})
        self.assertEqual(self.full("c3", self.failure(errors=["goals: f", "goals: g"])), [("update", self.A)])
        self.assertEqual(self.there[self.A]["data"]["since"], {"goals: f": ["c1", "c2"], "goals: g": ["c2", "c3"]})
        self.assertEqual(self.full("c4"), [("close", self.A)])
        self.assertEqual(self.full("c5"), [])
        self.assertEqual(self.full("c6", self.failure()), [("reopen", self.A)])
        self.assertEqual(self.there[self.A]["data"]["since"], {"goals: f": ["c5", "c6"]})

    def test_a_run_that_says_nothing_closes_nothing(self):
        self.full("c1", self.failure())
        self.assertEqual(self.full("c2", complete=False), [("open", issues.BROKEN)])
        self.assertEqual(self.step("c3", None), [("update", issues.BROKEN)])
        self.assertEqual(self.there[issues.STATE]["data"]["commit"], "c1")
        self.assertEqual(self.full("c4", self.failure("//b:b", new=False), blocked=["//a:a_test"]), [("close", issues.BROKEN)])
        self.assertTrue(self.there[self.A]["open"])
        self.assertEqual(self.full("c5", self.failure(new=False)), [("close", self.A)])

    def test_known_failures_need_no_issue_but_what_is_gone_does(self):
        self.assertEqual(self.full("c1", self.failure(new=False)), [])
        gone = [{"target": "//a:a", "step": "RattleTheorem", "errors": ["goals: f"]}]
        self.assertEqual(self.full("c2", out_of_date=gone), [("open", issues.OUT_OF_DATE)])
        self.assertEqual(self.full("c3"), [("close", issues.OUT_OF_DATE)])

    def test_a_broken_compiler_is_one_issue(self):
        self.full("c1", self.failure())
        many = [self.failure(f"//t:t{it}", step="test") for it in range(99)]
        self.assertEqual(self.full("c2", self.failure(), *many), [("update", self.A), ("open", issues.MANY)])

    def test_what_a_test_printed_stays_text(self):
        address = ".".join(["10", "1", "2", "3"])
        tail = f"``` @someone --> /home/me/work/rattle/rattle/rattle/a.rt:1 /home/me/secret {address}"
        self.full("c0")
        self.full("c1", self.failure(errors=["odd --> <!-- text"], tail=tail))
        body = self.there[self.A]["body"]
        self.assertEqual(self.there[self.A]["data"]["since"], {"odd --> <!-- text": ["c0", "c1"]})
        self.assertIn("````\n``` @someone --> rattle/a.rt:1 PATH ADDRESS\n````", body)
        self.assertIn("by @ someone (#7)", body)

    def test_a_run_is_as_good_as_its_worst_part(self):
        self.assertIsNone(issues.merged([]))
        parts = [{"complete": True, "good": it, "passed": 2, "failures": [it], "blocked": [], "out_of_date": []} for it in (True, False)]
        both = issues.merged(parts)
        self.assertEqual((both["complete"], both["good"], both["passed"], both["failures"]), (True, False, 4, [True, False]))

    def test_it_counts_only_the_bots_own_issues(self):
        mark = issues.write_mark({"name": "x"})
        listed = [{"number": n, "state": "open", "body": body, "by": by, "pull": False}
                  for n, body, by in [(1, mark, issues.BOT), (2, mark, "someone"), (3, "text\n" + mark, issues.BOT), (4, None, issues.BOT)]]
        found = issues.existing("o/r", lambda *words: "\n".join(json.dumps(it) for it in listed))
        self.assertEqual({name: it["number"] for name, it in found.items()}, {"x": 1})


class Riding(unittest.TestCase):
    """Who has to leave, with a made-up world in place of Bazel."""

    def ride(self, count, breaks, alone=None, flaky=(), stop_at=None):
        """breaks(numbers) gives the failures of main with these on it."""
        self.trials = []

        def trial(riders, names):
            numbers = [it["number"] for it in riders]
            self.trials.append((numbers, names))
            if len(self.trials) == stop_at:
                raise train.Stop("no time")
            found = dict(alone or {}) | breaks(numbers)
            if len(self.trials) <= len(flaky):
                found |= flaky[len(self.trials) - 1]
            return {name: errors for name, errors in found.items() if names is None or name in names}

        result = train.ride([{"number": it, "title": "", "head": f"h{it}"} for it in range(1, count + 1)], trial)
        return [it["number"] for it in result["landing"]], [it["number"] for it in result["left"]], result

    def test_a_good_group_lands_after_one_trial(self):
        self.assertEqual(self.ride(5, lambda _: {})[:2], ([1, 2, 3, 4, 5], []))
        self.assertEqual(len(self.trials), 1)
        self.assertEqual(self.ride(0, lambda _: {})[:2], ([], []))

    def test_each_culprit_leaves_and_the_others_land(self):
        for count in (1, 2, 5, 8):
            for culprit in range(1, count + 1):
                with self.subTest(count=count, culprit=culprit):
                    landing, left, result = self.ride(count, lambda them: {"t": {"e"}} if culprit in them else {})
                    self.assertEqual((left, culprit in landing, len(landing)), ([culprit], False, count - 1))
                    self.assertEqual(result["left"][0]["failures"], {"t": ["e"]})
        landing, left, _ = self.ride(6, lambda them: {f"t{it}": {"e"} for it in (2, 5) if it in them})
        self.assertEqual((landing, sorted(left)), ([1, 3, 4, 6], [2, 5]))

    def test_of_two_that_do_not_go_together_the_later_leaves(self):
        landing, left, result = self.ride(4, lambda them: {"t": {"e"}} if {2, 4} <= set(them) else {})
        self.assertEqual((landing, left), ([1, 2, 3], [4]))
        self.assertEqual(result["left"][0]["after"], [1, 2, 3])

    def test_only_the_same_test_failing_again_counts(self):
        landing, left, result = self.ride(3, lambda _: {}, flaky=[{"a": {"e"}}, {"b": {"e"}}])
        self.assertEqual((landing, left), ([1, 2, 3], []))
        self.assertIn("a failed once", result["notes"][0])

    def test_nobody_is_blamed_for_what_main_fails(self):
        landing, left, result = self.ride(3, lambda _: {}, alone={"t": {"e"}})
        self.assertEqual((landing, left), ([1, 2, 3], []))
        self.assertIn("on main too", result["notes"][0])
        worse = self.ride(3, lambda them: {"t": {"e", "f"}} if 2 in them else {}, alone={"t": {"e"}})
        self.assertEqual((worse[:2], worse[2]["left"][0]["failures"]), (([1, 3], [2]), {"t": ["f"]}))

    def test_without_an_answer_nothing_lands(self):
        landing, left, result = self.ride(4, lambda them: {"t": {"e"}} if 3 in them else {}, stop_at=4)
        self.assertEqual((landing, left, result["stopped"]), ([], [], "no time"))

    def test_the_window_grows_by_two_and_halves(self):
        self.assertEqual([train.next_window(it, True) for it in (1, 4, 15, 16)], [3, 6, 16, 16])
        self.assertEqual([train.next_window(it, False) for it in (16, 3, 1)], [8, 1, 1])
        self.assertEqual(train.window_of(["board", "next: up to ", "next: up to 6", "next: up to 8"]), 6)
        self.assertEqual(train.window_of(["next: up to 99"]), train.MOST)
        self.assertEqual(train.window_of([]), train.FIRST)

    def test_a_run_that_just_ended_can_be_read(self):
        """GitHub doesn't find `runs/ID/jobs` for some minutes after a run ended, but finds those of its attempt."""
        jobs = {}

        def run(*words, body=None):
            address = next(it for it in words if it.startswith("repos/"))
            if "/workflows/" in address:
                return "[7, 2]\n[6, 1]\n"
            if "/attempts/" not in address:
                raise train.Stop("Not Found (HTTP 404)")
            return jobs[address.removeprefix("repos/o/r/actions/runs/")]

        jobs |= {"7/attempts/2/jobs": "", "6/attempts/1/jobs": '"board"\n"next: up to 6"\n'}
        self.assertEqual(train.last_window("o/r", run), 6)
        for newest, older, good in [("", '"failure"\n', False), ('"success"\n', '"failure"\n', True), ('"skipped"\n', "", True)]:
            jobs |= {"7/attempts/2/jobs": newest, "6/attempts/1/jobs": older}
            self.assertEqual(train.is_main_good("o/r", run), good)

    def pull(self, number, **other):
        return {"number": number, "title": "", "head": "c0ffee", "draft": False, "base": "main", "from": "o/r", "labels": [],
                "files": ["rattle/a.rt"], "check": "success", "reviewed": False, "has_left": False, "acknowledges": False,
                "is_cut": False} | other

    TRUSTED = train.trusted_base("### Trusted base → `X`\n\n```\nrattle/logic/**\nlib/**/specs/**\none.sh\n```\n")

    def test_who_may_ride(self):
        pulls = [self.pull(9), self.pull(1), self.pull(2, draft=True), self.pull(3, **{"from": "else/r"}), self.pull(4, **{"from": None}),
                 self.pull(5, check="failure"), self.pull(6, files=[".github/workflows/ci.yml"]), self.pull(7, files=[train.LIST]),
                 self.pull(8, base="other"), self.pull(10, labels=[train.FIXES])]
        riders, waiting = train.board(pulls, "o/r", 3, True, self.TRUSTED)
        self.assertEqual([it["number"] for it in riders], [1, 7, 9])
        self.assertEqual([it["number"] for it in waiting], [2, 3, 4, 5, 6, 8, 10])
        self.assertEqual([it["number"] for it in train.board(pulls, "o/r", 3, False, self.TRUSTED)[0]], [10])

    def test_the_trusted_base_is_what_the_rules_list(self):
        for path, is_trusted in {"rattle/logic/a/b.rt": True, "lib/specs/a": True, "lib/x/y/specs/a": True, "one.sh": True,
                                 "rattle/logical/a": False, "lib/x/specsheet": False, "a/one.sh": False, "onexsh": False}.items():
            self.assertEqual(bool(self.TRUSTED.fullmatch(path)), is_trusted, path)
        real = train.trusted_base(train.RULES.read_text(encoding="utf-8"))
        self.assertTrue(real.fullmatch("rattle/compiler/driver/specs/Allows.antt"))
        self.assertFalse(real.fullmatch("README.md"))
        with self.assertRaisesRegex(train.Stop, "no trusted base"):
            train.trusted_base("# Rules")

    def test_only_what_asks_for_a_person_waits_for_one(self):
        asks, touches, ok = {"title": "NEEDS_TRUSTED_BASE_REVIEW: t"}, {"files": ["a", "one.sh"]}, {"labels": [train.REVIEWED], "reviewed": True}
        for pull, reason in [({}, None), (asks, "its title asks"), (touches, "it touches the trusted base"), (asks | ok, None), (touches | ok, None),
                             (touches | ok | {"reviewed": False}, "pushed to after"), (touches | {"reviewed": True}, "has to put the label"),
                             (ok | {"title": "REJECT_POLICY: t"}, "against it"), ({"has_left": True}, "after a push"),
                             ({"acknowledges": True}, "acknowledges a changed contract"), ({"acknowledges": True} | ok, None),
                             ({"is_cut": True} | ok, "doesn't list all")]:
            found = train.why_not(self.pull(1, **pull), "o/r", self.TRUSTED)
            self.assertIn(reason, found) if reason else self.assertIsNone(found)
        riders, _ = train.board([self.pull(1), self.pull(2, **touches, **ok), self.pull(3, acknowledges=True, **ok)], "o/r", 3, True, self.TRUSTED)
        self.assertEqual([it["asks"] for it in riders], [False, True, True])

    def ready(self, events=(), told="other", messages=("a", "b"), files=(("a", None), ("b", "c")), started=("t1", "t3"), **pull):
        """What `ready` makes of GitHub's answers for one pull request."""
        answers = {
            "/check-runs": [{"at": "2", "is": "failure"}, {"at": "1", "is": "success"}],
            "/events": [{"event": event, "at": at, "label": label} for event, at, label in events],
            "/comments": ["\n\n".join(train.letter({"after": [], "failures": {}}, told, "main", "run"))],
            "/files": files, "/commits?": messages, "/pulls?": [7], "/ci.yml/runs": started,
        }
        one = {"head": {"sha": "h", "ref": "a/b", "repo": None}, "title": "t", "draft": False, "base": {"ref": "main"}, "labels": [],
               "changed_files": 2, "commits": 2} | pull
        self.asked = []

        def gh(*words):
            address = words[1] if words[0] == "--paginate" else words[0]
            self.asked.append(address)
            return next(("\n".join(json.dumps(it) for it in listed) for part, listed in answers.items() if part in address), json.dumps(one))

        return next(iter(train.ready("o/r", gh)))

    def test_what_ci_said_last_counts(self):
        found = self.ready()
        self.assertEqual((found["check"], found["files"], found["from"]), ("failure", ["a", "b", "c"], None))
        self.assertEqual((found["reviewed"], found["has_left"], found["acknowledges"], found["is_cut"]), (False, False, False, False))
        self.assertTrue(self.ready(told="h")["has_left"])

    def test_a_review_holds_until_the_next_push(self):
        ok, forced = ("labeled", "t2", train.REVIEWED), ("head_ref_force_pushed", "t3", None)
        # The first run began with the push. A second one doesn't undo a review.
        self.assertTrue(self.ready([ok])["reviewed"])
        self.assertTrue(any("branch=a%2Fb&head_sha=h&" in it for it in self.asked), "only runs of this branch")
        self.assertFalse(self.ready([("labeled", "t0", train.REVIEWED)])["reviewed"])
        self.assertFalse(self.ready([("labeled", "t2", "other")])["reviewed"])
        self.assertFalse(self.ready([ok], started=[])["reviewed"], "nobody knows when it was pushed")
        self.assertFalse(self.ready([ok, forced])["reviewed"], "back to a commit from before the review")
        self.assertTrue(self.ready([ok, forced, ("labeled", "t4", train.REVIEWED)])["reviewed"])

    def test_who_acknowledges_a_contract_needs_a_person(self):
        self.assertTrue(self.ready(messages=["a", "b\n\nContract-Change: 0123456789abcdef because"])["acknowledges"])

    def test_a_list_that_is_cut_is_noticed(self):
        self.assertTrue(self.ready(changed_files=3)["is_cut"])
        self.assertTrue(self.ready(commits=251)["is_cut"])


class Landing(Tree):
    def setUp(self):
        super().setUp()
        self.git("branch", "-M", "main")
        self.main = self.commit({"a": "1\n", "b": "1\n", "c": "1\n"})
        self.riders = [self.rider(1, {"a": "2\n"}), self.rider(2, {"b": "2\n"}), self.rider(3, {"a": "3\n"})]
        self.git("checkout", "--quiet", "main")
        self.calls, self.at = [], self.main

    def rider(self, number, files):
        self.git("checkout", "--quiet", "-B", f"p{number}", self.main)
        return {"number": number, "title": f"t{number}", "head": self.commit(files), "asks": False}

    def gh(self, *words, body=None):
        self.calls.append((words, body))
        address = words[-1]
        if address.endswith("/git/ref/heads/main"):
            return json.dumps({"object": {"sha": self.at}})
        if address.endswith("/merge"):
            rider = next(it for it in self.riders if it["head"] == body["sha"])
            self.at, conflicts = train.combine(self.at, [rider], self.root)
            self.assertEqual(conflicts, [])
            return json.dumps({"sha": self.at})
        if "/git/commits/" in address:
            return json.dumps({"tree": {"sha": self.tree(address.rpartition("/")[2])}})
        if "/pulls/" in address:
            rider = next(it for it in self.riders if address.endswith(f"/{it['number']}"))
            return json.dumps({"head": {"sha": rider.get("now", rider["head"])}, "state": "open", "title": rider["title"], "draft": False,
                               "base": {"ref": "main"}, "labels": rider.get("labels", [])} | rider.get("since", {}))
        return ""

    def tree(self, commit):
        return self.git("rev-parse", f"{commit}^{{tree}}")

    def land(self, numbers, left=(), tree=None):
        riders = [it for it in self.riders if it["number"] in numbers]
        tree = tree or self.tree(train.combine(self.main, riders, self.root)[0])
        plan = {"main": self.main, "riders": self.riders}
        return train.land("o/r", plan, {"landing": riders, "left": list(left), "tree": tree}, "https://run", self.gh, self.root)

    def full_runs(self):
        return [body for words, body in self.calls if words[-1].endswith("/full.yml/dispatches")]

    def merges(self):
        return [body["commit_title"] for words, body in self.calls if words[-1].endswith("/merge")]

    def test_a_conflict_is_left_out(self):
        commit, conflicts = train.combine(self.main, self.riders, self.root)
        self.assertEqual([it["number"] for it in conflicts], [3])
        self.assertEqual(self.git("show", f"{commit}:a") + self.git("show", f"{commit}:b") + self.git("show", f"{commit}:c"), "221")

    def test_it_merges_in_turn_and_tells_who_left(self):
        left = {"number": 3, "failures": {"//t:t (test)": ["bad @someone"]}, "after": [1, 2]}
        self.assertEqual(self.land([1, 2], [left]), [1, 2])
        self.assertEqual(self.merges(), ["t1 (#1)", "t2 (#2)"])
        self.assertEqual(self.full_runs(), [{"ref": "main"}])
        text = next(body["body"] for words, body in self.calls if words[-1].endswith("/issues/3/comments"))
        self.assertIn("together with #1, #2", text)
        self.assertIn("```\nbad @someone\n```", text)
        self.assertIn(train.mark(self.riders[2]["head"]), text)

    def test_it_lands_nothing_else_than_what_passed(self):
        with self.assertRaisesRegex(train.Stop, "not what this would land"):
            self.land([1, 2], tree="0" * 40)
        self.at = self.riders[0]["head"]
        with self.assertRaisesRegex(train.Stop, "main moved"):
            self.land([1, 2])
        self.at, self.riders[1]["now"] = self.main, "pushed since"
        with self.assertRaisesRegex(train.Stop, "#2 changed"):
            self.land([2])
        del self.riders[1]["now"]
        for since in [{"draft": True}, {"base": {"ref": "other"}}, {"state": "closed"}, {"title": "NEEDS_TRUSTED_BASE_REVIEW: t"}, {"title": "REJECT_POLICY: t"}]:
            self.riders[1]["since"] = since
            with self.assertRaisesRegex(train.Stop, "#2 changed"):
                self.land([2])
        self.riders[1] |= {"since": {}, "asks": True}
        with self.assertRaisesRegex(train.Stop, "#2 changed"):
            self.land([2])
        self.assertEqual((self.merges(), self.full_runs()), ([], []))
        self.riders[1]["now"] = "pushed since"
        with self.assertRaisesRegex(train.Stop, r"#2 changed.*Landed before that: \[1\]"):
            self.land([1, 2])
        self.assertEqual((self.merges(), self.full_runs()), (["t1 (#1)"], [{"ref": "main"}]), "what did land is tested")
        del self.riders[1]["now"]
        self.at = self.main
        self.riders[1]["labels"] = [{"name": train.REVIEWED}]
        self.assertEqual(self.land([2]), [2])


class Trial(Tree):
    """A trial with stand-ins for the compiler and for Bazel."""

    def test_it_picks_the_compiler_and_the_tests(self):
        script = "#!/bin/bash\nset -e\n"
        self.write({
            ".gitignore": "rattle/build\n",
            "source": "old",
            ".github/scripts/toolchain.py": "print(open('source').read())",
            ".github/scripts/affected.py": "import sys; print('why it chose these')\n"
            "[open(it, 'w').write('everything' if open('text').read() == 'rules' and 'own' in it else 'the query') for it in sys.argv[1:3]]",
            ".github/scripts/build-from-published.sh": script + "[ \"$(cat source)\" != bad ]; echo built >> built; cp source rattle/build/rattle\n",
            ".github/scripts/list-tests.sh": script + "grep -q 'the query\\|everything' \"$1\"; echo //picked:test\n",
            ".github/scripts/run-bazel.sh": script + "echo \"$(cat rattle/build/rattle): $*\" >> rattle/build/ran\n"
            "cp rattle/build/report.json \"$(dirname \"$2\")/report.json\"\n",
        })
        for path in (self.root / ".github/scripts").glob("*.sh"):
            path.chmod(0o755)
        main = self.commit({"text": "old"})
        riders = [{"number": it, "head": None} for it in (1, 2, 3, 4)]
        for rider, files in zip(riders, [{"text": "new"}, {"source": "new"}, {"source": "bad"}, {"text": "rules"}]):
            self.git("checkout", "--quiet", "-B", "p", main)
            rider["head"] = self.commit(files)
        self.write({"rattle/build/seed/manifest.json": '{"compiler_key": "old"}', "rattle/build/seed/rattle": "published"})
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        ran, report = self.root / "rattle/build/ran", self.root / "rattle/build/report.json"
        bad = {"target": "//a:a", "step": "RattleTheorem", "new": True, "errors": ["x"], "new_errors": [], "seen_by": "//a:a_test"}
        report.write_text(json.dumps({"complete": True, "failures": [bad, bad | {"target": "//old:old", "new": False}]}))

        here = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, here)
        log, summary = io.StringIO(), self.root / "rattle/build/summary"
        quiet = contextlib.redirect_stdout(log)
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        known = unittest.mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(summary)})
        known.start()
        self.addCleanup(known.stop)
        machine = train.Machine(main, Path(outside.name), deadline=1e9, clock=lambda: 0)
        found = {"//a:a (RattleTheorem)": {"x"}}
        self.assertEqual(machine(riders[:1], None), found)
        both = found | {"//a:a (RattleTheorem) with its own compiler": {"x"}}
        self.assertEqual(machine(riders[:2], None), both)
        self.assertEqual(machine(riders[:2], sorted(both)), both)
        self.assertEqual(machine(riders[2:3], None), {"the compiler (build)": {"it can't be built"}})
        self.assertEqual(machine([], ["the compiler (build)"]), {})
        self.assertEqual(machine(riders[3:], None), found)
        lines = ran.read_text().splitlines()
        # The first group keeps the compiler, so both parts run with the published one.
        for line, wanted in zip(lines, [
            "^published: Trial 1, published compiler .*--target_pattern_file=.*published.targets",
            "^published: Trial 1, published compiler .*--target_pattern_file=.*own.targets",
            "^published: Trial 2, published compiler .*--target_pattern_file=",
            "^new: Trial 2, own compiler .*--target_pattern_file=",
            "^published: Trial 3, .*checked=off //a:a_test$",
            "^new: Trial 3, .*checked=off //a:a_test$",
            "^published: Trial 6, .*published.targets",
            "^published: Trial 6, .*own.targets",
        ], strict=True):
            self.assertRegex(line, wanted)
        said = summary.read_text()
        for line in ["Trial 1: why it chose these", "Trial 1: 1 tests with the published compiler", "Trial 2: 1 tests with its own compiler",
                     "Trial 6: every test and proof with the published compiler"]:
            self.assertIn(line + "\n", said)
            self.assertIn(line + "\n", log.getvalue())
        self.assertEqual((self.root / "built").read_text(), "built\n", "one build for one compiler")
        with self.assertRaisesRegex(train.Stop, "time"):
            train.Machine(main, Path(outside.name), deadline=60, clock=lambda: 0)(riders[:1], None)


class Releasing(unittest.TestCase):
    COMMIT = "c" * 40

    def gh(self, ends=("success",), status="behind", **build):
        given = {"head_sha": self.COMMIT, "conclusion": "success", "name": "w", "head_repository": {"full_name": "o/r"}} | build

        def run(address, *_):
            if "/compare/" in address:
                return status + "\n"
            if "full.yml" in address:
                return "".join(f"{it}\n" for it in range(len(ends)))
            if address.endswith("/jobs"):
                return ends[int(address.split("/")[-2])] + "\n"
            return json.dumps(given)

        return run

    def test_a_full_run_at_the_same_commit_counts(self):
        self.assertTrue(release.has_passed("o/r", self.COMMIT, self.gh(["failure", "success"])))
        for ends in [(), ("failure",), ("", "skipped")]:
            self.assertFalse(release.has_passed("o/r", self.COMMIT, self.gh(ends)))
        for status, wanted in [("behind", True), ("identical", True), ("ahead", False), ("diverged", False)]:
            self.assertEqual(release.is_on_main("o/r", self.COMMIT, self.gh(status=status)), wanted)

    def test_the_builds_have_to_be_of_this_commit(self):
        release.check_builds("o/r", self.COMMIT, ["1"], self.gh())
        for build in [{"head_sha": "d" * 40}, {"conclusion": "failure"}, {"head_repository": {"full_name": "else/r"}}]:
            with self.assertRaises(release.Wrong):
                release.check_builds("o/r", self.COMMIT, ["1"], self.gh(**build))
        with self.assertRaises(release.Wrong):
            release.check_builds("o/r", self.COMMIT, ["1/../2"], self.gh())

    def test_only_a_commit_of_a_branch_reaches_our_machines(self):
        steps = rules.load(HERE.parent / "workflows/release-check.yml")["jobs"]["find"]["steps"]
        script = next(it["run"] for it in steps if it["name"] == "Is it on a branch of this repository?")
        with tempfile.TemporaryDirectory() as folder:
            def git(*words, at):
                who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
                return subprocess.run(["git", "-C", f"{folder}/{at}", *who, *words], check=True, capture_output=True, text=True).stdout.strip()

            subprocess.run(["git", "init", "--quiet", f"{folder}/a"], check=True)
            git("commit", "--quiet", "--allow-empty", "--message", "ours", at="a")
            subprocess.run(["git", "clone", "--quiet", f"{folder}/a", f"{folder}/b"], check=True)
            ours = git("rev-parse", "HEAD", at="b")
            git("checkout", "--quiet", "--detach", at="b")
            git("commit", "--quiet", "--allow-empty", "--message", "a fork's", at="b")
            for commit, wanted in [(ours, 0), (git("rev-parse", "HEAD", at="b"), 1), ("d" * 40, 1), ("main", 1), ("", 1)]:
                own = {"PATH": os.environ["PATH"], "COMMIT": commit}
                done = subprocess.run(["bash", "-c", script], cwd=f"{folder}/b", env=own, capture_output=True, check=False)
                self.assertEqual(done.returncode, wanted, commit)

    def test_only_a_pass_may_be_published(self):
        script = rules.load(HERE.parent / "workflows/release-check.yml")["jobs"]["answer"]["steps"][0]["run"]
        for found, passed, check, published, wanted in [
            ("success", "true", "skipped", "success", 0), ("success", "false", "success", "skipped", 0),
            ("success", "true", "skipped", "failure", 1), ("success", "false", "failure", "skipped", 1),
            ("success", "false", "skipped", "skipped", 1), ("success", "", "skipped", "skipped", 1),
            ("failure", "", "skipped", "skipped", 1), ("failure", "true", "success", "success", 1),
        ]:
            own = {"PATH": os.environ["PATH"], "COMMIT": "c", "FOUND": found, "PASSED": passed, "CHECK": check, "PUBLISHED": published,
                   "GITHUB_STEP_SUMMARY": os.devnull}
            done = subprocess.run(["bash", "-c", script], env=own, capture_output=True, check=False)
            self.assertEqual(done.returncode, wanted, (found, passed, check))


class Whole(unittest.TestCase):
    """run-full.sh, with stand-ins for Bazel and for the size of the disk."""

    def run_it(self, free, red=False):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / ".github/scripts").mkdir(parents=True)
            (root / "rattle").mkdir()
            for name in ["run-full.sh", "run-bazel.sh", "known_failures.py", "keep-failures.py"]:
                (root / ".github/scripts" / name).write_bytes((HERE / name).read_bytes())
                (root / ".github/scripts" / name).chmod(0o755)
            (root / ".github/known-failures.json").write_text('{"failures": []}')
            (root / "rattle/user.bazelrc").write_text("build --remote_cache=http://main:right@h\nbuild --remote_default_exec_properties=host=12ab\nbuild --jobs=64\n")
            (root / "tools").mkdir()
            events = [{"id": {"testSummary": {"label": "//t:green"}}, "testSummary": {"overallStatus": "PASSED"}},
                      {"id": {"buildFinished": {}}, "finished": {"exitCode": {}}}]
            bad = [{"id": {"testSummary": {"label": "//t:red"}}, "testSummary": {"overallStatus": "FAILED"}}]
            (root / "events").write_text("".join(json.dumps(it) + "\n" for it in events))
            (root / "red").write_text("".join(json.dumps(it) + "\n" for it in bad))
            for name, text in {
                "bazel": f'echo "$*" >> {root}/asked\nfor it; do case $it in --build_event_json_file=*) to=${{it#*=}};; esac; done\n'
                         f'[ -z "${{to:-}}" ] || cat {root}/events > "$to"\n'
                         + (f'case "$*" in *//...) cat {root}/red >> "$to";; esac\n' if red else ""),
                "df": f'echo Avail; echo " {free}"\n',
            }.items():
                (root / "tools" / name).write_text("#!/bin/bash\n" + text)
                (root / "tools" / name).chmod(0o755)
            own = {"PATH": f"{root}/tools:{os.environ['PATH']}", "RUNNER_TEMP": folder, "BAZEL_OUTPUT_USER_ROOT": folder,
                   "GITHUB_STEP_SUMMARY": f"{root}/summary"}
            done = subprocess.run([root / ".github/scripts/run-full.sh", root / "job"], env=own, capture_output=True, text=True, check=False)
            self.assertEqual((root / "job/failures/host").read_text(), "host=12ab\n")
            report = json.loads((root / "job/failures/report.json").read_text())
            return done.returncode, report, (root / "asked").read_text().splitlines()

    def test_it_cleans_only_a_small_disk(self):
        status, report, asked = self.run_it(280)
        self.assertEqual((status, report["good"], report["passed"], len(asked)), (0, True, 2, 2))
        self.assertTrue(asked[0].endswith("//compiler:proved //compiler:verdicts") and asked[1].endswith(" //..."))
        status, _, asked = self.run_it(40)
        self.assertEqual((status, len(asked)), (0, 3))
        self.assertTrue(asked[1].endswith("clean --expunge"))

    def test_a_failure_in_one_part_fails_the_run(self):
        status, report, asked = self.run_it(280, red=True)
        self.assertEqual((status, report["good"], [it["target"] for it in report["failures"]]), (1, False, ["//t:red"]))


def message(*parts):
    """A Protocol Buffers message of these numbers and values."""
    def number(value):
        out = bytearray()
        while value > 127:
            out.append(value & 127 | 128)
            value >>= 7
        return bytes([*out, value])

    out = b""
    for field, value in parts:
        if isinstance(value, int):
            out += number(field << 3) + number(value)
        else:
            value = value.encode() if isinstance(value, str) else value
            out += number(field << 3 | 2) + number(len(value)) + value
    return out


def delimited(entry):
    """An entry as a stream of them has it, after its size."""
    return message((1, entry))[1:]


class Caches(http.server.BaseHTTPRequestHandler):
    """The shared cache under /shared, the public one under /public, and GitHub's tokens under /token."""

    def do_GET(self):
        self.server.agents.add(self.headers.get("User-Agent"))
        if self.path.startswith("/token"):
            self.server.audience = self.path
            return self.reply(200, b'{"value": "mine"}')
        found = self.server.shared.get(self.path.removeprefix("/shared/"))
        cut = self.path.startswith("/shared/cas/") and self.server.cuts > 0
        self.server.cuts -= cut
        return self.reply(404 if found is None else 200, found or b"", cut=cut)

    def do_PUT(self):
        self.write()

    def do_POST(self):
        self.write()

    def write(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        if self.headers.get("Authorization") != "Bearer mine":
            return self.reply(403)
        with self.server.lock:
            if self.server.trouble:
                self.server.trouble -= 1
                return self.reply(503)
            name, _, query = self.path.removeprefix("/public/").partition("?")
            if name == "missing":
                return self.reply(200, json.dumps([it for it in json.loads(data) if it not in self.server.public]).encode())
            if query == "uploads":
                return self.reply(200, b'{"upload": "u/1"}')
            if "part=" in query:
                self.server.parts.append(data)
                return self.reply(200, json.dumps({"partNumber": len(self.server.parts), "etag": "e"}).encode())
            if query:
                data = b"".join(self.server.parts[it["partNumber"] - 1] for it in json.loads(data))
            self.server.public[name] = data
            self.server.order.append(name)
        return self.reply(201)

    def reply(self, status, body=b"", cut=False):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body[:-1] if cut else body)

    def log_message(self, *words):
        pass


class Sharing(unittest.TestCase):
    """public-cache.py"""

    def setUp(self):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Caches)
        self.server.shared, self.server.public = {}, {}
        self.server.order, self.server.parts = [], []
        self.server.trouble, self.server.cuts, self.server.lock = 0, 0, threading.Lock()
        self.server.agents = set()
        thread = threading.Thread(target=self.server.serve_forever)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        own = {"ACTIONS_ID_TOKEN_REQUEST_URL": f"{self.url}/token?v=1", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "t", "no_proxy": "*"}
        for patch in [unittest.mock.patch.dict(os.environ, own), unittest.mock.patch.object(public.time, "sleep")]:
            patch.start()
            self.addCleanup(patch.stop)

    @staticmethod
    def name(number):
        return f"{number:064x}"

    def digest(self, number):
        return message((1, self.name(number)), (2, 300))

    def hold(self, data):
        """Puts a file into the shared cache, and gives its Digest message."""
        name = hashlib.sha256(data).hexdigest()
        self.server.shared[f"cas/{name}"] = data
        return message((1, name), (2, len(data)))

    def put(self, action, *parts):
        self.server.shared[f"ac/{self.name(action)}"] = message(*parts)

    def publish(self, *names):
        return public.Copy(f"{self.url}/shared", f"{self.url}/public").run([self.name(it) for it in names])

    def test_it_reads_what_bazel_writes(self):
        spawn = message((7, "//a:b"), (12, 1), (16, self.digest(1)))
        entries = [message((1, 5), (2, message((1, "SHA-256")))), message((1, 300), (7, spawn)), message((7, message((8, "Local"))))]
        log = b"".join(delimited(it) for it in entries)
        self.assertEqual(list(public.actions(log)), [self.name(1)])
        result = message((2, message((1, "a"), (2, self.digest(2)))), (3, message((1, "d"), (3, self.digest(3)))),
                         (4, 0), (6, self.digest(4)), (8, self.digest(5)))
        self.assertEqual(public.outputs(result), ({self.name(2), self.name(4), self.name(5)}, {self.name(3)}))
        file = message((1, "f"), (2, self.digest(6)))
        below = message((1, message((1, "g"), (2, self.digest(7)))), (2, message((1, "sub"), (2, self.digest(8)))))
        self.assertEqual(list(public.leaves(message((1, message((1, file))), (2, below)))), [self.name(6), self.name(7)])
        with self.assertRaises(ValueError):
            list(public.actions(log[:-1]))

    def test_it_sends_a_result_after_its_outputs_and_only_once(self):
        self.put(1, (2, message((1, "a"), (2, self.hold(b"two")))))
        tree = message((1, message((1, message((1, "f"), (2, self.hold(b"four")))))))
        self.put(5, (3, message((1, "d"), (3, self.hold(tree)))))
        self.assertIn("Sent 2 results and 3 outputs", self.publish(1, 5))
        self.assertEqual({it[:3] for it in self.server.order[:3]}, {"cas"})
        # Bazel is told that outputs are packed, and results aren't.
        got = {name: gzip.decompress(data) if name.startswith("cas/") else data for name, data in self.server.public.items()}
        self.assertEqual(got, self.server.shared)
        self.assertIn("audience=http%3A%2F%2F127.0.0.1", self.server.audience)
        self.assertIn("Sent 0 results and 0 outputs", self.publish(1, 5))

    def test_a_result_that_misses_an_output_stays_out(self):
        two = self.hold(b"two")
        self.put(1, (2, message((1, "a"), (2, two))), (6, self.digest(3)))
        self.put(4, (3, message((1, "d"), (3, self.digest(5)))))
        self.put(6, (2, message((1, "a"), (2, two))))
        said = self.publish(1, 4, 6, 7)
        self.assertIn("has the results of 1.", said)
        self.assertIn("The shared cache lacked 3.", said)
        self.assertEqual(set(self.server.public), {f"cas/{public.digest(two)}", f"ac/{self.name(6)}"})

    def test_it_sends_a_large_output_in_parts(self):
        large = random.Random(1).randbytes(2500)  # gzip can't make it smaller.
        file = self.hold(large)
        self.put(1, (2, message((1, "a"), (2, file))))
        with unittest.mock.patch.object(public, "PART", 1000):
            self.publish(1)
        self.assertEqual([len(it) > 999 for it in self.server.parts], [True, True, False])
        self.assertEqual(gzip.decompress(self.server.public[f"cas/{public.digest(file)}"]), large)

    def test_it_never_sends_a_file_that_came_cut_or_wrong(self):
        tree = self.hold(message((1, message((1, message((1, "f"), (2, self.hold(b"four"))))))))
        self.put(1, (3, message((1, "d"), (3, tree))))
        # The tree is cut twice, and then the file in it.
        self.server.cuts = public.TRIES - 1
        self.assertIn("Sent 1 results and 2 outputs", self.publish(1))
        self.assertEqual({gzip.decompress(data) for name, data in self.server.public.items() if name.startswith("cas/")},
                         {data for name, data in self.server.shared.items() if name.startswith("cas/")})
        self.server.public.clear()
        self.server.shared[f"cas/{public.digest(tree)}"] += b"x"
        with self.assertRaisesRegex(SystemExit, "another hash"):
            self.publish(1)
        self.assertEqual(self.server.public, {})
        file = self.hold(b"two")
        self.server.shared[f"cas/{public.digest(file)}"] = b"2"
        self.put(2, (2, message((1, "a"), (2, file))))
        with self.assertRaisesRegex(SystemExit, "the file has the hash"):
            self.publish(2)
        self.assertEqual(self.server.public, {})

    def test_it_tries_again_only_if_the_server_has_trouble(self):
        self.put(1, (4, 0))
        self.server.trouble = public.TRIES - 1
        self.assertIn("Sent 1 results", self.publish(1))
        self.server.trouble = public.TRIES
        with self.assertRaisesRegex(SystemExit, "503"):
            self.publish(1)
        self.server.trouble = 0
        with self.assertRaisesRegex(SystemExit, "status 403"):
            public.ask(f"{self.url}/public/missing", method="POST", data=b"[]")
        # Cloudflare refuses Python's own name.
        self.assertEqual(self.server.agents, {"rattle-public-cache"})

    def test_it_says_how_to_use_the_cache(self):
        said = public.options("https://c/o/r", "host=" + "a" * 64, "b" * 40)
        self.assertIn("\nbuild --remote_cache=https://c/o/r\n", said)
        self.assertIn("\nbuild --remote_default_exec_properties=host=" + "a" * 64 + "\n", said)
        for host, commit in [("host=", "b" * 40), ("host=" + "a" * 64, "main")]:
            with self.assertRaises(SystemExit):
                public.options("https://c/o/r", host, commit)

    def test_it_takes_the_newest_good_run_that_tested_something(self):
        run = {"id": 1, "conclusion": "success", "head_branch": "main", "head_repository": {"full_name": "o/r"}, "event": "push"}
        others = [{"conclusion": "failure"}, {"head_branch": "x"}, {"head_repository": {"full_name": "p/r"}}, {"event": "pull_request"}]
        runs = [run, *({**run, "id": 2 + i, **it} for i, it in enumerate(others))]
        # Of an hour without a new commit, and one whose files are gone.
        runs += [{**run, "id": 8, "event": "schedule"}, {**run, "id": 9}]
        kept = {it: [{"name": "release", "expired": False}, {"name": "failures-full", "expired": False}] for it in range(1, 8)}
        kept |= {8: [], 9: [{"name": "failures-full", "expired": True}]}
        self.assertEqual(public.newest(runs, "o/r", kept.get)["id"], 1)
        with self.assertRaisesRegex(SystemExit, "failures-full"):
            public.newest(runs[1:], "o/r", kept.get)


class Result(unittest.TestCase):
    """The check that merging needs. GitHub reads a skipped job as passed, and this one must not."""

    def passes(self, event="pull_request", light="false", wasm="true", antt="true", **results):
        steps = rules.load(HERE.parent / "workflows/ci.yml")["jobs"]["result"]["steps"]
        script = next(it["run"] for it in steps if it["name"].startswith("Require every job"))
        given = {"HYGIENE": "success", "CONTRACT_GUARD": "success", "PUBLISHED_COMPILER": "success", "BAZEL_TEST": "success",
                 "WASM_LOGIC": "success", "ELABORATOR": "success"}
        own = {"PATH": os.environ["PATH"], "GITHUB_EVENT_NAME": event, "SKIP_HEAVY": light, "WASM": wasm, "ANTT": antt}
        return subprocess.run(["bash", "-c", script], env=own | given | results, capture_output=True, check=False).returncode == 0

    def test_it_needs_every_job(self):
        self.assertTrue(self.passes())
        for job in ["HYGIENE", "CONTRACT_GUARD", "PUBLISHED_COMPILER", "BAZEL_TEST", "WASM_LOGIC", "ELABORATOR"]:
            for result in ["failure", "cancelled", "skipped"]:
                with self.subTest(job, result=result):
                    self.assertFalse(self.passes(**{job: result}))

    def test_only_a_change_with_nothing_to_build_may_skip(self):
        skipped = {"PUBLISHED_COMPILER": "skipped", "BAZEL_TEST": "skipped"}
        self.assertTrue(self.passes(light="true", **skipped))
        self.assertFalse(self.passes(light="", **skipped))
        self.assertTrue(self.passes(event="workflow_dispatch", CONTRACT_GUARD="skipped"))
        self.assertTrue(self.passes(wasm="false", WASM_LOGIC="skipped"))
        self.assertFalse(self.passes(wasm="", WASM_LOGIC="skipped"))
        self.assertTrue(self.passes(antt="false", ELABORATOR="skipped"))
        self.assertFalse(self.passes(antt="", ELABORATOR="skipped"))


if __name__ == "__main__":
    unittest.main()
