#!/usr/bin/env python3
"""workflow_rules.py [FOLDER]: checks who may write what the workflows share.

They share two things between runs: Bazel's results, in a store that anyone may read, and the published compiler.
Whoever can write to either can forge the result of a proof. So only full.yml writes them, only on main, and no
job of it has the rights for both.

A pull request can edit this file too. What holds against that is outside the repository: the environment main-cache
gives its secret only to a run on main, the store refuses to write without it, and `toolchain.py find` takes only a
compiler that full.yml attested on main. This keeps a mistake from landing.
"""

import json
import re
import sys
from pathlib import Path

WRITER = "BATTLESHIP_BAZEL_CACHE_WRITER"
ENVIRONMENT = "main-cache"
FULL = "full.yml"
PUBLIC = "public-cache.yml"
TRAIN, LANDS = "train.yml", "vars.TRAIN_LANDS == 'on'"
ON_MAIN = "github.ref == 'refs/heads/main'"
# `publish` makes the prerelease and attests it. `record` only writes into its notes what passed with it.
MAY_WRITE = {
    "publish": {"contents": "write", "id-token": "write", "attestations": "write"},
    "record": {"contents": "write"},
    # It opens an issue for each new failure.
    "report": {"issues": "write"},
}


def load(path):
    import yaml

    # `on:` has to stay a string. PyYAML would make it True.
    class Loader(yaml.SafeLoader):
        pass

    Loader.yaml_implicit_resolvers = {
        first: [it for it in resolvers if not it[0].endswith("bool")]
        for first, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    with path.open(encoding="utf-8") as file:
        return yaml.load(file, Loader=Loader)


def events(workflow):
    on = workflow.get("on") or {}
    return {on} if isinstance(on, str) else set(on)


def writes(permissions):
    """The rights to write that this grants. Without `permissions`, a job has the workflow's."""
    if isinstance(permissions, str):
        return {} if permissions == "read-all" else {"everything": permissions}
    return {name: it for name, it in (permissions or {}).items() if it == "write"}


def environment(job):
    it = job.get("environment")
    return it.get("name") if isinstance(it, dict) else it


def common(name, workflow):
    if "pull_request_target" in events(workflow):
        yield "must not use pull_request_target"
    if "permissions" not in workflow:
        yield "must set permissions, since the default may let every job write"
    if writes(workflow.get("permissions")):
        yield "must let no job write by default"


def others(name, workflow):
    """The rules for each workflow but full.yml, which may run a pull request's code."""
    yield from common(name, workflow)
    text = json.dumps(workflow)
    if re.search(r"secrets\s*[.\[]\s*['\"\\]*" + WRITER, text) or "toJSON(secrets)" in text:
        yield f"must not take the secret {WRITER}"
    if "bazel-cache.sh write" in text:
        yield "must only read the shared Bazel cache"
    for job_id, job in workflow["jobs"].items():
        if job.get("secrets") == "inherit":
            yield f"job {job_id} must not inherit secrets"
        if environment(job) == ENVIRONMENT or "${{" in str(environment(job)):
            yield f"job {job_id} must not use the environment {ENVIRONMENT}, which has the cache's secret"
        if name == "ci.yml" and writes(job.get("permissions")):
            yield f"job {job_id} must not have a right to write"


def steps_of_full(job_id, job, *, other_runs=False):
    """What the hygiene job also asks of ci.yml."""
    for step in job.get("steps") or []:
        uses, given = step.get("uses") or "", step.get("with") or {}
        if uses and not re.fullmatch(r"[^@]+@[0-9a-f]{40}", uses):
            yield f"job {job_id} has an unpinned action (need full SHA): {uses}"
        if uses.startswith("actions/cache"):
            yield f"job {job_id} must not use actions/cache"
        if uses.startswith("actions/checkout@") and str(given.get("persist-credentials")) != "false":
            yield f"job {job_id} must check out with persist-credentials: false"
        if not other_runs and uses.startswith("actions/download-artifact@") and {"run-id", "github-token", "repository"} & set(given):
            yield f"job {job_id} must not download another run's artifact"


def full(name, workflow):
    yield from common(name, workflow)
    if events(workflow) != {"push", "schedule", "workflow_dispatch"} or workflow["on"]["push"] != {"branches": ["main"]}:
        yield "must start only by a push to main, its schedule or by hand"
    for job_id, job in workflow["jobs"].items():
        yield from steps_of_full(job_id, job)
        if ON_MAIN not in str(job.get("if")) or "||" in str(job.get("if")):
            yield f"job {job_id} must need {ON_MAIN}"
        takes_secret = "secrets." in json.dumps(job) or environment(job) is not None
        granted = writes(job.get("permissions"))
        if takes_secret and (job_id != "check" or environment(job) != ENVIRONMENT):
            yield f"job {job_id} must not take a secret. Only job check may, from the environment {ENVIRONMENT}"
        if not granted.items() <= MAY_WRITE.get(job_id, {}).items():
            yield f"job {job_id} must not have a right to write that MAY_WRITE doesn't give it"
        if granted and job.get("runs-on") != "ubuntu-latest":
            yield f"job {job_id} must run on ubuntu-latest, since `find` takes no attestation from another runner"


def train(name, workflow):
    """The train runs pull requests' code in one job, and may write to main in another."""
    yield from others(name, workflow)
    if events(workflow) != {"schedule", "workflow_dispatch", "workflow_run"}:
        yield "must start only by its schedule, by hand or after ci"
    elif workflow["on"]["workflow_run"] != {"workflows": ["ci"], "types": ["completed"]}:
        yield "must start after no workflow but ci"
    if "github.event." in json.dumps(workflow):
        yield "must not read its event, which a pull request has a say in"
    for job_id, job in workflow["jobs"].items():
        yield from steps_of_full(job_id, job)
        if ON_MAIN not in str(job.get("if")) or "||" in str(job.get("if")):
            yield f"job {job_id} must need {ON_MAIN}"
        if "secrets." in json.dumps(job) or environment(job) is not None:
            yield f"job {job_id} must not take a secret"
        granted = writes(job.get("permissions"))
        if granted and (job_id != "land" or not granted.items() <= {"contents": "write", "pull-requests": "write", "actions": "write"}.items()):
            yield f"job {job_id} must not have a right to write"
        if granted and (LANDS not in str(job.get("if")) or job.get("runs-on") != "ubuntu-latest"):
            yield f"job {job_id} must need {LANDS}, and run on ubuntu-latest"
        if granted and re.search(r"run-bazel|build-from|build-rattle|train\.py ride", json.dumps(job.get("steps"))):
            yield f"job {job_id} must run nothing of the pull requests"


def public(name, workflow):
    """It writes to the public cache, which takes GitHub's token for this workflow on main in place of a password."""
    yield from others(name, workflow)
    if events(workflow) != {"schedule", "workflow_dispatch"}:
        yield "must start only by its schedule or by hand"
    for job_id, job in workflow["jobs"].items():
        yield from steps_of_full(job_id, job, other_runs=True)
        if ON_MAIN not in str(job.get("if")) or "||" in str(job.get("if")):
            yield f"job {job_id} must need {ON_MAIN}"
        if "secrets." in json.dumps(job) or environment(job) is not None:
            yield f"job {job_id} must not take a secret"
        if not writes(job.get("permissions")).items() <= {"id-token": "write"}.items():
            yield f"job {job_id} must not have a right to write"
        # Whatever it runs could write to the cache.
        if "uses" in job:
            yield f"job {job_id} must not call another workflow, which would get its token"
        for step in job.get("steps") or []:
            action = str(step.get("uses") or "").partition("@")[0]
            if action not in ("", "actions/checkout", "actions/download-artifact"):
                yield f"job {job_id} must not use {action}"
            lines = str(step.get("run") or "").replace("\\\n", " ")
            # The first word of each command, which may stand after another or after a variable's value.
            commands = re.findall(r"(?:^|&&|[;|&(])\s*(?:\w+=[^\s$(]*\s+)*([^\s\"'${}()|;&=]+)(?=[\s;]|$)", lines, re.MULTILINE)
            if odd := sorted(set(commands) - {"set", "test", "mkdir", "echo", "cd", "python3", "rm", "tee"}):
                yield f"job {job_id} must build and test nothing, but runs {' '.join(odd)}"


def check(folder):
    found = []
    paths = sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")])
    for path in paths:
        rules = {FULL: full, TRAIN: train, PUBLIC: public}.get(path.name, others)
        found += [f"{path.name}: {it}" for it in rules(path.name, load(path))]
    if FULL not in [it.name for it in paths]:
        found.append(f"{FULL} is missing, so nothing would run all tests and proofs")
    return found


if __name__ == "__main__":
    wrong = check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "workflows")
    print("\n".join(wrong) or "The workflows keep the rules on what they share.")
    sys.exit(bool(wrong))
