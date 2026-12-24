#!/usr/bin/env python3
"""Tests what decides which compiler, tests and shared results CI takes: toolchain.py, affected.py, bazel-cache.sh,
workflow_rules.py, known_failures.py, issues.py and the last job of ci.yml."""

import base64
import copy
import gzip
import http.server
import importlib.util
import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


toolchain, affected, rules, known, issues = (
    load(it) for it in ["toolchain", "affected", "workflow_rules", "known_failures", "issues"])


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

    def test_the_query_has_the_suite_and_what_names_a_changed_crate(self):
        self.assertNotIn("rdeps", affected.query([]))
        self.assertNotIn("rdeps", affected.query(["tests/files"]))
        self.assertIn("rdeps(//compiler/..., //compiler/a:*, 2)", affected.query(["compiler/a", "tests/files"]))
        self.assertIn("rdeps(//library/..., //library/std:*, 2)", affected.query(["library/std"]))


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

    def test_the_workflows_keep_them(self):
        self.assertEqual(rules.check(self.WORKFLOWS), [])

    def broken(self, name, change):
        workflow = copy.deepcopy(rules.load(self.WORKFLOWS / name))
        change(workflow, workflow["jobs"])
        return " ".join((rules.full if name == rules.FULL else rules.others)(name, workflow))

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

    def test_full_runs_only_on_main_and_parts_its_rights(self):
        for message, change in [
            ("only by its schedule", lambda it, _: it["on"].update(push=None)),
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

    def test_it_counts_only_the_bots_own_issues(self):
        mark = issues.write_mark({"name": "x"})
        listed = [{"number": n, "state": "open", "body": body, "by": by, "pull": False}
                  for n, body, by in [(1, mark, issues.BOT), (2, mark, "someone"), (3, "text\n" + mark, issues.BOT), (4, None, issues.BOT)]]
        found = issues.existing("o/r", lambda *words: "\n".join(json.dumps(it) for it in listed))
        self.assertEqual({name: it["number"] for name, it in found.items()}, {"x": 1})


class Result(unittest.TestCase):
    """The check that merging needs. GitHub reads a skipped job as passed, and this one must not."""

    def passes(self, event="pull_request", light="false", **results):
        steps = rules.load(HERE.parent / "workflows/ci.yml")["jobs"]["result"]["steps"]
        script = next(it["run"] for it in steps if it["name"].startswith("Require every job"))
        given = {"HYGIENE": "success", "CONTRACT_GUARD": "success", "PUBLISHED_COMPILER": "success", "BAZEL_TEST": "success"}
        own = {"PATH": os.environ["PATH"], "GITHUB_EVENT_NAME": event, "SKIP_HEAVY": light}
        return subprocess.run(["bash", "-c", script], env=own | given | results, capture_output=True, check=False).returncode == 0

    def test_it_needs_every_job(self):
        self.assertTrue(self.passes())
        for job in ["HYGIENE", "CONTRACT_GUARD", "PUBLISHED_COMPILER", "BAZEL_TEST"]:
            for result in ["failure", "cancelled", "skipped"]:
                with self.subTest(job, result=result):
                    self.assertFalse(self.passes(**{job: result}))

    def test_only_a_change_with_nothing_to_build_may_skip(self):
        skipped = {"PUBLISHED_COMPILER": "skipped", "BAZEL_TEST": "skipped"}
        self.assertTrue(self.passes(light="true", **skipped))
        self.assertFalse(self.passes(light="", **skipped))
        self.assertTrue(self.passes(event="workflow_dispatch", CONTRACT_GUARD="skipped"))


if __name__ == "__main__":
    unittest.main()
