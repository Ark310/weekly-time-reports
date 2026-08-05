"""Static asset resolution -- works from source and from a PyInstaller bundle.

The user supplies the logo themselves; the app must run before they do, so
logo_path() returns None when nothing is present rather than raising.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Ordered, deterministic candidates for the header logo -- never filesystem
# or glob order, which differs by machine and would make the header depend
# on where the app happens to run. The user supplied assets/brand-logo.png;
# contoso_logo.png and a couple of generic spellings are tolerated too, so a
# later rename or swap does not silently drop the logo back to text.
LOGO_CANDIDATES: tuple[str, ...] = (
    "brand-logo.png",
    "contoso_logo.png",
    "contoso-logo.png",
    "logo.png",
)


def assets_dir() -> Path:
    """The assets folder, resolved relative to the package -- or to
    sys._MEIPASS when frozen by PyInstaller, since a packaged exe unpacks
    its data files into a temporary bundle directory rather than leaving
    them next to the source tree."""
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "assets"
    return Path(__file__).resolve().parent.parent.parent / "assets"


def logo_path() -> Path | None:
    """The first LOGO_CANDIDATES entry that exists, or None if none do."""
    base = assets_dir()
    for name in LOGO_CANDIDATES:
        candidate = base / name
        if candidate.is_file():
            return candidate
    return None
