"""Hostile input: the parser must fail loudly, clearly and cheaply.

Nothing here may raise anything except CronError, take noticeable
time, or allocate unbounded memory.
"""

import random
import string
import time
import unittest

from neverfires import CronError, parse


class HostileExpressions(unittest.TestCase):
    def assertOnlyCronError(self, expression):
        try:
            parse(expression)
        except CronError:
            return
        except Exception as exc:  # noqa: BLE001 - that is the point
            self.fail(f"{expression!r} raised {type(exc).__name__}: {exc}")

    def test_huge_expression_rejected_fast(self):
        start = time.monotonic()
        with self.assertRaises(CronError):
            parse("* " * 100_000)
        self.assertLess(time.monotonic() - start, 1.0)

    def test_huge_number_rejected(self):
        self.assertOnlyCronError("9" * 5000 + " * * * *")
        with self.assertRaises(CronError):
            parse("9" * 100 + " * * * *")

    def test_huge_list_rejected(self):
        with self.assertRaises(CronError):
            parse(",".join(["1"] * 1000) + " * * * *")

    def test_nul_and_control_bytes(self):
        for expr in ("0 0 * * *\x00", "\x00", "0\x010 * * * *",
                     "0 0 * * *\x1b[31m"):
            with self.subTest(expr=expr):
                self.assertOnlyCronError(expr)

    def test_unicode_lookalikes(self):
        # Full-width digits, Arabic-Indic digits, emoji, RTL marks:
        # none of these are cron syntax and none may crash the parser.
        for expr in ("０ 0 * * *", "٠ 0 * * *", "🔥 * * * *",
                     "0 0 * * ‮FRI", "0 0 * * FRI​",
                     "＊ ＊ ＊ ＊ ＊"):
            with self.subTest(expr=expr):
                self.assertOnlyCronError(expr)

    def test_injection_attempts_are_just_syntax_errors(self):
        for expr in ("$(rm -rf /) * * * *", "`id` * * * *",
                     "0 0 * * *; rm -rf /", "0 0 * * * && reboot",
                     "__import__('os') * * * *", "0 0 * * *\n0 0 * * *"):
            with self.subTest(expr=expr):
                self.assertOnlyCronError(expr)

    def test_pathological_steps_and_ranges(self):
        for expr in ("*/999999999 * * * *", "0-59/1 * * * *",
                     "59-0 * * * *", "0/0 * * * *"):
            with self.subTest(expr=expr):
                self.assertOnlyCronError(expr)

    def test_random_garbage_never_crashes(self):
        rng = random.Random(20261219)  # fixed seed: reproducible
        alphabet = string.printable + "*/,-?LW#@"
        for _ in range(3000):
            expr = "".join(rng.choice(alphabet)
                           for _ in range(rng.randrange(0, 40)))
            self.assertOnlyCronError(expr)

    def test_random_mutations_of_valid_expressions(self):
        rng = random.Random(42)
        base = list("30 2 13 JAN-MAR MON-FRI")
        for _ in range(3000):
            mutated = base[:]
            for _ in range(rng.randrange(1, 4)):
                pos = rng.randrange(len(mutated))
                mutated[pos] = rng.choice(string.printable[:80])
            self.assertOnlyCronError("".join(mutated))


if __name__ == "__main__":
    unittest.main()
