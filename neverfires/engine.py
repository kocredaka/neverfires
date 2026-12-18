"""When does a schedule actually fire?

The engine answers three questions about a parsed schedule in a named
IANA time zone:

* ``next_fires``  -- the next N instants strictly after a given moment.
* ``audit``       -- what happens over a horizon: how often it fires,
  the longest silence, which wall-clock times fall into a daylight
  saving gap (they never happen) and which are ambiguous (they happen
  twice), and whether the expression can fire at all.
* ``never_fires_reason`` -- a static proof, where one exists, that an
  expression such as ``0 0 31 4 *`` (31 April) can never fire.

Semantics that are easy to get wrong, and are pinned down here:

* Day-of-month / day-of-week use the Vixie cron rule: if either field
  text began with ``*`` or ``?`` both fields must match; otherwise a
  day matching *either* field fires.  ``0 0 13 * FRI`` therefore fires
  on every Friday *and* every 13th, while ``0 0 */2 * FRI`` fires only
  on Fridays that are odd-numbered days.
* A wall-clock time inside a spring-forward gap does not exist.  It is
  skipped (never silently shifted) and reported by ``audit``.
* A wall-clock time in a fall-back overlap exists twice.  The
  ``ambiguous`` policy chooses the first occurrence (default, matching
  most cron daemons), the second, or both.
* Whole skipped dates (Pacific/Apia skipped 30 Dec 2011) are handled
  by the same gap machinery: every wall time that day is nonexistent.

Everything is computed by walking local calendar days and classifying
each candidate wall time by round-tripping it through UTC, so the
results follow the tz database exactly, including historical changes.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

from .parser import CronError

__all__ = [
    "Fire",
    "Audit",
    "day_matches",
    "next_fires",
    "audit",
    "never_fires_reason",
    "classify_wall_time",
    "MAX_COUNT",
    "MAX_HORIZON_DAYS",
    "SEARCH_YEARS",
]

MAX_COUNT = 10_000
MAX_HORIZON_DAYS = 3_660
# Long enough to cover the 28-year leap-day/weekday cycle and the
# 400-year Gregorian cycle's effect on Feb 29 weekdays is bounded by
# searching day by day; 50 years of days is ~18k cheap iterations.
SEARCH_YEARS = 50

_AMBIGUOUS_POLICIES = ("first", "second", "both")


@dataclass(frozen=True)
class Fire:
    """One actual firing instant."""

    instant: datetime  # aware, in the schedule's time zone
    wall: datetime  # naive wall-clock time the expression named
    ambiguous: bool = False
    fold: int = 0

    def to_dict(self):
        return {
            "instant": self.instant.isoformat(),
            "utc": self.instant.astimezone(timezone.utc).isoformat(),
            "wall_time": self.wall.isoformat(),
            "ambiguous": self.ambiguous,
            "fold": self.fold,
        }


@dataclass
class Audit:
    expression: str
    timezone_name: str
    start: datetime
    horizon_days: int
    ambiguous_policy: str
    fire_count: int = 0
    first_fire: Fire = None
    last_fire: Fire = None
    longest_gap: timedelta = None
    longest_gap_between: tuple = None
    skipped_gap_times: list = field(default_factory=list)
    skipped_gap_count: int = 0
    ambiguous_times: list = field(default_factory=list)
    ambiguous_count: int = 0
    fires_per_month: dict = field(default_factory=dict)
    never_fires: str = None
    sample_fires: list = field(default_factory=list)

    def to_dict(self):
        return {
            "expression": self.expression,
            "timezone": self.timezone_name,
            "start": self.start.isoformat(),
            "horizon_days": self.horizon_days,
            "ambiguous_policy": self.ambiguous_policy,
            "fire_count": self.fire_count,
            "first_fire": self.first_fire.to_dict() if self.first_fire else None,
            "last_fire": self.last_fire.to_dict() if self.last_fire else None,
            "longest_gap_seconds": (
                self.longest_gap.total_seconds() if self.longest_gap else None
            ),
            "longest_gap_between": (
                [f.instant.isoformat() for f in self.longest_gap_between]
                if self.longest_gap_between
                else None
            ),
            "skipped_in_dst_gap_count": self.skipped_gap_count,
            "skipped_in_dst_gap": self.skipped_gap_times,
            "ambiguous_count": self.ambiguous_count,
            "ambiguous_times": self.ambiguous_times,
            "fires_per_month": self.fires_per_month,
            "never_fires_reason": self.never_fires,
            "sample_fires": [f.to_dict() for f in self.sample_fires],
        }


def _cron_weekday(day):
    """Cron weekday for a date: Sunday=0 .. Saturday=6."""
    return (day.weekday() + 1) % 7


def _dom_matches(schedule, day):
    if day.day in schedule.dom:
        return True
    last = calendar.monthrange(day.year, day.month)[1]
    for special in schedule.dom_specials:
        kind = special[0]
        if kind == "L" and day.day == last:
            return True
        if kind == "L-" and day.day == last - special[1]:
            return True
        if kind == "LW":
            candidate = date(day.year, day.month, last)
            while candidate.weekday() >= 5:  # Sat/Sun -> walk back
                candidate -= timedelta(days=1)
            if day == candidate:
                return True
        if kind == "W":
            target = min(special[1], last)
            candidate = date(day.year, day.month, target)
            if candidate.weekday() == 5:  # Saturday -> Friday before,
                candidate -= timedelta(days=1)  # unless that leaves month
                if candidate.month != day.month:
                    candidate += timedelta(days=3)  # -> Monday 3rd
            elif candidate.weekday() == 6:  # Sunday -> Monday after,
                candidate += timedelta(days=1)  # unless that leaves month
                if candidate.month != day.month:
                    candidate -= timedelta(days=3)  # -> Friday
            if day == candidate:
                return True
    return False


def _dow_matches(schedule, day):
    weekday = _cron_weekday(day)
    if weekday in schedule.dow:
        return True
    for special in schedule.dow_specials:
        if special[1] != weekday:
            continue
        if special[0] == "L":
            # Last such weekday: adding a week leaves the month.
            if day.day + 7 > calendar.monthrange(day.year, day.month)[1]:
                return True
        elif special[0] == "#":
            if (day.day - 1) // 7 + 1 == special[2]:
                return True
    return False


def day_matches(schedule, day):
    """Does the schedule's day rule select this local calendar date?"""
    if day.month not in schedule.months:
        return False
    dom_ok = _dom_matches(schedule, day)
    dow_ok = _dow_matches(schedule, day)
    if schedule.dom_star or schedule.dow_star:
        return dom_ok and dow_ok
    return dom_ok or dow_ok


