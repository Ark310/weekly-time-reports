from __future__ import annotations

import ast
from pathlib import Path

FORBIDDEN = {
    "openpyxl", "playwright", "PySide6", "keyring", "requests",
    "httpx", "pandas", "urllib", "socket", "sqlite3",
}
CORE = Path(__file__).resolve().parent.parent / "wtr" / "core"


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_core_imports_only_stdlib_and_itself():
    offenders = {}
    for py in CORE.rglob("*.py"):
        bad = _imported_roots(py) & FORBIDDEN
        if bad:
            offenders[py.name] = sorted(bad)
    assert offenders == {}, f"wtr/core must stay pure, found: {offenders}"


def test_core_does_no_file_io():
    """open()/Path.read_* have no place in the pure core."""
    offenders = {}
    for py in CORE.rglob("*.py"):
        src = py.read_text(encoding="utf-8")
        hits = [tok for tok in ("open(", "read_text", "write_text", "read_bytes")
                if tok in src]
        if hits:
            offenders[py.name] = hits
    assert offenders == {}, f"wtr/core must not touch the filesystem: {offenders}"
