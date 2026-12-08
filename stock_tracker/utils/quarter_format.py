"""Canonical fiscal-quarter string format for quarterly_results/sector_forecasts.

Must be "FY<yy>-Q<n>" (e.g. "FY27-Q1"), never "Q<n>FY<yy>" ("Q1FY27") --
the latter sorts wrong under plain `ORDER BY quarter DESC` because it
compares the quarter digit before the year digits, so a later fiscal
year's Q1 can lexicographically sort behind an earlier year's Q4.
`normalize()` converts either form to the canonical one; `validate()`
raises on anything else so a bad write fails loudly instead of silently
corrupting Step 1's `ORDER BY quarter DESC` baseline read.
"""
import re

CANONICAL = re.compile(r"^FY(\d{2})-Q([1-4])$")
LEGACY = re.compile(r"^Q([1-4])FY(\d{2})$")


def normalize(quarter: str) -> str:
    """Return `quarter` in canonical FY<yy>-Q<n> form, converting the legacy
    Q<n>FY<yy> form if needed. Raises ValueError for anything else."""
    if CANONICAL.match(quarter):
        return quarter
    m = LEGACY.match(quarter)
    if m:
        q, yy = m.groups()
        return f"FY{yy}-Q{q}"
    raise ValueError(f"Unrecognized quarter format: {quarter!r}")


def validate(quarter: str) -> None:
    if not CANONICAL.match(quarter):
        raise ValueError(
            f"quarter {quarter!r} is not canonical FY<yy>-Q<n> form -- "
            f"use quarter_format.normalize() before writing it."
        )
