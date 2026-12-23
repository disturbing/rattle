"""Where requires needs `replicate` unfolded, the lemma that looks for a contract nothing meets has to unfold it too.
Otherwise it can't show that an input is allowed, so it refutes nothing."""
import unittest

from test_unsatisfiable import check, lift, unique

SOURCE = """pub fn f(s: &[u8]) -> u8
    requires { s.now ≡ specs.replicate (length s.now) 0 }
    ensures { (result ≡ 1) × (result ≡ 2) }
{ loop {} }
"""


def as_antt_does(block):
    """AnTT here proves this requires only in a lemma that unfolds replicate."""
    return unique(block) or block.startswith(("pub couplet-allowed", "pub couplet-impossible")) \
        and "\nunfolding replicate\n" in block


class RequiresWithReplicate(unittest.TestCase):
    def test_nothing_meets_it(self):
        row, _ = check(SOURCE, lift("Path ℕ res_r 1 × Path ℕ res_r 2"), as_antt_does,
                       requires=lift("Path (List ℕ) in_s.now (replicate {A = ℕ} (length in_s.now) 0)"),
                       full="std.Logic.Lift {0, 𝓁} (couplet_res ≡ 1 × couplet_res ≡ 2)")
        self.assertEqual((row["verdict"], row.get("strategy")), ("impossible", "omega or grind"))


if __name__ == "__main__":
    unittest.main()
