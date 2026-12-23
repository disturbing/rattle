"""Exit code 1 means a loose or changed contract. A failure of Couplet's own must not use it, and --json must still
print something a script can read."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import couplet as c


def run_main(*argv):
    out, err = io.StringIO(), io.StringIO()
    with patch.object(c.sys, "argv", ["couplet", *argv]), redirect_stdout(out), redirect_stderr(err):
        code = c.main()
    return code, out.getvalue(), err.getvalue()


def loose(crate):
    entry = {"function": "f", "verdict": "loose", "hash": "h", "contract": "c",
             "counterexample": {"inputs": {"x": 1}, "r": 0, "s": 1}}
    return {"crate": crate, "target": crate[-1], "functions": [entry]}


class Checkout(unittest.TestCase):
    """A private checkout with two small crates. No test here starts Bazel."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "bazel").mkdir()
        (self.root / "bazel/rules.bzl").write_text("")
        for name in "ab":
            crate = self.root / "crates" / name
            (crate / "src").mkdir(parents=True)
            (crate / "BUILD.bazel").write_text(f'load("//bazel:rules.bzl", "rattle_library")\nrattle_library(name = "{name}")\n')
            (crate / "src/lib.rt").write_text("pub fn f(x: u8) -> u8 ensures { result ≤ x } { x }\n")
        work = self.root / "work"
        for name, value in [("ROOT", self.root), ("WORK", work), ("REPORTS", work / "reports"),
                            ("LAST_RUN", work / "last_run.json"), ("LEDGER", self.root / "ledger.json")]:
            self.enterContext(patch.object(c, name, value))
        self.enterContext(patch.object(c.shutil, "which", return_value="/usr/bin/bazel"))
        self.enterContext(patch.object(c, "load_settings", return_value={"plain": False, "colors": {}}))
        self.crates = [str(self.root / "crates" / name) for name in "ab"]

    def check_two(self, first):
        """`check --json` of both crates, where checking the first one raises `first`."""
        with patch.object(c, "check_crate", side_effect=[first, loose("crates/b")]):
            code, out, err = run_main("check", "--json", *self.crates)
        report = json.loads(out)
        self.assertEqual((code, report["exit_code"]), (2, 2))
        self.assertEqual([r["crate"] for r in report["crates"]], ["crates/a", "crates/b"])
        self.assertEqual(report["crates"][1]["functions"][0]["verdict"], "loose")
        self.assertEqual(json.loads(c.LAST_RUN.read_text()), report["crates"])
        self.assertEqual(report["crates"][0]["functions"], [])
        return report["crates"][0]["error"], err


class OneCrate(Checkout):
    def test_a_crash_leaves_the_other_crates(self):
        error, err = self.check_two(ValueError("unbalanced\n("))
        self.assertEqual(error, "Couplet failed: ValueError: unbalanced (")
        self.assertIn("Traceback", err)

    def test_a_problem_the_caller_can_fix_is_told_without_a_traceback(self):
        error, err = self.check_two(c.CoupletError("couplet: can't read attempts/x.toml"))
        self.assertEqual(error, "couplet: can't read attempts/x.toml")
        self.assertNotIn("Traceback", err)

    def test_no_fail_does_not_hide_it(self):
        with patch.object(c, "check_crate", side_effect=[KeyError("x"), loose("crates/b")]):
            code, _, _ = run_main("check", "--no-fail", *self.crates)
        self.assertEqual(code, 2)


class Anywhere(Checkout):
    def test_a_crash_outside_the_crates(self):
        with patch.object(c, "find_crate", side_effect=RuntimeError("boom\nsecond line")):
            code, out, err = run_main("check", "--json", self.crates[0])
            report = json.loads(out)
            self.assertEqual((code, report["exit_code"], report["crates"]), (2, 2, []))
            self.assertEqual(report["error"], "Couplet failed: RuntimeError: boom second line")
            self.assertTrue(err.endswith("\nCouplet failed: RuntimeError: boom second line\n"), err)
            code, out, _ = run_main("check", self.crates[0])
        self.assertEqual((code, out), (2, ""))

    def test_accept_with_a_last_run_it_cannot_use(self):
        c.WORK.mkdir()
        c.LAST_RUN.write_text("[1]")
        code, out, err = run_main("accept", "f", "--reason", "x")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("Couplet failed: TypeError: ", err)

    def test_a_mistake_is_still_one_line(self):
        code, out, err = run_main("accept", "f", "--reason", "x")
        self.assertEqual((code, out, err), (2, "", "run `couplet check` first\n"))

    def test_an_old_python(self):
        with patch.object(c.sys, "version_info", (3, 10, 14, "final", 0)), \
             patch.object(c, "check_crate", return_value=loose("crates/a")):
            code, out, err = run_main("check", "--json", self.crates[0])
        said = "couplet: needs Python 3.11 or newer, and this is 3.10."
        self.assertEqual((code, json.loads(out)["error"], err), (2, said, said + "\n"))

    def test_a_reader_that_went_away(self):
        class Gone(io.StringIO):
            def write(self, _):
                raise BrokenPipeError(32, "Broken pipe")

        with patch.object(c, "check_crate", return_value=loose("crates/a")), \
             patch.object(c.sys, "argv", ["couplet", "check", "--json", self.crates[0]]), \
             redirect_stdout(Gone()), redirect_stderr(io.StringIO()):
            self.assertEqual(c.main(), 2)


if __name__ == "__main__":
    unittest.main()
