# Strict zero-axiom check

`strict.py` runs AnTT on one project and passes only what it accepts in full. It
is the check of [openrattleorg/rattle#1317](https://github.com/openrattleorg/rattle/pull/1317):
`antt report --no-cache -j 1 .` is not enough on its own, because a project that
allows itself an axiom still ends with status 0.

```sh
python3 antt/bench/proofs/strict.py --antt /path/to/antt path/to/project
```

It never takes a saved report. `--save DIR` keeps `report.json` and `stderr.txt`
in an existing folder outside the project.

| Exit status | First line | Meaning |
|---|---|---|
| 0 | `strict check: PASS` | The verdict is `accepted`, every library and module was checked in this run, no goal is open, and nothing was taken on trust |
| 1 | `strict check: DOES NOT PASS` | Under `not accepted:`, what AnTT refused or did not finish. Under `trust that a strict check does not allow:`, axioms, native extensions and whatever else this run did not check |
| 2 | `strict check: NO RESULT` | AnTT did not start, was stopped, ran out of time, or wrote no report that can be judged. A wrong option also ends with 2 |

`--timeout SECONDS` sets how long the run may take (600 by default). The report
can be up to 16 MiB, and standard error up to 1 MiB. AnTT gets no other option,
no input and no environment variable (on Windows, `SYSTEMROOT`). `--antt` is a
path and is not looked up in `PATH`. A program inside the project is refused.

The output has fixed words and numbers only, and the build of AnTT. No name or
message of the project is in it.

**It is no sandbox.** AnTT runs with your rights on what the project says, so use
it on projects that you trust.

`reader.py` is the report loader that the check uses. It is not an MCP server.

Run the tests from the root of the repository:

```sh
python3 -B -m unittest discover -s antt/bench/proofs -p 'test_strict.py'
```

Set `ANTT` to the path of a built `antt` to also check small projects with that
program.
