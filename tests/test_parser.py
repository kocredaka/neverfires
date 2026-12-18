"""Parser: accepted syntax, rejected syntax, and error quality."""

import unittest

from neverfires import CronError, parse


class AcceptedSyntax(unittest.TestCase):
    def test_star(self):
        s = parse("* * * * *")
        self.assertEqual(s.minutes, frozenset(range(60)))
        self.assertEqual(s.hours, frozenset(range(24)))
        self.assertEqual(s.dom, frozenset(range(1, 32)))
        self.assertEqual(s.months, frozenset(range(1, 13)))
        self.assertEqual(s.dow, frozenset(range(7)))
        self.assertTrue(s.dom_star and s.dow_star)

    def test_single_values(self):
        s = parse("30 4 1 2 3")
        self.assertEqual((s.minutes, s.hours, s.dom, s.months, s.dow),
                         (frozenset({30}), frozenset({4}), frozenset({1}),
                          frozenset({2}), frozenset({3})))
        self.assertFalse(s.dom_star or s.dow_star)

    def test_lists_ranges_steps(self):
        s = parse("0,15,30-45/5 */2 1,15 JAN-MAR/2 MON,WED,FRI")
        self.assertEqual(s.minutes, frozenset({0, 15, 30, 35, 40, 45}))
        self.assertEqual(s.hours, frozenset(range(0, 24, 2)))
        self.assertEqual(s.dom, frozenset({1, 15}))
        self.assertEqual(s.months, frozenset({1, 3}))
        self.assertEqual(s.dow, frozenset({1, 3, 5}))

    def test_step_from_value_means_to_max(self):
        # Vixie: "2/15" in minutes is 2,17,32,47 -- not just {2}.
        self.assertEqual(parse("2/15 * * * *").minutes,
                         frozenset({2, 17, 32, 47}))

    def test_names_case_insensitive_and_full(self):
        s = parse("0 0 * january monday")
        self.assertEqual(s.months, frozenset({1}))
        self.assertEqual(s.dow, frozenset({1}))

    def test_sunday_is_both_0_and_7(self):
        self.assertEqual(parse("0 0 * * 0").dow, frozenset({0}))
        self.assertEqual(parse("0 0 * * 7").dow, frozenset({0}))
        self.assertEqual(parse("0 0 * * SUN").dow, frozenset({0}))
        # 5-7 spans Fri, Sat, Sun.
        self.assertEqual(parse("0 0 * * 5-7").dow, frozenset({5, 6, 0}))

    def test_question_mark_is_star_in_day_fields(self):
        s = parse("0 0 ? * MON")
        self.assertEqual(s.dom, frozenset(range(1, 32)))
        self.assertTrue(s.dom_star)

    def test_star_step_still_counts_as_star(self):
        # The OR-rule flag comes from the field text, not the values.
        s = parse("0 0 */2 * FRI")
        self.assertTrue(s.dom_star)
        self.assertEqual(s.dom, frozenset(range(1, 32, 2)))

    def test_day_extensions(self):
        self.assertEqual(parse("0 0 L * *").dom_specials, (("L",),))
        self.assertEqual(parse("0 0 L-3 * *").dom_specials, (("L-", 3),))
        self.assertEqual(parse("0 0 LW * *").dom_specials, (("LW",),))
        self.assertEqual(parse("0 0 15W * *").dom_specials, (("W", 15),))
        self.assertEqual(parse("0 0 * * 5L").dow_specials, (("L", 5),))
        self.assertEqual(parse("0 0 * * FRIL").dow_specials, (("L", 5),))
        self.assertEqual(parse("0 0 * * 5#3").dow_specials, (("#", 5, 3),))
        self.assertEqual(parse("0 0 * * L").dow_specials, (("L", 6),))

    def test_extensions_can_be_listed_with_values(self):
        s = parse("0 0 1,L * *")
        self.assertEqual(s.dom, frozenset({1}))
        self.assertEqual(s.dom_specials, (("L",),))

    def test_aliases(self):
        cases = {
            "@yearly": ("0 0 1 1 *",),
            "@annually": ("0 0 1 1 *",),
            "@monthly": ("0 0 1 * *",),
            "@weekly": ("0 0 * * 0",),
            "@daily": ("0 0 * * *",),
            "@midnight": ("0 0 * * *",),
            "@hourly": ("0 * * * *",),
        }
        for alias, (expanded,) in cases.items():
            with self.subTest(alias=alias):
                a, b = parse(alias), parse(expanded)
                self.assertEqual(
                    (a.minutes, a.hours, a.dom, a.months, a.dow),
                    (b.minutes, b.hours, b.dom, b.months, b.dow))
                self.assertEqual(a.alias, alias)

    def test_extra_whitespace_and_tabs(self):
        s = parse("  0\t0   *  *   *  ")
        self.assertEqual(s.minutes, frozenset({0}))

    def test_leading_zeros(self):
        self.assertEqual(parse("05 04 * * *").minutes, frozenset({5}))


