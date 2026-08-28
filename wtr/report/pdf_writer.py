"""Branded A4 PDF of the weekly grid, for reading and emailing.

Rendered with Qt's `QPdfWriter` rather than a third-party engine, so no new
dependency is added: PySide6 is already required by the desktop app. Qt is
imported **lazily inside the functions** so importing this module never drags Qt
into the CLI's import graph.

`QPdfWriter` requires a `QGuiApplication` to exist — verified: painting without
one crashes the interpreter outright rather than raising, which would otherwise
have surfaced only when the CLI tried to write a PDF with no GUI running.
`_ensure_qt_app()` creates one when none exists and reuses whatever the desktop
app already made.

It must NOT force the `offscreen` platform. Measured on this machine: the real
Windows platform embeds SegoeUI (3 font objects, 2 embedded font files), while
`offscreen` embeds **none** and every string paints as an empty box. A PDF with no
fonts opens perfectly and contains no words, which is the worst kind of broken.

Writes atomically, the same way `write_workbook` does, and raises `PdfLocked` for
the same reasons: the target is open in a viewer, or the folder is mid-sync.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from wtr.core.calendar import week_label
from wtr.report import brand
from wtr.report.excel_writer import NA, _is_lock_error

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from wtr.core.model import WeeklyReport

# Page geometry, in device pixels at the resolution set below.
RESOLUTION = 150
MARGIN_MM = 10.0
# Landscape, so the workbook's full column names fit at a readable size. On
# portrait A4 the longest of them ("Number of LateIn/EarlyOut this Week") is wider
# than the whole column it would sit in, and the only way to show it is to wrap it
# over four lines and starve the numbers underneath.
PAGE_ORIENTATION_LANDSCAPE = True

# (heading, relative width, alignment)
#
# The headings are the WORKBOOK'S OWN, word for word, because the operator reads the
# two side by side and an abbreviation here is one more thing to translate. They fit
# because the page is LANDSCAPE -- on portrait A4 the full names could only be shown
# by wrapping them over four lines in columns too narrow for the numbers underneath.
#
# Still no Department column: it repeated the band's own text on every row and cost
# ~17% of the width, which is what forced the others to clip in the first place.
#
# Order follows the workbook: H, I, J, K, L, N, O, W, X, then the new Y.
MEMBER_COLUMNS: tuple[tuple[str, float, str], ...] = (
    # 2.9, not 2.6. Measured on the real paint device: "Database Administration
    # (1)" needs 257px at 9pt bold and 2.6 gave it 255px usable, so the longest
    # department name elided by two pixels. Measuring with SCREEN font metrics
    # says 162px and looks fine -- a PDF device is 150 DPI and renders the same
    # point size far larger, so the check has to run inside the painter.
    ("Row Labels", 2.9, "l"),
    ("Grand Total", 1.05, "r"),
    ("Total Work days this week", 1.35, "r"),
    ("Approved Absent days for the Week", 1.6, "r"),
    ("Expected Work Days for the Week", 1.55, "r"),
    ("Expected Hours for the Week", 1.4, "r"),
    ("Difference", 1.0, "r"),
    ("Average Daily Recorded Hours", 1.5, "r"),
    ("Billable Hours", 1.1, "r"),
    ("Non-Billable Hours", 1.25, "r"),
    ("Number of LateIn/EarlyOut this Week", 1.5, "r"),
)

# Keyed on the column's own heading, so a reader looks up exactly the words above
# the number. The headings are no longer abbreviated, so this explains what each
# figure MEANS rather than what a short label stands for.
GLOSSARY: tuple[tuple[str, str], ...] = (
    ("Total Work days this week",
     "The working-day baseline, normally 4.86, reduced by any public holiday that "
     "applies to the member's location."),
    ("Approved Absent days for the Week",
     "Days lost to recorded leave. Leave, Sick and Absent count 1.00; a Half Day "
     "counts 0.50; LateIn/EarlyOut counts 0.00. Where two records fall on one day, "
     "the larger weight applies and the day is counted once."),
    ("Expected Work Days for the Week",
     "Total Work days minus Approved Absent, floored at zero. This is the divisor "
     "for the average, so nobody is measured against days they were away."),
    ("Expected Hours for the Week",
     "Expected Work Days multiplied by the standard working day. Approved leave "
     "lowers this; being late does not \u2014 a late day was still owed in full."),
    ("Difference",
     "Actual hours minus Expected Hours, so a surplus reads positive and only a "
     "shortfall is negative and flagged."),
    ("Average Daily Recorded Hours",
     "Total hours divided by Expected Work Days. Shown as N/A when there were no "
     "reportable days at all."),
    ("Number of LateIn/EarlyOut this Week",
     "How many days carried a late arrival or early departure. It deducts nothing "
     "from Expected Work Days \u2014 the shortfall shows in Difference instead \u2014 so "
     "this column is the only record of it. Counted per day: one day recorded "
     "twice is one."),
    ("Billable Hours / Non-Billable Hours",
     "Split from each entry's own BILLABLE flag. The DONOT_BILL column is empty on "
     "every row the portal returns and is deliberately unused."),
    ("The red and amber rows",
     "Red is an average below 6.90. Amber is 6.90 up to but not including 7.00 "
     "\u2014 close enough that chasing it would be noise. Both are a prompt to look, "
     "not a conclusion: hours entered after this report ran do not appear in it, "
     "which on a measured week accounted for every apparent shortfall but one."),
    ("The boxes",
     "Each team is drawn inside its own box, with the team's own totals on the "
     "shaded band at the top of it. Everything inside a box belongs to that team."),
)


class PdfLocked(Exception):
    """The target PDF could not be replaced because something holds it open."""


def _ensure_qt_app():
    """Return a QGuiApplication, creating one if none exists.

    Painting a QPdfWriter with no application instance crashes the interpreter
    outright rather than raising, so this is not optional. Reuses an existing
    instance so the desktop app's own QApplication is never duplicated — Qt
    raises if a second one is constructed.

    **Deliberately does NOT force QT_QPA_PLATFORM=offscreen.** Measured: on the
    real Windows platform the PDF embeds SegoeUI (3 font objects, 2 embedded font
    files); under `offscreen` it embeds **none**, and every string paints as
    empty boxes. An earlier version of this function set offscreen as a default,
    which would have produced a completely textless PDF from the CLI — a file
    that looks plausible, opens fine, and contains no words.

    If Qt cannot initialise a platform at all, that raises loudly here, which is
    the right failure direction: a hard error beats a silently empty report.
    """
    from PySide6.QtGui import QGuiApplication

    existing = QGuiApplication.instance()
    return existing if existing is not None else QGuiApplication([])


def write_pdf(report: WeeklyReport, path: str | Path) -> Path:
    """Render `report` to a branded A4 PDF at `path`. Returns the written path."""
    from PySide6.QtCore import QMarginsF
    from PySide6.QtGui import QPageLayout, QPageSize, QPainter, QPdfWriter

    _ensure_qt_app()
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    # Temp file in the target's own directory so os.replace is a true atomic
    # rename rather than a cross-filesystem copy. Same reasoning as
    # write_workbook, and the same failure it prevents: a half-written file where
    # last week's good one used to be.
    try:
        handle, tmp_name = tempfile.mkstemp(dir=target.parent, suffix=".pdf.tmp")
    except OSError as exc:
        if _is_lock_error(exc):
            raise PdfLocked(
                f"{target.parent} could not be written to — it is most likely "
                f"locked by OneDrive sync or a permissions issue. The previous "
                f"PDF is untouched.") from exc
        raise

    tmp_path = Path(tmp_name)
    try:
        os.close(handle)
        writer = QPdfWriter(str(tmp_path))
        writer.setResolution(RESOLUTION)
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setPageOrientation(QPageLayout.Orientation.Landscape)
        writer.setPageMargins(QMarginsF(MARGIN_MM, MARGIN_MM, MARGIN_MM, MARGIN_MM),
                              QPageLayout.Unit.Millimeter)
        writer.setTitle(f"Contoso Weekly Time Ledger {week_label(report.window)}")

        painter = QPainter(writer)
        try:
            _paint(painter, writer, report)
        finally:
            painter.end()

        try:
            os.replace(tmp_path, target)
        except OSError as exc:
            if _is_lock_error(exc):
                raise PdfLocked(
                    f"{target} could not be replaced — it is most likely open in "
                    f"a PDF viewer. Close it and try again. The previous PDF is "
                    f"untouched.") from exc
            raise
    finally:
        tmp_path.unlink(missing_ok=True)
    return target


# ------------------------------------------------------------------ painting

def _paint(painter, writer, report: WeeklyReport) -> None:
    from PySide6.QtGui import QColor, QFont

    page = writer.pageLayout().paintRectPixels(RESOLUTION)
    width = page.width()
    y = 0

    y = _paint_header(painter, report, width, y)
    y = _paint_summary(painter, report, width, y)
    y = _paint_members(painter, writer, report, width, y)
    _paint_appendix(painter, writer, report, width, y)


def _paint_header(painter, report: WeeklyReport, width: int, y: int) -> int:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QPixmap

    from wtr.gui import assets

    logo_bottom = y
    logo_file = assets.logo_path()
    if logo_file is not None:
        pixmap = QPixmap(str(logo_file))
        if not pixmap.isNull():
            scaled = pixmap.scaledToHeight(
                48, Qt.TransformationMode.SmoothTransformation)
            painter.drawPixmap(0, y, scaled)
            logo_bottom = y + scaled.height()

    painter.setPen(QColor(f"#{brand.BRAND_DEEP[2:]}"))
    painter.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
    painter.drawText(QRect(0, y, width, 40),
                     int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop),
                     "Weekly Time Ledger")

    painter.setFont(QFont("Segoe UI", 10))
    painter.setPen(QColor("#5a6070"))
    subtitle = (f"{week_label(report.window)}   ·   {len(report.members)} members"
                f"   ·   {len(report.departments)} departments")
    painter.drawText(QRect(0, y + 42, width, 24),
                     int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop),
                     subtitle)

    y = max(logo_bottom, y + 70) + 8
    painter.setPen(QColor(f"#{brand.BRAND[2:]}"))
    painter.drawLine(0, y, width, y)
    return y + 24


def _paint_summary(painter, report: WeeklyReport, width: int, y: int) -> int:
    """The billable / non-billable boxes, over the people on this report."""
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont

    total = report.grand_total
    billable = report.billable_total
    nonbillable = report.nonbillable_total
    share = (100.0 * billable / total) if total else 0.0

    boxes = (
        ("Total hours", f"{total:,.2f}", "#5a6070"),
        ("Billable", f"{billable:,.2f}  ({share:.1f}%)", f"#{brand.BRAND[2:]}"),
        ("Non-billable", f"{nonbillable:,.2f}  ({100 - share:.1f}%)", "#8a6a4a"),
    )
    box_w = (width - 2 * 16) // 3
    height = 62
    for index, (label, value, colour) in enumerate(boxes):
        left = index * (box_w + 16)
        rect = QRect(left, y, box_w, height)
        painter.setPen(QColor("#d8dbe6"))
        painter.setBrush(QColor("#f7f8fb"))
        painter.drawRect(rect)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        painter.setPen(QColor("#5a6070"))
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(rect.adjusted(10, 6, -10, 0),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                         label)
        painter.setPen(QColor(colour))
        painter.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        painter.drawText(rect.adjusted(10, 22, -10, -6),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                         value)
    return y + height + 22


def _header_height(painter, font, widths: list[int]) -> int:
    """How tall the heading band must be for the longest wrapped name to fit.

    Measured, not guessed. "Number of LateIn/EarlyOut this Week" takes three lines
    in its column while "Grand Total" takes one, and a band sized for the short ones
    silently clips the long ones -- which is the whole complaint this is fixing.
    """
    from PySide6.QtCore import QRect, Qt

    previous = painter.font()
    painter.setFont(font)
    flags = int(Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap)
    tallest = 0
    for (heading, _weight, _align), col_w in zip(MEMBER_COLUMNS, widths):
        needed = painter.boundingRect(QRect(0, 0, col_w - 10, 10_000), flags, heading)
        tallest = max(tallest, needed.height())
    painter.setFont(previous)
    return tallest + 10


def _column_widths(width: int) -> list[int]:
    total_weight = sum(weight for _, weight, _ in MEMBER_COLUMNS)
    return [int(width * weight / total_weight) for _, weight, _ in MEMBER_COLUMNS]


def _fit(painter, text: str, box_width: int) -> str:
    """Elide text that will not fit, rather than letting Qt clip it.

    drawText() clips to its rectangle, which cuts a name off mid-character and
    reads as a broken report -- the "columns are cut off" complaint. An ellipsis
    says "there is more here", which is the truth.
    """
    from PySide6.QtCore import Qt

    metrics = painter.fontMetrics()
    if metrics.horizontalAdvance(text) <= box_width:
        return text
    return metrics.elidedText(text, Qt.TextElideMode.ElideRight, box_width)


def _expected_hours(member, standard_hours: float) -> float:
    """Hours the member was expected to log: the workbook's column L, exactly.

    The workbook computes K = MAX(Regular Days - Absent, 0) and L = K x standard
    hours, so leave and holidays reduce the expectation rather than making someone
    look short for being legitimately away. `days_reported` is that same K.

    Prefers the value the engine already computed and stamped on the member, and
    recomputes only for a member built without one. Three places used to derive
    this independently -- the workbook formula, this function and the app -- and
    three derivations of one number is two too many.
    """
    stored = getattr(member, "expected_hours", 0.0)
    if stored:
        return stored
    return member.days_reported * standard_hours


def _difference(member, standard_hours: float) -> float:
    """The workbook's column N: actual minus expected, so a surplus is positive."""
    return member.grand_total - _expected_hours(member, standard_hours)


