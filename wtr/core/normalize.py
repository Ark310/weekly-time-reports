"""Coerce raw portal values into engine types. Pure stdlib."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime

from wtr.core.model import Deviation, LedgerRow, RosterEntry

REQUIRED_COLUMNS = ("UserName", "DURATION", "TASK_DATE")


def parse_task_date(raw: str) -> date:
    """Parse the portal's TASK_DATE, e.g. '2026-01-31T00:00:00'.

    Raises ValueError on anything else — a silently-wrong date would land hours in
    the wrong week, which is worse than failing loudly.
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("empty TASK_DATE")
    return datetime.fromisoformat(text).date()


def parse_duration(raw: object) -> float | None:
    """Return the duration as a float, or None when it cannot be read."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def build_alias_map(roster: Iterable[RosterEntry]) -> dict[str, str]:
    """Map every known spelling (lowercased) to its canonical username."""
    amap: dict[str, str] = {}
    for entry in roster:
        amap[entry.username.lower()] = entry.username
        for alias in entry.aliases:
            amap[alias.lower()] = entry.username
    return amap


def resolve_user(raw: str, alias_map: Mapping[str, str]) -> str | None:
    return alias_map.get((raw or "").strip().lower())


_BILLABLE_TRUE = {"yes", "y", "true", "1"}
_BILLABLE_FALSE = {"no", "n", "false", "0"}


def _billable_flag(
    record: Mapping[str, object], user: str, day: date,
) -> tuple[bool, Deviation | None]:
    """Read the export's BILLABLE column into a bool, flagging anything else.

    Values observed on a real 38,659-row export are exactly YES (15,419) and NO
    (23,240). An unrecognised value defaults to **non-billable** and is reported:
    guessing billable would inflate a figure someone may bill against, so the
    conservative side is the only safe default.

    DONOT_BILL is deliberately ignored -- it is empty on every row of a real
    export. CategoryBillable is also ignored: it disagrees with BILLABLE on 1,158
    rows and looks like a category default rather than the per-entry truth.
    """
    if "BILLABLE" not in record:
        # The COLUMN is absent, not the value. Observed exports have carried 14,
        # 16 and 18 columns, so an older variant may genuinely lack it -- and
        # flagging every one of 38,659 rows for a missing column would bury every
        # real finding. The absence is reported once, by the caller.
        return False, None
    raw = record.get("BILLABLE")
    text = str(raw).strip().lower() if raw is not None else ""
    if text in _BILLABLE_TRUE:
        return True, None
    if text in _BILLABLE_FALSE:
        return False, None
    return False, Deviation(
        "bad_billable", f"{user} {day.isoformat()}",
        f"unreadable BILLABLE {str(raw)!r}; counted as non-billable")


def rows_from_dicts(
    records: Iterable[Mapping[str, object]],
) -> tuple[list[LedgerRow], list[Deviation]]:
    """Turn CSV dict records into LedgerRows, collecting anything questionable.

    Reads by header NAME, never by position: observed exports have had 14, 16 and 18
    columns with differing extras (Department, Team_Lead, Column1).

    A row with an unreadable DURATION is kept at 0.0 hours and flagged — dropping it
    would quietly shrink someone's total. A row with no user or no date cannot be
    placed at all, so it is flagged and skipped.

    CONTRACT: every record must carry the same keys. Only the first record is checked
    for the required columns, because the intended caller is `csv.DictReader`, which
    derives keys from one header row and so cannot produce a heterogeneous batch. That
    single check catches the real failure — an export that dropped a column entirely —
    with one clear error instead of thousands of per-row deviations. Validating every
    record was considered and rejected: it would let one sparse hand-built dict abort
    an otherwise good 36,000-row run, and a missing key already degrades safely into
    the same visible deviation as a blank value, so no number can be lost either way.
    """
    records = list(records)
    rows: list[LedgerRow] = []
    deviations: list[Deviation] = []

    if records and "BILLABLE" not in records[0]:
        # Once, not per row. Every hour counts as non-billable in this case, which
        # is visible in the split rather than silent -- but the operator needs to
        # know the column was absent rather than every entry being genuinely
        # non-billable.
        deviations.append(Deviation(
            "missing_billable_column", "export",
            "the export has no BILLABLE column; every hour is counted as "
            "non-billable and the billable split will read 0.00"))

    if not records:
        # The required-column check below sits inside the record loop, so an
        # empty export never trips it: no error, no deviation, and every
        # roster member downstream renders a plausible-looking M=0.00, R=1,
        # S=0.00 — the escalation column flagging the entire company. Report
        # it rather than raising, consistent with how every other unusable
        # row in this module degrades into a visible deviation instead of a
        # dropped number.
        deviations.append(Deviation(
            "empty_export", "ledger export",
            "0 records in the export; every roster member would render as 0.00 "
            "hours with no leave applied — check the session, filters and date range"))
        return rows, deviations

    checked_columns = False
    for index, record in enumerate(records, start=2):   # start=2: row 1 is the header
        if not checked_columns:
            missing = [c for c in REQUIRED_COLUMNS if c not in record]
            if missing:
                raise KeyError(f"ledger export is missing required column(s): {missing}")
            checked_columns = True

        user = str(record.get("UserName") or "").strip()
        if not user:
            deviations.append(Deviation("missing_user", f"row {index}", "blank UserName; row skipped"))
            continue

        try:
            day = parse_task_date(str(record.get("TASK_DATE") or ""))
        except ValueError as exc:
            deviations.append(
                Deviation("bad_task_date", f"{user} row {index}", f"{exc}; row skipped"))
            continue

        duration = parse_duration(record.get("DURATION"))
        if duration is None:
            raw = record.get("DURATION")
            if raw is None or not str(raw).strip():
                # Measured on a full YTD export (39,549 rows, 2026-08-12): 77 rows
                # have an unreadable DURATION and **all 77 are the empty string** --
                # no junk text, no odd formats. Every one is otherwise a complete
                # entry, with Client, TimeTask, TimeDesc and SupportId all filled.
                # And **no row anywhere stores 0.0**, so empty does not mean "zero
                # hours", it means the hours were never typed in.
                #
                # Calling that "unreadable" sent the operator looking for a parser
                # or export problem that does not exist. It is a person to ask.
                deviations.append(Deviation(
                    "missing_duration", f"{user} {day.isoformat()}",
                    "no hours recorded on an otherwise complete entry. Counted as "
                    "0.0, so this person's total is understated until the entry is "
                    "filled in."))
            else:
                deviations.append(Deviation(
                    "bad_duration", f"{user} {day.isoformat()}",
                    f"DURATION {raw!r} is not a number; counted as 0.0"))
            duration = 0.0

        billable, billable_dev = _billable_flag(record, user, day)
        if billable_dev is not None:
            deviations.append(billable_dev)
        rows.append(LedgerRow(user=user, day=day, duration=duration,
                              billable=billable))

    return rows, deviations
