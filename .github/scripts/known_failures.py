#!/usr/bin/env python3
"""Says whether a Bazel run is good: nothing failed but what .github/known-failures.json lists.

known_failures.py judge EVENTS REPORT [--all]  writes what the run showed to REPORT, and fails if the run isn't good
known_failures.py checks REPORT [TARGET STATUS LOG]..
                                               the same for checks outside Bazel, whose step is `wasm-check`
known_failures.py combine REPORT PART..         one report for a run in parts, which had every test and proof together
known_failures.py shorter OLD NEW              fails if the list NEW allows anything that OLD doesn't
known_failures.py propose REPORT               prints the list without what is gone, and with errors in place of `unlisted`
known_failures.py notes REPORT COMMIT RUN      puts what passed into a release's notes, from its input to its output

EVENTS is what `--build_event_json_file` wrote. With --all, the run had every test and proof, so an entry that didn't
fail is out of date, and the report says so.

An entry of the list names a target, the step that fails and its errors. A step is `test`, or an action like
`RattleTheorem`. An error is the text after `error: `, and a function with open goals is `goals: NAME`. A target that
fails with another error isn't known, so a known failure can't hide a new one. `unlisted` in place of the errors allows
any, for a target whose errors nobody has written down yet. `propose` writes them down after a run with --all.

The compiler prints 100 errors at most, and then says how many there are. The list has that number as an error too. When
a listed function is proved, one that was there before comes into view. It isn't new as long as the number falls too.

A target that can't be built since a known failure is below it says nothing about itself. REPORT counts those.

It fails on what it can't read: a run that ended early, an output that is gone, or errors that don't add up.
"""

import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

LIST = Path(__file__).resolve().parents[1] / "known-failures.json"
UNLISTED = "unlisted"
# Bazel's codes for a run that got to its end: all passed, an action failed, a test failed.
ENDED = {0, 1, 3}
TAIL_LINES, TAIL_BYTES = 20, 3000


def read_list(path):
    """Each known failure: a target with its step, and its errors, or None for any."""
    entries = json.loads(Path(path).read_text(encoding="utf-8"))["failures"]
    known = {}
    for entry in entries:
        if set(entry) != {"target", "step", "errors", "why"} or not entry["why"].strip():
            raise ValueError(f"an entry needs target, step, errors and why, and nothing else: {entry}")
        errors = entry["errors"]
        if errors != UNLISTED and not (isinstance(errors, list) and all(isinstance(it, str) for it in errors)):
            raise ValueError(f"errors has to be a list of texts, or `{UNLISTED}`: {entry}")
        name = entry["target"], entry["step"]
        if name in known:
            raise ValueError(f"{name} is listed twice")
        known[name] = None if errors == UNLISTED else set(errors)
    return known


def counted(errors):
    """The errors without the line about their number, and that number, or None."""
    for it in errors:
        found = re.fullmatch(r"it reports (\d+) errors, and \d+ could be read", it)
        if found:
            return errors - {it}, int(found[1])
    return errors, None


def beyond(errors, allowed):
    """The errors that these don't allow. Behind a number of errors are functions that the list can't name."""
    others = errors - allowed
    listed, count = counted(allowed)
    if not others or count is None:
        return others
    named, now = counted(errors)
    now = len(named) if now is None else now
    into_view, gone = named - listed, listed - named
    # A function that is really new keeps the number from falling by all that is gone.
    if all(it.startswith("goals: ") for it in into_view) and len(into_view) <= count - len(listed) and now <= count - len(gone):
        return set()
    return others


def shorter(old, new):
    """What the list `new` allows and `old` doesn't."""
    for name, errors in sorted(new.items()):
        if name not in old:
            yield f"{name[0]} ({name[1]}) is new"
        elif old[name] is not None:
            if errors is None:
                yield f"{name[0]} ({name[1]}) allows any error now"
            else:
                yield from (f"{name[0]} ({name[1]}) has a new error: {it}" for it in sorted(beyond(errors, old[name])))


