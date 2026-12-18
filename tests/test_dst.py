"""Daylight saving: gaps, overlaps, half-hour shifts, skipped dates.

Every expected instant below was derived from the IANA tz database
rules for the named zone and year, not from the implementation.
"""

import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from neverfires import audit, next_fires, parse
from neverfires.engine import classify_wall_time

NY = ZoneInfo("America/New_York")
LONDON = ZoneInfo("Europe/London")
LORD_HOWE = ZoneInfo("Australia/Lord_Howe")  # 30-minute DST shift
APIA = ZoneInfo("Pacific/Apia")              # skipped 30 Dec 2011
UTC = timezone.utc


def fires(expression, after, tz, count=3, ambiguous="first"):
    return next_fires(parse(expression), after, tz, count=count,
                      ambiguous=ambiguous)


class ClassifyWallTime(unittest.TestCase):
    def test_normal_time_has_one_instant(self):
        instants = classify_wall_time(datetime(2026, 6, 1, 12, 0), NY)
        self.assertEqual(len(instants), 1)

    def test_gap_time_has_no_instant(self):
        # 8 Mar 2026, 02:00 EST -> 03:00 EDT in New York.
        self.assertEqual(
            classify_wall_time(datetime(2026, 3, 8, 2, 30), NY), [])

    def test_overlap_time_has_two_instants(self):
        # 1 Nov 2026, 02:00 EDT -> 01:00 EST: 01:30 happens twice.
        instants = classify_wall_time(datetime(2026, 11, 1, 1, 30), NY)
        self.assertEqual([i.astimezone(UTC).isoformat() for i in instants],
                         ["2026-11-01T05:30:00+00:00",
                          "2026-11-01T06:30:00+00:00"])


class SpringForward(unittest.TestCase):
    def test_gap_day_is_skipped_not_shifted(self):
        result = fires("30 2 * * *", datetime(2026, 3, 7, tzinfo=UTC), NY)
        self.assertEqual([f.wall.date().isoformat() for f in result],
                         ["2026-03-07", "2026-03-09", "2026-03-10"])

    def test_audit_reports_the_skipped_wall_time(self):
        result = audit(parse("30 2 * * *"),
                       datetime(2026, 3, 7, 5, 0, tzinfo=UTC),
                       NY, "America/New_York", horizon_days=3)
        self.assertEqual(result.skipped_gap_count, 1)
        self.assertEqual(result.skipped_gap_times, ["2026-03-08T02:30:00"])
        self.assertEqual(result.fire_count, 2)

    def test_london_gap(self):
        # 29 Mar 2026, 01:00 GMT -> 02:00 BST.
        result = fires("30 1 * * *", datetime(2026, 3, 28, tzinfo=UTC),
                       LONDON, count=2)
        self.assertEqual([f.wall.date().isoformat() for f in result],
                         ["2026-03-28", "2026-03-30"])

    def test_half_hour_gap_lord_howe(self):
        # Lord Howe shifts only 30 minutes: 4 Oct 2026 02:00 -> 02:30.
        result = fires("15 2 * * *", datetime(2026, 10, 2, tzinfo=UTC),
                       LORD_HOWE, count=3)
        self.assertNotIn("2026-10-04",
                         [f.wall.date().isoformat() for f in result])


class FallBack(unittest.TestCase):
    AFTER = datetime(2026, 10, 31, tzinfo=UTC)

    def test_first_policy_fires_once_at_edt(self):
        result = fires("30 1 * * *", self.AFTER, NY, ambiguous="first")
        nov1 = [f for f in result if f.wall.date().isoformat() == "2026-11-01"]
        self.assertEqual(len(nov1), 1)
        self.assertEqual(nov1[0].instant.utcoffset().total_seconds(), -4 * 3600)
        self.assertTrue(nov1[0].ambiguous)

    def test_second_policy_fires_once_at_est(self):
        result = fires("30 1 * * *", self.AFTER, NY, ambiguous="second")
        nov1 = [f for f in result if f.wall.date().isoformat() == "2026-11-01"]
        self.assertEqual(len(nov1), 1)
        self.assertEqual(nov1[0].instant.utcoffset().total_seconds(), -5 * 3600)

    def test_both_policy_fires_twice_one_hour_apart(self):
        result = fires("30 1 * * *", self.AFTER, NY, count=4, ambiguous="both")
        nov1 = [f for f in result if f.wall.date().isoformat() == "2026-11-01"]
        self.assertEqual(len(nov1), 2)
        gap = (nov1[1].instant.astimezone(UTC)
               - nov1[0].instant.astimezone(UTC))
        self.assertEqual(gap.total_seconds(), 3600)

    def test_audit_counts_ambiguous(self):
        result = audit(parse("30 1 * * *"),
                       datetime(2026, 10, 31, 4, 0, tzinfo=UTC),
                       NY, "America/New_York", horizon_days=3,
                       ambiguous="both")
        self.assertEqual(result.ambiguous_count, 1)
        self.assertEqual(result.ambiguous_times, ["2026-11-01T01:30:00"])
        self.assertEqual(result.fire_count, 4)

    def test_longest_gap_uses_real_elapsed_time(self):
        # Daily 01:30 first-policy across fall-back: the silence from
        # 1 Nov 01:30 EDT to 2 Nov 01:30 EST is 25 hours, not 24.
        result = audit(parse("30 1 * * *"),
                       datetime(2026, 10, 31, 4, 0, tzinfo=UTC),
                       NY, "America/New_York", horizon_days=3)
        self.assertEqual(result.longest_gap.total_seconds(), 25 * 3600)


class SkippedDate(unittest.TestCase):
    def test_apia_skipped_30_december_2011(self):
        result = fires("0 12 * * *", datetime(2011, 12, 29, tzinfo=UTC),
                       APIA, count=3)
        self.assertEqual([f.wall.date().isoformat() for f in result],
                         ["2011-12-29", "2011-12-31", "2012-01-01"])


class AuditBasics(unittest.TestCase):
    def test_counts_and_months(self):
        result = audit(parse("0 0 1 * *"), datetime(2026, 1, 1, tzinfo=UTC),
                       UTC, "UTC", horizon_days=90)
        self.assertEqual(result.fire_count, 3)  # Jan, Feb, Mar 1st
        self.assertEqual(result.fires_per_month,
                         {"2026-01": 1, "2026-02": 1, "2026-03": 1})

    def test_every_minute_audit_is_streamed(self):
        result = audit(parse("* * * * *"), datetime(2026, 1, 1, tzinfo=UTC),
                       UTC, "UTC", horizon_days=2)
        self.assertEqual(result.fire_count, 2 * 24 * 60)
        self.assertEqual(len(result.sample_fires), 10)

    def test_horizon_bounds(self):
        from neverfires import CronError
        for bad in (0, -5, 3661, "30"):
            with self.subTest(bad=bad):
                with self.assertRaises(CronError):
                    audit(parse("* * * * *"), datetime(2026, 1, 1, tzinfo=UTC),
                          UTC, "UTC", horizon_days=bad)


if __name__ == "__main__":
    unittest.main()
