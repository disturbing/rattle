#!/usr/bin/env python3
"""The train: puts the pull requests that are ready together on main, tests them once as a group, and lands them.

train.py board REPOSITORY PLAN       picks who rides, from the open pull requests, into PLAN
train.py ride PLAN RESULT            tests the group and finds who breaks it. It runs their code, so it has no rights
train.py show PLAN [RESULT]          says in Markdown what happened, and what would land
train.py land REPOSITORY PLAN RESULT merges what passed, and tells the others why not

What passes is the group: main with each pull request squashed onto it in turn, as GitHub does it. RESULT has the hash of
that tree. `land` makes the tree again by itself, and lands nothing if it differs, or if main or a pull request moved.

A failure counts only if the same target fails again in the same step, and not on main alone. Then halves of the group
are tried with just those targets, until one pull request is left that breaks what the ones before it don't. It leaves,
and the rest is tested again. So one that breaks only together with another leaves too, and is told which came before.

A group that passes makes the next one bigger, and one that doesn't halves it. The last train's number is in the name of
its job `next`, so this needs no store. If the last full run of main has a new failure, only pull requests with the label
`fixes-main` ride.

A pull request needs no label to ride. A reviewer's OK is needed only if its title has a verdict that asks for one, if it
touches the trusted base (both in AI_REVIEWER_RULES.md), or if a commit of it acknowledges what the contract guard found:
whoever writes a change can write that line too. The label `reviewed` is that OK, and holds until the next push.
CURATION.md says who may put it on: a person, or for most changes an agent that has read the whole change.
Who had to leave rides again after a push.

Pull requests that change CI itself don't ride. They would be tested by the rules that they change, and GitHub doesn't
let a workflow's token merge a change of workflows. A person merges those.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
REVIEWED, FIXES = "reviewed", "fixes-main"
RULES = HERE.parent / "AI_REVIEWER_RULES.md"
FIRST, LEAST, MOST = 4, 1, 16
LIST = ".github/known-failures.json"
# What affected.py writes if a change can reach every test.
EVERYTHING = "everything"
# With less time left than this, it starts no other trial: one of a whole group, or one of a few targets.
TRIAL_SECONDS, SHORT_SECONDS = 90 * 60, 30 * 60


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Stop(Exception):
    """The train can't go on, and nobody in it is to blame."""


# ---- Who rides


