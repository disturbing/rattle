# Run 6 helper.
#   python3 make.py prompts              writes prompts/<name>.txt, the exact text each writer sees
#   python3 make.py bodies               one crate per function with only its body's `requires`: do the bodies build?
#   python3 make.py samples DIR          one crate per raw answer in DIR/<name>_s<k>.json
# Crates go under ~/rattle/rattle/playground/$RUN6_DIR (default ai_contracts_run6).
import json, os, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FUNCS = json.loads((HERE / "functions.json").read_text())
ROOT = Path.home() / "rattle/rattle/playground" / os.environ.get("RUN6_DIR", "ai_contracts_run6")
PROOFS = ("from RattleGenerated.Prelude use ThisTarget\nmod proofs ⦃this_target : ThisTarget⦄ where\n\n"
          "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n")


def code(f):
    types = f["types"] + "\n\n" if "types" in f else ""
    return f"// {f['name']}\n{types}/// {f['doc']}\n#[total]\n{f['sig']}\n{{ ... }}"


def crate(name, f, clauses):
    d = ROOT / name
    (d / "src").mkdir(parents=True, exist_ok=True)
    (d / "proofs").mkdir(exist_ok=True)
    (d / "BUILD.bazel").write_text(f'load("//bazel:rules.bzl", "rattle_library")\n\nrattle_library(name = "{name}")\n')
    (d / "proofs/Lib.antt").write_text(PROOFS)
    lines = "".join(f"    {l.strip()}\n" for l in clauses.splitlines() if l.strip())
    types = f["types"] + "\n\n" if "types" in f else ""
    (d / "src/lib.rt").write_text(
        f'#![targets("x86_64-linux")]\n\n{types}/// {f["doc"]}\n#[total]\n{f["sig"]}\n{lines}{f["body"]}\n')


what = sys.argv[1]
if what == "prompts":
    template = (HERE / "prompt-template.txt").read_text()
    (HERE / "prompts").mkdir(exist_ok=True)
    for f in FUNCS:
        (HERE / "prompts" / f"{f['name']}.txt").write_text(template.replace("{code}", code(f)))
elif what == "bodies":
    for f in FUNCS:
        crate(f["name"], f, f.get("body_requires", ""))
elif what == "samples":
    # Raw answers are kept exactly as written. The only thing read past is a ```json fence around the object.
    for raw in sorted(Path(sys.argv[2]).glob("*_s[0-9].txt")):
        name = raw.stem.rsplit("_s", 1)[0]
        f = next(f for f in FUNCS if f["name"] == name)
        text = raw.read_text().strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1].rsplit("```", 1)[0]
        try:
            clauses = json.loads(text)[name]
            assert isinstance(clauses, str)
        except (ValueError, KeyError, TypeError, AssertionError) as e:
            print(f"{raw.name}: unusable answer ({e!r}); not built")
            continue
        crate(raw.stem, f, clauses)
print(f"done: {what} -> {ROOT if what != 'prompts' else HERE / 'prompts'}")
