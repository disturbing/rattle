"""A function that may not return is a ONE-LINER on the sample check alone only if omega and grind can reason about
every part of its ensures. They don't look inside a spec, so AnTT could be asked about a contract nothing meets and
never notice."""
import unittest
from unittest.mock import patch

import couplet as c
from test_unsatisfiable import UNSHOWN, check, ends, lift, unique

HIDDEN = "pub fn f(x: u8) -> u8\n    ensures { (result ≡ x) × (result ≡ specs.limit x) }\n{ loop {} }\n"
SIZE = "pub fn f(s: &[u8]) -> usize\n    ensures { result ≡ length s.now }\n{ loop {} }\n"


def full(text):
    """A second print: ensures in full, with every name written out."""
    return "std.Logic.Lift {0, 𝓁} (" + text + ")"


HIDDEN_PRINT = lift("Path ℕ res_r in_x × Path ℕ res_r (limit in_x)")
HIDDEN_FULL = full("couplet_res ≡ couplet_in_0 × couplet_res ≡ limit couplet_in_0")


class Check(unittest.TestCase):
    def assert_unshown(self, row):
        self.assertEqual((row["verdict"], row.get("reason"), row.get("why")), ("unknown", "undecided", UNSHOWN))
        self.assertNotIn("strategy", row)

    def test_a_spec_the_tactics_cannot_see_into(self):
        row, builds = check(HIDDEN, HIDDEN_PRINT, full=HIDDEN_FULL)
        self.assert_unshown(row)
        self.assertIn("pub couplet-ends-f ", "".join(builds))

    def test_rattle_may_still_say_it_returns(self):
        row, builds = check(HIDDEN, HIDDEN_PRINT, lambda block: unique(block) or ends(block), full=HIDDEN_FULL)
        self.assertEqual((row["verdict"], row["existence"]), ("tight", "holds: total and verified"))
        self.assertIn("pub couplet-ends-f ", builds[-1])
        self.assertNotIn("couplet-names", builds[-1])

    def test_a_spec_named_like_a_built_in(self):
        computed = lift("Path ℕ res_r (length in_s.now)")   # the same for both
        row, _ = check(SIZE, computed, full=full("couplet_res ≡ Rattle.k.specs.length couplet_in_0.now"))
        self.assert_unshown(row)
        row, builds = check(SIZE, computed, full=full("couplet_res ≡ native.List.length couplet_in_0.now"))
        self.assertEqual((row["verdict"], row["existence"]), ("tight", "not refuted at sample inputs"))
        self.assertNotIn("couplet-ends", "".join(builds))

    def test_no_second_print(self):
        row, _ = check(SIZE, lift("Path ℕ res_r (length in_s.now)"))
        self.assert_unshown(row)

    def test_a_cut_second_print(self):
        row, _ = check(SIZE, lift("Path ℕ res_r (length in_s.now)"),
                       full=full("couplet_res ≡ native.List.length couplet_in_0.now × …[+99 bytes]"))
        self.assert_unshown(row)

    def test_what_the_second_print_asks(self):
        source = SIZE.replace("    ensures", "    requires { 1 ≤ length s.now }\n    ensures")
        _, builds = check(source, lift("Path ℕ res_r (length in_s.now)"),
                          lambda block: unique(block) or block.startswith("pub couplet-allowed"),
                          requires=lift("1 ≤ length in_s.now"))
        asked, = [b for b in builds if "couplet-names-f " in b]
        lemma = asked[asked.index("couplet-names-f {𝓁} "):].split("\n\n")[0].rstrip()
        statement, clause = lemma.split("\ncouplet-names-f ct cc ")
        for name in ["length", "suc", "take", "true", "◌+◌", "◌≤◌", "[]", "⊥", "Lift", "◌⊎◌"]:
            with self.subTest(name):
                self.assertIn(f"({name} : ℕ) ", statement)
        self.assertIn("f-ensures ct cc couplet_old_0 couplet_old_result", statement)
        self.assertNotIn("f-requires", lemma)
        self.assertRegex(clause, r"^(_ )+couplet_old_0 .* = simp \(couplet_eq_0, couplet_eq_result\) \?$")
        self.assertEqual(clause.split().count("_"), len(c.BUILT_IN_NAMES))

    def test_total_needs_no_second_print(self):
        row, builds = check("#[total]\n" + HIDDEN, HIDDEN_PRINT, full=HIDDEN_FULL)
        self.assertEqual((row["verdict"], row["existence"]), ("tight", "holds: total and verified"))
        self.assertNotIn("couplet-names", "".join(builds))


# The inputs below are couplet_in_0 to couplet_in_4: x, y, z, s and p.
PAIR = {"P": [("lo", "u8"), ("hi", "u8")]}


