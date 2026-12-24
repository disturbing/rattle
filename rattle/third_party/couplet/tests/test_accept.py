"""`accept CRATE:NAME` takes the crate the user wrote, not one whose path merely ends in the same letters."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import couplet as c


class NamedCrate(unittest.TestCase):
    def accept(self, fn, *crates):
        """`accept fn` after a check that found f loose in each of these crates. Returns the ledger's keys."""
        last = [{"crate": crate, "functions": [{"function": "f", "verdict": "loose", "contract": "c",
                                                "hash": c.HASH_PREFIX + "0"}]} for crate in crates]
        with tempfile.TemporaryDirectory() as folder:
            run, ledger = Path(folder) / "last_run.json", Path(folder) / "ledger.json"
            run.write_text(json.dumps(last))
            with patch.object(c, "LAST_RUN", run), patch.object(c, "LEDGER", ledger), redirect_stdout(io.StringIO()):
                try:
                    c.accept(fn, "loose on purpose")
                finally:
                    self.saved = list(json.loads(ledger.read_text())) if ledger.exists() else []
        return self.saved

    def test_not_a_crate_that_only_ends_in_those_letters(self):
        with self.assertRaisesRegex(c.CoupletError, "wasn't in the last check"):
            self.accept("mycrate:f", "x/notmycrate")
        self.assertEqual(self.saved, [])
        with self.assertRaisesRegex(c.CoupletError, "wasn't in the last check"):
            self.accept("crate:f", "x/mycrate")
        self.assertEqual(self.saved, [])

    def test_the_named_one_of_two_like_names(self):
        self.assertEqual(self.accept("mycrate:f", "x/notmycrate", "x/mycrate"), ["x/mycrate:f"])

    def test_the_whole_path_or_the_end_of_it(self):
        for hint in ["a/x/mycrate", "x/mycrate", "mycrate"]:
            with self.subTest(hint=hint):
                self.assertEqual(self.accept(f"{hint}:f", "a/x/mycrate"), ["a/x/mycrate:f"])

    def test_a_whole_path_wins_over_the_end_of_a_longer_one(self):
        # Otherwise nothing the user can type would name the shorter of the two.
        self.assertEqual(self.accept("x/mycrate:f", "a/x/mycrate", "x/mycrate"), ["x/mycrate:f"])

    def test_an_end_that_two_crates_share_still_asks_which(self):
        with self.assertRaisesRegex(c.CoupletError, "is in several crates"):
            self.accept("mycrate:f", "a/mycrate", "b/mycrate")
        self.assertEqual(self.saved, [])


if __name__ == "__main__":
    unittest.main()
