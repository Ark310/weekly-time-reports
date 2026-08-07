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