def classify_wall_time(wall, tz):
    """Classify a naive wall time in *tz*.

    Returns a list of aware datetimes (in *tz*) for the instants that
    wall time denotes: empty if it falls in a DST gap, one entry for a
    normal time, two (earliest first) for an ambiguous overlap time.
    """
    instants = []
    for fold in (0, 1):
        aware = wall.replace(tzinfo=tz, fold=fold)
        round_tripped = aware.astimezone(timezone.utc).astimezone(tz)
        if round_tripped.replace(tzinfo=None) == wall and round_tripped.fold == fold:
            # NB: aware datetimes sharing a tzinfo compare by wall
            # time, ignoring fold, so dedupe on the UTC instant.
            instant = aware.astimezone(timezone.utc)
            if all(instant != other.astimezone(timezone.utc)
                   for other in instants):
                instants.append(aware)
    instants.sort(key=lambda dt: dt.astimezone(timezone.utc))
    return instants


def _check_policy(ambiguous):
    if ambiguous not in _AMBIGUOUS_POLICIES:
        raise CronError(
            f"ambiguous policy {ambiguous!r} is not one of "
            + ", ".join(_AMBIGUOUS_POLICIES)
        )


def _day_fires(schedule, day, tz, ambiguous):
    """Yield (Fire-or-None, wall, kind) for one local date.

    kind is "fire", "gap" (wall time does not exist) or "ambiguous"
    (wall time exists twice; the yielded Fire follows the policy, and
    with policy "both" two fires are yielded for one wall time).
    """
    for hour in sorted(schedule.hours):
        for minute in sorted(schedule.minutes):
            wall = datetime.combine(day, time(hour, minute))
            instants = classify_wall_time(wall, tz)
            if not instants:
                yield None, wall, "gap"
            elif len(instants) == 1:
                yield Fire(instants[0], wall, False, instants[0].fold), wall, "fire"
            else:
                if ambiguous in ("first", "both"):
                    yield Fire(instants[0], wall, True, 0), wall, "ambiguous"
                if ambiguous in ("second", "both"):
                    yield Fire(instants[1], wall, True, 1), wall, "ambiguous"


