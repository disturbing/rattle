"""No ONE-LINER for a contract that nothing can meet. The lemmas that look for one may use every tactic that
uniqueness may, and a `(x : T) →`, which no tactic reads, needs a proof that a result exists."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import couplet as c

UNSHOWN = "at most one result passes, but Couplet couldn't show that one exists"
FLAG = "pub fn f(flag: bool) -> u8\n    ensures { (flag ≡ true) × (result ≡ 1) }\n{ loop {} }\n"
BYTES = "pub fn f(s: &[u8]) -> &[u8]\n    ensures { (result.now ≡ s.now) × (result.now ≡ (1 ∷ s.now)) }\n{ loop {} }\n"
NUMBER = "pub fn f(x: u8) -> u8\n    ensures { result ≡ x }\n{ x }\n"


def generic(ensures, params="x: u8", ret="u8", before="", also=""):
    clauses = f"{also}    ensures {{ {ensures} }}\n"
    return f"{before}pub fn f<level l>({params}) -> {ret}\nwhere\n    l >= 1,\n    logic l\n{clauses}{{ loop {{}} }}\n"


def lift(text):
    return "Lift {0, 𝓁} (" + text + ")"


def leibniz(value, of="ℕ"):
    return lift(f"(P : {of} → Type 0) → P {value} → P res_r")


def record(*fields):
    """How AnTT prints several clauses of a level-generic function."""
    names = ["value"] + [f"unnamed-{i}" for i in range(2, len(fields) + 1)]
    return "Lift {1, 1 ⊔ 𝓁} record {" + "; ".join(f"{n} : {f}" for n, f in zip(names, fields)) + "}"


def unique(lemma):
    return lemma.startswith(("pub couplet-unique", "pub couplet-fields"))


def exists(lemma):
    return lemma.startswith("pub couplet-exists")


def ends(lemma):
    return lemma.startswith("pub couplet-ends")


def check(source, ens, accept=unique, requires="Unit {𝓁}", private=False, full=None):
    """check_crate on `source`, whose ensures AnTT prints as `ens`. AnTT accepts the lemmas that `accept` picks by
    their text, and refuses the rest. `full` is its second print of ensures, with every name written out; None where
    it gives none. Returns the report's row and the text of each build after the probe."""
    builds = []

    def build(copy, target, timeout=0):
        text = (copy / "proofs/Couplet.antt").read_text()
        builds.append(text)
        probe = len(builds) == 1
        bad, line = [], 1
        for block in text.split("\n\n"):
            if block.startswith(("pub couplet-", "couplet-probe", "couplet-names")) and (probe or not accept(block)):
                computed = requires if block.startswith("couplet-probe-req") else ens
                said = f"computed as far as they go, the two types are `⊥` (expected) and `{computed}` (found)"
                if not probe:
                    said = f"this hole needs `{full}`" if block.startswith("couplet-names") and full else "refused"
                bad.append(f"error: {said}\n --> Couplet.antt:{line}:1\n")
            line += block.count("\n") + 2
        return not bad, "".join(bad) + (f"found {len(bad)} errors" if bad else ""), 0

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        crate = root / "crates/k"
        (crate / "src").mkdir(parents=True)
        (crate / "BUILD.bazel").write_text('load("//bazel:rules.bzl", "rattle_library")\nrattle_library(name = "k")\n')
        (crate / "src/lib.rt").write_text(source)
        with patch.object(c, "ROOT", root), patch.object(c, "WORK", root / "work"), \
             patch.object(c, "ATTEMPTS", root / "attempts"), patch.object(c, "bazel_build", build):
            report = c.check_crate(crate, log=lambda _: None, private=private)
    return report["functions"][0], builds[1:]


def lemma(text, name):
    """The lemma called `name`, from its statement to the blank line after it."""
    start = text.index(f"pub couplet-{name} {{𝓁}} ")
    return text[start:].split("\n\n")[0].rstrip()


