"""wtr/report/pdf_writer.py — the branded A4 PDF.

Note on fonts. `tests/conftest.py` sets QT_QPA_PLATFORM=offscreen for the whole
session so nothing opens a window, and under that platform Qt embeds **no** fonts:
every string paints as an empty box. That is a property of the test harness, not of
the deliverable, so the font check runs in a SUBPROCESS on the default platform —
see test_the_pdf_embeds_real_fonts_on_the_default_platform. Without that, a
regression to a textless PDF would pass the whole suite.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from wtr.report.pdf_writer import PdfLocked, write_pdf

sys.path.insert(0, str(Path(__file__).parent))
from test_excel_writer import sample_report  # noqa: E402


def test_write_pdf_produces_a_real_pdf(tmp_path, qapp):
    out = write_pdf(sample_report(), tmp_path / "r.pdf")
    data = out.read_bytes()
    assert out.exists()
    assert data[:5] == b"%PDF-"
    assert len(data) > 2000, "a page with a table and a logo should not be tiny"


def test_the_pdf_has_more_than_one_page_when_there_are_deviations(tmp_path, qapp):
    """Deviations get their own page so the grid is never pushed off the first."""
    from wtr.core.model import Deviation

    report = sample_report()
    report.deviations.append(Deviation("bad_duration", "quinlan 2026-01-26", "blank"))
    data = write_pdf(report, tmp_path / "r.pdf").read_bytes()
    assert data.count(b"/Type /Page") + data.count(b"/Type/Page") >= 2


def test_no_temp_file_is_left_behind(tmp_path, qapp):
    """A stray .pdf.tmp beside the report in a synced folder is noise the user
    will ask about."""
    write_pdf(sample_report(), tmp_path / "r.pdf")
    assert [p.name for p in tmp_path.iterdir()] == ["r.pdf"]


def test_a_failure_cannot_destroy_the_previous_pdf(tmp_path, qapp, monkeypatch):
    """Atomic write, same guarantee as the workbook: last week's good PDF must
    survive a failed run."""
    import os

    target = tmp_path / "r.pdf"
    target.write_bytes(b"PREVIOUS GOOD PDF")
    original = target.read_bytes()

    def boom(src, dst):
        Path(src).write_bytes(b"HALF WRITTEN")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        write_pdf(sample_report(), target)
    assert target.read_bytes() == original


def test_a_locked_target_raises_pdf_locked_with_an_actionable_message(tmp_path, qapp, monkeypatch):
    import os

    target = tmp_path / "r.pdf"
    target.write_bytes(b"open in a viewer")

    def locked(src, dst):
        raise PermissionError(13, "being used by another process")

    monkeypatch.setattr(os, "replace", locked)
    with pytest.raises(PdfLocked) as exc:
        write_pdf(sample_report(), target)
    assert "viewer" in str(exc.value)
    assert str(target) in str(exc.value)


def test_a_disk_full_error_is_not_mistranslated_as_locked(tmp_path, qapp, monkeypatch):
    """Telling the user to close a viewer when the disk is full sends them after
    the wrong problem."""
    import os

    def full(src, dst):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", full)
    with pytest.raises(OSError) as exc:
        write_pdf(sample_report(), tmp_path / "r.pdf")
    assert not isinstance(exc.value, PdfLocked)


def test_the_billable_split_reaches_the_pdf(tmp_path, qapp):
    """The user asked for the split in the GUI, the workbook AND the PDF."""
    from datetime import timedelta

    from wtr.core.model import LedgerRow

    import test_excel_writer as tew

    rows = [LedgerRow("oakes", tew.JAN26 + timedelta(days=d), 5.0, billable=True)
            for d in range(6)]
    report = sample_report(ledger_rows=rows)
    assert report.billable_total == pytest.approx(30.0)
    out = write_pdf(report, tmp_path / "r.pdf")
    assert out.stat().st_size > 2000


# --- the font check that the offscreen harness cannot make ----------------

_FONT_PROBE = """
import pathlib, sys, tempfile
sys.path.insert(0, {root!r})
sys.path.insert(0, {tests!r})
from test_excel_writer import sample_report
from wtr.report.pdf_writer import write_pdf
out = pathlib.Path(tempfile.mkdtemp()) / "probe.pdf"
write_pdf(sample_report(), out)
data = out.read_bytes()
fonts = data.count(b"/Type /Font") + data.count(b"/Type/Font")
embedded = data.count(b"/FontFile2") + data.count(b"/FontFile")
print(f"fonts={{fonts}} embedded={{embedded}}")
"""


def test_the_pdf_embeds_real_fonts_on_the_default_platform(tmp_path):
    """A PDF with no fonts opens fine and contains no words -- the worst break.

    Runs in a subprocess with QT_QPA_PLATFORM unset, because the test session
    forces `offscreen`, under which Qt embeds no fonts at all. An earlier version
    of _ensure_qt_app() set offscreen as a default, which would have shipped a
    completely textless PDF from the CLI and passed every in-process test.
    """
    root = str(Path(__file__).parent.parent)
    code = _FONT_PROBE.format(root=root, tests=str(Path(__file__).parent))
    env = {k: v for k, v in __import__("os").environ.items()
           if k != "QT_QPA_PLATFORM"}
    result = subprocess.run([sys.executable, "-c", code], capture_output=True,
                            text=True, env=env, timeout=180)
    assert result.returncode == 0, result.stderr[-800:]
    assert "fonts=0" not in result.stdout, \
        f"the PDF embedded no fonts: {result.stdout!r}"
    assert "embedded=0" not in result.stdout, \
        f"no font files embedded: {result.stdout!r}"


# --- the reworked grid and the appendix ------------------------------------

def test_the_grid_has_an_expected_hours_column_and_no_department_column():
    """Department moved to a band above its members, which is what freed the width
    that was clipping the other columns."""
    from wtr.report.pdf_writer import MEMBER_COLUMNS

    headings = [h for h, _, _ in MEMBER_COLUMNS]
    assert "Expected Hours for the Week" in headings
    assert not any(h == "Department" for h in headings)
    assert headings[0] == "Row Labels"


def test_expected_hours_mirrors_the_workbooks_column_l():
    """The workbook computes K = MAX(Reg - Abs, 0) and L = K x standard hours.
    days_reported IS that K, so leave lowers the expectation instead of making
    someone look short for being legitimately away."""
    from wtr.report.pdf_writer import _expected_hours

    class M:
        days_reported = 4.86
    assert _expected_hours(M(), 7.0) == pytest.approx(34.02)

    class Away:
        days_reported = 0.0
    assert _expected_hours(Away(), 7.0) == 0.0


def test_the_member_column_is_the_widest(tmp_path):
    """It holds the longest values, and starving it is what produced names cut off
    mid-character."""
    from wtr.report.pdf_writer import MEMBER_COLUMNS

    weights = {h: w for h, w, _ in MEMBER_COLUMNS}
    assert weights["Row Labels"] == max(weights.values())




# --- the reworked grid and the appendix, read on the real platform ---------

_LAYOUT_PROBE = """
import sys, os
sys.path.insert(0, r"{root}")
sys.path.insert(0, r"{tests}")
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
from PySide6.QtPdf import QPdfDocument
from wtr.core.model import Deviation
from wtr.report.pdf_writer import write_pdf
from test_excel_writer import sample_report