def _iter_days(schedule, first_day, last_day):
    """Yield matching dates in [first_day, last_day], skipping months."""
    day = first_day
    one = timedelta(days=1)
    while day <= last_day:
        if day.month not in schedule.months:
            # Jump to the first of next month.
            if day.month == 12:
                if day.year >= 9999:
                    return
                day = date(day.year + 1, 1, 1)
            else:
                day = date(day.year, day.month + 1, 1)
            continue
        if day_matches(schedule, day):
            yield day
        if day == date.max:
            return
        day += one


def next_fires(schedule, after, tz, count=5, ambiguous="first"):
    """The next *count* fires strictly after the aware datetime *after*.

    Returns fewer than *count* only if the schedule does not fire that
    many times within SEARCH_YEARS (see never_fires_reason).
    """
    _check_policy(ambiguous)
    if not isinstance(count, int) or isinstance(count, bool):
        raise CronError("count must be an integer")
    if count < 1 or count > MAX_COUNT:
        raise CronError(f"count must be between 1 and {MAX_COUNT}, got {count}")
    if after.tzinfo is None:
        raise CronError(
            "the reference instant must be timezone-aware",
            hint="pass an ISO time with an offset, or --tz with --from",
        )

    local_after = after.astimezone(tz)
    # Start one local day early: an overlap's second occurrence can be
    # after `after` while sharing its wall date, and a skipped date
    # can shift wall dates around the reference instant.
    first_day = local_after.date() - timedelta(days=1)
    try:
        last_day = date(
            local_after.year + SEARCH_YEARS, local_after.month, local_after.day
        )
    except ValueError:  # 29 Feb + SEARCH_YEARS lands in a non-leap year
        last_day = date(local_after.year + SEARCH_YEARS, local_after.month, 28)

    fires = []
    for day in _iter_days(schedule, first_day, last_day):
        todays = [
            fire
            for fire, _wall, _kind in _day_fires(schedule, day, tz, ambiguous)
            if fire is not None and fire.instant.astimezone(timezone.utc) > after.astimezone(timezone.utc)
        ]
        todays.sort(key=lambda f: f.instant.astimezone(timezone.utc))
        for fire in todays:
            if fires and fire.instant.astimezone(timezone.utc) <= fires[-1].instant.astimezone(timezone.utc):
                continue  # same instant reached via two wall paths
            fires.append(fire)
            if len(fires) >= count:
                return fires
    return fires