def errors_in(text):
    errors, lines = set(), 0
    for line in text.splitlines():
        if not line.startswith("error: "):
            continue
        lines += 1
        message = line.removeprefix("error: ").strip()
        goals = re.match(r"`([^`]+)` has goals\b", message)
        errors.add(f"goals: {goals[1]}" if goals else message)
    counts = [int(it) for it in re.findall(r"^found (\d+) errors?$", text, re.MULTILINE)]
    if counts and sum(counts) != lines:
        errors.add(f"it reports {sum(counts)} errors, and {lines} could be read")
    return errors


def tail(text):
    """The telling lines, for a person to read: each error with its place and its goals, or else the end of the output."""
    lines = [it for it in text.splitlines() if it.strip() and not re.match(r'exec \$\{PAGER|Executing tests from |-+$', it)]
    if any(it.startswith("error: ") for it in lines):
        lines = [it for it in lines if re.match(r"error: | *--> | *\d* *\| *\S| +goal ", it)][:TAIL_LINES]
    return "\n".join(it[:160] for it in lines[-TAIL_LINES:])[:TAIL_BYTES]


def output(file):
    """The text of an output that an event names, or None."""
    try:
        return Path(unquote(urlparse(file["uri"]).path)).read_text(encoding="utf-8", errors="replace")
    except (KeyError, OSError):
        return None


def label_in(kind):
    return next((it["label"] for it in kind.values() if isinstance(it, dict) and "label" in it), "the run")


def read_run(lines):
    """What failed, what couldn't be built and why, and which tests passed."""
    failed, unbuilt, passed, logs, code = {}, {}, set(), {}, None

    def fail(target, step, texts, more=()):
        entry = failed.setdefault((target, step), {"errors": set(more), "tail": ""})
        for text in texts:
            entry["errors"] |= {"its output is gone"} if text is None else errors_in(text)
            entry["tail"] = entry["tail"] or tail(text or "")

    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue  # A cancelled run may leave part of a line. Then it has no `finished` either.
        kind = event.get("id", {})
        if "aborted" in event:
            reason = event["aborted"].get("reason", "UNKNOWN")
            if reason != "SKIPPED":  # A target that isn't for this machine.
                fail(label_in(kind), "bazel", [event["aborted"].get("description", "")], [f"aborted: {reason}"])
        elif "action" in event and not event["action"].get("success"):
            action = event["action"]
            texts = [output(action[it]) for it in ("stdout", "stderr") if it in action]
            target = kind.get("actionCompleted", {}).get("label") or action.get("label", "an action")
            fail(target, action.get("type", "action"), texts or [None])
        elif "testResult" in event and event["testResult"].get("status") != "PASSED":
            files = [it for it in event["testResult"].get("testActionOutput", []) if it.get("name") == "test.log"]
            logs.setdefault(kind["testResult"]["label"], []).extend(output(it) for it in files)
        elif "testSummary" in event:
            target, status = kind["testSummary"]["label"], event["testSummary"].get("overallStatus", "NO_STATUS")
            if status == "PASSED":
                passed.add(target)
            else:
                # Failing is what a test's entry is about. Any other end, like a timeout, is an error of its own.
                fail(target, "test", logs.get(target) or [None], [] if status == "FAILED" else [f"ended as {status}"])
        elif "completed" in event and not event["completed"].get("success"):
            causes = {it["actionCompleted"]["label"] for it in event.get("children", []) if "actionCompleted" in it}
            unbuilt.setdefault(kind["targetCompleted"]["label"], set()).update(causes)
        elif "finished" in event:
            code = event["finished"].get("exitCode", {}).get("code", 0)
    return failed, unbuilt, passed, code


def seen_by(target, unbuilt):
    """A test that needs what failed, so that a person can run just that: its own if there is one. Or else None."""
    tests = sorted(it for it, causes in unbuilt.items() if target in causes and it.endswith("_test"))
    near = [it for it in tests if it.partition(":")[0] == target.partition(":")[0]]
    return next((it for it in [f"{target}_test"] if it in tests), None) or next(iter(near + tests), None)


def judge(lines, known, has_all=False):
    return compare(*read_run(lines), known, has_all)


