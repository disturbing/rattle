# Copyright 2026 d-rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Small crates with one promise each, for a worker's first trial and for measuring. One in 100 promises too much."""
from common import sha256

LIB = """#![targets("x86_64-linux")]
#[total]
pub fn below(x: u32) -> u32
    ensures {{ result ≤ {most} }}
{{
    if x < {bound} {{ x }} else {{ {bound} }}
}}
"""
PROOFS = b"""from RattleGenerated.Prelude use ThisTarget
mod proofs \xe2\xa6\x83this_target : ThisTarget\xe2\xa6\x84 where

from Rattle.core.specs.Lemmas.Auto use auto
from RattleGenerated.Prelude use Bool, List, None, Option, Some, [], cond, eqb, false, inl, inr, length, refl, true
from native.List use elements, lengths

pub ruleset default_tactic = (auto, elements, lengths)
"""


def job(at):
    lib = LIB.format(bound=at + 7, most=at + 7 - (at % 100 == 50)).encode()
    files = {"src/lib.rt": sha256(lib), "proofs/Lib.antt": sha256(PROOFS)}
    name = f"small_{at}"
    one = {"name": name, "kind": "library", "const_eval": False, "deps": [], "files": files}
    return {"crate": name, "tests": False, "crates": [one]}, {sha256(lib): lib, sha256(PROOFS): PROOFS}