class Refuting(unittest.TestCase):
    """AnTT here refutes a contract only with grind, as it does for these."""

    def refuted(self, source, ens):
        only_grind = lambda block: unique(block) or block.startswith("pub couplet-impossible") and "grind (" in block
        row, builds = check(source, ens, only_grind)
        self.assertEqual((row["verdict"], row["strategy"]), ("impossible", "omega or grind"))
        self.assertIn("pub couplet-impossible0-f ", builds[-1])

    def test_a_bool_parameter(self):
        self.refuted(FLAG, lift("Path Bool in_flag true × Path ℕ res_r 1"))

    def test_an_equation_of_lists(self):
        self.refuted(BYTES, lift("Path (List ℕ) res_r.now in_s.now × Path (List ℕ) res_r.now (1 ∷ in_s.now)"))

    def test_both_tactics_are_tried_in_one_lemma(self):
        _, builds = check(NUMBER, lift("Path ℕ res_r in_x"))
        self.assertRegex(lemma(builds[0], "impossible0-f"),
                         r"λ res_r rgr0 hr\. first_of \(omega \(rgr0, hr\), grind \(rgr0, hr\)\)\)$")

    def test_a_plain_contract_needs_no_existence_proof(self):
        row, builds = check(NUMBER, lift("Path ℕ res_r in_x"),
                            full="std.Logic.Lift {0, 𝓁} (couplet_res ≡ couplet_in_0)")
        self.assertEqual((row["verdict"], row["existence"]), ("tight", "not refuted at sample inputs"))
        self.assertNotIn("couplet-exists", "".join(builds))
        self.assertNotIn("couplet-ends", "".join(builds))


class Value(unittest.TestCase):
    """`(P : …) → P E → P result` says the result is E, so AnTT can be asked whether E is one."""

    def test_a_value_that_does_not_fit(self):
        row, builds = check(generic("(P : ℕ → Type 0) → P 300 → P result"), leibniz("300"))
        self.assertEqual((row["verdict"], row["reason"], row["why"]), ("unknown", "undecided", UNSHOWN))
        self.assertNotIn("strategy", row)
        self.assertNotIn("existence", row)
        text = lemma("".join(builds), "exists-f")
        self.assertIn("(f-ensures {1 ⊔ 𝓁} ct cc in_x (300)) × ((300) < 256)", text)
        self.assertNotIn("couplet-unique", builds[-1])

    def test_a_value_that_fits(self):
        row, builds = check(generic("(P : ℕ → Type 0) → P x → P result"), leibniz("in_x"),
                            lambda block: unique(block) or exists(block))
        self.assertEqual((row["verdict"], row["existence"]),
                         ("tight", "holds: AnTT checked that the result it names meets the contract"))
        self.assertIn("(record { lower = λ P h. h }, first_of (omega (rg_x_0), grind (rg_x_0)))", lemma(builds[-1], "exists-f"))

    def test_requires_is_a_hypothesis(self):
        source = generic("(P : ℕ → Type 0) → P x → P result", also="    requires { 1 ≤ x }\n")
        row, builds = check(source, leibniz("in_x"), lambda block: unique(block) or exists(block)
                            or block.startswith("pub couplet-allowed"), requires=lift("1 ≤ in_x"))
        self.assertEqual(row["verdict"], "tight")
        self.assertRegex(lemma(builds[-1], "exists-f"), r"f-requires \{.*\} ct cc in_x → \(f-ensures")

    def test_a_usize_has_to_fit_32_bits_too(self):
        source = generic("(P : ℕ → Type 0) → P x → P result", "x: usize", "usize")
        row, builds = check(source, leibniz("in_x"), lambda block: unique(block) or exists(block))
        self.assertEqual(row["verdict"], "tight")
        self.assertIn(f"in_x < {2 ** 64} → ", lemma(builds[-1], "exists-f"))
        self.assertIn(f"((in_x) < {2 ** 64})", lemma(builds[-1], "exists-f"))
        self.assertIn(f"in_x < {2 ** 32} → ", lemma(builds[-1], "exists32-f"))
        self.assertIn(f"((in_x) < {2 ** 32})", lemma(builds[-1], "exists32-f"))
        row, _ = check(source, leibniz("in_x"),
                       lambda block: unique(block) or block.startswith("pub couplet-exists-f "))
        self.assertEqual((row["verdict"], row["why"]), ("unknown", UNSHOWN))

    def test_each_field_of_a_struct_has_to_fit(self):
        source = generic("(P : types.P → Type 0) → P (record { a = x }) → P result", ret="P",
                         before="pub struct P { pub a: u8 }\n")
        _, builds = check(source, leibniz("record {a = in_x}", "P"))
        self.assertIn("× ((record {a = in_x}).a < 256)", lemma(builds[1], "exists-f"))

    def test_only_one_whole_value_is_read(self):
        f, = c.read_functions("pub fn f(x: u8) -> u8 ensures { true } { x }")
        for printed in ["(1 → P res_r) × Lift {0, 𝓁} ((P : ℕ → Type 0) → P 300", "x → P 300", "res_r",
                        "1) × (2", "…[9 bytes]…"]:
            with self.subTest(printed):
                self.assertEqual(c.exists_lemmas(f, leibniz(printed), "Unit"), {})
        self.assertEqual(list(c.exists_lemmas(f, leibniz("(in_x % 2)"), "Unit")), ["exists"])


