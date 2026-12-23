"""One run at a time in work/, and one time limit for all of a crate's builds. The clock here is a list."""
import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import couplet as c

try:
    import fcntl
except ImportError:
    fcntl = None

BUSY = "Another command (pid=7) is running. Waiting for it to complete on the server (server_pid=9)...\n"
LOCKED = "Another command holds the output base lock: \n  pid=7\nWaiting for it to complete...\n"


def run_main(*argv, err=None):
    out, err = io.StringIO(), err if err is not None else io.StringIO()
    with patch.object(c.sys, "argv", ["couplet", *argv]), redirect_stdout(out), redirect_stderr(err):
        code = c.main()
    return code, out.getvalue(), err.getvalue()


def held(path):
    """Whether somebody has the lock on this file."""
    with path.open("a") as again:
        try:
            fcntl.flock(again, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        return False


def refuse(text, prefixes, why):
    lines = [i for i, line in enumerate(text.splitlines(), 1) if line.startswith(prefixes)]
    return "".join(f"error: {why}\n --> Couplet.antt:{i}:1\n" for i in lines) + f"found {len(lines)} errors"


class FakeAntt:
    """Answers the builds of one loose function: probe, check, confirm, final, then two witness bodies.
    Build n takes `cost[n]` seconds on the clock, and `answers[n]` replaces its output."""

    def __init__(self, clock):
        self.clock, self.cost, self.answers, self.timeouts = clock, {}, {}, []

    def __call__(self, copy, target, timeout=600):
        self.timeouts.append(timeout)
        n = len(self.timeouts)
        self.clock[0] += self.cost.get(n, 0)
        if n in self.answers:
            return False, self.answers[n], 0
        text = (copy / "proofs/Couplet.antt").read_text()
        if n == 1:
            why = "computed as far as they go, the two types are `⊥` (expected) and `Unit` (found)"
            return False, refuse(text, ("couplet-probe",), why), 0
        if n == 2:
            why = "at `res_r` = 1, `res_s` = 0, `in_x` = 1"
            return False, refuse(text, ("pub couplet-impossible", "pub couplet-unique"), why), 0
        return True, "", 0


class Checkout(unittest.TestCase):
    """A private checkout and clock. No test here starts Bazel or waits."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        (self.root / "bazel").mkdir()
        (self.root / "bazel/rules.bzl").write_text("")
        work = self.root / "work"
        for name, value in [("ROOT", self.root), ("WORK", work), ("REPORTS", work / "reports"),
                            ("EVIDENCE", work / "evidence"), ("LAST_RUN", work / "last_run.json"),
                            ("LEDGER", self.root / "ledger.json"), ("ATTEMPTS", self.root / "attempts"),
                            ("ATTEMPT_LOG", work / "attempts.log")]:
            self.patch(c, name, value)
        self.patch(c.shutil, "which", lambda _: "/usr/bin/bazel")
        self.patch(c, "load_settings", lambda _: {"plain": False, "colors": {}})
        environ = patch.dict(c.os.environ)   # tests/run.sh may run with limits of its own
        environ.start()
        self.addCleanup(environ.stop)
        for name in ["COUPLET_CRATE_LIMIT", "COUPLET_BATCH_LIMIT"]:
            c.os.environ.pop(name, None)
        self.clock = [0.0]
        self.patch(c.time, "monotonic", lambda: self.clock[0])

    def patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def crate(self, name="a"):
        crate = self.root / "crates" / name
        (crate / "src").mkdir(parents=True)
        (crate / "BUILD.bazel").write_text('load("//bazel:rules.bzl", "rattle_library")\nrattle_library(name = "k")\n')
        (crate / "src/lib.rt").write_text("pub fn f(x: u8) -> u8 ensures { result ≤ x } { x }\n")
        return crate

    def check(self, antt, crate=None):
        with patch.object(c, "bazel_build", antt):
            report = c.check_crate(crate or self.crate(), log=lambda _: None)
        return report["functions"][0]


@unittest.skipIf(fcntl is None, "needs flock")
class OneAtATime(Checkout):
    def test_every_command_that_writes_copies_holds_the_work_folder(self):
        seen = []

        def check(crate_dir, **_):
            seen.append(held(c.WORK / ".lock"))
            return {"crate": "crates/a", "functions": []}

        crate = str(self.crate())
        entry = {"function": "f", "verdict": "loose", "hash": c.HASH_PREFIX + "0", "contract": "c"}
        c.WORK.mkdir()
        c.LAST_RUN.write_text(json.dumps([{"crate": "crates/a", "functions": [entry]}]))
        with patch.object(c, "check_crate", check):
            for argv in [("accept", "f", "--reason", "x", "--keep", "result"), ("check", crate),
                         ("strengthen", crate, "f", "--ensures", "result ≡ x")]:
                before = len(seen)
                run_main(*argv)
                self.assertEqual(seen[before:], [True], argv[0])
                self.assertFalse(held(c.WORK / ".lock"), argv[0])

    def test_a_second_run_says_so_and_waits(self):
        c.WORK.mkdir()
        holder = (c.WORK / ".lock").open("a")
        self.addCleanup(holder.close)
        fcntl.flock(holder, fcntl.LOCK_EX)
        clock = self.clock

        class TheFirstRunEnds(io.StringIO):   # once the second one has said something
            def write(self, text):
                fcntl.flock(holder, fcntl.LOCK_UN)
                clock[0] = 10_000.0           # waiting must not count toward the batch limit
                return super().write(text)

        crate = str(self.crate())
        with patch.object(c, "check_crate", return_value={"crate": "crates/a", "functions": []}) as check:
            code, _, err = run_main("check", crate, err=TheFirstRunEnds())
        self.assertIn("waiting", err.splitlines()[0])
        check.assert_called_once()
        self.assertEqual(code, 0)

    def test_like_names_get_their_own_folder_report_and_evidence(self):
        crates = [self.crate("a-b"), self.crate("a_b")]
        self.assertNotEqual(c.make_copy(crates[0]), c.make_copy(crates[1]))
        reports = [{"crate": f"crates/{name}", "functions": []} for name in ["a-b", "a_b"]]
        with patch.object(c, "check_crate", side_effect=reports):
            run_main("check", *map(str, crates))
        self.assertEqual(len(list(c.REPORTS.glob("*.json"))), 2)
        for crate in crates:
            self.assertEqual(self.check(FakeAntt(self.clock), crate)["verdict"], "loose")
        self.assertEqual(len(list(c.EVIDENCE.glob("*.rt"))), 4)


class TimeLimits(Checkout):
    def test_the_witness_builds_share_the_crate_limit(self):
        antt = FakeAntt(self.clock)
        antt.cost = {1: 100, 4: 300, 5: 50}
        self.assertEqual(self.check(antt)["verdict"], "loose")
        self.assertEqual(antt.timeouts, [600, 500, 500, 500, 200, 150])

    def test_no_witness_build_past_the_deadline(self):
        antt = FakeAntt(self.clock)
        antt.cost = {4: 700}
        entry = self.check(antt)
        self.assertEqual((entry["verdict"], entry["reason"]), ("unknown", "timeout"))
        self.assertEqual(entry["why"], "over the 10 minute limit for one crate")
        self.assertNotIn("witness", entry)
        self.assertEqual(len(antt.timeouts), 4)

    def test_a_witness_build_out_of_time_is_a_timeout(self):
        antt = FakeAntt(self.clock)
        antt.answers = {5: "TIMEOUT after 5 s\n"}
        entry = self.check(antt)
        self.assertEqual((entry["verdict"], entry["reason"]), ("unknown", "timeout"))
        self.assertNotIn("witness", entry)
        self.assertEqual(len(antt.timeouts), 5)
        self.assertEqual(list(c.WORK.glob("*__witness_*")), [])

    def test_a_busy_bazel_is_named(self):
        # the probe, a lemma round, the final build and a witness body; from Bazel's server or its client
        for n, message in [(1, BUSY), (2, BUSY), (4, BUSY), (5, BUSY), (1, LOCKED)]:
            with self.subTest(build=n, message=message):
                antt = FakeAntt(self.clock)
                antt.answers = {n: "TIMEOUT after 600 s\n" + message}
                entry = self.check(antt, self.crate(f"c{n}{len(message)}"))
                self.assertEqual((entry["verdict"], entry["reason"]), ("unknown", "timeout"))
                self.assertIn("another command", entry["why"])
        antt = FakeAntt(self.clock)   # the next crate starts clean
        antt.answers = {1: "TIMEOUT after 600 s\n"}
        self.assertEqual(self.check(antt, self.crate("d"))["why"], "over the 10 minute limit for one crate")

    def test_a_timeout_keeps_what_bazel_printed(self):
        crate = self.crate()
        for stdout, stderr in [(b"half a line", BUSY.encode() + b"\xe2"), (None, None)]:
            expired = subprocess.TimeoutExpired("bazel", 5, output=stdout, stderr=stderr)
            with patch.object(c.subprocess, "run", side_effect=expired):
                ok, output, _ = c.bazel_build(crate, "k", 5)
            self.assertFalse(ok)
            self.assertEqual(output.splitlines()[0], "TIMEOUT after 5 s")
            if stdout:
                self.assertIn("half a line", output)
                self.assertIn("Another command (pid=7)", output)

    def test_no_build_starts_without_time_left(self):
        with patch.object(c.subprocess, "run") as run:
            ok, output, _ = c.bazel_build(self.crate(), "k", -3)
        run.assert_not_called()
        self.assertFalse(ok)
        self.assertTrue(output.startswith("TIMEOUT"))

    def test_the_crate_limit_can_be_set(self):
        c.os.environ["COUPLET_CRATE_LIMIT"] = "90"
        antt = FakeAntt(self.clock)
        antt.cost = {4: 100}
        entry = self.check(antt)
        self.assertEqual(antt.timeouts[0], 90)
        self.assertEqual(entry["why"], "over the 90 second limit for one crate")

    def test_a_kept_part_names_the_limit_that_was_set(self):
        c.os.environ["COUPLET_CRATE_LIMIT"] = "7200"
        fn, = c.read_functions("pub fn id(x: u8) -> u8 ensures { ⊤ } { x }")
        out_of_time = lambda lemmas, label: ({}, "timeout")
        answer = c.check_keep("k", fn, "result", "Unit", "", out_of_time, None, self.root)
        self.assertEqual(answer, {"ok": False, "why": "over the 120 minute limit for one crate"})

    def test_the_batch_limit_can_be_set(self):
        crates = [str(self.crate("a")), str(self.crate("b"))]

        def check(crate_dir, **_):
            self.clock[0] += 100
            return {"crate": f"crates/{crate_dir.name}", "functions": []}

        for limit, code, started in [("60", 2, 1), ("7200", 0, 2)]:
            c.os.environ["COUPLET_BATCH_LIMIT"] = limit
            with patch.object(c, "check_crate", check):
                got, out, _ = run_main("check", "--json", *crates)
            self.assertEqual(got, code)
            self.assertEqual(sum("skipped" not in r for r in json.loads(out)["crates"]), started)

    def test_a_limit_must_be_whole_seconds(self):
        crate = str(self.crate())
        for name in ["COUPLET_CRATE_LIMIT", "COUPLET_BATCH_LIMIT"]:
            for value in ["0", "-1", "1.5", "ten", ""]:
                with self.subTest(name=name, value=value), patch.dict(c.os.environ, {name: value}):
                    with patch.object(c, "check_crate") as check:
                        code, _, err = run_main("check", crate)
                    check.assert_not_called()
                    self.assertEqual(code, 2)
                    self.assertIn(name, err)
                    self.assertEqual(err.count("\n"), 1)


if __name__ == "__main__":
    unittest.main()