def never_fires_reason(schedule):
    """A human proof that the schedule can never fire, or None.

    Only claims impossibility when it can prove it from the calendar:
    the day-of-month selection names no date that exists in any
    selected month (31 April, 30 February, ...), and the weekday field
    cannot rescue it under the OR rule.
    """
    if not schedule.dom_star and not schedule.dow_star:
        # OR rule: the weekday side matches some day in every selected
        # month, so the schedule always fires eventually.
        return None
    if schedule.dom_specials:
        return None  # L / LW / nW always name a real date
    if schedule.dom == frozenset(range(1, 32)):
        return None
    # Longest month lengths, February counted at its leap length.
    month_lengths = {m: calendar.monthrange(2000, m)[1] for m in schedule.months}
    if any(day <= length for day in schedule.dom for length in month_lengths.values()):
        return None
    dom_list = ", ".join(str(d) for d in sorted(schedule.dom))
    month_names = ", ".join(calendar.month_name[m] for m in sorted(schedule.months))
    longest = max(month_lengths.values())
    return (
        f"day-of-month {{{dom_list}}} never occurs in {month_names}: "
        f"the longest of those months has {longest} days, and the "
        f"day-of-week field cannot rescue it because "
        + (
            "it is '*' (both fields must match)"
            if schedule.dow_star
            else "day-of-month began with '*' (both fields must match)"
        )
    )


def audit(schedule, start, tz, tz_name, horizon_days=366, ambiguous="first",
          sample_limit=10, report_limit=50):
    """Audit the schedule over [start, start + horizon_days)."""
    _check_policy(ambiguous)
    if not isinstance(horizon_days, int) or isinstance(horizon_days, bool):
        raise CronError("horizon days must be an integer")
    if horizon_days < 1 or horizon_days > MAX_HORIZON_DAYS:
        raise CronError(
            f"horizon must be between 1 and {MAX_HORIZON_DAYS} days, "
            f"got {horizon_days}"
        )
    if start.tzinfo is None:
        raise CronError("the audit start must be timezone-aware")

    result = Audit(
        expression=schedule.expression,
        timezone_name=tz_name,
        start=start.astimezone(tz),
        horizon_days=horizon_days,
        ambiguous_policy=ambiguous,
        never_fires=never_fires_reason(schedule),
    )
    end = start + timedelta(days=horizon_days)
    first_day = start.astimezone(tz).date() - timedelta(days=1)
    last_day = end.astimezone(tz).date() + timedelta(days=1)

    previous = None
    seen_ambiguous_walls = set()
    for day in _iter_days(schedule, first_day, last_day):
        todays = []
        for fire, wall, kind in _day_fires(schedule, day, tz, ambiguous):
            if kind == "gap":
                # Only report gaps whose wall time is inside the window
                # as judged by the surrounding offset; approximate with
                # the naive window in local time.
                if start.astimezone(tz).replace(tzinfo=None) <= wall < \
                        end.astimezone(tz).replace(tzinfo=None):
                    result.skipped_gap_count += 1
                    if len(result.skipped_gap_times) < report_limit:
                        result.skipped_gap_times.append(wall.isoformat())
                continue
            if kind == "ambiguous" and wall not in seen_ambiguous_walls:
                seen_ambiguous_walls.add(wall)
                if start.astimezone(timezone.utc) <= fire.instant.astimezone(timezone.utc) < end.astimezone(timezone.utc):
                    result.ambiguous_count += 1
                    if len(result.ambiguous_times) < report_limit:
                        result.ambiguous_times.append(wall.isoformat())
            if fire is not None and start.astimezone(timezone.utc) <= fire.instant.astimezone(timezone.utc) < end.astimezone(timezone.utc):
                todays.append(fire)
        todays.sort(key=lambda f: f.instant.astimezone(timezone.utc))
        for fire in todays:
            if previous is not None and fire.instant.astimezone(timezone.utc) <= previous.instant.astimezone(timezone.utc):
                continue
            result.fire_count += 1
            if result.first_fire is None:
                result.first_fire = fire
            result.last_fire = fire
            if len(result.sample_fires) < sample_limit:
                result.sample_fires.append(fire)
            key = f"{fire.wall.year:04d}-{fire.wall.month:02d}"
            result.fires_per_month[key] = result.fires_per_month.get(key, 0) + 1
            if previous is not None:
                gap = (fire.instant.astimezone(timezone.utc)
                       - previous.instant.astimezone(timezone.utc))
                if result.longest_gap is None or gap > result.longest_gap:
                    result.longest_gap = gap
                    result.longest_gap_between = (previous, fire)
            previous = fire
    return result