class RejectedSyntax(unittest.TestCase):
    def assertRejected(self, expression, *needles):
        with self.assertRaises(CronError) as ctx:
            parse(expression)
        text = str(ctx.exception)
        for needle in needles:
            self.assertIn(needle, text)
        return ctx.exception

    def test_empty_and_blank(self):
        self.assertRejected("", "empty")
        self.assertRejected("   \t ", "empty")

    def test_wrong_field_count(self):
        self.assertRejected("* * * *", "expected 5 fields, got 4")
        self.assertRejected("* * * * * *", "seconds")
        self.assertRejected("* * * * * * *", "seconds/year")
        self.assertRejected("0 0", "expected 5 fields, got 2")

    def test_out_of_range_every_field(self):
        self.assertRejected("60 * * * *", "minute", "outside")
        self.assertRejected("* 24 * * *", "hour", "outside")
        self.assertRejected("* * 0 * *", "day-of-month", "outside")
        self.assertRejected("* * 32 * *", "day-of-month", "outside")
        self.assertRejected("* * * 13 *", "month", "outside")
        self.assertRejected("* * * 0 *", "month", "outside")
        self.assertRejected("* * * * 8", "day-of-week", "outside")

    def test_reversed_ranges_do_not_wrap(self):
        self.assertRejected("50-10 * * * *", "reversed")
        self.assertRejected("0 0 * * FRI-MON", "reversed")
        self.assertRejected("0 0 * DEC-JAN *", "reversed")

    def test_bad_steps(self):
        self.assertRejected("*/0 * * * *", "step must be at least 1")
        self.assertRejected("*/-1 * * * *", "not a non-negative integer")
        self.assertRejected("*/x * * * *", "not a non-negative integer")
        self.assertRejected("*/999 * * * *", "larger than the whole")
        self.assertRejected("*//2 * * * *", "more than one '/'")

    def test_bad_lists(self):
        self.assertRejected(",5 * * * *", "empty item")
        self.assertRejected("5, * * * *", "empty item")
        self.assertRejected("5,,6 * * * *", "empty item")

    def test_unknown_names(self):
        self.assertRejected("0 0 * FOO *", "unknown month name")
        self.assertRejected("0 0 * * FUNDAY", "unknown day-of-week name")
        self.assertRejected("0 0 * JANUARYY *", "unknown month name")

    def test_names_in_numeric_fields(self):
        self.assertRejected("JAN * * * *", "cannot parse")
        self.assertRejected("* MON * * *", "cannot parse")

    def test_signed_and_decimal_values(self):
        self.assertRejected("-5 * * * *", "signed")
        self.assertRejected("+5 * * * *", "signed")
        self.assertRejected("1.5 * * * *", "cannot parse")
        self.assertRejected("0x10 * * * *", "cannot parse")

    def test_question_mark_misuse(self):
        self.assertRejected("? * * * *", "'?' is only allowed")
        self.assertRejected("0 0 1? * *", "'?' is only allowed")

    def test_extension_misuse(self):
        self.assertRejected("L * * * *", "only allowed in the day fields")
        self.assertRejected("0 0 * * 5#0", "#0 does not exist")
        self.assertRejected("0 0 * * 5#6", "#6 does not exist")
        self.assertRejected("0 0 0W * *", "not a day of any month")
        self.assertRejected("0 0 32W * *", "not a day of any month")
        self.assertRejected("0 0 L-31 * *", "before the start")
        self.assertRejected("0 0 WL * *", "malformed")

    def test_reboot_and_unknown_alias(self):
        self.assertRejected("@reboot", "not a schedule")
        self.assertRejected("@sometimes", "unknown alias")
        self.assertRejected("@daily extra", "unknown alias")

    def test_error_names_field_and_token(self):
        exc = self.assertRejected("99 * * * *")
        self.assertEqual(exc.field_name, "minute")
        self.assertEqual(exc.token, "99")

    def test_non_string_input(self):
        for bad in (None, 42, b"* * * * *", ["* * * * *"]):
            with self.subTest(bad=bad):
                with self.assertRaises(CronError):
                    parse(bad)


if __name__ == "__main__":
    unittest.main()
