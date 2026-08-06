"""Contoso palette and cell styling for the workbook.

Colours are taken from the historical sheets so a generated workbook is visually
indistinguishable from the ones the team already reads.
"""
from __future__ import annotations

from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Font, PatternFill

BRAND = "FF51639E"
BRAND_DEEP = "FF3F4F82"

LEAVE_FILL = PatternFill(start_color="FFFFEB9C", end_color="FFFFEB9C", fill_type="solid")
LEAVE_FONT = Font(color="FF9C5700")

HEADER_FILL = PatternFill(start_color=BRAND, end_color=BRAND, fill_type="solid")
HEADER_FONT = Font(color="FFFFFFFF", bold=True)
BOLD = Font(bold=True)

DATE_FORMAT = "mm-dd-yy"
HOURS_FORMAT = "0.00"

# Public, unlike the other rule colours below: the GUI preview panel (Task 8)
# must flag a below-threshold average the same red the workbook renders it in,
# so wtr.gui.palette derives its pair from these rather than an underscore
# name that is free to change without notice.
RED_BG = "FFFFC7CE"
RED_FG = "FF9C0006"

_RED_FILL = PatternFill(start_color=RED_BG, end_color=RED_BG, fill_type="solid")
_RED_FONT = Font(color=RED_FG)
_AMBER_FILL = PatternFill(start_color="FFFFEB9C", end_color="FFFFEB9C", fill_type="solid")
_AMBER_FONT = Font(color="FF9C5700")
_STRONG_FILL = PatternFill(start_color="FFFF8A8A", end_color="FFFF8A8A", fill_type="solid")
_STRONG_FONT = Font(color="FF7F0000", bold=True)


def _num(value: float) -> str:
    """Render a threshold without a pointless trailing '.0'."""
    return str(int(value)) if float(value).is_integer() else str(value)


def red_rule(threshold: float) -> CellIsRule:
    """Average below the standard working day."""
    return CellIsRule(operator="lessThan", formula=[_num(threshold)],
                      fill=_RED_FILL, font=_RED_FONT)


def amber_rule(band: int) -> CellIsRule:
    """Occurrence above the first band.

    priority=2: lower precedence than strong_red_rule(), pinned explicitly so
    it does not depend on which of the two is add()-ed to the sheet first.
    """
    rule = CellIsRule(operator="greaterThan", formula=[_num(band)],
                      fill=_AMBER_FILL, font=_AMBER_FONT)
    rule.priority = 2
    return rule


def strong_red_rule(band: int) -> CellIsRule:
    """Occurrence above the second band — the escalation signal.

    R=3 must always render strong red, never amber, regardless of the order
    excel_writer.py adds this and amber_rule() to the sheet. Two things pin
    that, deliberately redundant:
      * stopIfTrue=True, so once this rule matches, amber_rule() is not
        evaluated for that cell at all.
      * priority=1, set explicitly rather than left to whichever add() call
        happens first — Excel resolves two simultaneously-true rules with
        conflicting formats by priority number, not by which one has
        stopIfTrue, so stopIfTrue alone does not protect a rule that ends up
        on the wrong side of an accidental reorder.
    """
    rule = CellIsRule(operator="greaterThan", formula=[_num(band)],
                      fill=_STRONG_FILL, font=_STRONG_FONT, stopIfTrue=True)
    rule.priority = 1
    return rule
