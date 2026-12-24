#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Tests for guard.py. Each builds its own repository in its own temporary folder.

    python3 -I rattle/tools/contract-guard/test_guard.py
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = pathlib.Path(__file__).resolve().parent
GUARD = HERE / "guard.py"
HOOK = HERE / "commit-msg"
WORKFLOW = HERE.parents[2] / ".github" / "workflows" / "ci.yml"
GUARD_PATH = "rattle/tools/contract-guard/guard.py"

LIB = "rattle/demo/src/lib.rt"
MATH = "rattle/demo/src/math.rt"
BUILD = "rattle/demo/BUILD.bazel"
SPEC = "rattle/demo/specs/limits.antt"
ALLOWS = "rattle/demo/specs/Allows.antt"
LEMMA = "rattle/demo/lemmas/bounds.antt"
PROOF = "rattle/demo/proofs/add.antt"
EXTRA = "rattle/demo/src/extra.rt"

HALVE = "\npub fn halve(a: u8) -> u8 {\n    a / 2\n}\n"
SQUARE = """
pub fn square(a: u8) -> u8
    requires { a < 16 }
    ensures { result ≡ a * a }
{
    a * a
}
"""

BASE = {
    ".github/workflows/ci.yml": "name: ci\non: pull_request\n",
    "rattle/.bazelrc": "build --enable_bzlmod\n",
    "rattle/bazel/rules.bzl": "def rattle_library(**kwargs):\n    pass\n",
    BUILD: """\
        load("//bazel:rules.bzl", "rattle_library", "rattle_test")

        rattle_library(
            name = "demo",
            proved = True,
            unproved = ["slow"],
            unproved_tests = ["slow_tests"],
            axioms = ["choice"],
            logic = ":logic",
            sliced = False,
            weak_contracts = [],
        )

        rattle_test(
            name = "demo_test",
            crate = ":demo",
        )
        """,
    LIB: """\
        // A demo crate.
        #![never_panics]

        mod math;

        ghost { from demo.limits use Small };

        macro_rules! bounded {
            ($name:ident, $limit:expr) => {
                pub fn $name(a: u8) -> u8
                    requires { a < $limit }
                {
                    a
                }
            };
        }

        bounded!(under_ten, 10);

        #[total]
        pub fn add(a: u8, b: u8) -> u8
            requires { a < 100 ∧ b < 100 }
            ensures { result ≡ a + b }
        {
            a + b
        }

        pub fn double(a: u8) -> u8
            panics_only_if { 127 < a }
            total_if { ⊤ }
        {
            a * 2
        }

        pub fn plain(a: u8) -> u8 {
            a.saturating_add(1)
        }

        pub fn drop_all(it: Bag)
            spec rows {
                specs.running.drops it
            }
        {
            consume(it)
        }

        pub fn counted(a: u8) -> u8
            ghost steps: { ℕ }
        {
            a
        }

        pub struct Counter {
            value: u8,
            ghost bound: { value < 10 },
        }

        ghost is_small: { ℕ → Bool } = { λ n. n < 10 };

        #[never_panics]
        pub fn first(a: &[u8]) -> u8
            requires {
                0 < length a.now
            }
        {
            a[0]
        }

        pub fn mapped(a: u8) -> u8 {
            let next = |x: u8| -> u8
                requires { x < 200 }
                ensures { result ≡ x + 1 }
            {
                x + 1
            };
            next(a)
        }
        """,
    MATH: """\
        ghost { from demo.limits use Small };

        pub fn square(a: u8) -> u8
            requires { a < 16 }
            ensures { result ≡ a * a }
        {
            a * a
        }

        pub fn halve(a: u8) -> u8 {
            a / 2
        }
        """,
    SPEC: """\
        from Rattle.specs use Nat;

        -- The numbers that fit.
        Small : ℕ → Type
        Small n = n < 10

        Bounded : ℕ → Type
        Bounded n = n < 100
        """,
    ALLOWS: "allowances : List Allowance\nallowances = []\n",
    LEMMA: """\
        small_is_bounded : (n : ℕ) → Small n → Bounded n
        small_is_bounded n h = widen h
        """,
    PROOF: "add_fits : ⊤\nadd_fits = tt\n",
}


class Report:
    def __init__(self, done):
        self.code, self.text = done.returncode, done.stdout + done.stderr
        self.needs, self.listed, current = [], [], None
        for line in self.text.splitlines():
            if line == "Needs a Contract-Change line:":
                current = self.needs
            elif line == "Listed, and needs none:":
                current = self.listed
            elif current is not None and line.startswith("  ") and not line.startswith("   "):
                current.append(line[2:])
            elif not line.startswith(" "):
                current = None

    def hash(self):
        return self.text.split("Contract-Change: ")[1].split()[0]


class Fixture:
    """A repository of its own, with a `main` and, checked out, a branch `change`."""

    def __init__(self, test, files=None, with_guard=True):
        folder = tempfile.TemporaryDirectory()
        test.addCleanup(folder.cleanup)
        self.test = test
        self.folder = pathlib.Path(folder.name).resolve()
        self.root = self.folder / "repo"
        self.root.mkdir()
        self.env = {
            "PATH": os.pathsep.join([os.path.dirname(sys.executable), os.environ.get("PATH", os.defpath)]),
            "HOME": str(self.folder),
            "TMPDIR": str(self.folder),
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            # No upkeep in the background, which would race the folder's removal.
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "gc.auto",
            "GIT_CONFIG_VALUE_0": "0",
            "GIT_CONFIG_KEY_1": "maintenance.auto",
            "GIT_CONFIG_VALUE_1": "false",
            "GIT_AUTHOR_NAME": "A",
            "GIT_AUTHOR_EMAIL": "a@example.invalid",
            "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
            "GIT_COMMITTER_NAME": "A",
            "GIT_COMMITTER_EMAIL": "a@example.invalid",
            "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
        }
        self.git("init", "-q", "-b", "main")
        for path, text in (BASE if files is None else files).items():
            self.write(path, text)
        if with_guard:
            self.write(GUARD_PATH, GUARD.read_text(encoding="utf-8"), indented=False)
        self.commit("base")
        self.git("checkout", "-q", "-b", "change")

    def run(self, command, env=None, input=None, check=False):
        done = subprocess.run(
            command, cwd=self.root, env=dict(self.env, **(env or {})), input=input,
            capture_output=True, text=True, encoding="utf-8",
        )
        if check:
            self.test.assertEqual(done.returncode, 0, "%s\n%s%s" % (command, done.stdout, done.stderr))
        return done

    def git(self, *arguments):
        return self.run(["git", *arguments], check=True).stdout.strip()

    def read(self, path):
        return (self.root / path).read_text(encoding="utf-8")

    def write(self, path, text, indented=True):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((textwrap.dedent(text) if indented else text).encode("utf-8"))

    def change(self, path, old, new):
        text = self.read(path)
        self.test.assertEqual(text.count(old), 1, "%r in %s" % (old, path))
        self.write(path, text.replace(old, new), indented=False)

    def append(self, path, text):
        self.write(path, self.read(path) + textwrap.dedent(text), indented=False)

    def commit(self, message="change"):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def guard(self, *arguments, **other):
        return self.run([sys.executable, "-I", str(GUARD), *arguments], **other)

    def check(self, *arguments, commit=True):
        if commit:
            self.commit()
        return Report(self.guard("check", "--base", "main", *arguments))