def next_window(window, went_well):
    return min(MOST, window + 2) if went_well else max(LEAST, window // 2)


def window_of(names):
    """From the names of the jobs of earlier trains, the newest first."""
    for name in names:
        found = re.fullmatch(r"next: up to (\d{1,2})", name)
        if found:
            return min(MOST, max(LEAST, int(found[1])))
    return FIRST


def trusted_base(text):
    """What matches the paths that the rules for reviewers list as the trusted base."""
    found = re.search(r"^### Trusted base .*?^```\n(.*?)^```$", text, re.MULTILINE | re.DOTALL)
    globs = found[1].split() if found else []
    if not globs:
        raise Stop(f"{RULES.name} lists no trusted base")
    parts = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
    return re.compile("|".join("".join(parts.get(it) or re.escape(it) for it in re.split(r"(\*\*/|\*\*|\*)", glob)) for glob in globs))


def asks_for_a_person(title, files, trusted, acknowledges=False):
    """Why a reviewer has to say OK first, or None."""
    if "NEEDS_TRUSTED_BASE_REVIEW" in title:
        return "its title asks for a review of the trusted base"
    if acknowledges:
        return "it acknowledges a changed contract itself"
    touched = next((it for it in files if trusted.fullmatch(it)), None)
    return f"it touches the trusted base ({touched})" if touched else None


def why_not(pull, repository, trusted):
    """Why a pull request can't ride, or None."""
    if pull["draft"]:
        return "it is a draft"
    if pull["base"] != "main":
        return "it isn't for main"
    if pull["from"] != repository:
        return "it comes from a fork. A maintainer can push it to a branch of this repository"
    if pull["is_cut"]:
        return "GitHub doesn't list all of its files or commits, so a person has to merge it"
    ci = [it for it in pull["files"] if it.startswith(".github/") and it != LIST]
    if ci:
        return f"it changes CI ({ci[0]}), so a person has to merge it"
    if pull["check"] != "success":
        return f"its check `ci` is {pull['check'] or 'missing'} at {pull['head'][:9]}"
    if "REJECT_" in pull["title"]:
        return "its title has a verdict against it"
    asks = asks_for_a_person(pull["title"], pull["files"], trusted, pull["acknowledges"])
    if asks and REVIEWED not in pull["labels"]:
        return f"{asks}. A reviewer has to put the label `{REVIEWED}` on it"
    if asks and not pull["reviewed"]:
        return f"{asks}, and was pushed to after it got the label `{REVIEWED}`. A reviewer has to take it off and put it on again"
    if pull["has_left"]:
        return "an earlier train took it out. It rides again after a push"
    return None


def board(pulls, repository, window, main_is_good, trusted):
    """The pull requests that ride, the oldest first, and why each other one waits."""
    riders, waiting = [], []
    for pull in sorted(pulls, key=lambda it: it["number"]):
        reason = why_not(pull, repository, trusted)
        if not reason and not main_is_good and FIXES not in pull["labels"]:
            reason = f"main has a new failure. Until it is fixed, only pull requests with the label `{FIXES}` ride"
        if not reason and len(riders) >= window:
            reason = f"this train takes {window}"
        if reason:
            waiting.append({"number": pull["number"], "why": reason})
        else:
            asks = asks_for_a_person(pull["title"], pull["files"], trusted, pull["acknowledges"]) is not None
            riders.append({it: pull[it] for it in ("number", "title", "head")} | {"asks": asks})
    return riders, waiting


# ---- The ride


def same_again(first, second):
    """The failures of `first` whose target failed again in the same step. Another one failing doesn't confirm it."""
    return {name: errors for name, errors in first.items() if name in second}


def without(failures, alone):
    """The failures that main doesn't have by itself, error by error."""
    return {name: errors - alone.get(name, set()) for name, errors in failures.items() if name not in alone or errors - alone[name]}


def ride(riders, trial):
    """Who can land, who has to leave and why, and what else a person should know.

    trial(riders, names) gives the failures of main with these on it, as {name: errors}. With names it runs only those.
    """
    riders, left, notes = list(riders), [], []

    def result(landing, reason=""):
        return {"landing": landing, "left": left, "notes": notes, "stopped": reason}

    try:
        while riders:
            first = trial(riders, None)
            real = same_again(first, trial(riders, sorted(first))) if first else {}
            for name in sorted(set(first) - set(real)):
                notes.append(f"{name} failed once and then passed, on the same commit. It is flaky.")
            alone = trial([], sorted(real)) if real else {}
            notes += [f"{name} fails on main too, without any of these." for name in sorted(set(real) - set(without(real, alone)))]
            real = without(real, alone)
            if not real:
                return result(riders)

            # The first `good` of them don't have the failures, and the first `bad` do.
            good, bad = 0, len(riders)
            while bad - good > 1:
                middle = (good + bad) // 2
                found = same_again(real, without(trial(riders[:middle], sorted(real)), alone))
                if found:
                    bad, real = middle, found
                else:
                    good = middle
            culprit = riders.pop(good)
            left.append({
                **culprit, "failures": {name: sorted(errors) for name, errors in sorted(real.items())},
                "after": [it["number"] for it in riders[:good]],
            })
        return result([])
    except Stop as error:
        return result([], str(error))


# ---- The tree of a group


def git(*words, root=None, text=None):
    done = subprocess.run(["git", *(["-C", str(root)] if root else []), *words], input=text, capture_output=True, text=True, check=False)
    if done.returncode:
        raise Stop(f"git {words[0]} failed: {(done.stderr or done.stdout).strip()[:500]}")
    return done.stdout.strip()


def squash(base, head, root=None):
    """The tree that GitHub's squash of `head` onto `base` has. None if they conflict."""
    done = subprocess.run(["git", *(["-C", str(root)] if root else []), "merge-tree", "--write-tree", "--no-messages", base, head],
                          capture_output=True, text=True, check=False)
    if done.returncode == 1:
        return None
    if done.returncode:
        raise Stop(f"git merge-tree failed: {done.stderr.strip()[:500]}")
    return done.stdout.split()[0]


def combine(main, riders, root=None):
    """The commit of main with each rider on it, and the riders that conflict, which are left out."""
    who = ["-c", "user.name=train", "-c", "user.email=train@example.invalid"]
    commit, conflicts = main, []
    for rider in riders:
        tree = squash(commit, rider["head"], root)
        if tree is None:
            conflicts.append(rider)
        else:
            commit = git(*who, "commit-tree", tree, "-p", commit, "-m", f"train: #{rider['number']}", root=root)
    return commit, conflicts


# ---- The trials


class Machine:
    """Runs a trial in this checkout. Its scripts stay those of main, since whoever changes them doesn't ride."""

    def __init__(self, main, work, deadline, clock=time.time):
        self.main, self.work, self.deadline, self.clock = main, work, deadline, clock
        self.tests, self.runs = {}, 0

    def run(self, *words, stdout=None):
        return subprocess.run([str(it) for it in words], stdout=stdout, check=False).returncode

    def compiler(self):
        """Makes this tree's compiler, and gives its path, beside which the proof checker is. None if it can't be built."""
        rattle, seed = Path("rattle/build/rattle"), Path("rattle/build/seed")
        key = subprocess.run([sys.executable, "-I", ".github/scripts/toolchain.py", "key"], capture_output=True, text=True, check=False)
        if key.returncode:
            raise Stop(f"this group's compiler has no name: {key.stderr.strip()[:300]}")
        name = key.stdout.strip()
        if name == json.loads((seed / "manifest.json").read_text(encoding="utf-8"))["compiler_key"]:
            return seed / "rattle"
        kept = self.work / f"compiler-{name}"
        if not kept.exists():
            if self.run(".github/scripts/build-from-published.sh"):
                return None
            shutil.copy(rattle, kept)
            shutil.copy(f"{rattle}-checker", f"{kept}-checker")
        return kept

    def __call__(self, riders, names):
        if self.clock() + (TRIAL_SECONDS if names is None else SHORT_SECONDS) > self.deadline:
            raise Stop("the time was up before it was clear who breaks the group")
        commit, conflicts = combine(self.main, riders)
        if conflicts:
            raise Stop(f"#{conflicts[0]['number']} conflicts, though it did not when the train was made")
        git("checkout", "--quiet", "--force", "--detach", commit)
        self.runs += 1
        print(f"::group::Trial {self.runs}: main{''.join(' + #%d' % it['number'] for it in riders)}, "
              f"{'the tests that it reaches' if names is None else ' '.join(names)}", flush=True)
        try:
            return self.trial(commit, names)
        finally:
            print("::endgroup::", flush=True)

    def trial(self, commit, names):
        broken, published = "the compiler (build)", Path("rattle/build/seed/rattle")
        own = self.compiler()
        if own is None:
            return {broken: {"it can't be built"}}
        if names == [broken]:
            return {}
        folder = self.work / f"trial-{self.runs}"
        folder.mkdir()
        failures = {}
        if names is not None:
            # Each with the kind of compiler that it failed with.
            for is_own, compiler in [(False, published), (True, own)]:
                again = sorted({self.tests[it][1] for it in names if it in self.tests and self.tests[it][0] == is_own})
                if again:
                    failures |= self.part(folder / ("own" if is_own else "published"), compiler, is_own, again)
        else:
            queries, why = [folder / "published.query", folder / "own.query"], folder / "why"
            with why.open("w") as file:
                if self.run(sys.executable, "-I", ".github/scripts/affected.py", *queries, self.main, commit, stdout=file):
                    raise Stop("affected.py failed")
            self.say(why.read_text(encoding="utf-8").strip())
            for is_own, compiler, query in [(False, published, queries[0]), (own != published, own, queries[1])]:
                self.place(compiler)
                targets = query.with_suffix(".targets")
                with targets.open("w") as file:
                    if self.run(".github/scripts/list-tests.sh", query, stdout=file):
                        raise Stop("Bazel could not list the tests")
                listed = targets.read_text(encoding="utf-8").splitlines()
                count = f"{len(listed)} tests" if query.read_text(encoding="utf-8").strip() != EVERYTHING else "every test and proof"
                self.say(f"{count} with {'its own' if is_own else 'the published'} compiler")
                if listed:
                    failures |= self.part(folder / query.stem, compiler, is_own, [f"--target_pattern_file={targets}"])
        return failures

    def say(self, text):
        """For the log, and for the run's summary, where run-bazel.sh puts its counts too."""
        text = f"Trial {self.runs}: {text}"
        print(text, flush=True)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
                file.write(f"{text}\n\n")

    def place(self, compiler):
        rattle = Path("rattle/build/rattle")
        for end in ["", "-checker"]:
            Path(f"{rattle}{end}").unlink(missing_ok=True)
            shutil.copy(f"{compiler}{end}", f"{rattle}{end}")

    def part(self, folder, compiler, is_own, words):
        """Runs these with one compiler, and gives what failed. The folder is for what Bazel says."""
        self.place(compiler)
        kind = "own" if is_own else "published"
        folder.mkdir()
        self.run(".github/scripts/run-bazel.sh", f"Trial {self.runs}, {kind} compiler", folder / "events.json",
                 "--define", "checked=off", *words)
        report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
        if not report["complete"]:
            raise Stop("Bazel did not get to its end")
        failures = {}
        for it in report["failures"]:
            if it["new"]:
                # One that fails with both is two failures, since each can have its own cause.
                name = f"{it['target']} ({it['step']})" + (" with its own compiler" if is_own else "")
                failures[name] = set(it["new_errors"] or it["errors"])
                self.tests.setdefault(name, (is_own, it["seen_by"] or it["target"]))
        return failures


# ---- For people


def describe(plan, result):
    yield f"**The train** on main {plan['main'][:9]}, for up to {plan['window']} pull requests"
    if not plan["riders"]:
        yield "Nobody rides."
    if result["landing"]:
        yield "Passed together: " + ", ".join(f"#{it['number']}" for it in result["landing"])
    if result["stopped"]:
        yield f"It stopped, and nothing lands: {result['stopped']}. Nobody is to blame for that."
    for it in result["left"]:
        yield f"- #{it['number']} has to leave. {reason(it)}"
    for it in plan["conflicts"]:
        yield f"- #{it['number']} conflicts with main or with one before it."
    for it in plan["waiting"]:
        yield f"- #{it['number']} waits: {it['why']}."
    for it in result["notes"]:
        yield f"- {it}"


def reason(left):
    after = " together with " + ", ".join(f"#{it}" for it in left["after"]) if left["after"] else ""
    names = list(left["failures"])
    listed = ", ".join(f"`{it}`" for it in names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else "")
    return f"With it{after}, these fail twice in a row, and without it they pass: {listed}."


def mark(head):
    """In what the train tells a pull request, so that the next trains know which commit had to leave."""
    return f"<!-- the train took out {head} -->"


def letter(left, head, main, run):
    """What a pull request is told that has to leave."""
    issues = load("issues")
    yield f"The train took this out. {reason(left)} It was tested on main {main[:9]}, in [this run]({run})."
    for name, errors in list(left["failures"].items())[:10]:
        shown = [issues.clean(it.removeprefix("goals: "))[:300] for it in errors[:40]]
        if any(shown):
            yield f"`{name}`:\n{issues.block(chr(10).join(shown))}"
    yield "Push a fix, and it rides again."
    yield mark(head)


# ---- GitHub


def gh(*words, body=None):
    done = subprocess.run(["gh", "api", *words, *(["--input", "-"] if body is not None else [])],
                          input=json.dumps(body) if body is not None else None, capture_output=True, text=True, check=False)
    if done.returncode:
        raise Stop(f"gh api {words[-1]} failed: {done.stderr.strip()[:500]}")
    return done.stdout


def lines(*words, run=gh):
    return [json.loads(it) for it in run("--paginate", *words).splitlines()]


def ready(repository, run=gh):
    pulls = lines(f"repos/{repository}/pulls?state=open&per_page=100", "--jq", ".[] | .number", run=run)
    for number in pulls:
        pull = json.loads(run(f"repos/{repository}/pulls/{number}"))
        head = pull["head"]["sha"]
        checks = lines(f"repos/{repository}/commits/{head}/check-runs?check_name=ci&filter=all&per_page=100", "--jq",
                       ".check_runs[] | select(.app.slug == \"github-actions\") | {at: .started_at, is: (.conclusion // .status)}", run=run)
        events = lines(f"repos/{repository}/issues/{number}/events?per_page=100", "--jq",
                       ".[] | {event, at: .created_at, label: .label.name}", run=run)
        labeled = [it["at"] for it in events if it["event"] == "labeled" and it["label"] == REVIEWED]
        # GitHub's own times. A commit's date is whatever its author says. ci.yml starts within seconds of a push. Only
        # its runs for this branch count, since another branch may have had the commit before. And a branch may go back
        # to a commit that it had before.
        started = lines(f"repos/{repository}/actions/workflows/ci.yml/runs?event=pull_request&branch={quote(pull['head']['ref'], safe='')}"
                        f"&head_sha={head}&per_page=100", "--jq", ".workflow_runs[] | .created_at | @json", run=run)
        forced = [it["at"] for it in events if it["event"] == "head_ref_force_pushed"]
        pushed = max([min(started), *forced]) if started else ""
        files = lines(f"repos/{repository}/pulls/{number}/files?per_page=100", "--jq", ".[] | [.filename, .previous_filename]", run=run)
        commits = lines(f"repos/{repository}/pulls/{number}/commits?per_page=100", "--jq", ".[] | .commit.message | @json", run=run)
        told = lines(f"repos/{repository}/issues/{number}/comments?per_page=100", "--jq",
                     ".[] | select(.user.login == \"github-actions[bot]\") | .body | @json", run=run)
        yield {
            "reviewed": bool(pushed) and max(labeled, default="") > pushed, "has_left": any(mark(head) in it for it in told),
            "number": number, "title": pull["title"], "head": head, "draft": pull["draft"], "base": pull["base"]["ref"],
            "from": (pull["head"]["repo"] or {}).get("full_name"), "labels": [it["name"] for it in pull["labels"]],
            "files": [it for both in files for it in both if it],
            "acknowledges": any("Contract-Change:" in it for it in commits),
            # It lists 3,000 files and 250 commits at most.
            "is_cut": len(files) != pull["changed_files"] or len(commits) != pull["commits"],
            "check": max(checks, key=lambda it: it["at"] or "")["is"] if checks else "",
        }


def ended(repository, workflow, most, run=gh):
    """The last runs of a workflow on main that ended, the newest first, each as the address of its jobs.

    It names the attempt. GitHub lists a run as completed at once, but for some minutes `runs/ID/jobs` isn't found.
    """
    listed = lines(f"repos/{repository}/actions/workflows/{workflow}/runs?branch=main&status=completed&per_page={most}", "--jq",
                   ".workflow_runs[] | [.id, .run_attempt]", run=run)
    # `--paginate` may give more pages than the first.
    return [f"repos/{repository}/actions/runs/{it}/attempts/{attempt}/jobs" for it, attempt in listed[:most]]


def last_window(repository, run=gh):
    names = (name for jobs in ended(repository, "train.yml", 10, run) for name in lines(jobs, "--jq", ".jobs[] | .name | @json", run=run))
    return window_of(names)


def is_main_good(repository, run=gh):
    """Whether the last full run that got to its tests was good. With none yet, there is no news of a failure."""
    for jobs in ended(repository, "full.yml", 20, run):
        ends = lines(jobs, "--jq", ".jobs[] | select(.name == \"full-good\") | .conclusion | @json", run=run)
        if ends and ends[0] in ("success", "failure"):
            return ends[0] == "success"
    return True


def land(repository, plan, result, run_address, run=gh, root=None):
    """Merges what passed, starts the full run of it, and tells who had to leave."""
    done = []
    try:
        merge(repository, plan, result, done, run, root)
    finally:
        # A push with the workflow's own token starts nothing, so this has to, also if only some of them landed.
        if done:
            run("--method", "POST", f"repos/{repository}/actions/workflows/full.yml/dispatches", body={"ref": "main"})
    riding = {it["number"]: it for it in plan["riders"]}
    for left in result["left"]:
        if left["number"] in riding:
            text = "\n\n".join(letter(left, riding[left["number"]]["head"], plan["main"], run_address))
            run("--method", "POST", f"repos/{repository}/issues/{left['number']}/comments", body={"body": text})
    return done


def merge(repository, plan, result, done, run, root):
    """Merges one after the other, into `done`. Each time, main has to be where the last one left it."""
    trusted = trusted_base(RULES.read_text(encoding="utf-8"))
    if result["landing"]:
        by_number = {it["number"]: it for it in plan["riders"]}
        # The result comes from a machine that ran their code, so only the numbers and the hash are taken from it.
        riders = [by_number[it["number"]] for it in result["landing"]]
        commit, conflicts = combine(plan["main"], riders, root)
        tree = git("rev-parse", f"{commit}^{{tree}}", root=root)
        if conflicts or tree != result["tree"]:
            raise Stop("what passed is not what this would land")
        at = plan["main"]
        for rider in riders:
            now = json.loads(run(f"repos/{repository}/git/ref/heads/main"))["object"]["sha"]
            pull = json.loads(run(f"repos/{repository}/pulls/{rider['number']}"))
            if now != at:
                raise Stop(f"main moved to {now[:9]}. Landed before that: {done or 'none'}")
            asks = rider["asks"] or asks_for_a_person(pull["title"], [], trusted)
            is_free = "REJECT_" not in pull["title"] and (not asks or REVIEWED in [it["name"] for it in pull["labels"]])
            is_same = pull["head"]["sha"] == rider["head"] and pull["base"]["ref"] == "main" and pull["state"] == "open" and not pull["draft"]
            if not is_same or not is_free:
                raise Stop(f"#{rider['number']} changed since it was tested. Landed before that: {done or 'none'}")
            merged = json.loads(run("--method", "PUT", f"repos/{repository}/pulls/{rider['number']}/merge", body={
                "merge_method": "squash", "sha": rider["head"], "commit_title": f"{pull['title']} (#{rider['number']})"}))
            at = merged["sha"]
            done.append(rider["number"])
        landed = json.loads(run(f"repos/{repository}/git/commits/{at}"))["tree"]["sha"]
        if landed != tree:
            raise Stop(f"main has the tree {landed[:9]} now, and {tree[:9]} passed. The full run shows whether it is good")


# ---- The commands


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, data):
    Path(path).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")


