from __future__ import annotations

from wtr.core.model import Settings


def test_settings_defaults_match_the_spec():
    s = Settings()
    assert s.regular_days_baseline == 4.86
    assert s.standard_hours == 7.0
    assert s.half_day_weight == 0.5
    assert s.red_threshold == 7.0
    assert s.holiday_locations == frozenset({"Offshore", "Karachi"})


def test_settings_is_frozen():
    import dataclasses
    import pytest

    s = Settings()
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.standard_hours = 8.0  # type: ignore[misc]


def test_settings_overrides_are_honoured():
    s = Settings(regular_days_baseline=5.0, standard_hours=8.0)
    assert s.regular_days_baseline == 5.0
    assert s.standard_hours == 8.0
    assert s.half_day_weight == 0.5
