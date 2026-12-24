#!/usr/bin/env python3
"""release_check.py REPOSITORY COMMIT [RUN..]: may a release of this commit be published?

COMMIT is a whole SHA. Each RUN is the number of a run of a release workflow whose artifacts are to be published. It has
to have passed, and to have built this commit.

It prints the step outputs `passed`, whether full.yml was good at this very commit on main, and `on_main`. If it wasn't,
release-check.yml builds the compiler and runs everything itself.
"""

import json
import re
import subprocess
import sys


class Wrong(Exception):
    """An error for the person who reads the log."""


def gh(*words):
    done = subprocess.run(["gh", "api", *words], capture_output=True, text=True, check=False)
    if done.returncode:
        raise Wrong(f"gh api {words[0]} failed: {done.stderr.strip()[:500]}")
    return done.stdout


def is_on_main(repository, commit, run=gh):
    return run(f"repos/{repository}/compare/main...{commit}", "--jq", ".status").strip() in ("behind", "identical")


def has_passed(repository, commit, run=gh):
    """Whether a full run of main was good at this commit. A check's name alone wouldn't say which workflow it is from."""
    runs = run(f"repos/{repository}/actions/workflows/full.yml/runs?branch=main&head_sha={commit}&per_page=50",
               "--jq", ".workflow_runs[].id").split()
    return any(
        "success" in run(f"repos/{repository}/actions/runs/{it}/jobs", "--jq", ".jobs[] | select(.name == \"full-check\") | .conclusion").split()
        for it in runs)


def check_builds(repository, commit, numbers, run=gh):
    for number in numbers:
        if not re.fullmatch(r"\d+", number):
            raise Wrong(f"{number} is not the number of a run")
        build = json.loads(run(f"repos/{repository}/actions/runs/{number}"))
        if build["head_sha"] != commit:
            raise Wrong(f"run {number} ({build['name']}) built {build['head_sha'][:9]}, and not {commit[:9]}")
        if build["conclusion"] != "success":
            raise Wrong(f"run {number} ({build['name']}) ended as {build['conclusion'] or build['status']}")
        if build["head_repository"]["full_name"] != repository:
            raise Wrong(f"run {number} ({build['name']}) is of another repository")


def main(words):
    if len(words) < 2:
        raise Wrong(__doc__)
    repository, commit, *numbers = words
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise Wrong("give the commit's whole SHA, of 40 digits")
    check_builds(repository, commit, numbers)
    on_main = is_on_main(repository, commit)
    print(f"on_main={str(on_main).lower()}")
    print(f"passed={str(on_main and has_passed(repository, commit)).lower()}")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Wrong as error:
        sys.exit(f"::error::{error}")