def _signed(value: float) -> str:
    """"+2.40" / "-2.42". The sign is the whole information content of the column:
    without it a positive difference looks like a figure nothing was compared to."""
    return f"{value:+,.2f}"


def _draw_row(painter, values, widths, y: int, row_h: int) -> None:
    from PySide6.QtCore import QRect, Qt

    left = 0
    for value, (_, _, align), col_w in zip(values, MEMBER_COLUMNS, widths):
        flag = (Qt.AlignmentFlag.AlignRight if align == "r"
                else Qt.AlignmentFlag.AlignLeft)
        box = col_w - 12
        painter.drawText(QRect(left + 6, y, box, row_h),
                         int(flag | Qt.AlignmentFlag.AlignVCenter),
                         _fit(painter, str(value), box))
        left += col_w


def _paint_members(painter, writer, report: WeeklyReport, width: int, y: int) -> int:
    """The weekly grid, with each department's totals ABOVE its members.

    The department band carries the totals because that is what it is for: reading
    down the page you meet the department's figures first, then the people who make
    them up. The old layout put a subtotal underneath, so the number arrived after
    the rows it summarised.

    There is no Department column any more. It repeated the band's own text on every
    row and cost ~17% of the page width, which is what forced the remaining columns
    to clip.
    """
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont, QPen

    page_bottom = writer.pageLayout().paintRectPixels(RESOLUTION).height()
    widths = _column_widths(width)
    row_h = 26
    settings = report.settings_used
    threshold = settings.red_threshold if settings is not None else 7.0
    standard_hours = settings.standard_hours if settings is not None else 7.0
    red_below = threshold
    clean_from = standard_hours

    def box(top: int, bottom: int) -> None:
        """Outline one team's block, matching the workbook's department border.

        Drawn AFTER the rows so the outline sits on top of the band fill and the
        red row fills rather than being painted over by them. A box closed at a
        page break and reopened on the next page is deliberate: a single rectangle
        spanning a page boundary cannot be drawn, and a box left unclosed at the
        foot of a page reads as a team that continues into the margin.
        """
        if bottom <= top:
            return
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(f"#{brand.BRAND_DEEP[2:]}"), 2))
        painter.drawRect(QRect(0, top, width, bottom - top))

    header_font = QFont("Segoe UI", 8, QFont.Weight.Bold)
    header_h = _header_height(painter, header_font, widths)

    def header_row(top: int) -> int:
        """The heading band, with each name WRAPPED inside its own column.

        Wrapped rather than elided, which is what `_draw_row` does everywhere else.
        Eliding is right for a value -- an ellipsis says "there is more here" and the
        reader can go to the workbook. It is wrong for a heading: "Approved Absent
        days for the We..." names nothing, and these headings are the workbook's own
        wording precisely so the two documents can be read side by side.
        """
        painter.setPen(QColor("#ffffff"))
        painter.setBrush(QColor(f"#{brand.BRAND_DEEP[2:]}"))
        painter.drawRect(QRect(0, top, width, header_h))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setFont(header_font)
        painter.setPen(QColor("#ffffff"))
        left = 0
        for (heading, _weight, align), col_w in zip(MEMBER_COLUMNS, widths):
            flag = (Qt.AlignmentFlag.AlignRight if align == "r"
                    else Qt.AlignmentFlag.AlignLeft)
            painter.drawText(
                QRect(left + 5, top + 3, col_w - 10, header_h - 6),
                int(flag | Qt.AlignmentFlag.AlignBottom | Qt.TextFlag.TextWordWrap),
                heading)
            left += col_w
        return top + header_h

    def department_band(top: int, dept) -> int:
        painter.setPen(QColor("#00000000"))
        painter.setBrush(QColor(f"#{brand.BRAND[2:]}"))
        painter.drawRect(QRect(0, top, width, row_h))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        painter.setPen(QColor("#ffffff"))
        per_head = dept.per_head_average
        expected = sum(_expected_hours(m, standard_hours) for m in dept.members)
        # The band shows a team-level Difference where the workbook's department row
        # leaves N blank. The two are consistent rather than contradictory: the
        # workbook's department row carries no Expected Hours either, so there is
        # nothing there for a gap to be measured against, whereas this band already
        # shows Expected -- and total actual against total expected is exactly the
        # figure a summary page exists to give.
        _draw_row(painter, (
            f"{dept.name}  ({dept.team_count})",
            f"{dept.grand_total:,.2f}", "", "", "",
            f"{expected:,.2f}",
            _signed(dept.grand_total - expected),
            NA if per_head is None else f"{per_head:.2f}",
            f"{dept.billable_hours:,.2f}", f"{dept.nonbillable_hours:,.2f}",
            f"{dept.late_count}" if dept.late_count else "",
        ), widths, top, row_h)
        return top + row_h

    y = header_row(y)

    for dept in report.departments:
        # A band needs at least one of its members with it: a department heading
        # alone at the foot of a page reads as an empty department.
        if y + row_h * 2 > page_bottom - 40:
            writer.newPage()
            y = header_row(0)
        block_top = y
        y = department_band(y, dept)

        painter.setFont(QFont("Segoe UI", 9))
        for member in dept.members:
            if y + row_h > page_bottom - 40:
                box(block_top, y)                 # close this page's box first
                writer.newPage()
                y = header_row(0)
                block_top = y
                y = department_band(y, dept)      # a split table stays labelled
                painter.setFont(QFont("Segoe UI", 9))

            average = member.average
            short = average is not None and average < red_below
            close = average is not None and red_below <= average < clean_from
            if short or close:
                # The workbook's two tiers, in the same colours: red for a real
                # shortfall, amber for the narrow band just below the threshold.
                fill = brand.RED_BG if short else brand.AMBER_BG
                painter.setPen(QColor("#00000000"))
                painter.setBrush(QColor(f"#{fill[2:]}"))
                painter.drawRect(QRect(0, y, width, row_h))
                painter.setBrush(Qt.BrushStyle.NoBrush)

            if short:
                painter.setPen(QColor(f"#{brand.RED_FG[2:]}"))
            elif close:
                painter.setPen(QColor(f"#{brand.AMBER_FG[2:]}"))
            else:
                painter.setPen(QColor("#1a1a1a"))
            _draw_row(painter, (
                member.username,
                f"{member.grand_total:,.2f}", f"{member.regular_days:.2f}",
                f"{member.absent_days:.2f}", f"{member.days_reported:.2f}",
                f"{_expected_hours(member, standard_hours):,.2f}",
                _signed(_difference(member, standard_hours)),
                NA if average is None else f"{average:.2f}",
                f"{member.billable_hours:,.2f}", f"{member.nonbillable_hours:,.2f}",
                # Blank at zero, matching the workbook: a column of noughts hides
                # the handful of rows that actually carry something.
                f"{member.late_count}" if member.late_count else "",
            ), widths, y, row_h)
            y += row_h

        box(block_top, y)
        y += 12
    return y


