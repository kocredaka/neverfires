"""Command-line interface: next / audit / explain / validate.

Exit codes (stable, documented in the README):
    0  success
    2  the expression or an argument was rejected (CronError)
    3  the schedule never fires (next/audit proved or found none)

The CLI never prints a traceback for bad input: hostile expressions,
unknown time zones and malformed instants all become one clear line on
stderr (or a JSON error object with --json).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import __version__
from .engine import MAX_COUNT, MAX_HORIZON_DAYS, audit, never_fires_reason, next_fires
from .explain import explain
from .parser import CronError, parse

__all__ = ["main"]


def _load_tz(name):
    if not isinstance(name, str) or not name or len(name) > 128:
        raise CronError(f"invalid time zone name {name!r}")
    if name.upper() in ("UTC", "Z", "GMT"):
        return timezone.utc, "UTC"
    try:
        return ZoneInfo(name), name
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        raise CronError(
            f"unknown IANA time zone {name!r}",
            hint="examples: UTC, Europe/London, America/New_York, Asia/Jakarta",
        )


def _parse_instant(text, tz):
    """Parse an ISO-8601 instant; naive values are read in *tz*."""
    if text is None:
        return datetime.now(timezone.utc)
    if len(text) > 64:
        raise CronError(f"instant {text[:32]!r}... is too long to be a date")
    cleaned = text.strip()
    if cleaned.endswith(("Z", "z")):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        raise CronError(
            f"cannot parse instant {text!r}",
            hint="use ISO 8601, e.g. 2026-12-19T01:00:00+07:00 or "
                 "2026-12-18T18:00:00Z",
        )
    if parsed.tzinfo is None:
        # A naive wall time in a DST gap/overlap is ambiguous input;
        # reject gap times outright instead of guessing an offset.
        from .engine import classify_wall_time

        instants = classify_wall_time(parsed, tz)
        if not instants:
            raise CronError(
                f"{text!r} does not exist in this time zone "
                "(it falls in a daylight-saving gap)",
                hint="give an offset, e.g. +01:00, to name an exact instant",
            )
        parsed = instants[0]
    return parsed


def _add_common(parser):
    parser.add_argument("expression", help="cron expression, quoted")
    parser.add_argument("--tz", default="UTC",
                        help="IANA time zone name (default: UTC)")
    parser.add_argument("--json", action="store_true",
                        help="emit JSON instead of text")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="neverfires",
        description="Audit a cron schedule: prove when it actually fires, "
                    "including DST gaps, overlaps and never-firing "
                    "expressions.",
    )
    parser.add_argument("--version", action="version",
                        version=f"neverfires {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_next = sub.add_parser("next", help="next fire times after an instant")
    _add_common(p_next)
    p_next.add_argument("--from", dest="from_instant", default=None,
                        help="ISO instant to start from (default: now); "
                             "naive values are read in --tz")
    p_next.add_argument("--count", type=int, default=5,
                        help=f"how many fires (1-{MAX_COUNT}, default 5)")
    p_next.add_argument("--ambiguous", choices=("first", "second", "both"),
                        default="first",
                        help="fall-back overlap policy (default first)")

    p_audit = sub.add_parser("audit", help="audit over a horizon")
    _add_common(p_audit)
    p_audit.add_argument("--from", dest="from_instant", default=None,
                         help="ISO instant to start from (default: now)")
    p_audit.add_argument("--days", type=int, default=366,
                         help=f"horizon in days (1-{MAX_HORIZON_DAYS}, "
                              "default 366)")
    p_audit.add_argument("--ambiguous", choices=("first", "second", "both"),
                         default="first",
                         help="fall-back overlap policy (default first)")

    p_explain = sub.add_parser("explain", help="explain in plain English")
    _add_common(p_explain)

    p_validate = sub.add_parser("validate",
                                help="validate and show the parsed fields")
    _add_common(p_validate)
    return parser


def _fmt_fire(fire):
    note = ""
    if fire.ambiguous:
        note = f"  [ambiguous wall time, occurrence {fire.fold + 1} of 2]"
    return (f"{fire.instant.isoformat()}  "
            f"({fire.instant.astimezone(timezone.utc).isoformat()} UTC){note}")


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        schedule = parse(args.expression)
        tz, tz_name = _load_tz(args.tz)

        if args.command == "validate":
            reason = never_fires_reason(schedule)
            if args.json:
                payload = schedule.to_dict()
                payload["valid"] = True
                payload["never_fires_reason"] = reason
                print(json.dumps(payload, indent=2))
            else:
                print(f"valid: {schedule.expression}")
                print(explain(schedule))
                if reason:
                    print(f"warning: this schedule never fires: {reason}")
            return 0

        if args.command == "explain":
            reason = never_fires_reason(schedule)
            if args.json:
                print(json.dumps({
                    "expression": schedule.expression,
                    "explanation": explain(schedule),
                    "never_fires_reason": reason,
                }, indent=2))
            else:
                print(explain(schedule))
                if reason:
                    print(f"But it never fires: {reason}")
            return 0

        start = _parse_instant(args.from_instant, tz)

        if args.command == "next":
            fires = next_fires(schedule, start, tz, count=args.count,
                               ambiguous=args.ambiguous)
            reason = never_fires_reason(schedule) if not fires else None
            if args.json:
                print(json.dumps({
                    "expression": schedule.expression,
                    "timezone": tz_name,
                    "after": start.astimezone(tz).isoformat(),
                    "ambiguous_policy": args.ambiguous,
                    "fires": [f.to_dict() for f in fires],
                    "never_fires_reason": reason,
                }, indent=2))
            else:
                print(explain(schedule))
                if fires:
                    print(f"Next {len(fires)} fire(s) in {tz_name} "
                          f"after {start.astimezone(tz).isoformat()}:")
                    for fire in fires:
                        print("  " + _fmt_fire(fire))
                else:
                    print("No fire time exists in the next 50 years.")
                    if reason:
                        print(f"Why: {reason}")
            return 0 if fires else 3

        if args.command == "audit":
            result = audit(schedule, start, tz, tz_name,
                           horizon_days=args.days,
                           ambiguous=args.ambiguous)
            if args.json:
                print(json.dumps(result.to_dict(), indent=2))
            else:
                print(explain(schedule))
                print(f"Audit in {tz_name} over {args.days} day(s) from "
                      f"{result.start.isoformat()}:")
                print(f"  fires: {result.fire_count}")
                if result.first_fire:
                    print(f"  first: {_fmt_fire(result.first_fire)}")
                    print(f"  last:  {_fmt_fire(result.last_fire)}")
                if result.longest_gap:
                    days = result.longest_gap.total_seconds() / 86400
                    print(f"  longest silence: {days:.2f} day(s) between "
                          f"{result.longest_gap_between[0].instant.isoformat()} "
                          f"and {result.longest_gap_between[1].instant.isoformat()}")
                print(f"  wall times skipped in a DST gap: "
                      f"{result.skipped_gap_count}")
                for wall in result.skipped_gap_times[:5]:
                    print(f"    skipped {wall} (does not exist in {tz_name})")
                print(f"  ambiguous wall times (occur twice): "
                      f"{result.ambiguous_count}")
                for wall in result.ambiguous_times[:5]:
                    print(f"    ambiguous {wall}")
                if result.never_fires:
                    print(f"  NEVER FIRES: {result.never_fires}")
            return 0 if result.fire_count else 3

        return 2  # pragma: no cover - argparse enforces the choices
    except CronError as exc:
        if getattr(args, "json", False):
            print(json.dumps(exc.to_dict(), indent=2), file=sys.stderr)
        else:
            print(f"error: {exc}", file=sys.stderr)
        return 2
    except BrokenPipeError:  # pragma: no cover
        return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