def output(name, value):
    print(f"{name}={value}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
            file.write(f"{name}={value}\n")


def fetch(riders):
    if riders:
        git("fetch", "--quiet", "--no-tags", "origin", *[it["head"] for it in riders])


def main(words):
    match words:
        case ["board", repository, plan]:
            window = last_window(repository)
            riders, waiting = board(list(ready(repository)), repository, window, is_main_good(repository),
                                    trusted_base(RULES.read_text(encoding="utf-8")))
            commit = git("rev-parse", "HEAD")
            fetch(riders)
            _, conflicts = combine(commit, riders)
            riders = [it for it in riders if it not in conflicts]
            write(plan, {"main": commit, "window": window, "riders": riders, "waiting": waiting, "conflicts": conflicts})
            output("main", commit)
            output("riders", len(riders))
        case ["ride", plan, result]:
            plan = read(plan)
            fetch(plan["riders"])
            work = Path(os.environ["RUNNER_TEMP"]) / "d-rattle/train"
            work.mkdir(parents=True)
            machine = Machine(plan["main"], work, time.time() + int(os.environ["TRAIN_SECONDS"]))
            found = ride(plan["riders"], machine)
            commit, _ = combine(plan["main"], found["landing"])
            went_well = not found["left"] and not found["stopped"]
            write(result, {**found, "tree": git("rev-parse", f"{commit}^{{tree}}"), "trials": machine.runs})
            output("next", next_window(plan["window"], went_well))
            output("landing", len(found["landing"]))
        case ["show", plan, *result] if len(result) < 2:
            nothing = {"landing": [], "left": [], "notes": [], "stopped": ""}
            print("\n".join(describe(read(plan), read(result[0]) if result else nothing)))
        case ["land", repository, plan, result]:
            plan = read(plan)
            fetch(plan["riders"])
            address = f"{os.environ['GITHUB_SERVER_URL']}/{repository}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
            print("Landed:", land(repository, plan, read(result), address) or "none")
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Stop as error:
        sys.exit(f"::error::{error}")