def _paint_paragraph(painter, text: str, x: int, y: int, width: int,
                     row_gap: int = 4) -> int:
    """Draw wrapped text and return the y below it.

    Wrapped, not elided: an appendix exists to be read in full, and a truncated
    explanation of why somebody's hours are missing is worse than none.
    """
    from PySide6.QtCore import QRect, Qt

    flags = int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
                | Qt.TextFlag.TextWordWrap)
    needed = painter.boundingRect(QRect(x, y, width - x, 10_000), flags, text)
    painter.drawText(QRect(x, y, width - x, needed.height()), flags, text)
    return y + needed.height() + row_gap


def _paint_appendix(painter, writer, report: WeeklyReport, width: int, y: int) -> None:
    """Appendix A: how to read this report.

    There used to be an "Hours at risk" section ahead of this one, listing every
    flagged item. It was removed as noise: it repeated what the workbook's
    Validation and Billable Review sheets already carry in a form somebody can sort
    and filter, while making a management summary read like a bug report. The PDF is
    the summary; the workbook is where the detail is checked.
    """
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont

    page_bottom = writer.pageLayout().paintRectPixels(RESOLUTION).height()

    def break_if_needed(top: int, needed: int) -> int:
        if top + needed > page_bottom:
            writer.newPage()
            return 0
        return top

    writer.newPage()
    y = break_if_needed(0, 70)
    painter.setPen(QColor(f"#{brand.BRAND_DEEP[2:]}"))
    painter.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
    # 38, not 30: at 13pt bold a 30px box clips the descenders.
    painter.drawText(QRect(0, y, width, 38),
                     int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                     "Appendix A - How to read this report")
    y += 46

    for term, meaning in GLOSSARY:
        y = break_if_needed(y, 70)
        painter.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        painter.setPen(QColor("#1a1a1a"))
        y = _paint_paragraph(painter, term, 0, y, width, 3)
        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(QColor("#5a6070"))
        y = _paint_paragraph(painter, meaning, 24, y, width, 10)
