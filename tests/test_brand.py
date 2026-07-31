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


def test_strong_red_rule_outranks_amber_regardless_of_add_order():
    """R=3 must render strong red, not amber. That must not depend on which of
    the two rules gets added to the sheet first: stopIfTrue alone does not
    protect a rule that ends up on the wrong side of an accidental swap, since
    Excel resolves two simultaneously-true rules by priority number. Both are
    pinned explicitly here."""
    strong = brand.strong_red_rule(2)
    amber = brand.amber_rule(1)
    assert strong.stopIfTrue is True
    assert strong.priority == 1
    assert amber.priority == 2
    assert strong.priority < amber.priority