def judge_checks(checks, known):
    """For (target, status, output) of each check that ran on its own. They are all there are."""
    failed = {}
    for target, status, text in checks:
        if status:
            # antt writes FILE:LINE:COLUMN: KIND: MESSAGE. A line moves with any edit above it, so it isn't kept.
            own = re.findall(r"^(\S+\.antt):\d+:\d+: ([A-Z]\w*: .*)$", text, re.MULTILINE)
            shown = "\n".join(it for it in text.splitlines() if not own or re.match(r"\S+\.antt:\d+:\d+: ", it))
            failed[target, "wasm-check"] = {"errors": errors_in(text) | {f"{file}: {it}" for file, it in own}, "tail": tail(shown)}
    passed = {it for it, status, _ in checks if not status}
    ours = {name: errors for name, errors in known.items() if name[1] == "wasm-check"}
    report = compare(failed, {}, passed, 1 if failed else 0, ours, False)
    report["out_of_date"] += [{"target": name[0], "step": name[1], "errors": sorted(ours[name] or [])}
                              for name in sorted(ours) if name[0] in passed]
    return report


def compare(failed, unbuilt, passed, code, known, has_all):
    broken = {target for target, step in failed if step != "test"}
    for target, causes in unbuilt.items():
        if not causes or not causes <= broken:
            failed[target, "bazel"] = {"errors": {"it could not be built, and Bazel named no action that failed"}, "tail": ""}

    failures, new = [], 0
    for (target, step), entry in sorted(failed.items()):
        name, errors = (target, step), entry["errors"]
        allowed = known.get(name, set())
        others = set() if allowed is None else beyond(errors, allowed)
        # Without an error to read, all that counts is whether it is listed that way too.
        is_new = name not in known or bool(others) or (allowed is not None and bool(allowed) != bool(errors))
        new += is_new
        failures.append({
            "target": target, "step": step, "errors": sorted(errors), "new": is_new,
            "new_errors": sorted(others), "unlisted": name in known and allowed is None, "tail": entry["tail"],
            "seen_by": target if step == "test" else seen_by(target, unbuilt),
        })

    # A few targets run again may all fail. A whole run in which nothing passed is broken.
    is_complete = code in ENDED and bool(passed or (failed and not has_all))
    seen = {name: it["errors"] for name, it in failed.items()}
    return {
        "complete": is_complete, "good": is_complete and not new, "all": has_all, "bazel_status": code, "passed": len(passed),
        "failures": failures, "blocked": sorted(set(unbuilt) - {it for it, _ in failed}),
        "out_of_date": list(gone_from(seen, passed, known, has_all)) if is_complete else [],
    }


def gone_from(failed, passed, known, has_all):
    """What the list has and the run didn't show, though it would have."""
    for name, allowed in sorted(known.items()):
        if name not in failed and name[1] != "wasm-check":
            # Of an action, only a run that had everything can say that it would have run.
            if has_all or (name[1] == "test" and name[0] in passed):
                yield {"target": name[0], "step": name[1], "errors": sorted(allowed or [])}
        elif allowed and name in failed and not beyond(failed[name], allowed) and allowed - failed[name]:
            yield {"target": name[0], "step": name[1], "errors": sorted(allowed - failed[name])}


def combine(parts, known):
    """One report for a run in parts. Only together can they say what the list has too much."""
    failures = {}
    for it in (it for part in parts for it in part["failures"]):
        name = it["target"], it["step"]
        both = [failures[name], it] if name in failures else [it]
        failures[name] = both[0] | {"new": any(one["new"] for one in both)} | {
            key: sorted({error for one in both for error in one[key]}) for key in ("errors", "new_errors")}
    is_complete = bool(parts) and all(it["complete"] for it in parts)
    seen = {name: set(it["errors"]) for name, it in failures.items()}
    return {
        "complete": is_complete, "good": is_complete and all(it["good"] for it in parts), "all": True,
        "bazel_status": [it["bazel_status"] for it in parts], "passed": sum(it["passed"] for it in parts),
        "failures": [failures[it] for it in sorted(failures)], "blocked": sorted({it for part in parts for it in part["blocked"]}),
        "out_of_date": list(gone_from(seen, set(), known, True)) if is_complete else [],
    }


