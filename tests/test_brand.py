from __future__ import annotations

from wtr.report import brand


def test_leave_styling_matches_the_historical_sheets():
    assert brand.LEAVE_FILL.start_color.rgb == "FFFFEB9C"
    assert brand.LEAVE_FONT.color.rgb == "FF9C5700"


def test_date_and_hours_number_formats():
    assert brand.DATE_FORMAT == "mm-dd-yy"
    assert brand.HOURS_FORMAT == "0.00"


def test_conditional_rules_target_the_expected_comparisons():
    red = brand.red_rule(7.0)
    assert red.operator == "lessThan" and red.formula == ["7"]
    amber = brand.amber_rule(1)
    assert amber.operator == "greaterThan" and amber.formula == ["1"]
    strong = brand.strong_red_rule(2)
    assert strong.operator == "greaterThan" and strong.formula == ["2"]


def test_thresholds_render_without_trailing_noise():
    assert brand.red_rule(7).formula == ["7"]
    assert brand.red_rule(7.5).formula == ["7.5"]
