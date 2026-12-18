"""Property and differential tests.

The differential oracle is intentionally dumb: it scans UTC minute by
minute and applies the field predicates directly.  It shares no code
with the engine's day-walking search, so agreement between the two is
real evidence.  Random cases use fixed seeds and are reproducible.
"""

import random
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from neverfires import day_matches, next_fires, parse

UTC = timezone.utc


def brute_force_fires(schedule, after, count, scan_days=60):
    """Minute-by-minute UTC oracle (no DST in UTC, by construction)."""
    found = []
    cursor = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    deadline = after + timedelta(days=scan_days)
    while cursor <= deadline and len(found) < count:
        if (cursor.minute in schedule.minutes
                and cursor.hour in schedule.hours
                and day_matches(schedule, cursor.date())):
            found.append(cursor)
        cursor += timedelta(minutes=1)
    return found


def random_expression(rng):
    def field(low, high):
        kind = rng.randrange(5)
        if kind == 0:
            return "*"
        if kind == 1:
            return str(rng.randint(low, high))
        if kind == 2:
            a = rng.randint(low, high)
            b = rng.randint(a, high)
            return f"{a}-{b}"
        if kind == 3:
            return f"*/{rng.randint(1, 12)}"
        return ",".join(str(rng.randint(low, high))
                        for _ in range(rng.randint(2, 3)))

    return " ".join([field(0, 59), field(0, 23), field(1, 28),
                     field(1, 12), field(0, 6)])


class DifferentialOracle(unittest.TestCase):
    def test_engine_agrees_with_brute_force(self):
        rng = random.Random(20261218)
        after = datetime(2026, 1, 1, tzinfo=UTC)
        checked = 0
        for _ in range(40):
            expression = random_expression(rng)
            schedule = parse(expression)
            expected = brute_force_fires(schedule, after, 3)
            if len(expected) < 3:
                continue  # too rare for the oracle window; skip honestly
            got = [f.instant for f in
                   next_fires(schedule, after, UTC, count=3)]
            self.assertEqual(got, expected, expression)
            checked += 1
        self.assertGreater(checked, 20)  # the test must actually bite


class Invariants(unittest.TestCase):
    EXPRESSIONS = [
        "* * * * *", "*/7 */5 * * *", "0 0 29 2 *", "0 0 13 * FRI",
        "30 2 * * *", "30 1 * * *", "0 0 L * *", "0 0 * * 5#3",
        "15,45 9-17 * * MON-FRI", "0 0 31 1,3,5,7,8,10,12 *",
    ]
    ZONES = [UTC, ZoneInfo("America/New_York"), ZoneInfo("Europe/London"),
             ZoneInfo("Australia/Lord_Howe"), ZoneInfo("Asia/Jakarta")]

    def test_fires_are_strictly_increasing_and_after_reference(self):
        after = datetime(2026, 1, 1, tzinfo=UTC)
        for expression in self.EXPRESSIONS:
            for tz in self.ZONES:
                with self.subTest(expression=expression, tz=str(tz)):
                    fires = next_fires(parse(expression), after, tz, count=12,
                                       ambiguous="both")
                    instants = [f.instant.astimezone(UTC) for f in fires]
                    self.assertTrue(all(i > after for i in instants))
                    self.assertEqual(instants, sorted(set(instants)))

    def test_every_fire_matches_its_wall_fields(self):
        after = datetime(2026, 1, 1, tzinfo=UTC)
        for expression in self.EXPRESSIONS:
            schedule = parse(expression)
            for tz in self.ZONES:
                for fire in next_fires(schedule, after, tz, count=10,
                                       ambiguous="both"):
                    self.assertIn(fire.wall.minute, schedule.minutes)
                    self.assertIn(fire.wall.hour, schedule.hours)
                    self.assertTrue(day_matches(schedule, fire.wall.date()))

    def test_next_after_a_fire_skips_that_fire(self):
        schedule = parse("0 12 * * *")
        first = next_fires(schedule, datetime(2026, 1, 1, tzinfo=UTC),
                           UTC, count=1)[0]
        following = next_fires(schedule, first.instant, UTC, count=1)[0]
        self.assertEqual(following.wall.date().isoformat(), "2026-01-02")


if __name__ == "__main__":
    unittest.main()
