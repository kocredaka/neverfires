# NeverFires

**A cron schedule auditor that proves when a schedule actually fires —
including the times it silently doesn't.**

> Code Olympics Winter Championship 2026 · **Precision lane** ·
> solo entry by xuner ([@kocredaka](https://github.com/kocredaka)) ·
> built inside the 72-hour window (18–21 Dec 2026)

Every engineer has shipped a cron job that never ran, or ran twice.
`0 0 31 4 *` looks fine and fires never (April has 30 days).
`30 2 * * *` in New York vanishes one day a year (02:30 does not exist
on spring-forward day). `30 1 * * *` happens *twice* on fall-back day.
`0 0 13 * FRI` is not "Friday the 13th" — it is every Friday **and**
every 13th. Existing cron calculators tell you the next run and stop.
NeverFires *audits* a schedule: over a horizon it reports how often it
fires, the longest silence, every wall-clock time that falls into a
daylight-saving gap, every ambiguous wall time that occurs twice, and
— where it can prove it — that an expression can never fire at all,
with the reason.

## Run it (30 seconds, no dependencies)

Requires Python 3.9+ (standard library only; on Windows also
`pip install tzdata` for the IANA database).

```bash
git clone https://github.com/kocredaka/neverfires
cd neverfires

python3 -m neverfires next    '30 2 * * *' --tz America/New_York --count 3
python3 -m neverfires audit   '30 1 * * *' --tz America/New_York --days 366
python3 -m neverfires explain '0 0 13 * FRI'
python3 -m neverfires validate '0 0 31 4 *'
```

```text
$ python3 -m neverfires audit '30 2 * * *' --tz America/New_York \
      --from 2026-03-07T00:00:00 --days 3
Fires at 02:30, every day.
Audit in America/New_York over 3 day(s) from 2026-03-07T00:00:00-05:00:
  fires: 2
  first: 2026-03-07T02:30:00-05:00  (2026-03-07T07:30:00+00:00 UTC)
  last:  2026-03-09T02:30:00-04:00  (2026-03-09T06:30:00+00:00 UTC)
  longest silence: 1.96 day(s) between 2026-03-07T02:30:00-05:00 and 2026-03-09T02:30:00-04:00
  wall times skipped in a DST gap: 1
    skipped 2026-03-08T02:30:00 (does not exist in America/New_York)
  ambiguous wall times (occur twice): 0
```

Every command accepts `--json` for machine-readable output, `--tz`
with any IANA zone name, and `--from` with an ISO-8601 instant (naive
values are read in `--tz`; a naive value inside a DST gap is rejected
rather than guessed). Exit codes are stable: `0` success, `2` the
expression or an argument was rejected, `3` the schedule never fires.

**Live demo:** https://kocredaka.github.io/neverfires/ — the same
Python package running in your browser via Pyodide, fetched from this
repository at load time (no reimplementation to drift out of sync).

## Run the tests (one command)

```bash
python3 -m unittest discover -s tests
```

95 tests, ~4 seconds, standard library only. They are the product as
much as the engine is — see [what the tests cover](#edge-cases-covered)
below. CI runs the same command on Python 3.9–3.13
(`.github/workflows/tests.yml`).

## What it accepts

Five fields — `minute hour day-of-month month day-of-week` — with
Vixie/cronie semantics, plus the common Quartz day extensions:

| Syntax | Meaning |
|---|---|
| `*` `*/n` `a` `a-b` `a-b/n` `a/n` `x,y,z` | values, ranges, steps, lists (`a/n` = a..max step n) |
| `JAN`–`DEC`, `SUN`–`SAT` | names, case-insensitive, full names too |
| `0` and `7` | both Sunday; `5-7` is Fri, Sat, Sun |
| `?` | "no specific value" in the day fields (= `*`) |
| `L`, `L-n`, `LW`, `nW` | last day / n days before last / last weekday / weekday nearest day n |
| `xL`, `x#n` | last weekday x of the month / n-th weekday x (n = 1..5) |
| `@yearly @monthly @weekly @daily @midnight @hourly` | aliases |

Rejected loudly, with the field and token named: out-of-range values,
reversed ranges (`FRI-MON` does not wrap), `*/0`, unknown names,
signed or decimal values, `@reboot` (not a schedule), and 6/7-field
Quartz expressions with seconds/year fields (a named non-goal, below).

## Decisions worth arguing with

1. **The DOM/DOW OR rule is implemented exactly as Vixie cron does
   it**, including the subtle part: the flag comes from the field
   *text*. If either day field began with `*` or `?`, both must match
   (`0 0 */2 * FRI` = odd-numbered Fridays only); otherwise either
   matching fires (`0 0 13 * FRI` = Fridays and 13ths). `explain`
   states which rule applied, in words.
2. **Gap wall times are skipped, never shifted.** A job named 02:30
   does not silently become 03:30 on spring-forward day; the audit
   reports the skipped wall time so a human decides.
3. **Overlap policy is explicit**: `--ambiguous first|second|both`,
   default `first` (what most cron daemons effectively do). The audit
   counts ambiguous wall times either way.
4. **"Never fires" is only claimed with a proof.** The static check
   proves impossibility from month lengths (February counted at its
   leap length) and correctly refuses to accuse `0 0 31 4 FRI`, which
   the OR rule rescues. `next` additionally searches 50 years of days
   before reporting no fire time.
5. **Hostile input is capped, not just validated**: expression length,
   list size, digit count, `--count` and audit horizon all have hard
   limits with clear errors. The parser never evaluates input, and
   non-ASCII digits (full-width `０`, Arabic-Indic `٠`) are rejected
   rather than silently accepted by Python's `int()`.
6. **Correctness over cleverness in the engine**: it walks local
   calendar days and classifies each candidate wall time by
   round-tripping through UTC, so results follow the tz database
   exactly — including the 30-minute Lord Howe shift and Pacific/Apia
   skipping 30 December 2011 entirely. All instant comparisons go
   through UTC, because aware datetimes sharing a `tzinfo` compare by
   wall time and ignore `fold` (a bug the test suite caught).

## Edge cases covered

Each row is a named test; `python3 -m unittest discover -s tests -v`
lists them.

| Area | Cases |
|---|---|
| Parser acceptance | stars, lists, ranges, steps, `a/n`, names (short/full/lowercase), Sunday 0/7, `5-7`, `?`, star-step flag, all `L/W/#` forms, aliases, tabs, leading zeros |
| Parser rejection | empty, wrong field count (incl. 6/7-field hints), out-of-range in every field, reversed ranges, bad steps, bad lists, unknown names, names in numeric fields, signed/decimal/hex values, `?` misuse, extension misuse (`5#6`, `32W`, `L-31`), `@reboot`, non-string input |
| Calendar | month/year rollover, leap day, century non-leap (2096→2104), last day, `L-1`, `LW`, `nW` at both month edges, `xL`, `x#n`, missing 5th weekday |
| DOM/DOW rule | OR when both restricted, AND with `*/2`, AND with `?`, month restricting both sides |
| DST | spring-forward gap skipped + reported (New York, London), fall-back under all three policies, 25-hour longest silence, Lord Howe half-hour shift, Apia skipped date |
| Never-fires | `31 4`, `30 2`, `31 2,4,6,9,11` proved; `29 2`, `31 1,4`, `31 4 FRI` not accused |
| Hostile input | 200k-char expression, 5000-digit number, 1000-item list, NUL/control bytes, unicode lookalikes, shell-injection strings, 6000 seeded fuzz/mutation cases — only `CronError` may escape |
| Properties | differential test against a brute-force minute-scan oracle (shares no search code with the engine), strictly-increasing fires in 5 zones, every fire matches its wall fields |
| CLI | exit codes 0/2/3, JSON shapes, unknown zone, malformed/impossible instants, naive instant in a DST gap, no tracebacks |

## Known limits (named, not hidden)

- No seconds or year fields; 6/7-field expressions get a specific
  error saying so.
- `@reboot` is rejected: it has no fire times to audit.
- The never-fires *proof* covers day-of-month/month impossibility.
  An expression that is merely extremely rare (e.g. Feb 29 that is
  also a specific weekday under AND semantics) is found by the
  50-year search in `next`, not by the static proof.
- Audit gap reporting judges wall times against the local window;
  at the exact horizon boundary a gap wall time within one UTC offset
  of the edge may be included or excluded. Fire counts themselves are
  exact (compared as UTC instants).
- Results are only as current as the system tz database.

## Layout

```text
neverfires/
  parser.py    strict parser; CronError names field + token
  engine.py    day-walking search, DST classification, audit, proof
  explain.py   plain-English explanation incl. the OR rule
  cli.py       next / audit / explain / validate, --json, exit codes
tests/         95 tests (parser, engine, DST, hostile, properties, CLI)
docs/          live demo (Pyodide, loads this package from the repo)
examples/      sample audits to try
```

## How AI tools were used

This entry was built with an AI coding assistant (Muse) under the
entrant's direction, as the rules allow: the assistant wrote the code
and tests inside the competition window, the entrant chose the lane,
the problem and the semantics, and reviewed the results. Every design
decision above is documented so it can be explained and defended
without the tool. The test suite deliberately includes a brute-force
oracle and seeded fuzzing so correctness does not rest on trusting
the generated code — run it and check.