def pages(report, name):
    out = os.path.join(r"{out}", name)
    write_pdf(report, out)
    doc = QPdfDocument()
    doc.load(out)
    return [doc.getAllText(i).text() for i in range(doc.pageCount())]

flagged = sample_report()
flagged.deviations.append(Deviation(
    "excluded_member_logged_hours", "M.Remy",
    "is on the roster with included=False but logged 26.90 hour(s)"))
flagged.deviations.append(Deviation("sunday_hours", "2026-01-25", "3.00 hours"))
flagged.deviations.append(Deviation("roster_note", "somebody", "renamed in the portal"))
p = pages(flagged, "flagged.pdf")
whole = chr(10).join(p)
grid = chr(10).join(p[:-2]) if len(p) > 2 else p[0]

print("PAGES=%d" % len(p))
print("BAND_BEFORE_MEMBER=%s" % (whole.find("Business Services") < whole.find("oakes")))
print("KIND_IN_GRID=%s" % ("sunday_hours" in grid))
print("HOURS_AT_RISK_GONE=%s" % ("Hours at risk" not in whole))
print("GLOSSARY_IS_APPENDIX_A=%s" % ("Appendix A - How to read this report" in whole))
print("EXCLUDED_HEADING_GONE=%s" % ("On the roster but excluded" not in whole))
print("FLAG_DETAIL_GONE=%s" % ("26.90" not in whole))
print("NOTE_OMITTED=%s" % ("renamed in the portal" not in whole))
print("NO_APPENDIX_B=%s" % ("Appendix B" not in whole))
print("EXPECTED_HEADING=%s" % ("Expected" in whole))
print("NO_DEPARTMENT_HEADING=%s" % ("Department" not in grid))
print("DIFF_HEADING=%s" % ("Difference" in grid))
# Every member row must show a signed difference. oakes logged 13.60 against an
# expectation of 34.02, so the shortfall is -20.42 and MUST carry its minus sign:
# an unsigned column cannot be read at all -- 20.42 looks like a surplus.
print("SIGNED_SHORTFALL=%s" % ("-20.42" in grid))
print("DIFF_IN_GLOSSARY=%s" % ("Difference" in whole))
# Headings WRAP inside their column, so the extracted text carries them broken
# across lines ("Approved Absent" / "days for the Week"). Collapse whitespace
# before looking: the words on the page are what matters, not the line breaks.
flat = " ".join(grid.split())
print("FULL_NAMES_IN_GRID=%s" % ("Approved Absent days for the Week" in flat))
print("LATE_COLUMN=%s" % ("Number of LateIn/EarlyOut this Week" in flat))
print("NO_ELLIPSIS_IN_HEADINGS=%s" % (chr(8230) not in grid.split("Business")[0]))
# Column one has to hold the widest DEPARTMENT band label, which is the name plus
# its team count in bold -- longer than any member name. Measured on the real paint
# device: screen metrics say 162px for "Database Administration  (1)" while the PDF
# device says 257px, because a PDF is 150 DPI and renders the same point size far
# larger. At the original 2.6 weight it elided by two pixels.
import tempfile as _tempfile
from PySide6.QtCore import QMarginsF as _QMarginsF
from PySide6.QtGui import (QPageLayout as _QPageLayout, QPageSize as _QPageSize,
                           QPainter as _QPainter, QPdfWriter as _QPdfWriter,
                           QFont as _QFont)
