#!/usr/bin/env python3
"""The macOS port builds only in a two-hour job, so these cheap tests hold what a merge has broken before."""
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "rattle/bootstrap/macos"))
import generate_mounts as gm  # noqa: E402
import generate_sources as gs  # noqa: E402


def targets(crate):
    """What the crate's root lists, or None when a script generates the root or it lists nothing."""
    try:
        text = gs.crate_root(crate).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    listed = re.search(r"^#!\[targets\(([^)]*)\)\]", text, re.M)
    return set(re.findall(r'"([^"]+)"', listed[1])) if listed else None


class Port(unittest.TestCase):
    def test_a_crate_lists_every_target_of_the_crates_that_use_it(self):
        lacking, seen = [], 0
        for crate in gs.all_crates("compiler/cli/rattle"):
            wanted = targets(crate)
            for dep in gs.deps_of(crate) if wanted else ():
                has = targets(dep)
                seen += has is not None
                if has is not None and not wanted <= has:
                    lacking.append(f"{dep} lacks {sorted(wanted - has)}, which {crate} lists")
        self.assertGreater(seen, 100)
        self.assertEqual(lacking, [])

    def test_every_arm64_verdict_says_that_its_code_is_not_proved(self):
        for name in ("proved.rt", "hosted.rt"):
            text = (ROOT / "rattle/compiler/cli/rattle/src" / name).read_text(encoding="utf-8")
            branch = text[text.index("if let Some(os) = arm64_os {"):]
            branch = branch[:branch.index("\n    }\n")]
            self.assertRegex(branch, r"note_unproved_code\(\)\?;[\s\S]*disk::write_executable_bytes", name)

    def test_the_self_test_looks_for_that_note(self):
        note = re.search(r'fn note_unproved_code\(\)[^{]*\{\s*disk::note\("([^"]+)"\)',
                         (ROOT / "rattle/compiler/cli/rattle/src/proved.rt").read_text(encoding="utf-8"))
        script = (ROOT / "rattle/bootstrap/macos/rattle-macos").read_text(encoding="utf-8")
        self.assertIn(f'ARM64_NOTE = "{note[1]}"', script)

    def test_the_compiler_has_the_option_that_the_build_looks_for(self):
        # A new name would turn it off without an error, since a compiler that lacks it is only noted.
        usage = (ROOT / "rattle/compiler/cli/src/arguments.rt").read_text(encoding="utf-8")
        script = (ROOT / "rattle/bootstrap/macos/build_rattle.py").read_text(encoding="utf-8")
        self.assertIn('cmd += ["--lossy-casts", cname]', script)
        for option in ("--lossy-casts CRATE", "--library-crates "):
            self.assertIn("\n  " + option, usage)

    def test_the_mounts_keep_the_names_of_constants(self):
        path = ROOT / "rattle/compiler/backend/link/src/elf/format.rt"
        source = path.read_text(encoding="utf-8")
        wanted = re.findall(r"^(?:pub )?const ([A-Z0-9_]+): u", source, re.M)
        env = {}
        gm.parse_constants("", path, env)
        self.assertIn("DF_1_PIE", wanted)
        self.assertEqual(list(env), wanted)
        self.assertEqual(env["PT_GNU_STACK"], 0x6474E551)

    def test_rattle_x64_v1_has_the_modules_of_rattle(self):
        # Bazel builds that program only when it is named, so a new module of rattle would break it unseen.
        folders = [ROOT / "rattle/compiler/cli" / name / "src" for name in ("rattle", "rattle_x64_v1")]
        usual, older = ({it.relative_to(src) for it in [*src.glob("*.rt"), *src.glob("build/*.rt")]} for src in folders)
        self.assertGreater(len(usual), 20)
        self.assertEqual(usual - older, set())

    def test_the_checker_has_the_modules_that_it_shares(self):
        # A module that is moved would leave a link to nothing, and a new one of cli would be missing.
        cli = ROOT / "rattle/compiler/cli"
        modules = {it.relative_to(cli / "src") for it in (cli / "src").rglob("*.rt")}
        # Nobody builds the checker for Windows.
        modules = {it for it in modules if not it.name.endswith(".windows.rt")}
        self.assertEqual(modules, {it.relative_to(cli / "checker/cli/src") for it in (cli / "checker/cli/src").rglob("*.rt")})
        for link in (cli / "checker").rglob("*.rt"):
            self.assertTrue(link.exists(), link)


if __name__ == "__main__":
    unittest.main()
