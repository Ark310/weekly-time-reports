"""Shared table helpers for the portal's Angular data tables.

Two hard-won rules from recon:

1. Pager labels differ per page. All three pages key on the `title` attribute,
   but the leaves table's next button is title="Next page" while the holidays
   and users tables use title="Next". A single shared assumption breaks on the
   leaves page.

   These values were VERIFIED AGAINST THE LIVE PORTAL, not taken from the recon
   notes, which recorded the leaves pager as aria-label="Next page". On the live
   page `aria-label` is null and the attribute is `title` — the label text was
   right, the attribute was wrong. Keying on aria-label matched zero buttons, so
   pagination stopped after page one and the 819-record leaves table silently
   yielded its first 100 rows. Do not "restore" any of these from the recon doc.
2. Read cells by HEADER NAME, never by position. Ledger exports have appeared
   with 14, 16 and 18 columns and differing extras.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


def header_index(headers: Sequence[str]) -> dict[str, int]:
    """Map trimmed header text to its 0-based column index."""
    return {str(h).strip(): i for i, h in enumerate(headers) if str(h).strip()}


def cell(row: Sequence[str], index: Mapping[str, int], name: str,
         default: str = "") -> str:
    """Read one cell by header name. Returns `default` if absent or short."""
    i = index.get(name)
    if i is None or i >= len(row):
        return default
    value = row[i]
    return str(value).strip() if value is not None else default


@dataclass(frozen=True)
class PagerSelectors:
    """How one page's pagination buttons are labelled."""

    next_label: str
    by: str          # "aria-label" or "title"

    def selector(self) -> str:
        return f'button[{self.by}="{self.next_label}"]'


LEAVES_PAGER = PagerSelectors(next_label="Next page", by="title")
USERS_PAGER = PagerSelectors(next_label="Next", by="title")
HOLIDAYS_PAGER = PagerSelectors(next_label="Next", by="title")