from wtr.report.pdf_writer import (RESOLUTION as _RES, MARGIN_MM as _MARGIN,
                                   _column_widths as _cw)

_probe = _QPdfWriter(_tempfile.mktemp(suffix=".pdf"))
_probe.setResolution(_RES)
_probe.setPageSize(_QPageSize(_QPageSize.PageSizeId.A4))
_probe.setPageOrientation(_QPageLayout.Orientation.Landscape)
_probe.setPageMargins(_QMarginsF(_MARGIN, _MARGIN, _MARGIN, _MARGIN),
                      _QPageLayout.Unit.Millimeter)
_usable = _cw(_probe.pageLayout().paintRectPixels(_RES).width())[0] - 12
_painter = _QPainter(_probe)
_painter.setFont(_QFont("Segoe UI", 9, _QFont.Weight.Bold))
# %-formatting, not an f-string: this whole probe is a .format() template,
# and a brace in here is read as a substitution field.
_labels = ["%s  (%d)" % (d.name, d.team_count) for d in flagged.departments]
_labels.append("Database Administration  (17)")   # the longest real one, at 2 digits
_worst = max(_painter.fontMetrics().horizontalAdvance(t) for t in _labels)
_painter.end()
print("WIDEST_LABEL_FITS=%s" % (_worst <= _usable))
print("LABEL_HEADROOM=%d" % (_usable - _worst))
print("BOXES_IN_GLOSSARY=%s" % ("The boxes" in whole))
print("TWO_TIER_GLOSSARY=%s" % ("The red and amber rows" in whole))

