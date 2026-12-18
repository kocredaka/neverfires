"""Engine: next fires, the DOM/DOW OR rule, leap years, extensions."""

import unittest
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from neverfires import CronError, day_matches, never_fires_reason, next_fires, parse

UTC = timezone.utc


def fires(expression, after, count=3, tz=UTC, ambiguous="first"):
    return next_fires(parse(expression), after, tz, count=count,
                      ambiguous=ambiguous)


def walls(result):
    return [f.wall.isoformat() for f in result]


class NextFires(unittest.TestCase):
    def test_strictly_after(self):
        # A fire exactly at the reference instant is not "next".
        result = fires("0 12 * * *", datetime(2026, 1, 1, 12, 0, tzinfo=UTC))
        self.assertEqual(walls(result)[0], "2026-01-02T12:00:00")

    def test_every_minute(self):
        result = fires("* * * * *", datetime(2026, 1, 1, 0, 0, 30, tzinfo=UTC))
        self.assertEqual(walls(result), ["2026-01-01T00:01:00",
                                         "2026-01-01T00:02:00",
                                         "2026-01-01T00:03:00"])

    def test_month_and_year_rollover(self):
        result = fires("0 0 1 1 *", datetime(2026, 6, 15, tzinfo=UTC), count=2)
        self.assertEqual(walls(result),
                         ["2027-01-01T00:00:00", "2028-01-01T00:00:00"])

    def test_leap_day(self):
        result = fires("0 0 29 2 *", datetime(2025, 1, 1, tzinfo=UTC), count=3)
        self.assertEqual(walls(result), ["2028-02-29T00:00:00",
                                         "2032-02-29T00:00:00",
                                         "2036-02-29T00:00:00"])

    def test_leap_day_skips_century_non_leap(self):
        # 2100 is not a leap year: 2096 -> 2104 is an 8-year silence.
        result = fires("0 0 29 2 *", datetime(2096, 3, 1, tzinfo=UTC), count=1)
        self.assertEqual(walls(result), ["2104-02-29T00:00:00"])

    def test_weekday_names(self):
        # 2026-01-01 is a Thursday; next Monday is 2026-01-05.
        result = fires("0 9 * * MON", datetime(2026, 1, 1, tzinfo=UTC), count=2)
        self.assertEqual(walls(result), ["2026-01-05T09:00:00",
                                         "2026-01-12T09:00:00"])

    def test_count_bounds(self):
        schedule = parse("* * * * *")
        after = datetime(2026, 1, 1, tzinfo=UTC)
        for bad in (0, -1, 10_001, 1.5, "3", True):
            with self.subTest(bad=bad):
                with self.assertRaises(CronError):
                    next_fires(schedule, after, UTC, count=bad)

    def test_naive_reference_rejected(self):
        with self.assertRaises(CronError):
            next_fires(parse("* * * * *"), datetime(2026, 1, 1), UTC)

    def test_bad_ambiguous_policy(self):
        with self.assertRaises(CronError):
            fires("* * * * *", datetime(2026, 1, 1, tzinfo=UTC),
                  ambiguous="whenever")


class DomDowRule(unittest.TestCase):
    """The classic cron trap, pinned in both directions."""

    def test_both_restricted_means_or(self):
        # 0 0 13 * FRI is every Friday AND every 13th, not Friday 13th.
        schedule = parse("0 0 13 * FRI")
        self.assertTrue(day_matches(schedule, date(2026, 2, 13)))   # Fri 13th
        self.assertTrue(day_matches(schedule, date(2026, 2, 20)))   # plain Fri
        self.assertTrue(day_matches(schedule, date(2026, 3, 13)))   # 13th, Fri
        self.assertTrue(day_matches(schedule, date(2026, 4, 13)))   # 13th, Mon
        self.assertFalse(day_matches(schedule, date(2026, 4, 14)))  # neither

    def test_star_step_dom_means_and(self):
        # */2 began with '*', so both fields must match: odd Fridays.
        schedule = parse("0 0 */2 * FRI")
        self.assertTrue(day_matches(schedule, date(2026, 2, 13)))   # Fri, odd
        self.assertFalse(day_matches(schedule, date(2026, 2, 20)))  # Fri, even
        self.assertFalse(day_matches(schedule, date(2026, 2, 15)))  # odd, Sun

    def test_question_mark_means_and(self):
        schedule = parse("0 0 ? * FRI")
        self.assertTrue(day_matches(schedule, date(2026, 2, 20)))
        self.assertFalse(day_matches(schedule, date(2026, 2, 21)))

    def test_dom_only_and_dow_only(self):
        self.assertTrue(day_matches(parse("0 0 15 * *"), date(2026, 5, 15)))
        self.assertFalse(day_matches(parse("0 0 15 * *"), date(2026, 5, 16)))
        self.assertTrue(day_matches(parse("0 0 * * SAT"), date(2026, 5, 16)))
        self.assertFalse(day_matches(parse("0 0 * * SAT"), date(2026, 5, 17)))

    def test_month_restricts_both_sides_of_or(self):
        schedule = parse("0 0 13 2 FRI")
        self.assertFalse(day_matches(schedule, date(2026, 3, 13)))  # March
        self.assertTrue(day_matches(schedule, date(2026, 2, 20)))


