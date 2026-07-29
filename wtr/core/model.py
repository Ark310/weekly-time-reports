"""Every dataclass the engine uses. Pure stdlib — see tests/test_core_purity.py."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class Settings:
    """Tunable rules. Whatever produced a sheet is stamped into its Validation tab."""

    regular_days_baseline: float = 4.86
    standard_hours: float = 7.0
    half_day_weight: float = 0.5
    red_threshold: float = 7.0
    holiday_locations: frozenset[str] = frozenset({"Offshore", "Karachi"})