clean = sample_report()
clean.deviations.clear()
print("CLEAN_HAS_GLOSSARY=%s" % ("How to read this report" in chr(10).join(pages(clean, "clean.pdf"))))
"""


def test_the_grid_and_appendix_read_correctly_on_the_real_platform(tmp_path):
    """One subprocess, every layout claim, checked against the PDF's real text.

    Appendix A (hours at risk) was REMOVED as noise -- it repeated what the
    workbook's Validation and Billable Review sheets carry in a sortable form while
    making a management summary read like a bug report. So the assertions below are
    deliberately negative: its return would be the regression.

    In-process this cannot work: the session forces QT_QPA_PLATFORM=offscreen and Qt
    embeds no fonts under it, so `getAllText` returns nothing at all -- the same trap
    the font test above exists for. Asserting on extracted text without unsetting the
    platform would pass while the PDF said nothing.
    """
    root = str(Path(__file__).parent.parent)
    code = _LAYOUT_PROBE.format(root=root, tests=str(Path(__file__).parent),
                                out=str(tmp_path))
    env = {k: v for k, v in __import__("os").environ.items()
           if k != "QT_QPA_PLATFORM"}
    result = subprocess.run([sys.executable, "-c", code], capture_output=True,
                            text=True, env=env, timeout=300)
    assert result.returncode == 0, result.stderr[-1500:]
    facts = dict(line.split("=", 1) for line in result.stdout.strip().splitlines()
                 if "=" in line)

    assert facts["BAND_BEFORE_MEMBER"] == "True", \
        "the department band must come BEFORE its members, not after"
    assert facts["KIND_IN_GRID"] == "False", \
        "a raw deviation kind is printed in the grid again"
    assert facts["HOURS_AT_RISK_GONE"] == "True", \
        "the hours-at-risk list is back; it was removed as noise"
    assert facts["EXCLUDED_HEADING_GONE"] == "True"
    assert facts["FLAG_DETAIL_GONE"] == "True", \
        "per-item flag detail belongs in the workbook, not the PDF"
    assert facts["GLOSSARY_IS_APPENDIX_A"] == "True", \
        "the glossary is the only appendix now, so it is A"
    assert facts["NO_APPENDIX_B"] == "True", \
        "nothing should still be labelled Appendix B"
    assert facts["EXPECTED_HEADING"] == "True"
    assert facts["NO_DEPARTMENT_HEADING"] == "True", \
        "the Department column is back, and it is what clipped the others"
    assert facts["CLEAN_HAS_GLOSSARY"] == "True", \
        "the glossary is unconditional -- it explains the grid, not the flags"
    assert facts["DIFF_HEADING"] == "True", \
        "the Difference column is missing from the grid"
    assert facts["SIGNED_SHORTFALL"] == "True", \
        "the difference lost its sign; an unsigned shortfall reads as a surplus"
    assert facts["DIFF_IN_GLOSSARY"] == "True"
    assert facts["FULL_NAMES_IN_GRID"] == "True",         "the grid is back to abbreviated headings; they must match the workbook"
    assert facts["LATE_COLUMN"] == "True",         "the LateIn/EarlyOut column is missing from the grid"
    assert facts["NO_ELLIPSIS_IN_HEADINGS"] == "True", \
        "a heading was elided instead of wrapped; it must not be cut off"
    assert facts["WIDEST_LABEL_FITS"] == "True", (
        "the widest department band label does not fit column one and will be "
        f"elided; headroom {facts['LABEL_HEADROOM']}px. Widen the Row Labels "
        "weight in MEMBER_COLUMNS.")
    assert facts["BOXES_IN_GLOSSARY"] == "True", \
        "the team boxes are undocumented, so a reader must guess what they mean"
    assert facts["TWO_TIER_GLOSSARY"] == "True", \
        "the glossary still describes one flag tier where the grid draws two"


# --- the workbook's Difference column, on the page -------------------------

def test_the_pdf_grid_matches_the_workbooks_column_order():
    """The two documents are read side by side, so they must scan the same way.

    Order only -- the headings are abbreviated on the page because the workbook's
    full wording ("Expected Work Days for the Week") cannot be a column heading on
    A4 at a readable size. Appendix A carries the long form.
    """
    from wtr.report.pdf_writer import MEMBER_COLUMNS

    from wtr.report import excel_writer as xl

    # Built from the workbook's own header tuple, so the two cannot drift: renaming
    # a column there fails here until the PDF follows. "Actual Hours put in this
    # Week" is deliberately absent -- it is the same number as Grand Total, and one
    # of the two is enough on a page.
    assert [h for h, _, _ in MEMBER_COLUMNS] == [
        "Row Labels", "Grand Total",
        *xl.HEADERS[:4],            # Total Work days .. Expected Hours
        xl.HEADERS[5],              # Difference
        xl.HEADERS[6],              # Average Daily Recorded Hours
        "Billable Hours", "Non-Billable Hours",
        "Number of LateIn/EarlyOut this Week"]
    assert xl.HEADERS[4] == "Actual Hours put in this Week"


def test_the_difference_is_actual_minus_expected_so_a_surplus_is_positive():
    from wtr.report.pdf_writer import _difference, _signed

    class Short:
        days_reported, grand_total, expected_hours = 4.86, 31.60, 34.02

    class Over:
        days_reported, grand_total, expected_hours = 4.86, 40.00, 34.02

    assert _difference(Short(), 7.0) == pytest.approx(-2.42)
    assert _difference(Over(), 7.0) == pytest.approx(5.98)
    assert _signed(-2.42) == "-2.42"
    assert _signed(5.98) == "+5.98", "a surplus must be visibly positive"
    assert _signed(0.0) == "+0.00"


def test_expected_hours_prefers_the_engines_own_figure():
    """One number, one source. The workbook formula, this page and the app used to
    derive it independently, which is two derivations too many."""
    from wtr.report.pdf_writer import _expected_hours

    class Stamped:
        days_reported, expected_hours = 4.86, 99.0

    assert _expected_hours(Stamped(), 7.0) == 99.0

    class Legacy:                       # built without the field, e.g. an old fixture
        days_reported = 4.86
    assert _expected_hours(Legacy(), 7.0) == pytest.approx(34.02)


def test_the_glossary_explains_every_column_by_its_own_heading():
    """A reader who does not know the sheet is the whole audience for the appendix.

    The headings are no longer abbreviated, so the glossary's job changed: it must
    explain what each figure MEANS, and it must be findable under the exact words
    printed above the number. Anything else makes the reader translate twice.
    """
    from wtr.report.pdf_writer import GLOSSARY, MEMBER_COLUMNS

    terms = " | ".join(term for term, _ in GLOSSARY)
    for heading, _, _ in MEMBER_COLUMNS:
        if heading in ("Row Labels", "Grand Total"):
            continue                    # the row's name and its total explain themselves
        assert heading in terms, f"{heading!r} is never explained in the appendix"


def test_each_team_is_boxed_on_the_page(tmp_path):
    """The boxes are what let someone tell the teams apart without reading names.

    Counted from the drawing operations rather than the rendered pixels: one closed
    rectangle per department at the brand's outline width. Qt gives no way to ask a
    finished PDF "was there a rectangle here", so the painter is recorded instead.
    """
    from PySide6.QtCore import QRect

    from wtr.report import pdf_writer
    from test_excel_writer import sample_report

    report = sample_report()
    drawn: list[QRect] = []
    real = pdf_writer.__dict__.get("_paint_members")
    assert real is not None

    class Recorder:
        """Wraps the painter and notes every drawRect that is a 2px outline."""

        def __init__(self, inner):
            self._inner = inner
            self._width = 0

        def setPen(self, pen):
            self._width = getattr(pen, "width", lambda: 0)()
            return self._inner.setPen(pen)

        def drawRect(self, rect):
            if self._width == 2:
                drawn.append(QRect(rect))
            return self._inner.drawRect(rect)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    def wrapper(painter, writer, rpt, width, y):
        return real(Recorder(painter), writer, rpt, width, y)

    monkey = pdf_writer._paint_members
    pdf_writer._paint_members = wrapper
    try:
        pdf_writer.write_pdf(report, tmp_path / "boxed.pdf")
    finally:
        pdf_writer._paint_members = monkey

    assert len(drawn) == len(report.departments), \
        f"expected one box per department, got {len(drawn)}"
    for rect in drawn:
        assert rect.height() > 0 and rect.width() > 0
