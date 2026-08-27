"""Contoso palette and cell styling for the workbook.

Colours are taken from the historical sheets so a generated workbook is visually
indistinguishable from the ones the team already reads.
"""
from __future__ import annotations

from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

from wtr.core.report_flags import NEAR_MISS_BAND as _NEAR_MISS_BAND

BRAND = "FF51639E"
BRAND_DEEP = "FF3F4F82"

LEAVE_FILL = PatternFill(start_color="FFFFEB9C", end_color="FFFFEB9C", fill_type="solid")
LEAVE_FONT = Font(color="FF9C5700")   # see AMBER_BG/AMBER_FG below

HEADER_FILL = PatternFill(start_color=BRAND, end_color=BRAND, fill_type="solid")
HEADER_FONT = Font(color="FFFFFFFF", bold=True)
BOLD = Font(bold=True)

DATE_FORMAT = "mm-dd-yy"
HOURS_FORMAT = "0.00"
# Signed, so a surplus reads "+2.40" and a shortfall "-2.42". Without the leading
# sign a positive difference is indistinguishable at a glance from a figure that
# simply has not been compared to anything.
DIFFERENCE_FORMAT = "+0.00;-0.00;0.00"

# --- wrapping and alignment
#
# Every header wraps. Before this, "Number of Non Compliant weeks in Past 4 weeks"
# forced its column to the width of the sentence, so a sheet of two-digit numbers
# was several screens wide and could not be read without scrolling past the names.
WRAP_HEADER = Alignment(horizontal="center", vertical="center", wrap_text=True)
WRAP_LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
NUMBER_ALIGN = Alignment(horizontal="right", vertical="center")

# --- department banding
#
# A box around each department, so a reader who knows nothing about the sheet can
# see where one team ends and the next begins without reading a single name. The
# outline is the brand blue at full weight; the interior lines are hairlines, which
# separate rows without turning the block into a grid that competes with the data.
_EDGE = Side(style="medium", color=BRAND_DEEP)
_INNER = Side(style="hair", color="FFBFBFBF")

DEPT_TOP = Border(top=_EDGE, left=_EDGE, right=_EDGE, bottom=_INNER)
DEPT_MIDDLE = Border(top=_INNER, left=_EDGE, right=_EDGE, bottom=_INNER)
DEPT_BOTTOM = Border(top=_INNER, left=_EDGE, right=_EDGE, bottom=_EDGE)
DEPT_ONLY_ROW = Border(top=_EDGE, left=_EDGE, right=_EDGE, bottom=_EDGE)

# The department's own subtotal row: same box, and a fill so the band reads as a
# heading for the members beneath it rather than another member among them.
DEPT_FILL = PatternFill(start_color="FFDCE3F2", end_color="FFDCE3F2",
                        fill_type="solid")
TOTAL_FILL = PatternFill(start_color="FFBFCBE5", end_color="FFBFCBE5",
                         fill_type="solid")

# Public, unlike the other rule colours below: the GUI preview panel (Task 8)
# must flag a below-threshold average the same red the workbook renders it in,
# so wtr.gui.palette derives its pair from these rather than an underscore
# name that is free to change without notice.
RED_BG = "FFFFC7CE"
RED_FG = "FF9C0006"
# Public for the same reason: the near-miss tier is drawn in the app and on the PDF
# as well as in the workbook, and three hand-typed copies of "FFFFEB9C" is how the
# three stop agreeing with each other.
AMBER_BG = "FFFFEB9C"
AMBER_FG = "FF9C5700"

# Public: the Flags sheet tints its own rows in these same pairs so a row there is
# recognisable as the cell it describes on the grid. The rules below use them too,
# so there is one definition of "this is what red looks like" rather than a private
# one for the conditional formatting and a second for everything else.
RED_FILL = PatternFill(start_color=RED_BG, end_color=RED_BG, fill_type="solid")
RED_FONT = Font(color=RED_FG)
AMBER_FILL = PatternFill(start_color=AMBER_BG, end_color=AMBER_BG, fill_type="solid")
AMBER_FONT = Font(color=AMBER_FG)

_RED_FILL = RED_FILL
_RED_FONT = RED_FONT
_AMBER_FILL = AMBER_FILL
_AMBER_FONT = AMBER_FONT
_STRONG_FILL = PatternFill(start_color="FFFF8A8A", end_color="FFFF8A8A", fill_type="solid")
_STRONG_FONT = Font(color="FF7F0000", bold=True)
_YELLOW_FILL = AMBER_FILL
_YELLOW_FONT = AMBER_FONT

# Re-exported, not redefined: the band is a rule about the data, so wtr.core owns
# it and every renderer reads the same number. Declaring it in both places would
# let the sheet colour a cell that the Flags sheet says is not flagged.
NEAR_MISS_BAND = _NEAR_MISS_BAND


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


def near_miss_rule(threshold: float) -> CellIsRule:
    """Average below the threshold but close to it — yellow, not red.

    priority=3, below average_red_rule's 2, and the band is expressed as "below
    the threshold" rather than "between 6.90 and 6.99". A `between` rule cannot
    state this correctly: Excel's between is inclusive at both ends, so
    between(6.9, 7) would paint a clean 7.00 yellow, and between(6.9, 6.99) leaves
    6.995 -- which displays as 7.00 but is a shortfall -- with no colour at all.
    Letting the red rule stop first partitions the range exactly, with no gap and
    no arithmetic on the upper edge.
    """
    rule = CellIsRule(operator="lessThan", formula=[_num(threshold)],
                      fill=_YELLOW_FILL, font=_YELLOW_FONT)
    rule.priority = 3
    return rule


def average_red_rule(threshold: float, band: float = NEAR_MISS_BAND) -> CellIsRule:
    """Average far enough below the threshold to be a real shortfall.

    priority=2 with stopIfTrue, so a cell this rule matches is never also
    considered by near_miss_rule() -- which is deliberately the wider condition.
    Pinned for the same reason strong_red_rule() is: precedence must not depend on
    which add() call reached the sheet first.
    """
    rule = CellIsRule(operator="lessThan", formula=[_num(threshold - band)],
                      fill=_RED_FILL, font=_RED_FONT, stopIfTrue=True)
    rule.priority = 2
    return rule


def shortfall_rule() -> CellIsRule:
    """Difference below zero — fewer hours than expected.

    Zero is not a shortfall, so this is strictly less than: someone who met their
    expectation exactly is not flagged for it.
    """
    return CellIsRule(operator="lessThan", formula=["0"],
                      fill=_RED_FILL, font=_RED_FONT)
