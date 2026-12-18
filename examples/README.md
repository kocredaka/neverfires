# Sample audits

Each of these is a real schedule shape that bites in production.
Run from the repository root.

```bash
# The job that vanishes one day a year (spring-forward gap)
python3 -m neverfires audit '30 2 * * *' --tz America/New_York --days 366

# The job that runs twice one day a year (fall-back overlap)
python3 -m neverfires audit '30 1 * * *' --tz America/New_York --days 366 --ambiguous both

# The job that never runs at all (31 April)
python3 -m neverfires validate '0 0 31 4 *'

# Not "Friday the 13th" -- every Friday and every 13th
python3 -m neverfires explain '0 0 13 * FRI'
python3 -m neverfires next '0 0 13 * FRI' --from 2026-01-01T00:00:00Z --count 8

# Payroll on the last weekday of the month
python3 -m neverfires next '0 9 LW * *' --tz Europe/London --count 6

# Leap-day job: note the 8-year silence across 2100
python3 -m neverfires next '0 0 29 2 *' --from 2096-03-01T00:00:00Z --count 2

# A whole skipped date (Pacific/Apia, 30 Dec 2011)
python3 -m neverfires next '0 12 * * *' --tz Pacific/Apia --from 2011-12-29T00:00:00Z --count 3
```
