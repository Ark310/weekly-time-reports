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
MARGIN_MM = 12.0

MEMBER_COLUMNS: tuple[tuple[str, float, str], ...] = (
    # (heading, relative width, alignment)
    #
    # No Department column: it repeated the department band's own text on every
    # single row and spent ~17% of the page width doing it, which is what left the
    # remaining columns too narrow and clipping.
    #
    # Column ORDER follows the workbook so the two documents read the same way --
    # Total (H), Total Work days (I), Approved Absent (J), Expected Work Days (K),
    # Expected Hours (L), Difference (N), Average (O), billable split (W, X). The
    # headings are abbreviated because a page is not a spreadsheet: the workbook's
    # "Number of Non Compliant weeks in Past 4 weeks" cannot be a column heading on
    # A4 at a readable size, and Appendix A carries the full wording for every one.
    ("Member", 3.0, "l"),
    ("Total", 1.15, "r"),
    ("Reg", 0.8, "r"),
    ("Abs", 0.8, "r"),
    ("Rep", 0.8, "r"),
    ("Expected", 1.15, "r"),
    ("Diff", 1.0, "r"),
    ("Avg/day", 1.1, "r"),
    ("Billable", 1.15, "r"),
    ("Non-bill", 1.15, "r"),
)

GLOSSARY: tuple[tuple[str, str], ...] = (
    ("Reg - Regular Days",
     "The working-day baseline for the week, normally 4.86, reduced by any public "
     "holiday that applies to the member's location."),
    ("Abs - Absent days",
     "Days lost to recorded leave. A half day counts as 0.5."),
    ("Rep - Days Reported",
     "Regular Days minus Absent, floored at zero. This is the divisor for the "
     "average, so nobody is measured against days they were away."),
    ("Expected",
     "Days Reported multiplied by the standard working day, so approved leave and "
     "holidays lower the expectation rather than making someone look short."),
    ("Diff - Difference",
     "Actual hours minus Expected, so a surplus is positive and only a shortfall "
     "is negative. This is the workbook's column N, on the same sign convention: "
     "positive is good and is never flagged."),
    ("Avg/day",
     "Total hours divided by Days Reported. Shown as N/A when there were no "
     "reportable days at all."),
    ("The red and amber rows",
     "Red is an average more than 0.1 below the threshold; amber is the narrow "
     "band just under it, close enough that chasing it would be noise. Both are a "
     "prompt to look, not a conclusion: hours entered after this report ran do not "
     "appear in it, which on a measured week accounted for every apparent shortfall "
     "but one."),
    ("The boxes",
     "Each team is drawn inside its own box, with the team's own totals on the "
     "shaded band at the top of it. Everything inside a box belongs to that "
     "team."),
    ("Billable / Non-bill",
     "Split from each entry's BILLABLE flag. The DONOT_BILL column is empty on "
     "every row the portal returns and is deliberately unused."),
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
    near_miss = threshold - brand.NEAR_MISS_BAND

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

    def header_row(top: int) -> int:
        painter.setPen(QColor("#ffffff"))
        painter.setBrush(QColor(f"#{brand.BRAND_DEEP[2:]}"))
        painter.drawRect(QRect(0, top, width, row_h))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        _draw_row(painter, [h for h, _, _ in MEMBER_COLUMNS], widths, top, row_h)
        return top + row_h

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
            short = average is not None and average < near_miss
            close = average is not None and near_miss <= average < threshold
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
