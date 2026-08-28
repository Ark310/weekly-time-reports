"""Qt stylesheet and brand colours, derived from the workbook's own palette.

Colours are converted from wtr/report/brand.py rather than re-typed here -- a
second copy of a hex value drifts, and then the window and the workbook
disagree about Contoso's own colour. This module must not import PySide6:
it returns a stylesheet string, which keeps it testable with no display
attached.
"""
from __future__ import annotations

import re

from wtr.report import brand

_ARGB_RE = re.compile(r"^[0-9A-Fa-f]{8}$")

# Spec §7 names this a warm accent with no brand.py equivalent -- there is
# nothing in the workbook's palette to derive it from, so it is the one
# colour here that is a value rather than a conversion.
WARM = "#de9b6f"
# A near-white header so the logo's dark navy ink has something to read against.
HEADER_BG = "#f7f8fb"
# Neutrals. There is nothing in the workbook's palette to derive a border grey
# from -- the workbook draws no borders -- so these are values, like WARM.
BORDER = "#d4d8e4"
SURFACE = "#eceef5"
MUTED = "#5a6070"


def css_hex(argb: str) -> str:
    """Convert an openpyxl ARGB hex ("FF51639E") to CSS ("#51639e").

    Strict, not idempotent: raises ValueError on anything that is not an
    8-character ARGB hex string. This function's whole job is to enforce
    "derive the palette from brand.py's ARGB values, never re-type a CSS
    literal" -- accepting an already-#-prefixed string unchanged would let
    a hand-typed value that bypassed that rule pass through silently
    instead of failing loudly, which is not this codebase's style
    elsewhere (fail loudly on a locked workbook, on an unexpected page
    size, and so on).
    """
    if not _ARGB_RE.match(argb):
        raise ValueError(f"css_hex() expects an 8-character ARGB hex string, got {argb!r}")
    return "#" + argb[-6:].lower()


BRAND = css_hex(brand.BRAND)
BRAND_DEEP = css_hex(brand.BRAND_DEEP)

# The workbook's red is a pair, not one colour: red_rule() applies a pale
# pink fill *with* dark red text. A single colour cannot match that -- a
# cell tinted the text colour as a background would be near-black with
# unreadable text, the inverse of the workbook. Derived from brand.py's
# public RED_BG/RED_FG (never the underscore-prefixed _RED_FILL/_RED_FONT,
# which are free to change without notice), so a below-threshold average
# flagged in the preview panel (Task 8) reads as the same red the workbook
# renders it in.
# An inactive control still has to be readable. Measured before this existed:
# #eeeeee on #b7bcd6 is 1.62:1, far under the 4.5:1 minimum for text at this size,
# and it was the NORMAL appearance of Save Excel, Save PDF and Email report --
# all three are disabled until a report has run, so the operator could not read
# what the buttons would do. This pair is 4.90:1: visibly inactive, still legible.
#
# Named rather than written into the stylesheet as literals, so a contrast check
# can read the same values the app paints instead of carrying its own copy.
DISABLED_BG = "#dfe3ee"
DISABLED_FG = "#5a6070"

RED_FLAG_BG = css_hex(brand.RED_BG)
RED_FLAG_FG = css_hex(brand.RED_FG)
# The near-miss tier: an average below the threshold but within 0.1 of it. Same
# pair-not-a-colour reasoning as the red above.
AMBER_FLAG_BG = css_hex(brand.AMBER_BG)
AMBER_FLAG_FG = css_hex(brand.AMBER_FG)


# --- type scale -------------------------------------------------------------
#
# Five steps, each a clear jump rather than a 1px nudge, so hierarchy reads from
# size before weight. The reference's desktop guidance is 13pt default with 10pt
# as the floor; at 96 DPI that is roughly 17px and 13px, which is where BODY and
# CAPTION sit. Nothing below CAPTION, and no weight under 500 at these sizes --
# light weights at small sizes are what the accessibility reference warns off.
TITLE_PX = 21          # the app name, once, in the masthead
HEADING_PX = 16        # a pane's own title
BODY_PX = 14           # tables, buttons, form labels
CAPTION_PX = 12        # supporting lines under a heading
MICRO_PX = 11          # the version stamp and other incidentals

# --- spacing ----------------------------------------------------------------
#
# One 4px base unit. Padding was previously set per-widget at 4, 6, 8, 10, 12 and
# 14, so nothing lined up with anything and the eye had no rhythm to follow.
UNIT = 4
TIGHT = UNIT           # 4  - inside a control
SNUG = UNIT * 2        # 8  - between related controls
ROOMY = UNIT * 3       # 12 - between groups
LOOSE = UNIT * 4       # 16 - between sections