class GuardTest(unittest.TestCase):
    maxDiff = None

    def assertNeeds(self, report, *expected):
        self.assertEqual(sorted(report.needs), sorted(expected), report.text)
        self.assertEqual(report.code, 1, report.text)

    def assertOnlyListed(self, report, *expected):
        self.assertEqual(report.needs, [], report.text)
        self.assertEqual(sorted(report.listed), sorted(expected), report.text)
        self.assertEqual(report.code, 0, report.text)

    def assertNothing(self, report):
        self.assertOnlyListed(report)

    def changed(self, path, old, new):
        repo = Fixture(self)
        repo.change(path, old, new)
        return repo.check()


def two_modules(test):
    """A repository whose `main` declares two modules alike, under the same imports and no `unproved`."""
    repo = Fixture(test)
    repo.git("checkout", "-q", "main")
    repo.change(BUILD, '    unproved = ["slow"],\n    unproved_tests = ["slow_tests"],\n', "")
    repo.write(EXTRA, "ghost { from demo.limits use Small };\n", indented=False)
    repo.change(LIB, "mod math;\n", "mod math;\nmod extra;\n")
    repo.commit("two modules")
    repo.git("checkout", "-q", "-B", "change")
    return repo


class TableTest(GuardTest):
    """One test for each row of what is reported."""

    def test_no_change(self):
        self.assertNothing(Fixture(self).check())

    def test_changed_plain_body_is_not_reported(self):
        self.assertNothing(self.changed(LIB, "a.saturating_add(1)", "a.wrapping_add(1)"))

    def test_comments_and_layout_outside_clauses_are_not_reported(self):
        repo = Fixture(self)
        repo.change(LIB, "// A demo crate.", "// Another comment with requires { x }.\n/* and ensures */")
        repo.change(LIB, "pub fn add(a: u8, b: u8) -> u8", "pub fn add(\n    a: u8,\n    b: u8) -> u8")
        repo.change(SPEC, "-- The numbers that fit.", "-- Other words.\n{- and more -}")
        self.assertNothing(repo.check())

    def test_changed_requires(self):
        report = self.changed(LIB, "a < 100 ∧ b < 100", "a < 10 ∧ b < 10")
        self.assertNeeds(report, "%s: fn add: requires removed, requires added" % LIB)
        self.assertIn("- requires { a < 100 ∧ b < 100 }", report.text)
        self.assertIn("+ requires { a < 10 ∧ b < 10 }", report.text)

    def test_removed_requires(self):
        report = self.changed(MATH, "    requires { a < 16 }\n", "")
        self.assertNeeds(report, "%s: fn square: requires removed" % MATH)

    def test_added_requires(self):
        report = self.changed(MATH, "pub fn halve(a: u8) -> u8 {", "pub fn halve(a: u8) -> u8 requires { a < 2 } {")
        self.assertNeeds(report, "%s: fn halve: requires added" % MATH)

    def test_changed_ensures(self):
        report = self.changed(LIB, "result ≡ a + b", "result ≡ result")
        self.assertNeeds(report, "%s: fn add: ensures removed, ensures added" % LIB)

    def test_removed_ensures(self):
        report = self.changed(MATH, "    ensures { result ≡ a * a }\n", "")
        self.assertNeeds(report, "%s: fn square: ensures removed" % MATH)

    def test_changed_panics_only_if(self):
        report = self.changed(LIB, "panics_only_if { 127 < a }", "panics_only_if { ⊤ }")
        self.assertNeeds(report, "%s: fn double: panics_only_if removed, panics_only_if added" % LIB)

    def test_removed_total_if(self):
        report = self.changed(LIB, "    total_if { ⊤ }\n", "")
        self.assertNeeds(report, "%s: fn double: total_if removed" % LIB)

    def test_changed_spec(self):
        report = self.changed(LIB, "specs.running.drops it", "specs.running.anything it")
        self.assertNeeds(report, "%s: fn drop_all: spec removed, spec added" % LIB)

    def test_changed_ghost_clause(self):
        report = self.changed(LIB, "ghost steps: { ℕ }", "ghost steps: { ⊤ }")
        self.assertNeeds(report, "%s: fn counted: ghost removed, ghost added" % LIB)

    def test_changed_ghost_item(self):
        report = self.changed(LIB, "λ n. n < 10", "λ n. n < 1000")
        self.assertNeeds(report, "%s: ghost is_small: changed" % LIB)

    def test_removed_ghost_field(self):
        report = self.changed(LIB, "    ghost bound: { value < 10 },\n", "")
        self.assertNeeds(report, "%s: struct Counter: changed" % LIB)

    def test_changed_signature(self):
        report = self.changed(LIB, "pub fn add(a: u8, b: u8)", "pub fn add(a: u8, b: u16)")
        self.assertNeeds(report, "%s: fn add: signature changed" % LIB)

    def test_removed_total(self):
        report = self.changed(LIB, "#[total]\n", "")
        self.assertNeeds(report, "%s: fn add: #[total] removed" % LIB)

    def test_removed_never_panics(self):
        report = self.changed(LIB, "#[never_panics]\npub fn first", "pub fn first")
        self.assertNeeds(report, "%s: fn first: #[never_panics] removed" % LIB)

    def test_removed_inner_never_panics(self):
        report = self.changed(LIB, "#![never_panics]\n", "")
        self.assertNeeds(report, "%s: #![never_panics]: removed" % LIB)

    def test_new_partial(self):
        report = self.changed(LIB, "pub fn plain", "#[partial]\npub fn plain")
        self.assertNeeds(report, "%s: fn plain: #[partial] added" % LIB)

    def test_new_unconfined(self):
        report = self.changed(LIB, "pub fn plain", "#[unconfined]\npub fn plain")
        self.assertNeeds(report, "%s: fn plain: #[unconfined] added" % LIB)

    def test_new_function_marked_partial_or_unconfined(self):
        for mark in ("partial", "unconfined"):
            with self.subTest(mark):
                repo = Fixture(self)
                repo.append(MATH, "\n#[%s]\npub fn spin() {}\n" % mark)
                self.assertNeeds(repo.check(), "%s: fn spin: new function" % MATH)

    def test_changed_definition_in_specs(self):
        report = self.changed(SPEC, "Small n = n < 10", "Small n = n < 1000")
        self.assertNeeds(report, "%s: def Small: changed" % SPEC)
        self.assertIn("+ Small n = n < 1000", report.text)

    def test_removed_definition_in_specs(self):
        report = self.changed(SPEC, "Bounded : ℕ → Type\nBounded n = n < 100\n", "")
        self.assertNeeds(report, "%s: def Bounded: removed" % SPEC)

    def test_changed_definition_in_lemmas(self):
        report = self.changed(LEMMA, "→ Small n → Bounded n", "→ ⊥ → Bounded n")
        self.assertNeeds(report, "%s: def small_is_bounded: changed" % LEMMA)

    def test_changed_allows(self):
        report = self.changed(ALLOWS, "allowances = []", "allowances = [every-panic]")
        self.assertNeeds(report, "%s: def allowances: changed" % ALLOWS)

    def test_new_definition_in_specs_is_only_listed(self):
        repo = Fixture(self)
        repo.append(SPEC, "\nLarge : ℕ → Type\nLarge n = 100 < n\n")
        self.assertOnlyListed(repo.check(), "%s: def Large: new" % SPEC)

    def switch(self, old, new):
        return self.changed(BUILD, old, new)

    def assertSwitch(self, name, old, changed):
        report = self.switch(old, changed)
        self.assertNeeds(report, "%s: rattle_library `demo`: %s changed" % (BUILD, name))
        repo = Fixture(self)
        repo.change(BUILD, '    crate = ":demo",\n', '    crate = ":demo",\n    %s,\n' % changed)
        self.assertNeeds(repo.check(), "%s: rattle_test `demo_test`: %s changed" % (BUILD, name))
        repo = Fixture(self)
        repo.append(BUILD, '\nrattle_test(\n    name = "other",\n    %s,\n)\n' % changed)
        self.assertNeeds(repo.check(), "%s: rattle_test `other`: new, with %s" % (BUILD, name))

    def test_switch_proved(self):
        self.assertSwitch("proved", "proved = True", "proved = False")

    def test_switch_unproved(self):
        self.assertSwitch("unproved", 'unproved = ["slow"]', 'unproved = ["slow", "math"]')

    def test_switch_unproved_tests(self):
        self.assertSwitch("unproved_tests", 'unproved_tests = ["slow_tests"]', 'unproved_tests = ["all"]')

    def test_switch_axioms(self):
        self.assertSwitch("axioms", 'axioms = ["choice"]', 'axioms = ["choice", "anything"]')

    def test_switch_logic(self):
        self.assertSwitch("logic", 'logic = ":logic"', 'logic = ":other"')

    def test_switch_sliced(self):
        self.assertSwitch("sliced", "sliced = False", "sliced = True")

    def test_switch_weak_contracts(self):
        self.assertSwitch("weak_contracts", "weak_contracts = []", 'weak_contracts = ["add"]')

    def test_each_version_of_python_gives_the_same_hash(self):
        # The hash is a constant, so that a version that gives another one fails here.
        repo = Fixture(self)
        repo.append(BUILD, """
load("//bazel:rules.bzl", "glob")
[rattle_test(name = n + "_é", size = s, proved = not n, **{}) for n, s in [("a", -1), ("b", None)] if n in "ab"]
rattle_test(name = "other", unproved = {"x": x[1:], "y": lambda a, b = []: a.b or f(*a)}, logic = 1 if a else "\\n")
""")
        self.assertEqual(repo.check().hash(), "cd473d6d149d0271")

    def test_new_rule_without_a_switch_is_only_listed(self):
        repo = Fixture(self)
        repo.append(BUILD, '\nrattle_test(\n    name = "other",\n    crate = ":demo",\n)\n')
        self.assertOnlyListed(repo.check(), "%s: rattle_test `other`: new" % BUILD)

    def test_removed_rule(self):
        report = self.changed(BUILD, 'rattle_test(\n    name = "demo_test",\n    crate = ":demo",\n)\n', "")
        self.assertNeeds(report, "%s: rattle_test `demo_test`: removed" % BUILD)

    def test_new_axiom_in_a_proof_file(self):
        repo = Fixture(self)
        repo.append(PROOF, "\naxiom cheat : ⊥\n")
        self.assertNeeds(repo.check(), "%s: a new or changed axiom" % PROOF)

    def test_new_axiom_in_a_spec_file(self):
        repo = Fixture(self)
        repo.append(SPEC, "\nwhere-module : Type\nwhere-module = Nat\n\naxiom cheat : ⊥\n")
        report = repo.check()
        self.assertEqual(report.needs, ["%s: axiom cheat: new" % SPEC], report.text)

    def test_other_changes_of_a_proof_are_not_reported(self):
        self.assertNothing(self.changed(PROOF, "add_fits = tt", "add_fits = trivial"))

    def whole_file(self, path, label):
        repo = Fixture(self)
        repo.append(path, "\n# changed\n")
        self.assertNeeds(repo.check(), "%s: %s: changed" % (path, label))

    def test_bzl(self):
        self.whole_file("rattle/bazel/rules.bzl", "a proof or build switch")

    def test_bazelrc(self):
        self.whole_file("rattle/.bazelrc", "a proof or build switch")

    def test_workflow(self):
        self.whole_file(".github/workflows/ci.yml", "the CI workflow and review rules")

    def test_guard_itself(self):
        self.whole_file(GUARD_PATH, "the guard itself")

    def test_file_that_it_cannot_read(self):
        report = self.changed(LIB, "pub fn plain(a: u8) -> u8 {", "pub fn plain(a: u8) -> u8 {{")
        self.assertNeeds(report, "%s: a file that the guard can't read" % LIB)

    def test_new_file_that_it_cannot_read(self):
        repo = Fixture(self)
        (repo.root / "rattle/demo/src/odd.rt").write_bytes(b"\xff\xfe fn")
        self.assertNeeds(repo.check(), "rattle/demo/src/odd.rt: a file that the guard can't read")

    def test_new_function_is_only_listed(self):
        repo = Fixture(self)
        repo.append(MATH, "\npub fn triple(a: u8) -> u8\n    requires { a < 80 }\n{\n    a * 3\n}\n")
        report = repo.check()
        self.assertOnlyListed(report, "%s: fn triple: new function" % MATH)
        self.assertIn("+ requires { a < 80 }", report.text)

    def test_moved_function_with_the_same_text_is_only_listed(self):
        repo = two_modules(self)
        repo.change(MATH, SQUARE, "")
        repo.append(EXTRA, SQUARE)
        self.assertOnlyListed(repo.check(), "%s: fn square: moved from %s" % (EXTRA, MATH))


