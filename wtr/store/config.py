"""Non-secret settings at ~/.contoso/wtr_settings.json.

Follows the pattern the Incident Report Scraper established. No password ever
lands here -- that lives in the Windows keyring (wtr.store.creds).
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULTS: dict = {
    "portal_url": "https://portal.contoso.example",
    "username": None,
    "output_root": None,
    "headless": True,
    "regular_days_baseline": 4.86,
    "standard_hours": 7.0,
    "half_day_weight": 0.5,
    "red_threshold": 6.9,
    "holiday_locations": ["Offshore", "Karachi"],
    # Email. Recipients are ordinary config, not secrets -- no password is ever
    # stored for email, because Outlook sends through the user's own authenticated
    # profile.
    "email_recipients": [],
    # A SECOND list, on purpose. The weekly task and the test button must not share
    # one: with a single list every test send goes to the whole team, and testing
    # safely means editing the saved list and remembering to put it back.
    "email_schedule_recipients": [],
    "email_subject": None,
    "email_sender": None,
    "email_schedule_day": "MON",
    "email_schedule_time": "09:00",
}
_SECRET_HINTS = ("password", "pass", "secret", "token", "key")


def config_path() -> Path:
    return Path.home() / ".contoso" / "wtr_settings.json"


def _is_secret(name: str) -> bool:
    return any(hint in name.lower() for hint in _SECRET_HINTS)


def load(path: Path | None = None) -> dict:
    """Return settings, defaults filled in. A corrupt file falls back silently.

    Any key that looks like a secret is dropped on the way in too -- a save()
    written by an older version, or a hand-edited file, must not resurrect a
    secret into the running config.
    """
    target = Path(path) if path else config_path()
    cfg = dict(DEFAULTS)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return cfg
    cfg.update({k: v for k, v in data.items() if not _is_secret(k)})
    return cfg


def save(cfg: dict, path: Path | None = None) -> Path:
    """Write settings, dropping anything that looks like a secret."""
    target = Path(path) if path else config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    clean = {k: v for k, v in {**DEFAULTS, **cfg}.items() if not _is_secret(k)}
    target.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
    return target
