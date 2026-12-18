"""Parsing and validation of five-field cron expressions.

The parser is deliberately strict: anything it does not understand is a
:class:`CronError` naming the field, the offending token and what was
expected.  It never guesses, never evaluates input as code, and caps the
size of every input so hostile expressions cannot make it allocate or
loop without bound.

Supported syntax (Vixie/cronie compatible, plus the common Quartz
extensions ``L``, ``W`` and ``#`` in the day fields):

    minute hour day-of-month month day-of-week
    0-59   0-23 1-31         1-12  0-7 (0 and 7 are Sunday)

    *            every value
    */n          every n-th value
    a            a single value
    a-b          an inclusive range
    a-b/n        every n-th value in a range
    a/n          every n-th value from a to the field maximum
    x,y,z        a list of any of the above
    JAN..DEC     month names (full names also accepted)
    SUN..SAT     weekday names (full names also accepted)
    ?            "no specific value" in day-of-month / day-of-week (= *)
    L            last day of the month (day-of-month)
    L-n          n days before the last day of the month
    LW           last weekday (Mon-Fri) of the month
    nW           weekday nearest to day n of the month
    xL           last weekday x of the month (day-of-week)
    x#n          n-th weekday x of the month, n in 1..5 (day-of-week)

Aliases: @yearly @annually @monthly @weekly @daily @midnight @hourly.
``@reboot`` is rejected: it is not a schedule and cannot be audited.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = ["CronError", "Schedule", "parse", "ALIASES", "MAX_EXPRESSION_LENGTH"]

MAX_EXPRESSION_LENGTH = 4096
MAX_LIST_ITEMS = 256
MAX_NUMBER_DIGITS = 10

ALIASES = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

MONTH_NAMES = {
    "JAN": 1, "JANUARY": 1,
    "FEB": 2, "FEBRUARY": 2,
    "MAR": 3, "MARCH": 3,
    "APR": 4, "APRIL": 4,
    "MAY": 5,
    "JUN": 6, "JUNE": 6,
    "JUL": 7, "JULY": 7,
    "AUG": 8, "AUGUST": 8,
    "SEP": 9, "SEPTEMBER": 9,
    "OCT": 10, "OCTOBER": 10,
    "NOV": 11, "NOVEMBER": 11,
    "DEC": 12, "DECEMBER": 12,
}

WEEKDAY_NAMES = {
    "SUN": 0, "SUNDAY": 0,
    "MON": 1, "MONDAY": 1,
    "TUE": 2, "TUESDAY": 2,
    "WED": 3, "WEDNESDAY": 3,
    "THU": 4, "THURSDAY": 4,
    "FRI": 5, "FRIDAY": 5,
    "SAT": 6, "SATURDAY": 6,
}

# name, minimum, maximum, names-or-None
_FIELD_SPECS = (
    ("minute", 0, 59, None),
    ("hour", 0, 23, None),
    ("day-of-month", 1, 31, None),
    ("month", 1, 12, MONTH_NAMES),
    ("day-of-week", 0, 7, WEEKDAY_NAMES),
)


class CronError(ValueError):
    """A cron expression (or related input) that cannot be accepted.

    Carries the field name and token so callers can point at the exact
    problem instead of printing a bare "invalid expression".
    """

    def __init__(self, message, *, field_name=None, token=None, hint=None):
        super().__init__(message)
        self.message = message
        self.field_name = field_name
        self.token = token
        self.hint = hint

    def __str__(self):
        parts = []
        if self.field_name:
            parts.append(f"{self.field_name} field")
        if self.token is not None:
            parts.append(f"token {self.token!r}")
        head = ", ".join(parts)
        text = f"{head}: {self.message}" if head else self.message
        if self.hint:
            text += f" ({self.hint})"
        return text

    def to_dict(self):
        return {
            "error": self.message,
            "field": self.field_name,
            "token": self.token,
            "hint": self.hint,
        }


@dataclass(frozen=True)
class Schedule:
    """A parsed cron expression.

    ``dom_specials`` holds tuples such as ``("L",)``, ``("L-", 3)``,
    ``("LW",)`` or ``("W", 15)``; ``dow_specials`` holds ``("L", 5)``
    (last Friday) or ``("#", 5, 3)`` (third Friday).  ``dom_star`` /
    ``dow_star`` record whether the field *text* began with ``*`` or
    ``?``; that flag, not the value set, drives the classic cron
    day-of-month/day-of-week OR rule (see engine.day_matches).
    """

    expression: str
    minutes: frozenset
    hours: frozenset
    dom: frozenset
    months: frozenset
    dow: frozenset
    dom_specials: tuple = ()
    dow_specials: tuple = ()
    dom_star: bool = True
    dow_star: bool = True
    alias: str = field(default=None)

    def to_dict(self):
        return {
            "expression": self.expression,
            "alias": self.alias,
            "minutes": sorted(self.minutes),
            "hours": sorted(self.hours),
            "day_of_month": sorted(self.dom),
            "day_of_month_specials": [list(s) for s in self.dom_specials],
            "months": sorted(self.months),
            "day_of_week": sorted(self.dow),
            "day_of_week_specials": [list(s) for s in self.dow_specials],
            "day_of_month_star": self.dom_star,
            "day_of_week_star": self.dow_star,
        }


def parse(expression):
    """Parse *expression* into a :class:`Schedule` or raise CronError."""
    if not isinstance(expression, str):
        raise CronError(
            f"expression must be a string, got {type(expression).__name__}"
        )
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CronError(
            f"expression is {len(expression)} characters; "
            f"the limit is {MAX_EXPRESSION_LENGTH}",
            hint="a real schedule fits in a few dozen characters",
        )
    if "\x00" in expression:
        raise CronError("expression contains a NUL byte")
    text = expression.strip()
    if not text:
        raise CronError(
            "expression is empty",
            hint="expected 5 fields: minute hour day-of-month month day-of-week",
        )

    alias = None
    if text.startswith("@"):
        key = text.lower()
        if key == "@reboot":
            raise CronError(
                "@reboot is not a schedule: it fires at daemon startup, "
                "so there is no next fire time to compute",
                token=text,
            )
        if key not in ALIASES:
            raise CronError(
                f"unknown alias {text!r}",
                token=text,
                hint="known aliases: " + " ".join(sorted(ALIASES)),
            )
        alias = key
        text = ALIASES[key]

    fields = text.split()
    if len(fields) != 5:
        hint = "expected: minute hour day-of-month month day-of-week"
        if len(fields) == 6:
            hint += (
                "; 6-field expressions with a leading seconds field "
                "(Quartz style) are not supported"
            )
        elif len(fields) == 7:
            hint += "; 7-field expressions with seconds/year are not supported"
        raise CronError(
            f"expected 5 fields, got {len(fields)}", token=text, hint=hint
        )

    parsed = []
    specials = {2: (), 4: ()}
    for index, (name, low, high, names) in enumerate(_FIELD_SPECS):
        values, field_specials = _parse_field(
            fields[index], name, low, high, names, index
        )
        parsed.append(values)
        if index in specials:
            specials[index] = field_specials

    minutes, hours, dom, months, dow = parsed
    # Normalise Sunday: 7 is an alias for 0 everywhere downstream.
    dow = frozenset(0 if value == 7 else value for value in dow)
    dow_specials = tuple(
        (kind, 0 if weekday == 7 else weekday, *rest)
        for kind, weekday, *rest in specials[4]
    )

    return Schedule(
        expression=expression.strip(),
        minutes=minutes,
        hours=hours,
        dom=dom,
        months=months,
        dow=dow,
        dom_specials=specials[2],
        dow_specials=dow_specials,
        dom_star=fields[2][0] in "*?",
        dow_star=fields[4][0] in "*?",
        alias=alias,
    )


def _parse_field(text, name, low, high, names, index):
    items = text.split(",")
    if len(items) > MAX_LIST_ITEMS:
        raise CronError(
            f"list has {len(items)} items; the limit is {MAX_LIST_ITEMS}",
            field_name=name,
            token=text[:64] + "...",
        )
    values = set()
    specials = []
    for item in items:
        if item == "":
            raise CronError(
                "empty item in list (leading, trailing or doubled comma)",
                field_name=name,
                token=text,
            )
        item_values, item_specials = _parse_item(
            item, name, low, high, names, index
        )
        values |= item_values
        specials.extend(item_specials)
    if not values and not specials:
        raise CronError("field selects no values", field_name=name, token=text)
    return frozenset(values), tuple(specials)


def _parse_item(item, name, low, high, names, index):
    upper = item.upper()

    # Day-field extensions first: they are not plain values/ranges.
    if index == 2:  # day-of-month
        special = _dom_special(upper, item, name)
        if special is not None:
            return set(), [special]
    if index == 4:  # day-of-week
        special = _dow_special(upper, item, name, names)
        if special is not None:
            return set(), [special]
    if "?" in item:
        if item == "?" and index in (2, 4):
            return set(range(low, high + 1)), []
        raise CronError(
            "'?' is only allowed alone in day-of-month / day-of-week",
            field_name=name,
            token=item,
        )
    # Names may contain those letters (WED, JUL); only flag items that
    # are not plain names / name ranges.
    name_parts = upper.split("/")[0].split("-")
    is_name_item = bool(names) and all(part in names for part in name_parts)
    if any(ch in upper for ch in "LW#") and not is_name_item:
        raise CronError(
            "L, W and # extensions are only allowed in the day fields "
            "in the forms L, L-n, LW, nW, xL, x#n",
            field_name=name,
            token=item,
        )

    base, slash, step_text = item.partition("/")
    if slash:
        if "/" in step_text:
            raise CronError(
                "more than one '/' in item", field_name=name, token=item
            )
        step = _parse_number(step_text, name, item, "step")
        if step == 0:
            raise CronError(
                "step must be at least 1 (*/0 would never advance)",
                field_name=name,
                token=item,
            )
        if step > (high - low + 1) * 2:
            raise CronError(
                f"step {step} is larger than the whole {name} range",
                field_name=name,
                token=item,
                hint=f"use a step between 1 and {high - low + 1}",
            )
    else:
        step = 1

    if base == "*":
        start, end = low, high
    elif base[:1] in ("+", "-"):
        raise CronError(
            f"signed value {base!r} is not allowed in cron fields",
            field_name=name,
            token=item,
        )
    elif "-" in base:
        start_text, _, end_text = base.partition("-")
        if not start_text or not end_text or "-" in end_text:
            raise CronError("malformed range", field_name=name, token=item)
        start = _parse_value(start_text, name, item, low, high, names)
        end = _parse_value(end_text, name, item, low, high, names)
        if start > end:
            raise CronError(
                f"range {start_text}-{end_text} is reversed "
                f"({start} > {end}); cron ranges do not wrap",
                field_name=name,
                token=item,
                hint="write two list items, e.g. FRI-SUN as 5-7 or 5,6,0",
            )
    else:
        start = _parse_value(base, name, item, low, high, names)
        # "a/n" means a..max step n in Vixie cron; plain "a" is just a.
        end = high if slash else start

    return set(range(start, end + 1, step)), []


def _dom_special(upper, item, name):
    if upper == "L":
        return ("L",)
    if upper == "LW":
        return ("LW",)
    match = re.fullmatch(r"L-(\d+)", upper)
    if match:
        offset = _parse_number(match.group(1), name, item, "L offset")
        if offset > 30:
            raise CronError(
                f"L-{offset} is before the start of every month",
                field_name=name,
                token=item,
                hint="offset must be between 0 and 30",
            )
        return ("L-", offset)
    match = re.fullmatch(r"(\d+)W", upper)
    if match:
        day = _parse_number(match.group(1), name, item, "W day")
        if not 1 <= day <= 31:
            raise CronError(
                f"{day}W is not a day of any month",
                field_name=name,
                token=item,
                hint="day must be between 1 and 31",
            )
        return ("W", day)
    if "L" in upper or "W" in upper:
        raise CronError(
            "malformed day-of-month extension",
            field_name=name,
            token=item,
            hint="use L, L-n, LW or nW",
        )
    return None


def _dow_special(upper, item, name, names):
    if upper == "L":
        # Quartz: a bare L in day-of-week means Saturday.  (Not 7:
        # in value position 7 is Sunday in Vixie numbering.)
        return ("L", 6)
    match = re.fullmatch(r"([A-Z]+|\d+)L", upper)
    if match:
        weekday = _parse_value(match.group(1), name, item, 0, 7, names)
        return ("L", weekday)
    match = re.fullmatch(r"([A-Z]+|\d+)#(\d+)", upper)
    if match:
        weekday = _parse_value(match.group(1), name, item, 0, 7, names)
        nth = _parse_number(match.group(2), name, item, "# ordinal")
        if not 1 <= nth <= 5:
            raise CronError(
                f"#{nth} does not exist; a month has at most 5 of a weekday",
                field_name=name,
                token=item,
                hint="ordinal must be between 1 and 5",
            )
        return ("#", weekday, nth)
    if "L" in upper or "#" in upper:
        raise CronError(
            "malformed day-of-week extension",
            field_name=name,
            token=item,
            hint="use xL (last weekday x) or x#n (n-th weekday x)",
        )
    return None


def _parse_value(text, name, item, low, high, names):
    upper = text.upper()
    if names and upper in names:
        return names[upper]
    if text.isascii() and text.isdigit():
        value = _parse_number(text, name, item, name)
        if not low <= value <= high:
            raise CronError(
                f"{value} is outside the {name} range {low}-{high}",
                field_name=name,
                token=item,
            )
        return value
    if text.startswith(("+", "-")) and text[1:].isascii() and text[1:].isdigit():
        raise CronError(
            f"signed value {text!r} is not allowed in cron fields",
            field_name=name,
            token=item,
        )
    if names and upper.isalpha():
        known = ", ".join(sorted({k for k in names if len(k) == 3}))
        raise CronError(
            f"unknown {name} name {text!r}",
            field_name=name,
            token=item,
            hint=f"known names: {known}",
        )
    raise CronError(
        f"cannot parse {text!r} as a {name} value",
        field_name=name,
        token=item,
    )


def _parse_number(text, name, item, what):
    if not (text.isascii() and text.isdigit()):
        raise CronError(
            f"{what} {text!r} is not a non-negative integer",
            field_name=name,
            token=item,
        )
    if len(text) > MAX_NUMBER_DIGITS:
        raise CronError(
            f"{what} has {len(text)} digits; that is not a real schedule",
            field_name=name,
            token=item[:64] + "...",
        )
    return int(text)
