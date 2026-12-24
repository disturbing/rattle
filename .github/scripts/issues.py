#!/usr/bin/env python3
"""Keeps one issue for each failure of full.yml on main: opens it, updates it, and closes it once it passes.

issues.py REPOSITORY COMMIT RUN [REPORT..] --live|--dry

Each REPORT is what known_failures.py wrote. Without any, the run failed before its tests. RUN is the run's address.
With --dry, or if the repository has its issues switched off, it only prints what it would do. full.yml leaves --dry
out once the repository variable FULL_RUN_ISSUES is `on`.

An issue is found again by the first line of its body, a comment that people don't see. It has the failure's name, and
for each error the commits between which it came: the last full run without it, and the first one with it. One more
issue has the state of main, which is how the next run knows the commit of the last.

Only issues that GitHub's own bot opened count, since anyone may open one in a public repository.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

MARK = "<!-- full-run "
LABEL = "full-run"
BOT = "github-actions[bot]"
STATE = "state of main"
OUT_OF_DATE = "known failures that are gone"
BROKEN = "the full run itself"
MANY = "many failures at once"
# A broken compiler fails thousands of tests, and that is one problem.
MOST_NEW_ISSUES = 10
SHOWN_ERRORS, KEPT_ERRORS, SHOWN_COMMITS = 40, 300, 40


def clean(text):
    """Without the machine's folders and addresses."""
    text = re.sub(r"(?:/[\w.+-]+)*?/(?:execroot/_main|rattle/rattle)/", "", text)
    text = re.sub(r"/(?:home|root|tmp|Users|private|var|opt|mnt|runner)/[^\s:'\"`)]*", "PATH", text)
    return re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "ADDRESS", text)


