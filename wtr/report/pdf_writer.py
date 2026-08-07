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
    ("Member", 2.4, "l"),
    ("Department", 1.9, "l"),
    ("Total", 1.0, "r"),
    ("Reg", 0.8, "r"),
    ("Abs", 0.8, "r"),
    ("Rep", 0.8, "r"),
    ("Avg/day", 1.1, "r"),
    ("Billable", 1.1, "r"),
    ("Non-bill", 1.1, "r"),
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
    _paint_deviations(painter, writer, report, width, y)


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


def _paint_members(painter, writer, report: WeeklyReport, width: int, y: int) -> int:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont

    page_bottom = writer.pageLayout().paintRectPixels(RESOLUTION).height()
    widths = _column_widths(width)
    row_h = 26
    threshold = (report.settings_used.red_threshold
                 if report.settings_used is not None else 7.0)

    def header_row(top: int) -> int:
        painter.setPen(QColor("#ffffff"))
        painter.setBrush(QColor(f"#{brand.BRAND_DEEP[2:]}"))
        painter.drawRect(QRect(0, top, width, row_h))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        left = 0
        for (heading, _, align), col_w in zip(MEMBER_COLUMNS, widths):
            flag = (Qt.AlignmentFlag.AlignRight if align == "r"
                    else Qt.AlignmentFlag.AlignLeft)
            painter.drawText(QRect(left + 6, top, col_w - 12, row_h),
                             int(flag | Qt.AlignmentFlag.AlignVCenter), heading)
            left += col_w
        return top + row_h

    y = header_row(y)
    painter.setFont(QFont("Segoe UI", 9))

    for dept in report.departments:
        for member in dept.members:
            if y + row_h > page_bottom - 40:
                writer.newPage()
                y = 0
                y = header_row(y)
                painter.setFont(QFont("Segoe UI", 9))

            average = member.average
            flagged = average is not None and average < threshold
            if flagged:
                painter.setPen(QColor("#00000000"))
                painter.setBrush(QColor(f"#{brand.RED_BG[2:]}"))
                painter.drawRect(QRect(0, y, width, row_h))
                painter.setBrush(Qt.BrushStyle.NoBrush)

            values = (
                member.username, member.department,
                f"{member.grand_total:,.2f}", f"{member.regular_days:.2f}",
                f"{member.absent_days:.2f}", f"{member.days_reported:.2f}",
                NA if average is None else f"{average:.2f}",
                f"{member.billable_hours:,.2f}", f"{member.nonbillable_hours:,.2f}",
            )
            painter.setPen(QColor(f"#{brand.RED_FG[2:]}") if flagged
                           else QColor("#1a1a1a"))
            left = 0
            for value, (_, _, align), col_w in zip(values, MEMBER_COLUMNS, widths):
                flag = (Qt.AlignmentFlag.AlignRight if align == "r"
                        else Qt.AlignmentFlag.AlignLeft)
                painter.drawText(QRect(left + 6, y, col_w - 12, row_h),
                                 int(flag | Qt.AlignmentFlag.AlignVCenter), value)
                left += col_w
            y += row_h

        # Department subtotal
        painter.setPen(QColor("#d8dbe6"))
        painter.drawLine(0, y, width, y)
        painter.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        painter.setPen(QColor(f"#{brand.BRAND_DEEP[2:]}"))
        per_head = dept.per_head_average
        values = (f"{dept.name} ({dept.team_count})", "",
                  f"{dept.grand_total:,.2f}", "", "", "",
                  NA if per_head is None else f"{per_head:.2f}",
                  f"{dept.billable_hours:,.2f}", f"{dept.nonbillable_hours:,.2f}")
        left = 0
        for value, (_, _, align), col_w in zip(values, MEMBER_COLUMNS, widths):
            flag = (Qt.AlignmentFlag.AlignRight if align == "r"
                    else Qt.AlignmentFlag.AlignLeft)
            painter.drawText(QRect(left + 6, y, col_w - 12, row_h),
                             int(flag | Qt.AlignmentFlag.AlignVCenter), value)
            left += col_w
        y += row_h + 10
        painter.setFont(QFont("Segoe UI", 9))
    return y


def _paint_deviations(painter, writer, report: WeeklyReport, width: int, y: int) -> None:
    """Every deviation, never a truncated subset.

    The live runs produced 94-111 of these, including people whose hours were
    silently excluded from every department total. A PDF that quietly showed the
    first ten would let a wrong report be emailed to a manager.
    """
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QColor, QFont

    if not report.deviations:
        return

    page_bottom = writer.pageLayout().paintRectPixels(RESOLUTION).height()
    row_h = 20

    writer.newPage()
    y = 0
    painter.setPen(QColor(f"#{brand.BRAND_DEEP[2:]}"))
    painter.setFont(QFont("Segoe UI", 13, QFont.Weight.Bold))
    painter.drawText(QRect(0, y, width, 30),
                     int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop),
                     f"Deviations ({len(report.deviations)})")
    y += 38

    painter.setFont(QFont("Segoe UI", 8))
    for deviation in report.deviations:
        if y + row_h > page_bottom:
            writer.newPage()
            y = 0
        painter.setPen(QColor("#8a6a4a"))
        painter.drawText(QRect(0, y, int(width * 0.20), row_h),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         deviation.kind)
        painter.setPen(QColor("#1a1a1a"))
        painter.drawText(QRect(int(width * 0.20), y, int(width * 0.22), row_h),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         deviation.subject)
        painter.setPen(QColor("#5a6070"))
        painter.drawText(QRect(int(width * 0.42), y, int(width * 0.58), row_h),
                         int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                         deviation.detail)
        y += row_h
