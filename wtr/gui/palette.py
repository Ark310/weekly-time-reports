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
RED_FLAG_BG = css_hex(brand.RED_BG)
RED_FLAG_FG = css_hex(brand.RED_FG)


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
    #headerTitle {{
        font-size: 16px;
        letter-spacing: 0.5px;
    }}
    #headerSubtitle {{
        color: #5a6070;
        font-size: 11px;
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
        padding: 6px 14px;
    }}
    QPushButton:hover {{
        background-color: {BRAND};
    }}
    QPushButton:disabled {{
        background-color: #b7bcd6;
        color: #eeeeee;
    }}

    QHeaderView::section {{
        background-color: {BRAND_DEEP};
        color: #ffffff;
        padding: 4px;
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
    """