class Transparent(unittest.TestCase):
    def transparent(self, printed, ret="u8"):
        f, = c.read_functions("pub fn f(x: u8) -> u8 ensures { true } { x }")
        f.params = [("x", "u8"), ("y", "u8"), ("z", "u8"), ("s", c.SLICE), ("p", "P")]
        f.ret = ret
        with patch.dict(c.STRUCTS, PAIR):
            return c.transparent(f, printed)

    def test_parts_the_tactics_know(self):
        le, suc = "Prim.Native.Nat.◌≤◌", "Prim.Native.Nat.suc"
        for printed, ret in [
            (full("couplet_res ≡ couplet_in_0"), "u8"),
            # clamp, wrapped as AnTT wraps it
            (f"  std.Logic.Lift {{0, 𝓁}}\n            ({le} couplet_in_1 couplet_res ×\n"
             f"              {le} couplet_res couplet_in_2 ×\n              std.Logic.◌⊎◌\n"
             "                (couplet_res ≡ couplet_in_0)\n                (std.Logic.◌⊎◌\n"
             f"                  ({le} ({suc} couplet_in_0) couplet_in_1 × couplet_res ≡ couplet_in_1)\n"
             f"                  ({le} ({suc} couplet_in_2) couplet_in_0 × couplet_res ≡ couplet_in_2)))", "u8"),
            (full("couplet_res ≡ native.Compare.is_eq (Prim.Native.Nat.compare "
                  "(Prim.Native.Nat.◌%◌ couplet_in_0 2) 0)"), "bool"),
            (full(f"(couplet_res ≡ std.Bool.true → {le} couplet_in_0 3) × "
                  f"({le} couplet_in_0 3 → couplet_res ≡ std.Bool.true)"), "bool"),
            (full("couplet_res ≡ 0 → Prim.⊥"), "u8"),
            (full("Prim.Native.Nat.◌+◌ (Prim.Native.Nat.◌*◌ 2 couplet_res) 1 ≡ "
                  "Prim.Native.Nat.◌*◌ couplet_in_0 couplet_in_1"), "u8"),
            (full("Prim.Native.Nat.◌/◌ couplet_res 2 ≡ Prim.Native.Nat.◌-◌ "
                  "(Prim.Native.Nat.◌^◌ couplet_in_0 8) couplet_in_1"), "u8"),
            (full("couplet_res.lo ≡ couplet_in_4.hi × couplet_res ≡ couplet_in_4"), "P"),
            (full("couplet_res.now ≡ couplet_in_3.now"), c.SLICE),
            (full(f"{le} (native.List.length couplet_res.now) (native.List.length couplet_in_3.now)"), c.SLICE),
            (full("native.List.take 2 couplet_in_3.now ≡ std.List.◌∷◌ 1 (std.List.◌∷◌ 0 std.List.[])"), "u8"),
            (full("std.List.◌++◌ (native.List.drop 1 couplet_in_3.now) std.List.[] ≡ couplet_res.now"), c.SLICE),
            ("std.Logic.Lift {1, 1 ⊔ 𝓁} record {value : couplet_res ≡ couplet_in_0; unnamed-2 : "
             "couplet_res ≡ couplet_in_1}", "u8"),
        ]:
            with self.subTest(printed):
                self.assertTrue(self.transparent(printed, ret))

    def test_parts_they_do_not(self):
        r, x = "couplet_res", "couplet_in_0"
        for printed, ret in [
            (None, "u8"), ("", "u8"),
            # specs AnTT leaves folded, one of them a crate's own `≡`
            (full(f"{r} ≡ limit {x}"), "u8"), (full(f"{r} ≡ {x} × is_300 {r}"), "u8"),
            (full(f"{r} ≡ Rattle.k.specs.suc {x}"), "u8"), (full(f"Rattle.k.specs.◌≡◌ {r} {x}"), "u8"),
            (full(f"{r} ≡ replicate {x} 0"), "u8"), (full(f"{r} ≡ std.Nat.max {x} 1"), "u8"),
            (full(f"{r} ≡ couplet_in_5"), "u8"), (full(f"{r} ≡ {x}.now"), "u8"), (full(f"{r} ≡ couplet_old_0"), "u8"),
            (full(f"{r} ≡ res_r"), "u8"), (full(f"Prim.Path ℕ {r} {x}"), "u8"),
            # a `(x : T) →`
            (full(f"(i : ℕ) → i ≡ 0 → {r} ≡ 300"), "u8"), (full(f"(P : ℕ → Type 0) → P 300 → P {r}"), "u8"),
            (full(f"(i : ℕ) × {r} ≡ i"), "u8"), (full(f"∀ i, {r} ≤ i"), "u8"),
            # not linear in the result
            (full(f"Prim.Native.Nat.◌*◌ {r} {r} ≡ 4"), "u8"), (full(f"Prim.Native.Nat.◌/◌ 5 {r} ≡ 4"), "u8"),
            (full(f"Prim.Native.Nat.◌%◌ {x} {r} ≡ 4"), "u8"), (full(f"Prim.Native.Nat.◌^◌ {r} 2 ≡ 4"), "u8"),
            (full(f"Prim.Native.Nat.◌^◌ 2 {r} ≡ 4"), "u8"), (full(f"{r} ≡ Prim.Native.Nat.◌^◌ 2 {x}"), "u8"),
            # a list built from the result
            (full(f"native.List.take {r} couplet_in_3.now ≡ std.List.[]"), "u8"),
            (full(f"std.List.◌∷◌ 1 {r}.now ≡ {r}.now"), c.SLICE),
            (full(f"{r}.now ≡ std.List.◌++◌ {r}.now couplet_in_3.now"), c.SLICE),
            # not a whole print
            (full(f"{r} ≡ {x} × …[99 bytes]… × {r} ≡ {x}"), "u8"), (f"std.Logic.Lift {{0, 𝓁}} ({r} ≡ {x}", "u8"),
            (f"{r} ≡ {x}) × ({r} ≡ {x}", "u8"), (full(f"({r}) 1 ≡ {x}"), "u8"), (full(f"{r}"), "u8"),
            (full(f"{r} ≡ Prim.Native.Nat.compare {x} 1"), "u8"), (full(f"{r} ≡ native.Compare.is_eq {x}"), "u8"),
            (full(f"{r} ≡ Prim.Native.Nat.suc"), "u8"), ("Unit {𝓁}", "u8"),
        ]:
            with self.subTest(printed):
                self.assertFalse(self.transparent(printed, ret))


if __name__ == "__main__":
    unittest.main()
