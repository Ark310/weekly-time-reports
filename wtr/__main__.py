"""Entry point for `python -m wtr`."""
from __future__ import annotations

import sys

from wtr.cli import main

if __name__ == "__main__":
    sys.exit(main())
