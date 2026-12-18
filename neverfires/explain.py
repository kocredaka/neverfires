"""Plain-English explanation of a parsed schedule.

The explanation states the day-of-month/day-of-week interaction
explicitly, because that OR rule is the single most surprising part of
cron: ``0 0 13 * FRI`` is not "Friday the 13th".
"""

from __future__ import annotations

import calendar

__all__ = ["explain"]

_WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday",
             "Friday", "Saturday"]


def _join(items):
    items = list(items)
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def _ordinal(n):
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _time_phrase(schedule):
    hours = sorted(schedule.hours)
    minutes = sorted(schedule.minutes)
    if len(hours) == 24 and len(minutes) == 60:
        return "every minute"
    if len(minutes) == 60:
        return "every minute of " + _join(f"{h:02d}:00" for h in hours) \
            if len(hours) <= 4 else f"every minute of {len(hours)} hours a day"
    if len(hours) * len(minutes) <= 6:
        times = [f"{h:02d}:{m:02d}" for h in hours for m in minutes]
        return "at " + _join(times)
    if len(minutes) == 1:
        return f"at minute {minutes[0]} of {len(hours)} hours a day"
    if len(hours) == 1:
        return (f"at {len(minutes)} minutes past {hours[0]:02d}:00 "
                f"({', '.join(f'{m:02d}' for m in minutes)})")
    return (f"{len(hours) * len(minutes)} times a day "
            f"({len(hours)} hours x {len(minutes)} minutes)")


def _dom_phrase(schedule):
    parts = []
    if schedule.dom and schedule.dom != frozenset(range(1, 32)):
        parts.append("on day " + _join(str(d) for d in sorted(schedule.dom))
                     + " of the month")
    for special in schedule.dom_specials:
        if special[0] == "L":
            parts.append("on the last day of the month")
        elif special[0] == "L-":
            parts.append(f"{special[1]} day(s) before the last day of the month")
        elif special[0] == "LW":
            parts.append("on the last weekday of the month")
        elif special[0] == "W":
            parts.append(
                f"on the weekday nearest day {special[1]} of the month")
    return _join(parts) if parts else None


def _dow_phrase(schedule):
    parts = []
    if schedule.dow and schedule.dow != frozenset(range(7)):
        parts.append("on " + _join(_WEEKDAYS[d] + "s"
                                   for d in sorted(schedule.dow)))
    for special in schedule.dow_specials:
        if special[0] == "L":
            parts.append(f"on the last {_WEEKDAYS[special[1]]} of the month")
        elif special[0] == "#":
            parts.append(f"on the {_ordinal(special[2])} "
                         f"{_WEEKDAYS[special[1]]} of the month")
    return _join(parts) if parts else None


def explain(schedule):
    """One or two sentences describing when the schedule fires."""
    sentences = []
    if schedule.alias:
        sentences.append(f"{schedule.alias} is a cron alias.")
    time_phrase = _time_phrase(schedule)
    dom = _dom_phrase(schedule)
    dow = _dow_phrase(schedule)

    if dom and dow:
        if schedule.dom_star or schedule.dow_star:
            day_phrase = f"{dom}, but only when that day is also {dow[3:]}" \
                if dow.startswith("on ") else f"{dom} and {dow}"
            sentences.append(f"Fires {time_phrase} {day_phrase}.")
        else:
            sentences.append(
                f"Fires {time_phrase} {dom}, and also {dow}. "
                "Both day fields are restricted, so cron's OR rule "
                "applies: a day matching either field fires. This is "
                "not the intersection of the two.")
    elif dom:
        sentences.append(f"Fires {time_phrase} {dom}.")
    elif dow:
        sentences.append(f"Fires {time_phrase} {dow}.")
    else:
        sentences.append(f"Fires {time_phrase}, every day.")

    if schedule.months != frozenset(range(1, 13)):
        months = _join(calendar.month_name[m] for m in sorted(schedule.months))
        sentences.append(f"Only in {months}.")
    return " ".join(sentences)