def stylesheet() -> str:
    """The application-wide Qt stylesheet, built from the derived palette.

    The header is LIGHT, not brand-coloured. The supplied logo's ink is dark
    navy -- measured dominant rgb(64,96,128) with rgb(32,32,96) and a warm
    rgb(192,128,96) accent -- so painting the medium-blue BRAND behind it put
    dark-on-medium and read as muddy. The brand colour moves to a bottom rule and
    the title text instead, which keeps the branding while letting the logo read
    as its designer intended.

    The logo label is explicitly transparent: the PNG is genuinely 81%
    transparent, so a filled label was the "white background" that made it look
    like a box pasted onto a bar.

    Buttons use BRAND_DEEP with a BRAND hover; WARM accents the progress bar;
    RED_FLAG_BG/RED_FLAG_FG mark flagged cells with the same
    pale-pink-fill-with-dark-red-text pair the workbook uses.
    """
    return f"""
    QMainWindow, QWidget {{
        background-color: #ffffff;
        color: #1a1a1a;
        font-family: "Segoe UI", sans-serif;
    }}

    #header {{
        background-color: {HEADER_BG};
        border-bottom: 3px solid {BRAND};
    }}
    #header QLabel {{
        color: {BRAND_DEEP};
        font-weight: bold;
        background-color: transparent;
    }}
    QWidget {{
        font-size: {BODY_PX}px;
    }}

    /* A caption beside a control, not a value. Muted and one step down, so the
       eye separates "what this is" from "what it says" without reading either. */
    #fieldLabel {{
        color: {MUTED};
        font-size: {CAPTION_PX}px;
        font-weight: 500;
    }}

    #headerTitle {{
        font-size: {HEADING_PX}px;
        letter-spacing: 0.5px;
    }}
    #headerSubtitle {{
        color: #5a6070;
        font-size: {CAPTION_PX}px;
        font-weight: normal;
    }}
    /* The logo PNG is 81% transparent; any fill here becomes the white box. */
    #logoLabel {{
        background-color: transparent;
        border: none;
    }}

    QPushButton {{
        background-color: {BRAND_DEEP};
        color: #ffffff;
        border: none;
        border-radius: 4px;
        padding: {SNUG}px {ROOMY}px;
    }}
    QPushButton:hover {{
        background-color: {BRAND};
    }}

    /* The People tab's checkboxes are the control the operator clicks most, and
       they measured 24px against a 28px desktop recommendation. Guideline -
       Accessibility: "Offer sufficiently sized controls", desktop 28x28pt. */
    QTreeWidget::indicator, QTableWidget::indicator {{
        width: 18px;
        height: 18px;
    }}
    QTreeWidget::item {{
        min-height: 28px;
    }}
    QPushButton:disabled {{
        /* Measured at 1.62:1 before this -- #eeeeee on #b7bcd6, well under the
           4.5:1 minimum for text at this size. It mattered more than a disabled
           state usually does: Save Excel, Save PDF and Email report are disabled
           until a report has run, so this was their normal appearance and the
           operator could not read what the buttons would do. Now 4.90:1, still
           visibly inactive but legible.

           Guideline - Accessibility: text up to 17pt needs a contrast ratio of at
           least 4.5:1 at any weight. */
        background-color: {DISABLED_BG};
        color: {DISABLED_FG};
    }}

    QHeaderView::section {{
        background-color: {BRAND_DEEP};
        color: #ffffff;
        padding: {TIGHT}px {SNUG}px;
        border: none;
    }}

    QProgressBar {{
        border: 1px solid {BRAND_DEEP};
        border-radius: 3px;
        text-align: center;
    }}
    QProgressBar::chunk {{
        background-color: {WARM};
    }}

    QLabel[flagged="true"] {{
        background-color: {RED_FLAG_BG};
        color: {RED_FLAG_FG};
        font-weight: bold;
    }}

    /* ---------------------------------------------------------------- tabs
       Every rule below exists because `QMainWindow, QWidget` above also
       matches QTabBar, QLineEdit, QTreeWidget and the rest -- setting any
       property on them hands their painting to Qt's stylesheet engine, which
       then draws the sub-controls this sheet does not describe as plain
       rectangles. Measured on the real Windows platform: **only the selected
       tab was painted at all** (a grey #a6a6a6 pill) and every unselected tab
       rendered as blank white. That is what "I don't see the email tab" was --
       and on the Email tab, Home was invisible, leaving no way back. */
    QTabWidget::pane {{
        border: none;
        top: -1px;
    }}
    QTabBar {{
        qproperty-drawBase: 0;
    }}
    QTabBar::tab {{
        background-color: transparent;
        color: {MUTED};
        font-weight: bold;
        padding: {SNUG}px {LOOSE}px;
        margin-right: 2px;
        border: none;
        /* A transparent underline of the same width as the selected one, so
           selecting a tab never shifts the row's height. */
        border-bottom: 3px solid transparent;
    }}
    QTabBar::tab:selected {{
        color: {BRAND_DEEP};
        border-bottom: 3px solid {BRAND};
    }}
    QTabBar::tab:hover:!selected {{
        color: {BRAND_DEEP};
        background-color: {SURFACE};
    }}

    /* --------------------------------------------------------------- inputs */
    QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox,
    QDoubleSpinBox, QTimeEdit, QDateEdit {{
        background-color: #ffffff;
        border: 1px solid {BORDER};
        border-radius: 4px;
        padding: {TIGHT}px {SNUG}px;
        selection-background-color: {BRAND};
        selection-color: #ffffff;
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus,
    QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus, QDateEdit:focus {{
        border: 1px solid {BRAND};
    }}
    QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled,
    QDoubleSpinBox:disabled, QTimeEdit:disabled {{
        background-color: {SURFACE};
        color: {MUTED};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 22px;
    }}

    /* ------------------------------------------------------- lists & tables */
    QTreeWidget, QTreeView, QTableWidget, QTableView, QListWidget {{
        border: 1px solid {BORDER};
        border-radius: 4px;
        gridline-color: {BORDER};
    }}
    QTreeView::item, QTableView::item {{
        padding: {TIGHT}px;
    }}
    QTreeView::item:selected, QTableView::item:selected {{
        background-color: {SURFACE};
        color: #1a1a1a;
    }}
    /* Filled square = in the report, empty = out, WARM = some of the
       department. Without an explicit rule these render as a bare glyph with no
       box, which reads as decoration rather than a control. */
    QTreeView::indicator {{
        width: 14px;
        height: 14px;
        border: 1px solid #9aa0b5;
        border-radius: 3px;
        background-color: #ffffff;
    }}
    QTreeView::indicator:checked {{
        background-color: {BRAND_DEEP};
        border-color: {BRAND_DEEP};
    }}
    QTreeView::indicator:indeterminate {{
        background-color: {WARM};
        border-color: {WARM};
    }}

    /* -------------------------------------------------------------- grouping */
    QGroupBox {{
        border: 1px solid {BORDER};
        border-radius: 4px;
        margin-top: 10px;
        padding: {ROOMY}px {SNUG}px {SNUG}px {SNUG}px;
        font-weight: bold;
    }}
    QGroupBox::title {{
        subcontrol-origin: margin;
        subcontrol-position: top left;
        left: 8px;
        padding: 0 4px;
        color: {BRAND_DEEP};
    }}

    QMenuBar {{
        background-color: {HEADER_BG};
        border-bottom: 1px solid {BORDER};
    }}
    QMenuBar::item:selected {{
        background-color: {SURFACE};
    }}
    QSplitter::handle {{
        background-color: {BORDER};
    }}
    QSplitter::handle:horizontal {{
        width: 4px;
    }}

    /* Same reason as the tabs: these are QWidgets, so the rule at the top of the
       sheet already claimed them, and what was left was the unstyled default --
       a wide hatched trough with stepper arrows, next to controls that had all
       been restyled. The tables scroll horizontally by design when the columns do
       not fit, so this is not a rare sight. */
    /* Our own tab close button (see MainWindow._install_close_button): small and
       quiet until hovered, then the red it actually is. */
    QPushButton#tabClose {{
        background-color: transparent;
        color: {MUTED};
        font-weight: bold;
        padding: 0;
        border-radius: 9px;
    }}
    QPushButton#tabClose:hover {{
        background-color: {RED_FLAG_BG};
        color: {RED_FLAG_FG};
    }}

    QScrollBar:vertical, QScrollBar:horizontal {{
        background-color: {SURFACE};
        border: none;
        border-radius: 6px;
    }}
    QScrollBar:vertical {{
        width: 12px;
        margin: 0;
    }}
    QScrollBar:horizontal {{
        height: 12px;
        margin: 0;
    }}
    QScrollBar::handle {{
        background-color: #b9c0d4;
        border-radius: 6px;
        min-width: 28px;
        min-height: 28px;
    }}
    QScrollBar::handle:hover {{
        background-color: {BRAND};
    }}
    /* No stepper buttons and no page-region fill: both are what made the default
       bar look like a Windows 95 control. */
    QScrollBar::add-line, QScrollBar::sub-line {{
        width: 0;
        height: 0;
    }}
    QScrollBar::add-page, QScrollBar::sub-page {{
        background: transparent;
    }}
    """
