"""Freshness of scan payloads, measured by producer stamps, never file mtime.

Checkout renews file mtimes even for old committed scans. Unknown or materially
future producer stamps therefore cannot establish a fresh reading.
"""
from clawock.safe_io import CLOCK_SKEW_HOURS
from clawock.safe_io import payload_age_hours as payload_age_hours

DEFAULT_STALE_AFTER_HOURS = 36


def is_stale(age, cutoff_h):
    return age is None or age > cutoff_h or age < -CLOCK_SKEW_HOURS