def block(text):
    """As a block of code, where GitHub turns no word into a link or a mention."""
    longest = max((len(it) for it in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}\n{text}\n{fence}"


def write_mark(data):
    # An HTML comment ends at the first `-->`.
    return MARK + json.dumps(data, sort_keys=True).replace(">", "\\u003e").replace("<", "\\u003c") + " -->"


def read_mark(body):
    first = (body or "").partition("\n")[0].strip()
    if not (first.startswith(MARK) and first.endswith(" -->")):
        return None
    try:
        data = json.loads(first.removeprefix(MARK).removesuffix(" -->"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) and "name" in data else None


def name_of(failure):
    return f"{failure['target']} ({failure['step']})"


def package(label):
    return label.partition(":")[0]


def in_words(name, since, test=None):
    """The title, what broke, and how to see it."""
    count = len(since)
    if name == BROKEN:
        return "The full run of main did not finish", f"The full run of main did not finish: {' and '.join(since)}. So nobody knows whether main is good.", ""
    if name == MANY:
        return (f"{count} tests and proofs fail on main at once",
                f"{count} tests and proofs fail on main that did not fail before. So many at once mostly have one cause, so they share this issue.", "")
    if name == OUT_OF_DATE:
        return ("Known failures that pass now can leave the list",
                "Good news: some failures that `.github/known-failures.json` lists are gone. Please take them out of the list, "
                "so that they show if they come back. `known_failures.py propose` prints the shorter list from the run's `report.json`.", "")
    target, _, step = name.rpartition(" (")
    step = step.removesuffix(")")
    if step == "test":
        return f"Test {target} fails on main", f"The test `{target}` fails on main.", f"bazel test --define checked=off {target}"
    if step == "wasm-check":
        return f"{target} fails its check on main", f"The check of `{target}` fails on main.", "cd .. && .github/scripts/wasm-check.sh all /tmp/wasm"
    if step == "RattleTheorem":
        proof = f"bazel test {test}" if test else f"bazel build {target}"
        functions = [it.removeprefix("goals: ") for it in since if it.startswith("goals: ")]
        if functions:
            what = f"{len(functions)} of its functions have" if len(functions) > 1 else f"its function `{functions[0]}` has"
            more = f" and {len(functions) - 1} more" if len(functions) > 1 else ""
            return (f"Proofs of {target} fail on main: {functions[0]}{more}",
                    f"The proofs of the crate `{target}` do not pass on main: {what} goals that nothing proves.", proof)
        return f"Proofs of {target} fail on main", f"The proofs of the crate `{target}` can't be checked on main.", proof
    return f"{target} can't be built on main", f"`{target}` can't be built on main. The step that fails is {step}.", f"bazel build --define checked=off {target}"


def body_of(name, since, tail, test, commit, run, commits_between):
    """`since` has for each error the last commit without it, or None, and the first with it."""
    _, what, command = in_words(name, since, test)
    yield write_mark({"name": name, "since": dict(sorted(since.items())[:KEPT_ERRORS])})
    yield what
    ranges = {}
    for error, (good, bad) in sorted(since.items()):
        ranges.setdefault((good, bad), []).append(error)
    for (good, bad), errors in ranges.items():
        of = "" if len(ranges) == 1 else f" ({len(errors)} of the {len(since)} errors)"
        if not good:
            yield f"**Since when{of}:** not known. It was there at {bad[:9]}, the first full run that looked."
            continue
        yield f"**Since when{of}:** it was not there at {good[:9]}, and it is there at {bad[:9]}."
        listed = commits_between(good, bad)
        if listed:
            more = f"\n- and {len(listed) - SHOWN_COMMITS} more" if len(listed) > SHOWN_COMMITS else ""
            yield "One of these changes brought it:\n" + "\n".join(f"- {it.replace('@', '@ ')}" for it in listed[:SHOWN_COMMITS]) + more
    if command:
        yield f"**How to see it:** in the folder `rattle/`, with a compiler of this commit as its README says:\n{block(command)}"
    for (_, bad), errors in ranges.items():
        shown = [clean(it.removeprefix("goals: "))[:300] for it in errors if it]
        if shown:
            title = "Functions with open goals" if all(it.startswith("goals: ") for it in errors) else "What it reports"
            of = "" if len(ranges) == 1 else f", since {bad[:9]}"
            more = f"\nand {len(shown) - SHOWN_ERRORS} more" if len(shown) > SHOWN_ERRORS else ""
            yield f"**{title}{of}:**\n" + block("\n".join(shown[:SHOWN_ERRORS]) + more)
    if tail:
        yield "**From the log:**\n" + block(clean(tail))
    yield (f"Last seen at {commit[:9]}, in [this run]({run}). Its artifact `failures-full` has the whole output, for a week. "
           "The full run keeps this text up to date, and closes the issue once the failure is gone.")


def failures_in(report, issues):
    """What needs an issue, by name: its errors, the lines to show, and a test that shows it."""
    if not report or not report["complete"]:
        why = "it stopped before every test had run" if report else "the compiler could not be built, or a step before the tests failed"
        return {BROKEN: ({why}, "", None)}
    found = {
        name_of(it): (set(it["new_errors"] or it["errors"]) or {""}, it["tail"], it["seen_by"])
        for it in report["failures"] if it["new"]
    }
    unopened = [it for it in found if not issues.get(it, {}).get("open")]
    if len(unopened) > MOST_NEW_ISSUES:
        found = {name: it for name, it in found.items() if name not in unopened}
        found[MANY] = set(unopened), "", None
    if report["out_of_date"]:
        gone = {f"{name_of(it)}: {error}" for it in report["out_of_date"] for error in (it["errors"] or ["the whole entry"])}
        found[OUT_OF_DATE] = gone, "", None
    return found


def plan(report, issues, commit, run, commits_between):
    """What to do, as (action, name, title, body or comment). `issues` has the data, the number and the state by name."""
    judged = bool(report and report["complete"])
    before = issues.get(STATE, {}).get("data", {}).get("commit")
    found = failures_in(report, issues)
    for name, (errors, tail, test) in sorted(found.items()):
        issue = issues.get(name)
        is_open = bool(issue and issue["open"])
        old = issue["data"].get("since", {}) if is_open else {}
        since = {it: old.get(it) or [before, commit] for it in errors}
        text = "\n\n".join(body_of(name, since, tail, test, commit, run, commits_between))
        title = clean(in_words(name, since)[0])[:200]
        if not issue:
            yield "open", name, title, text
        elif is_open:
            yield "update", name, title, text
        else:
            yield "reopen", name, title, text

    for name, issue in sorted(issues.items()):
        if name in found or name == STATE or not issue["open"]:
            continue
        if not judged:
            continue  # It says nothing about the rest.
        target = name.partition(" (")[0]
        if any(package(it) == package(target) for it in report["blocked"]):
            # A failure below it may have kept it from being tried.
            continue
        listed = any(name_of(it) == name for it in report["failures"])
        why = "is in the list of known failures now" if listed else "is gone"
        yield "close", name, "", f"This {why}, at {commit}, in [this run]({run}). The last full run before it was at {before}."

    if judged:
        news = sorted(name_of(it) for it in report["failures"] if it["new"])
        lines = [
            write_mark({"name": STATE, "commit": commit, "good": report["good"], "new": news[:KEPT_ERRORS]}),
            f"The last full run was at {commit}: [this run]({run}). It {'was good' if report['good'] else 'was **not good**'}.",
            f"{report['passed']} tests and proofs passed, {len(news)} failures are new, "
            f"{len(report['failures']) - len(news)} are known, and {len(report['blocked'])} targets could not be judged.",
            "full.yml keeps this text. Don't close it: the next run finds here where the last one was.",
        ]
        state = issues.get(STATE)
        action = "open" if not state else "update" if state["open"] else "reopen"
        yield action, STATE, "State of main: the last full run", "\n\n".join(lines)


def gh(*words, body=None):
    done = subprocess.run(["gh", "api", *words, *(["--input", "-"] if body is not None else [])],
                          input=json.dumps(body) if body is not None else None, capture_output=True, text=True, check=False)
    if done.returncode:
        raise SystemExit(f"error: gh api {words[-1]} failed: {done.stderr.strip()}")
    return done.stdout


def existing(repository, run=gh):
    """This script's issues by name. If two have one name, the newest counts."""
    listed = run("--paginate", f"repos/{repository}/issues?state=all&labels={LABEL}&per_page=100",
                 "--jq", ".[] | {number, state, body, by: .user.login, pull: (.pull_request != null)}")
    found = {}
    for line in listed.splitlines():
        it = json.loads(line)
        data = read_mark(it["body"])
        if data and it["by"] == BOT and not it["pull"]:
            if it["number"] > found.get(data["name"], {}).get("number", 0):
                found[data["name"]] = {"number": it["number"], "open": it["state"] == "open", "data": data}
    return found


def carry_out(repository, actions, issues, run=gh):
    for action, name, title, text in actions:
        number = issues.get(name, {}).get("number")
        print(f"{action}: {name}")
        if action == "open":
            run("--method", "POST", f"repos/{repository}/issues", body={"title": title, "body": text, "labels": [LABEL]})
            continue
        if action == "close":
            run("--method", "POST", f"repos/{repository}/issues/{number}/comments", body={"body": text})
            change = {"state": "closed", "state_reason": "completed"}
        else:
            change = {"body": text} | ({"state": "open"} if action == "reopen" else {})
        run("--method", "PATCH", f"repos/{repository}/issues/{number}", body=change)


def merged(reports):
    """One report of a run's parts, or None if there is no part."""
    if not reports:
        return None
    return {
        "complete": all(it["complete"] for it in reports), "good": all(it["good"] for it in reports),
        "passed": sum(it["passed"] for it in reports),
    } | {key: [one for it in reports for one in it[key]] for key in ("failures", "blocked", "out_of_date")}


def commits_of(good, bad):
    done = subprocess.run(["git", "log", "--first-parent", "--format=%h %s", f"{good}..{bad}"], capture_output=True, text=True, check=False)
    return done.stdout.splitlines() if done.returncode == 0 else []


def main(words):
    options, words = [it for it in words if it.startswith("--")], [it for it in words if not it.startswith("--")]
    if options not in (["--live"], ["--dry"]) or len(words) < 3:
        sys.exit(__doc__)
    repository, commit, run, *files = words
    report = merged([json.loads(Path(it).read_text(encoding="utf-8")) for it in files])
    is_on = gh(f"repos/{repository}", "--jq", ".has_issues").strip() == "true"
    issues = existing(repository) if is_on else {}
    actions = list(plan(report, issues, commit, run, commits_of))
    if is_on and options == ["--live"]:
        carry_out(repository, actions, issues)
        return
    if not is_on:
        print("::warning::This repository has its issues switched off, so this only prints what it would open.")
    for action, name, title, text in actions:
        print(f"\n===== {action}: {title or name}\n{text}")


if __name__ == "__main__":
    main(sys.argv[1:])
