#!/usr/bin/env python3
"""keep-failures.py EVENTS FOLDER: copies what each failed test and action of a Bazel run printed into FOLDER.

EVENTS is what `--build_event_json_file` wrote. The job's log leaves out an output of more than a megabyte,
and the runner discards Bazel's files. Of a long output, this keeps the start and the end.
"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

FILE_BYTES = 1 << 20
ALL_BYTES = 24 << 20


def failures(events):
    """The name and the file of each output."""
    for line in events:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue  # A cancelled run may leave part of a line.
        kind = event.get("id", {})
        if "testResult" in event and event["testResult"].get("status") != "PASSED":
            for output in event["testResult"].get("testActionOutput", []):
                if output.get("name") == "test.log" and "uri" in output:
                    test = kind["testResult"]
                    part = "-".join(str(test[it]) for it in ("run", "shard", "attempt") if it in test)
                    yield f"{test['label']}.{part}.test.log", output["uri"]
        elif "action" in event and not event["action"].get("success"):
            action = event["action"]
            label = kind.get("actionCompleted", {}).get("label", "action")
            for stream in ("stdout", "stderr"):
                if "uri" in action.get(stream, {}):
                    yield f"{label}.{action.get('type', '')}.{stream}", action[stream]["uri"]


def shortened(path):
    size = path.stat().st_size
    with path.open("rb") as file:
        if size <= FILE_BYTES:
            return file.read()
        start = file.read(FILE_BYTES // 2)
        file.seek(size - FILE_BYTES // 2)
        return start + b"\n[... %d bytes left out ...]\n" % (size - FILE_BYTES) + file.read()


def main():
    events, folder = Path(sys.argv[1]), Path(sys.argv[2])
    folder.mkdir(parents=True, exist_ok=True)
    if not events.is_file():
        print("Bazel wrote no events")
        return
    room, taken = ALL_BYTES, set()
    with events.open(encoding="utf-8", errors="replace") as lines:
        for name, uri in failures(lines):
            path = Path(unquote(urlparse(uri).path))
            if not path.is_file():
                print(f"gone: {name}")
                continue
            kept = re.sub(r"[^A-Za-z0-9_.+-]+", "_", name).strip("_")[-180:]
            while kept in taken:
                kept = "again_" + kept
            taken.add(kept)
            text = shortened(path)
            if len(text) > room:
                print(f"no room: {name}")
                continue
            room -= len(text)
            (folder / kept).write_bytes(text)
            print(f"kept: {kept} ({len(text)} bytes)")


main()