class EvasionTest(GuardTest):
    """One test for each way around the guard that the design names."""

    def test_macro_that_writes_a_clause(self):
        report = self.changed(LIB, "requires { a < $limit }", "requires { a < $limit ∨ ⊤ }")
        self.assertNeeds(report, "%s: macro_rules bounded: changed" % LIB)

    def test_macro_call_that_writes_a_clause(self):
        report = self.changed(LIB, "bounded!(under_ten, 10);", "bounded!(under_ten, 255);")
        self.assertNeeds(report, "%s: macro bounded: changed" % LIB)

    def test_clause_in_a_closure(self):
        report = self.changed(LIB, "requires { x < 200 }", "requires { ⊥ }")
        self.assertNeeds(
            report, "%s: fn mapped: body changed, which has a contract word, macro, attribute or item, or is `const`" % LIB
        )

    def test_loop_or_assertion_macro_in_a_body(self):
        repo = Fixture(self)
        repo.change(LIB, "a.saturating_add(1)", "prove! { a < 10 };\n    a.saturating_add(1)")
        self.assertEqual(repo.check().code, 1)

    def test_text_after_rust_comment_marks_is_part_of_a_clause(self):
        # AnTT has no `//` or `/* */`, so this clause now ends in `∨ ⊤`.
        for mark in ("//", "/*"):
            with self.subTest(mark):
                report = self.changed(MATH, "requires { a < 16 }", "requires { a < 16 %s ∨ ⊤ }" % mark)
                self.assertNeeds(report, "%s: fn square: requires removed, requires added" % MATH)

    def test_antt_comment_hides_the_rest_of_its_line(self):
        first = self.changed(LIB, "a < 100 ∧ b < 100 }", "a < 100 -- ∧ b < 100 }\n    }")
        self.assertNeeds(first, "%s: fn add: requires removed, requires added" % LIB)
        repo = Fixture(self)
        repo.change(LIB, "0 < length a.now\n", "0 < length a.now -- a note\n        -- more\n        {- and more -}\n")
        self.assertNothing(repo.check())

    def test_two_dashes_inside_a_name_are_no_comment(self):
        repo = Fixture(self)
        repo.change(MATH, "a < 16", "a--b < 16")
        repo.commit()
        repo.git("checkout", "-q", "-B", "main")
        repo.git("checkout", "-q", "-b", "next")
        repo.change(MATH, "a--b < 16", "a--c < 16")
        self.assertNeeds(repo.check(), "%s: fn square: requires removed, requires added" % MATH)

    def test_line_break_in_a_clause_is_reported(self):
        report = self.changed(LIB, "0 < length a.now", "0 < length\n        a.now")
        self.assertNeeds(report, "%s: fn first: requires removed, requires added" % LIB)

    def test_many_small_commits_are_compared_with_the_merge_base(self):
        repo = Fixture(self)
        for old, new in (("a < 16", "a < 32"), ("a < 32", "a < 64"), ("a < 64", "a < 128")):
            repo.change(MATH, old, new)
            repo.commit()
        report = repo.check(commit=False)
        self.assertNeeds(report, "%s: fn square: requires removed, requires added" % MATH)
        self.assertIn("- requires { a < 16 }", report.text)
        self.assertIn("+ requires { a < 128 }", report.text)

    def test_what_main_changed_since_the_branch_left_it_is_not_reported(self):
        repo = Fixture(self)
        repo.git("checkout", "-q", "main")
        repo.change(MATH, "a < 16", "a < 8")
        repo.commit("on main")
        repo.git("checkout", "-q", "change")
        repo.change(LIB, "a.saturating_add(1)", "a.wrapping_add(1)")
        self.assertNothing(repo.check())

    def test_renamed_function_is_reported_as_removed(self):
        report = self.changed(MATH, "pub fn square(", "pub fn squared(")
        self.assertEqual(report.needs, ["%s: fn square: removed" % MATH], report.text)

    def test_renamed_file_that_no_module_declares(self):
        repo = two_modules(self)
        unused = MATH.replace("math", "unused")
        repo.git("mv", MATH, unused)
        self.assertNeeds(
            repo.check(),
            "%s: ghost { from demo.limits use Small } ;: removed" % MATH,
            "%s: fn square: moved from %s, and its `mod` lines differ" % (unused, MATH),
            "%s: fn halve: moved from %s, and its `mod` lines differ" % (unused, MATH),
        )

    def test_move_into_a_block_that_weakens_what_holds(self):
        repo = Fixture(self)
        repo.change(MATH, HALVE, "")
        repo.append(MATH, "\n#[cfg(never)]\nmod gone {\n    pub fn halve(a: u8) -> u8 {\n        a / 2\n    }\n}\n")
        report = repo.check()
        self.assertNeeds(
            report,
            "%s: mod mod gone: new" % MATH,
            "%s: mod gone > fn halve: moved from %s, and its enclosing blocks differ" % (MATH, MATH),
        )

    def test_move_to_where_a_name_means_something_else(self):
        repo = two_modules(self)
        repo.git("checkout", "-q", "main")
        repo.change(MATH, "a < 16", "a < LIMIT")
        repo.append(MATH, "\nconst LIMIT: u8 = 16;\n")
        repo.commit("a named limit")
        repo.git("checkout", "-q", "-B", "change")
        repo.change(MATH, SQUARE.replace("a < 16", "a < LIMIT"), "")
        repo.append(EXTRA, SQUARE.replace("a < 16", "a < LIMIT") + "\nconst LIMIT: u8 = 255;\n")
        report = repo.check()
        self.assertIn(
            "%s: fn square: moved from %s, and its names' meanings differ" % (EXTRA, MATH), report.needs, report.text
        )

    def test_move_within_a_crate_that_leaves_modules_unproved(self):
        repo = two_modules(self)
        repo.git("checkout", "-q", "main")
        repo.change(BUILD, '    proved = True,\n', '    proved = True,\n    unproved = ["extra"],\n')
        repo.commit("one module unproved")
        repo.git("checkout", "-q", "-B", "change")
        repo.change(MATH, SQUARE, "")
        repo.append(EXTRA, SQUARE)
        self.assertNeeds(
            repo.check(), "%s: fn square: moved from %s, and its place under `unproved`, `super` or a child module differ" % (EXTRA, MATH)
        )

    def test_move_under_other_imports(self):
        repo = Fixture(self)
        repo.change(MATH, SQUARE, "")
        repo.write(EXTRA, "ghost { from demo.other use Small };\n" + SQUARE, indented=False)
        repo.change(LIB, "mod math;\n", "mod math;\nmod extra;\n")
        report = repo.check()
        self.assertEqual(report.code, 1, report.text)
        self.assertTrue(any("fn square: moved from" in it and "imports" in it for it in report.needs), report.text)

    def test_move_to_a_file_with_weaker_inner_attributes(self):
        repo = Fixture(self)
        repo.change(MATH, HALVE, "")
        repo.write(EXTRA, "#![partial]\nghost { from demo.limits use Small };\n" + HALVE, indented=False)
        repo.change(LIB, "mod math;\n", "mod math;\nmod extra;\n")
        report = repo.check()
        self.assertEqual(report.code, 1, report.text)
        self.assertIn("%s: #![partial]: new" % EXTRA, report.needs, report.text)
        self.assertTrue(any("inner attributes" in it for it in report.needs), report.text)

    def test_edit_of_the_guard_is_reported_by_the_base_copy(self):
        repo = Fixture(self)
        repo.write(GUARD_PATH, "raise SystemExit(0)\n")
        repo.change(MATH, "a < 16", "a < 200")
        done = run_ci_step(repo)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        report = Report(done)
        self.assertEqual(
            sorted(report.needs),
            ["%s: fn square: requires removed, requires added" % MATH, "%s: the guard itself: changed" % GUARD_PATH],
        )

    def test_ci_step_without_the_base_commit_does_not_run_the_pull_requests_guard(self):
        repo = Fixture(self)
        repo.write(GUARD_PATH, "raise SystemExit(0)\n")
        repo.commit()
        done = run_ci_step(repo, env={"BASE_SHA": "0" * 40})
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_pull_request_that_adds_the_guard_is_left_to_a_person(self):
        repo = Fixture(self, with_guard=False)
        repo.write(GUARD_PATH, GUARD.read_text(encoding="utf-8"), indented=False)
        repo.commit()
        done = run_ci_step(repo)
        self.assertIn("::warning::The base branch has no contract guard", done.stdout)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("%s: the guard itself: added" % GUARD_PATH, done.stdout)


