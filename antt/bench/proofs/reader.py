# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Shape check for one saved `antt report DIR` document.

This is the loader that `strict.py` uses. It is not an MCP server: it checks that
the bytes are a project report whose recorded exit status agrees, and refuses
anything else. A saved report can be fabricated; only a fresh strict check
decides whether a proof stands.

Provenance: adapted from openrattleorg/rattle `antt/bench/proofs/reader.py`
(PR #1317 head 71573450b5bbb8db8a582eb313767ad677821d41), keeping `load` and
the document checks, omitting the MCP serve path which this tree does not host.
"""

from typing import Any

INPUT_BUDGET = 16 * 1024 * 1024

ACCEPTED = frozenset({"accepted", "accepted:with-axioms", "accepted:with-holes"})
EXIT_STATUSES = range(4)


class Refused(Exception):
    """The loader refuses its input; the message says why."""


def _cut(text: str, limit: int = 256) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[: limit - 1] + "…", True


def _json_type(value: Any) -> str:
    if value is None:
        return "null"
    if type(value) is bool:
        return "a boolean"
    if type(value) is int or type(value) is float:
        return "a number"
    if isinstance(value, str):
        return "a string"
    if isinstance(value, list):
        return "an array"
    return "an object"


def _need(value: Any, kind: type, where: str) -> Any:
    if kind is int or kind is bool:
        ok = type(value) is kind
    else:
        ok = isinstance(value, kind)
    if not ok:
        name = {
            int: "an integer",
            bool: "a boolean",
            str: "a string",
            list: "an array",
            dict: "an object",
        }[kind]
        raise Refused(f"{where} should be {name}, not {_json_type(value)}")
    return value


def _objects(value: Any, where: str) -> list[dict]:
    for index, item in enumerate(_need(value, list, where)):
        _need(item, dict, f"{where}/{index}")
    return value


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict:
    seen: dict = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(f"the key {_cut(key, 64)[0]!r} appears twice in one object")
        seen[key] = value
    return seen


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def load(data: bytes, status: Any) -> dict:
    """Check one saved project report and the exit status recorded with it.

    Raises Refused for a missing or empty report, one over the input budget, text
    that is not JSON or not `antt report DIR`'s document, and statuses that
    contradict each other.
    """
    import json

    if type(status) is not int or not 0 <= status <= 255:
        raise Refused(
            f"the recorded exit status should be an integer from 0 to 255, not {status!r}"
        )
    if len(data) > INPUT_BUDGET:
        raise Refused(f"the saved report is over the {INPUT_BUDGET}-byte input budget")
    if not data.strip():
        raise Refused(
            'the saved report is empty: antt wrote no document (docs/tooling.md, "A run with no document"), '
            "so go by its exit status and standard error"
        )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Refused(f"the saved report is not UTF-8 text (byte {error.start})") from None
    try:
        doc = json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constant)
    except RecursionError:
        raise Refused("the saved report is nested too deeply to read") from None
    except ValueError as error:
        raise Refused(f"the saved report is not valid JSON: {_cut(str(error))[0]}") from None
    _need(doc, dict, "the saved report")
    for key in ("verdict", "exit_status", "trust", "caught", "modules", "libraries"):
        if key not in doc:
            raise Refused(
                f"the saved report has no {key!r}: it is not the document of `antt report DIR`"
            )
    verdict = _need(doc["verdict"], str, "/verdict")
    exit_status = _need(doc["exit_status"], int, "/exit_status")
    if exit_status not in EXIT_STATUSES:
        raise Refused(f"/exit_status is {exit_status}; antt report ends with 0, 1, 2 or 3")
    _need(_need(doc["trust"], dict, "/trust").get("clean"), bool, "/trust/clean")
    _objects(doc["caught"], "/caught")
    _need(doc["libraries"], list, "/libraries")
    for m, module in enumerate(_objects(doc["modules"], "/modules")):
        at = f"/modules/{m}"
        _need(module.get("name"), str, f"{at}/name")
        if module.get("stopped") is not None:
            _need(module["stopped"], dict, f"{at}/stopped")
        for d, decl in enumerate(
            _objects(module.get("declaration_reports", []), f"{at}/declaration_reports")
        ):
            where = f"{at}/declaration_reports/{d}"
            for key in ("errors", "obligations", "goals", "notes"):
                _objects(decl.get(key, []), f"{where}/{key}")
            if "goal_count" in decl:
                count = _need(decl["goal_count"], int, f"{where}/goal_count")
                if count < len(decl.get("goals", [])):
                    raise Refused(f"{where} lists {len(decl['goals'])} goals but counts {count}")

    shown, _ = _cut(verdict)
    if status != exit_status:
        raise Refused(
            f"the exit status recorded with the report is {status}, but the report says antt ended "
            f"with {exit_status}: they contradict each other"
        )
    if exit_status == 0 and verdict not in ACCEPTED:
        raise Refused(
            f"the report ends with status 0 and the verdict {shown!r}, which is no accepted verdict that "
            "this reader knows: an unknown or refusing verdict never stands beside a passing status"
        )
    if exit_status != 0 and verdict.startswith("accepted"):
        raise Refused(
            f"the report ends with status {exit_status} and yet the verdict {shown!r}: they contradict each other"
        )
    return doc