def propose(entries, report):
    """The entries that a run with --all still needs. It adds no new failure."""
    seen = {(it["target"], it["step"]): it["errors"] for it in report["failures"]}
    for entry in entries:
        errors = seen.get((entry["target"], entry["step"]))
        if errors is not None:
            listed = entry["errors"]
            yield entry | {
                "errors": errors if listed == UNLISTED or not beyond(set(errors), set(listed)) else [it for it in errors if it in listed]}


def describe(report):
    """The report for a person, in Markdown."""
    if not report["complete"]:
        yield f"**The run didn't get to its end** (Bazel's status: {report['bazel_status']}, tests passed: {report['passed']})."
    new = [it for it in report["failures"] if it["new"]]
    old = [it for it in report["failures"] if not it["new"]]
    for title, found in [("New failures", new), ("Known failures", old)]:
        if found:
            yield f"**{title}: {len(found)}**"
        for it in found:
            errors = it["new_errors"] if it["new"] and it["new_errors"] else it["errors"]
            shown = "; ".join(errors[:5]).replace("`", "")[:600] + (f"; and {len(errors) - 5} more" if len(errors) > 5 else "")
            yield f"- `{it['target']}` ({it['step']}, {len(errors)} errors){': ' + shown if it['new'] and shown else ''}{', which the list allows without naming them' if it['unlisted'] else ''}"
    if report["blocked"]:
        yield f"{len(report['blocked'])} targets were not judged, since a failure below them kept them from being built."
    for it in report["out_of_date"]:
        what = f"{len(it['errors'])} of its errors are" if it["errors"] else "it is"
        yield f"- `{it['target']}` ({it['step']}): {what} listed in .github/known-failures.json and gone. Take that out."
    end = "is good: nothing failed that isn't listed" if report["good"] else "**is not good**"
    yield f"This run {end}. {report['passed']} tests and proofs passed."


PASSED = "## What passed with it"


def notes(before, report, commit, run):
    kept = before.replace("\r\n", "\n").partition(PASSED)[0].rstrip()
    return "\n\n".join([kept, PASSED, f"At {commit}, in [the last full run]({run}):", *describe(report)]) + "\n"


def finish(result, report):
    Path(report).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    text = "\n".join(describe(result))
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(text + "\n\n")
    return 0 if result["good"] else 1


def main(words):
    match words:
        case ["checks", report, *rest] if rest and len(rest) % 3 == 0:
            checks = [(target, int(status), Path(log).read_text(encoding="utf-8", errors="replace"))
                      for target, status, log in zip(*[iter(rest)] * 3)]
            return finish(judge_checks(checks, read_list(LIST)), report)
        case ["judge", events, report, *options] if options in ([], ["--all"]):
            found = []
            if Path(events).is_file():
                with open(events, encoding="utf-8", errors="replace") as lines:
                    found = list(lines)
            return finish(judge(found, read_list(LIST), bool(options)), report)
        case ["combine", report, *parts] if parts:
            read = [json.loads(Path(it).read_text(encoding="utf-8")) if Path(it).is_file() else judge([], {}) for it in parts]
            return finish(combine(read, read_list(LIST)), report)
        case ["shorter", old, new]:
            longer = list(shorter(read_list(old), read_list(new)))
            for it in longer:
                print(f"::error::The list of known failures may only get shorter: {it}")
            return 1 if longer else 0
        case ["propose", report]:
            result = json.loads(Path(report).read_text(encoding="utf-8"))
            if not (result["all"] and result["complete"]):
                print("Only a run that had everything, and got to its end, can say what the list needs", file=sys.stderr)
                return 1
            entries = json.loads(LIST.read_text(encoding="utf-8"))["failures"]
            print(json.dumps({"failures": list(propose(entries, result))}, indent=2))
            return 0
        case ["notes", report, commit, run]:
            sys.stdout.write(notes(sys.stdin.read(), json.loads(Path(report).read_text(encoding="utf-8")), commit, run))
            return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