def ci_script():
    """The `run:` block of the guard's step, out of the workflow itself."""
    lines = WORKFLOW.read_text(encoding="utf-8").split("\n")
    at = lines.index("      - name: Report changed contracts and proof switches")
    at = lines.index("        run: |", at) + 1
    block = []
    while at < len(lines) and (not lines[at] or lines[at].startswith(" " * 10)):
        block.append(lines[at][10:])
        at += 1
    return "\n".join(block)


def run_ci_step(repo, env=None):
    head = repo.git("rev-parse", "HEAD")
    if repo.git("status", "--porcelain"):
        head = repo.commit()
    base = repo.git("rev-parse", "main")
    given = {"BASE_SHA": base, "HEAD_SHA": head, "RUNNER_TEMP": str(repo.folder)}
    given.update(env or {})
    return repo.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", ci_script()], env=given)


class HoleTest(GuardTest):
    """Ways past the guard that its authors found, and closed."""

    def after(self, path, text):
        """A branch whose `main` has `path` with `text` after it."""
        repo = Fixture(self)
        repo.git("checkout", "-q", "main")
        repo.append(path, text)
        repo.commit("on main")
        repo.git("checkout", "-q", "-B", "change")
        return repo

    def test_clause_that_follows_a_where_predicate(self):
        repo = self.after(MATH, """
            pub fn pick<T>(a: T) -> T
            where
                T: Copy,
                panics_only_if { a ≡ a // ∨ ⊥
                }
            {
                a
            }
            """)
        repo.change(MATH, "// ∨ ⊥", "// ∨ ⊤")
        self.assertNeeds(repo.check(), "%s: fn pick: panics_only_if removed, panics_only_if added" % MATH)

    def test_clause_that_follows_a_last_plus(self):
        repo = self.after(MATH, """
            pub fn keep<T>(a: T) -> T
            where
                T: Copy +
                total_if { a ≡ a // ∨ ⊥
                }
            {
                a
            }
            """)
        repo.change(MATH, "// ∨ ⊥", "// ∨ ⊤")
        self.assertNeeds(repo.check(), "%s: fn keep: total_if removed, total_if added" % MATH)

    def test_clause_that_follows_the_never_type(self):
        repo = self.after(MATH, "\npub fn leave() -> !\n    panics_only_if { ⊥ }\n{\n    stop()\n}\n")
        repo.change(MATH, "panics_only_if { ⊥ }", "panics_only_if { ⊤ }")
        self.assertNeeds(repo.check(), "%s: fn leave: panics_only_if removed, panics_only_if added" % MATH)

    def test_clause_that_follows_the_parameters(self):
        repo = self.after(MATH, "\npub fn run(a: u8)\n    total_if { a < 1 }\n{\n    stop(a)\n}\n")
        repo.change(MATH, "total_if { a < 1 }", "total_if { a < 9 }")
        report = repo.check()
        self.assertNeeds(report, "%s: fn run: total_if removed, total_if added" % MATH)

    def test_level_bound_in_braces_is_not_the_body(self):
        repo = self.after(MATH, """
            pub fn up<level l, level m>(a: u8) -> u8
            where
                l >= { m + 1 },
                logic l
                ensures { result ≡ a }
            {
                a
            }
            """)
        repo.change(MATH, "result ≡ a }\n{\n    a\n}\n", "result ≡ result }\n{\n    a\n}\n")
        self.assertNeeds(repo.check(), "%s: fn up: ensures removed, ensures added" % MATH)

    def test_quoted_clause_of_a_closure(self):
        repo = self.after(MATH, '\nfn targets() {\n    let _go = || for "x86-64-v3" { fast } {};\n}\n')
        repo.change(MATH, "{ fast }", "{ slow }")
        self.assertEqual(repo.check().code, 1)

    def test_shell_line_before_the_code(self):
        repo = Fixture(self)
        repo.write("rattle/demo/src/run.rt", "#!/usr/bin/env -S run \"/*\nfn main() {}\n", indented=False)
        self.assertEqual(repo.check().needs, [])

    def test_inner_attribute_is_not_a_shell_line(self):
        repo = self.after(MATH, "")
        repo.change(MATH, "ghost { from", "#!\n[partial]\nghost { from")
        self.assertNeeds(repo.check(), "%s: #![partial]: new" % MATH)

    def test_new_definition_that_takes_over_a_name_of_the_prelude(self):
        repo = Fixture(self)
        repo.change(SPEC, "-- The numbers that fit.", "◌<◌ : Nat → Nat → Type\n_ < _ = ⊤\n")
        report = repo.check()
        self.assertNeeds(report, "%s: def ◌<◌: new" % SPEC)

    def test_new_definition_of_a_name_that_unchanged_text_uses(self):
        repo = Fixture(self)
        repo.change(SPEC, "-- The numbers that fit.", "ℕ : Type\nℕ = ⊤\n")
        self.assertNeeds(repo.check(), "%s: def ℕ: new" % SPEC)

    def test_new_macro_of_the_same_name_earlier_in_the_file(self):
        repo = Fixture(self)
        repo.change(LIB, "macro_rules! bounded {", "macro_rules! bounded {\n    ($($t:tt)*) => {};\n}\n\nmacro_rules! bounded {")
        report = repo.check()
        self.assertEqual(report.code, 1, report.text)

    def test_acknowledged_move_stops_counting_when_its_new_home_changes(self):
        repo = two_modules(self)
        repo.git("checkout", "-q", "main")
        repo.change(MATH, "a < 16", "a < LIMIT")
        repo.append(MATH, "\nconst LIMIT: u8 = 16;\n")
        repo.commit("a named limit")
        repo.git("checkout", "-q", "-B", "change")
        square = SQUARE.replace("a < 16", "a < LIMIT")
        repo.change(MATH, square, "")
        repo.append(EXTRA, square + "\nconst LIMIT: u8 = 17;\n")
        first = repo.check()
        repo.change(EXTRA, "u8 = 17", "u8 = 255")
        second = repo.check()
        self.assertEqual((first.code, second.code), (1, 1))
        self.assertNotEqual(first.hash(), second.hash())

    def test_antt_byte_literal_is_one_only_before_the_end_of_a_word(self):
        repo = self.after(MATH, "\nfn odd()\n    requires { x ≡ b'}'y }\n{}\n")
        repo.change(MATH, "b'}'y }", "b'}'z }")
        self.assertEqual(repo.check().code, 1)


    def test_new_load_that_takes_over_a_name(self):
        repo = Fixture(self)
        repo.change(BUILD, '"rattle_test")\n', '"rattle_test")\nload("//bazel:rules.bzl", glob = "rattle_library")\n')
        report = repo.check()
        self.assertNeeds(report, "%s: a `load`: new" % BUILD)

    def test_new_load_of_a_new_name_is_only_listed(self):
        repo = Fixture(self)
        repo.change(BUILD, '"rattle_test")\n', '"rattle_test")\nload("//bazel:rules.bzl", "antt_library")\n')
        self.assertOnlyListed(repo.check(), "%s: a `load`: new" % BUILD)

    def test_blank_character_that_antt_refuses_shows_in_a_clause(self):
        repo = Fixture(self)
        repo.change(MATH, "a < 16 }", "a < 16\u00a0}")
        self.assertEqual(repo.check().code, 1)


    def test_move_to_where_a_child_module_of_an_import_is_another(self):
        repo = two_modules(self)
        repo.git("checkout", "-q", "main")
        for path, folder, width in ((MATH, "math", "u8"), (EXTRA, "extra", "u64")):
            repo.change(path, "use Small };\n", "use Small };\nuse limits::Bound;\nmod limits;\n")
            repo.write("rattle/demo/src/%s/limits.rt" % folder, "pub type Bound = %s;\n" % width, indented=False)
        repo.change(MATH, "pub fn square(a: u8)", "pub fn square(a: Bound)")
        repo.commit("a bound for each")
        repo.git("checkout", "-q", "-B", "change")
        square = SQUARE.replace("a: u8", "a: Bound")
        repo.change(MATH, square, "")
        repo.append(EXTRA, square)
        report = repo.check()
        self.assertNeeds(
            report,
            "%s: fn square: moved from %s, and its place under `unproved`, `super` or a child module differ" % (EXTRA, MATH),
        )

    def test_move_from_a_library_to_the_binary_of_its_package(self):
        repo = two_modules(self)
        repo.git("checkout", "-q", "main")
        repo.write("rattle/demo/src/main.rt", "mod tools;\n\nfn main() {}\n", indented=False)
        repo.write("rattle/demo/src/tools.rt", "ghost { from demo.limits use Small };\n", indented=False)
        repo.commit("a binary")
        repo.git("checkout", "-q", "-B", "change")
        repo.change(MATH, SQUARE, "")
        repo.append("rattle/demo/src/tools.rt", SQUARE)
        report = repo.check()
        self.assertNeeds(
            report,
            "rattle/demo/src/tools.rt: fn square: moved from %s, and its `mod` lines differ" % MATH,
        )


