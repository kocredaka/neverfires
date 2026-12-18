"""NeverFires: a cron schedule auditor.

Proves when a cron schedule actually fires in a named IANA time zone,
including daylight-saving gaps (wall times that never happen),
fall-back overlaps (wall times that happen twice), leap years, and
expressions that can never fire at all.
"""

from .engine import Audit, Fire, audit, day_matches, never_fires_reason, next_fires
from .explain import explain
from .parser import CronError, Schedule, parse

__version__ = "1.0.0"

__all__ = [
    "Audit",
    "CronError",
    "Fire",
    "Schedule",
    "audit",
    "day_matches",
    "explain",
    "never_fires_reason",
    "next_fires",
    "parse",
    "__version__",
]