class DayExtensions(unittest.TestCase):
    def test_last_day_of_month(self):
        result = fires("0 0 L * *", datetime(2026, 1, 15, tzinfo=UTC), count=3)
        self.assertEqual(walls(result), ["2026-01-31T00:00:00",
                                         "2026-02-28T00:00:00",
                                         "2026-03-31T00:00:00"])

    def test_last_day_leap_february(self):
        result = fires("0 0 L 2 *", datetime(2027, 1, 1, tzinfo=UTC), count=2)
        self.assertEqual(walls(result), ["2027-02-28T00:00:00",
                                         "2028-02-29T00:00:00"])

    def test_l_minus_offset(self):
        result = fires("0 0 L-1 * *", datetime(2026, 2, 1, tzinfo=UTC), count=1)
        self.assertEqual(walls(result), ["2026-02-27T00:00:00"])

    def test_last_weekday(self):
        # 31 May 2026 is a Sunday, so LW is Friday 29 May.
        result = fires("0 0 LW * *", datetime(2026, 5, 1, tzinfo=UTC), count=1)
        self.assertEqual(walls(result), ["2026-05-29T00:00:00"])

    def test_nearest_weekday(self):
        # 15 Aug 2026 is a Saturday -> Friday 14th.
        result = fires("0 0 15W * *", datetime(2026, 8, 1, tzinfo=UTC), count=1)
        self.assertEqual(walls(result), ["2026-08-14T00:00:00"])
        # 1 Nov 2026 is a Sunday -> Monday 2nd (never crosses month).
        result = fires("0 0 1W * *", datetime(2026, 10, 15, tzinfo=UTC), count=1)
        self.assertEqual(walls(result), ["2026-11-02T00:00:00"])
        # 31 May 2026 is a Sunday -> Friday 29th, not Monday 1 June.
        result = fires("0 0 31W * *", datetime(2026, 5, 1, tzinfo=UTC), count=1)
        self.assertEqual(walls(result), ["2026-05-29T00:00:00"])

    def test_last_weekday_of_month_xl(self):
        # Last Friday of Feb 2026 is 27 Feb.
        result = fires("0 0 * * 5L", datetime(2026, 2, 1, tzinfo=UTC), count=1)
        self.assertEqual(walls(result), ["2026-02-27T00:00:00"])

    def test_nth_weekday(self):
        # Third Friday of Feb 2026 is 20 Feb.
        result = fires("0 0 * * 5#3", datetime(2026, 2, 1, tzinfo=UTC), count=1)
        self.assertEqual(walls(result), ["2026-02-20T00:00:00"])

    def test_fifth_weekday_may_not_exist(self):
        # Feb 2026 has only four Mondays; the next 5th Monday is
        # 30 March 2026.
        result = fires("0 0 * * 1#5", datetime(2026, 2, 1, tzinfo=UTC), count=1)
        self.assertEqual(walls(result), ["2026-03-30T00:00:00"])


class NeverFires(unittest.TestCase):
    def test_impossible_dates_proved(self):
        for expression in ("0 0 31 4 *", "0 0 30 2 *", "0 0 31 2,4,6,9,11 *",
                           "0 0 31 4,6,9,11 *"):
            with self.subTest(expression=expression):
                reason = never_fires_reason(parse(expression))
                self.assertIsNotNone(reason)
                result = fires(expression, datetime(2026, 1, 1, tzinfo=UTC))
                self.assertEqual(result, [])

    def test_possible_dates_not_accused(self):
        for expression in ("0 0 29 2 *", "0 0 31 1,4 *", "0 0 L 2 *",
                           "* * * * *", "0 0 31 4 FRI"):
            with self.subTest(expression=expression):
                # 31 Apr OR Friday fires on April Fridays: not never.
                self.assertIsNone(never_fires_reason(parse(expression)))

    def test_or_rule_rescues_impossible_dom(self):
        result = fires("0 0 31 4 FRI", datetime(2026, 4, 1, tzinfo=UTC), count=1)
        self.assertEqual(walls(result), ["2026-04-03T00:00:00"])  # a Friday


class TimeZones(unittest.TestCase):
    def test_fixed_offset_zone(self):
        jakarta = ZoneInfo("Asia/Jakarta")  # UTC+7, no DST
        result = fires("0 9 * * *", datetime(2026, 1, 1, tzinfo=UTC),
                       count=1, tz=jakarta)
        self.assertEqual(result[0].instant.isoformat(),
                         "2026-01-01T09:00:00+07:00")

    def test_reference_in_another_zone(self):
        new_york = ZoneInfo("America/New_York")
        result = fires("0 0 * * *",
                       datetime(2026, 1, 1, 11, 0, tzinfo=ZoneInfo("Asia/Jakarta")),
                       count=1, tz=new_york)
        self.assertEqual(result[0].wall.isoformat(), "2026-01-01T00:00:00")


if __name__ == "__main__":
    unittest.main()