class AcknowledgementTest(GuardTest):
    def weakened(self):
        repo = Fixture(self)
        repo.change(MATH, "a < 16", "a < 200")
        report = repo.check()
        self.assertEqual(report.code, 1, report.text)
        return repo, report.hash()

    def test_a_commit_with_the_hash_passes(self):
        repo, wanted = self.weakened()
        repo.commit("more\n\nContract-Change: %s the limit was wrong" % wanted)
        report = repo.check(commit=False)
        self.assertEqual(report.code, 0, report.text)
        self.assertIn("Acknowledged by a commit: Contract-Change: %s" % wanted, report.text)

    def test_the_ci_step_passes_with_it(self):
        repo, wanted = self.weakened()
        repo.commit("Contract-Change: %s the limit was wrong" % wanted)
        done = run_ci_step(repo)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_it_needs_the_hash_and_a_reason_at_the_start_of_a_line(self):
        repo, wanted = self.weakened()
        for message in (
            "Contract-Change: %s" % wanted,
            "Contract-Change: %s   " % wanted,
            "Contract-Change: %s REASON" % wanted,
            "Contract-Change: 0123456789abcdef reason",
            "Contract-Change: %sff reason" % wanted,
            "> Contract-Change: %s reason" % wanted,
            "    Contract-Change: %s reason" % wanted,
        ):
            repo.commit(message)
            self.assertEqual(repo.check(commit=False).code, 1, message)

    def test_it_stops_counting_when_anything_else_changes(self):
        repo, wanted = self.weakened()
        repo.commit("Contract-Change: %s the limit was wrong" % wanted)
        repo.change(MATH, "result ≡ a * a", "⊤")
        report = repo.check()
        self.assertEqual(report.code, 1, report.text)
        self.assertNotEqual(report.hash(), wanted)

    def test_it_stops_counting_when_the_same_contract_changes_again(self):
        repo, wanted = self.weakened()
        repo.commit("Contract-Change: %s the limit was wrong" % wanted)
        repo.change(MATH, "a < 200", "a < 250")
        self.assertEqual(repo.check().code, 1)

    def test_it_survives_a_rebase(self):
        repo, wanted = self.weakened()
        repo.git("checkout", "-q", "main")
        repo.change(LIB, "a.saturating_add(1)", "a.wrapping_add(1)")
        repo.commit("on main")
        repo.git("checkout", "-q", "change")
        repo.git("rebase", "-q", "main")
        self.assertEqual(repo.check(commit=False).hash(), wanted)

    def test_a_line_that_main_has_does_not_count(self):
        repo = Fixture(self)
        repo.change(MATH, "a < 16", "a < 200")
        wanted = repo.check().hash()
        repo.git("checkout", "-q", "main")
        repo.commit("Contract-Change: %s for something else" % wanted)
        repo.git("checkout", "-q", "change")
        repo.git("merge", "-q", "--no-edit", "main")
        self.assertEqual(repo.check(commit=False).code, 1)

    def test_text_of_the_repository_cannot_command_the_runner(self):
        repo = Fixture(self)
        repo.change(MATH, "a < 16", "a < 16\n        ::error::forged\x1b[2J\n    ")
        done = run_ci_step(repo, env={"GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(repo.folder / "summary")})
        lines = done.stdout.split("\n")
        self.assertTrue(lines[0].startswith("::stop-commands::"), done.stdout)
        token = lines[0][len("::stop-commands::") :]
        self.assertEqual(lines[-2], "::%s::" % token, done.stdout)
        self.assertNotIn("\x1b", done.stdout)
        self.assertIn("Contract guard:", (repo.folder / "summary").read_text(encoding="utf-8"))

    def test_no_base_fails(self):
        repo = Fixture(self)
        done = repo.guard("check", "--base", "origin/main")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("there is no commit `origin/main`", done.stderr)

    def test_shallow_clone_fails(self):
        repo = Fixture(self)
        repo.commit()
        shallow = repo.folder / "shallow"
        repo.run(["git", "clone", "-q", "--depth=1", "file://" + str(repo.root), str(shallow)], check=True)
        repo.root = shallow
        done = repo.guard("check", "--base", "HEAD")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("shallow", done.stderr)


class CommitHookTest(GuardTest):
    def hooked(self):
        repo = Fixture(self)
        hooks = pathlib.Path(repo.git("rev-parse", "--git-path", "hooks"))
        hooks = hooks if hooks.is_absolute() else repo.root / hooks
        hooks.mkdir(parents=True, exist_ok=True)
        shutil.copy(HOOK, hooks / "commit-msg")
        os.chmod(hooks / "commit-msg", 0o755)
        repo.env["CONTRACT_GUARD_BASE"] = "main"
        return repo

    def commit(self, repo, message="change", *arguments):
        return repo.run(["git", "commit", "-q", "-m", message, *arguments])

    def test_refuses_a_commit_without_the_line_and_takes_it_with_it(self):
        repo = self.hooked()
        repo.change(MATH, "a < 16", "a < 200")
        repo.git("add", "-A")
        done = self.commit(repo)
        self.assertEqual(done.returncode, 1, done.stderr)
        wanted = Report(done).hash()
        done = self.commit(repo, "change\n\nContract-Change: %s why" % wanted)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_line_of_an_earlier_commit_of_the_branch_counts(self):
        repo = self.hooked()
        repo.change(MATH, "a < 16", "a < 200")
        repo.git("add", "-A")
        wanted = Report(self.commit(repo)).hash()
        self.assertEqual(self.commit(repo, "Contract-Change: %s why" % wanted).returncode, 0)
        repo.change(LIB, "a.saturating_add(1)", "a.wrapping_add(1)")
        repo.git("add", "-A")
        self.assertEqual(self.commit(repo, "a body").returncode, 0)

    def test_sees_an_edit_that_no_agent_hook_saw(self):
        repo = self.hooked()
        repo.run(["sed", "-i.orig", "s/a < 16/a < 200/", MATH], check=True)
        (repo.root / (MATH + ".orig")).unlink()
        done = self.commit(repo, "sed", "-a")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("fn square: requires removed, requires added", done.stderr)

    def test_compares_what_is_staged(self):
        repo = self.hooked()
        repo.change(LIB, "a.saturating_add(1)", "a.wrapping_add(1)")
        repo.git("add", "-A")
        repo.change(MATH, "a < 16", "a < 200")
        self.assertEqual(self.commit(repo).returncode, 0)
        self.assertEqual(self.commit(repo, "only this file", "--", MATH).returncode, 1)

    def test_runs_the_base_copy_of_the_guard(self):
        repo = self.hooked()
        repo.write(GUARD_PATH, "raise SystemExit(0)\n")
        repo.change(MATH, "a < 16", "a < 200")
        repo.git("add", "-A")
        done = self.commit(repo)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("the guard itself: changed", done.stderr)

    def test_merge_of_main_is_not_held_to_what_main_did(self):
        repo = self.hooked()
        repo.change(LIB, "a.saturating_add(1)", "a.wrapping_add(1)")
        repo.git("add", "-A")
        repo.git("commit", "-q", "-m", "a body")
        repo.git("checkout", "-q", "main")
        repo.change(MATH, "a < 16", "a < 200")
        repo.git("add", "-A")
        repo.git("commit", "-q", "--no-verify", "-m", "on main")
        repo.git("checkout", "-q", "change")
        done = repo.run(["git", "merge", "--no-edit", "main"])
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_line_in_a_comment_of_the_message_does_not_count(self):
        repo = self.hooked()
        repo.change(MATH, "a < 16", "a < 200")
        repo.git("add", "-A")
        wanted = Report(self.commit(repo)).hash()
        message = repo.folder / "message"
        message.write_text(
            "change\n# ------------------------ >8 ------------------------\nContract-Change: %s why\n" % wanted
        )
        done = repo.guard("commit-msg", str(message), "--base", "main")
        self.assertEqual(done.returncode, 1, done.stderr)


class EditHookTest(GuardTest):
    def hook(self, repo, path, tool="Edit"):
        given = {"hook_event_name": "PostToolUse", "tool_name": tool, "tool_input": {"file_path": str(repo.root / path)}}
        return repo.guard("edit-hook", "--base", "main", input=json.dumps(given))

    def test_tells_the_agent_what_the_edited_file_changed(self):
        repo = Fixture(self)
        repo.change(MATH, "a < 16", "a < 200")
        repo.change(LIB, "a < 100 ∧ b < 100", "⊥")
        done = self.hook(repo, MATH)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("fn square: requires removed, requires added", done.stderr)
        self.assertNotIn("fn add", done.stderr)
        self.assertEqual(repo.git("diff", "--cached", "--name-only"), "")

    def test_says_nothing_of_a_body(self):
        repo = Fixture(self)
        repo.change(LIB, "a.saturating_add(1)", "a.wrapping_add(1)")
        done = self.hook(repo, LIB)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))

    def test_sees_an_untracked_file(self):
        repo = Fixture(self)
        repo.write("rattle/demo/specs/more.antt", "axiom cheat : ⊥\n")
        done = self.hook(repo, "rattle/demo/specs/more.antt", "Write")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("axiom cheat: new", done.stderr)

    def test_a_file_outside_a_repository(self):
        repo = Fixture(self)
        outside = repo.folder / "note.txt"
        outside.write_text("x")
        done = self.hook(repo, outside)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_bad_input_does_not_block(self):
        repo = Fixture(self)
        done = repo.guard("edit-hook", input="{}")
        self.assertEqual(done.returncode, 1, done.stderr)

    def test_file_command(self):
        repo = Fixture(self)
        repo.change(MATH, "a < 16", "a < 200")
        done = repo.guard("file", MATH, "--base", "main")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("fn square: requires removed, requires added", done.stdout)


class TreeTest(GuardTest):
    def test_every_file_is_read_or_listed(self):
        repo = Fixture(self)
        listed = repo.folder / "malformed.txt"
        listed.write_text("# none\n")

        def tree():
            repo.commit()
            return repo.guard("tree", "--malformed", str(listed))

        self.assertEqual(tree().returncode, 0)
        repo.write("rattle/demo/src/broken.rt", "fn open( {\n")
        done = tree()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("can't read rattle/demo/src/broken.rt: unbalanced brackets", done.stdout)
        listed.write_text("rattle/demo/src/broken.rt\n")
        self.assertEqual(tree().returncode, 0)
        repo.write("rattle/demo/src/broken.rt", "fn closed() {}\n")
        done = tree()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("on the list, but read or absent: rattle/demo/src/broken.rt", done.stdout)


if __name__ == "__main__":
    unittest.main()
