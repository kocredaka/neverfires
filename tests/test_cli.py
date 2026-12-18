"""CLI: exit codes, JSON shape, and no tracebacks on bad input."""

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout

from neverfires.cli import main


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class Cli(unittest.TestCase):
    def test_next_text(self):
        code, out, _ = run(["next", "0 9 * * MON", "--from",
                            "2026-01-01T00:00:00Z", "--count", "2"])
        self.assertEqual(code, 0)
        self.assertIn("2026-01-05T09:00:00+00:00", out)

    def test_next_json_shape(self):
        code, out, _ = run(["next", "30 1 * * *", "--tz", "America/New_York",
                            "--from", "2026-10-31T00:00:00", "--count", "3",
                            "--ambiguous", "both", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["timezone"], "America/New_York")
        self.assertEqual(len(payload["fires"]), 3)
        self.assertTrue(payload["fires"][1]["ambiguous"])
        self.assertEqual(payload["fires"][2]["fold"], 1)

    def test_never_fires_exit_code_3(self):
        code, out, _ = run(["next", "0 0 31 4 *", "--from",
                            "2026-01-01T00:00:00Z"])
        self.assertEqual(code, 3)
        self.assertIn("never occurs in April", out)

    def test_bad_expression_exit_code_2_no_traceback(self):
        code, out, err = run(["next", "99 * * * *"])
        self.assertEqual(code, 2)
        self.assertIn("minute field", err)
        self.assertNotIn("Traceback", err)

    def test_bad_expression_json_error(self):
        code, _, err = run(["validate", "0 0 * FOO *", "--json"])
        self.assertEqual(code, 2)
        payload = json.loads(err)
        self.assertEqual(payload["field"], "month")

    def test_unknown_timezone(self):
        code, _, err = run(["next", "* * * * *", "--tz", "Mars/Olympus"])
        self.assertEqual(code, 2)
        self.assertIn("unknown IANA time zone", err)

    def test_malformed_instant(self):
        code, _, err = run(["next", "* * * * *", "--from", "next Tuesday-ish"])
        self.assertEqual(code, 2)
        self.assertIn("cannot parse instant", err)

    def test_impossible_instant(self):
        code, _, err = run(["next", "* * * * *", "--from",
                            "2026-02-30T00:00:00Z"])
        self.assertEqual(code, 2)
        self.assertIn("cannot parse instant", err)

    def test_naive_instant_in_dst_gap_rejected(self):
        code, _, err = run(["next", "* * * * *", "--tz", "America/New_York",
                            "--from", "2026-03-08T02:30:00"])
        self.assertEqual(code, 2)
        self.assertIn("does not exist", err)

    def test_count_out_of_bounds(self):
        code, _, err = run(["next", "* * * * *", "--count", "100000"])
        self.assertEqual(code, 2)
        self.assertIn("count must be between", err)

    def test_validate_and_explain(self):
        code, out, _ = run(["validate", "0 0 13 * FRI"])
        self.assertEqual(code, 0)
        self.assertIn("OR rule", out)
        code, out, _ = run(["explain", "@daily"])
        self.assertEqual(code, 0)
        self.assertIn("00:00", out)

    def test_audit_json(self):
        code, out, _ = run(["audit", "30 2 * * *", "--tz", "America/New_York",
                            "--from", "2026-03-07T00:00:00", "--days", "3",
                            "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["skipped_in_dst_gap_count"], 1)
        self.assertEqual(payload["fire_count"], 2)


if __name__ == "__main__":
    unittest.main()
