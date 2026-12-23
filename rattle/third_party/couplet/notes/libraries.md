# Community Rattle libraries (read from web pages on 2026-12-20; nothing downloaded)

All by github.com/iluebbe, Apache-2.0, "not by Anthropic", pinned to Rattle commit 3237c14 (the commit
checked out here), one crate each, no community dependencies. Build times are GUESSES (no page states one).

| Library | Purpose | Fit for Couplet | Build-time guess |
|---|---|---|---|
| coildate | Gregorian dates, ISO 8601 | best: integer day numbers, weekday 1-7, a Date struct; read/write use byte slices | 10-60 s |
| coildiff | Myers shortest diff | poor: generic lists in, list of steps out | 10-60 s |
| coilregex | regex: first match, longest end | poor: byte slices in, Option of a pair out | 30 s-3 min |
| coilcsv | CSV (RFC 4180) round trip | poor: byte text and records | 20 s-2 min |
| coilbig | big integers | probably poor: big-number structs | 1-5 min |

Also listed by the same author, not read in detail: coilson, coilback, coilroute, coiltile, coilmend, coilproto.
More may be in https://github.com/rattlelang/awesome-rattle.