class Ending(unittest.TestCase):
    """Where there is no value to name, Rattle has to say that the function ends and never panics."""

    BESIDE = generic("(P : ℕ → Type 0) → P 300 → P result", also="    ensures { result ≡ x }\n")
    PRINT = record("Path ℕ res_r in_x", "(P : ℕ → Type 0) → P 300 → P res_r")

    def test_a_clause_beside_it(self):
        row, builds = check(self.BESIDE, self.PRINT)
        self.assertEqual((row["verdict"], row["reason"], row["why"]), ("unknown", "undecided", UNSHOWN))
        text = "".join(builds)
        self.assertIn("from Rattle.k.contracts use f-total_if, f-panics_only_if\n", text)
        self.assertIn("(f-total_if {1 ⊔ 𝓁} cc in_x) × (f-panics_only_if {1 ⊔ 𝓁} cc in_x → ⊥)",
                      lemma(text, "ends-f"))

    def test_an_ending_function_has_a_result(self):
        row, builds = check(self.BESIDE, self.PRINT, lambda block: unique(block) or ends(block))
        self.assertEqual((row["verdict"], row["existence"]), ("tight", "holds: total and verified"))
        self.assertIn("pub couplet-ends-f ", builds[-1])
        self.assertIn("from Rattle.k.contracts use f-total_if, f-panics_only_if\n", builds[-1])

    def test_a_private_one_is_cited_from_its_own_module(self):
        source = self.BESIDE.replace("pub fn", "fn")
        row, builds = check(source, self.PRINT, lambda block: unique(block) or ends(block), private=True)
        self.assertEqual(row["verdict"], "tight")
        self.assertIn("from Rattle.k.crate.contracts use f-total_if, f-panics_only_if\n", builds[-1])

    def test_a_bool_result_can_be_missing_too(self):
        source = generic("(P : Bool → Type 0) → P true → P result", "flag: bool", "bool",
                         also="    ensures { result ≡ flag }\n")
        row, _ = check(source, record("Path Bool res_r in_flag", "(P : Bool → Type 0) → P true → P res_r"))
        self.assertEqual((row["verdict"], row["why"]), ("unknown", UNSHOWN))

    def test_total_needs_nothing_more(self):
        row, builds = check("#[total]\n" + self.BESIDE, self.PRINT)
        self.assertEqual((row["verdict"], row["existence"]), ("tight", "holds: total and verified"))
        self.assertNotIn("couplet-ends", "".join(builds))

    def test_a_cut_print_may_hide_one(self):
        cut = lift("Path ℕ res_r in_x × …[99 bytes]… × Path ℕ res_r in_x")
        row, _ = check(NUMBER, cut)
        self.assertEqual((row["verdict"], row["why"]), ("unknown", UNSHOWN))
        row, _ = check(NUMBER, cut, lambda block: unique(block) or ends(block))
        self.assertEqual(row["verdict"], "tight")


class Quantified(unittest.TestCase):
    def test_which_prints(self):
        no = [lift("Path ℕ res_r in_x"), lift("Path ℕ res_r 0 → ⊥"), lift("Path ℕ in_x in_x → Path ℕ res_r 300"),
              lift("(Path ℕ (in_x % 2) res_r) → ⊥"), "Lift {0, 𝓁} ((res_r ≤ 1) × (Path ℕ res_r 0 → ⊥))",
              record("res_r ≤ 1", "Path ℕ res_r 0 → ⊥"), lift("record {a = (in_x + 1)}.a ≤ res_r")]
        yes = [leibniz("300"), leibniz("(in_x + 1)"), record("res_r ≤ 1", "(P : ℕ → Type 0) → P 3 → P res_r"),
               lift("(i : ℕ) → i ≤ 15 → Path ℕ res_r i"), lift("(value : RefValue (List ℕ)) (byte : ℕ)\n    → ⊥"),
               "… × ((N : ℕ) → Path ℕ res_r …[9 bytes]…", "(F : (ℕ → (ℕ → ℕ)) → Type 0) → F (λ n. n)",
               "∀ i, result ≤ i", "Π (i : ℕ), result ≤ i", lift("⦃i : ℕ⦄ → Path ℕ res_r i")]
        for printed in no:
            with self.subTest(printed):
                self.assertFalse(c.quantified(printed))
        for printed in yes:
            with self.subTest(printed):
                self.assertTrue(c.quantified(printed))


if __name__ == "__main__":
    unittest.main()
