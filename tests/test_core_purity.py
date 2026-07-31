from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parent.parent / "wtr" / "core"
IO_METHODS = {"open", "read_text", "write_text", "read_bytes", "write_bytes", "listdir", "stat"}
EXPECTED_MODULES = {"model.py", "normalize.py", "calendar.py", "absence.py", "metrics.py"}


def _core_modules() -> list[Path]:
    """The wtr/core modules both purity guards walk.

    If CORE resolved to a missing or empty directory (a Phase 3 packaging move
    to src/, for instance) rglob("*.py") would yield nothing and both guards
    would pass vacuously with offenders == {}. Asserting the expected modules
    were actually found keeps a moved or renamed package from silently
    disarming the gate the rest of the architecture rests on.
    """
    modules = list(CORE.rglob("*.py"))
    found = {p.name for p in modules}
    assert found >= EXPECTED_MODULES, (
        f"expected core modules not found under {CORE}: "
        f"missing {EXPECTED_MODULES - found}; guard would pass vacuously")
    return modules


def test_core_modules_guard_fails_loudly_when_expected_modules_are_missing(
    tmp_path, monkeypatch,
):
    """Prove the vacuous-pass gap actually closes.

    Point CORE at a directory that exists but holds none of the expected
    modules (the shape a src/ packaging move would take) and confirm
    _core_modules refuses to let the guards run against nothing.
    """
    empty = tmp_path / "moved_core"
    empty.mkdir()
    monkeypatch.setattr(sys.modules[__name__], "CORE", empty)
    with pytest.raises(AssertionError, match="missing"):
        _core_modules()


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def _allowed_roots() -> set[str]:
    """Real stdlib, plus our own package. NOT a blocklist.

    A blocklist of known-bad names passes silently for anything not on it —
    pydantic, attrs, boto3, subprocess. Ten later tasks trust this gate, so it
    must assert what the architecture actually requires.
    """
    return set(sys.stdlib_module_names) | {"wtr"}


def _io_calls(path: Path) -> list[str]:
    """Extract filesystem I/O calls from a Python module's AST."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    io_calls = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            # Flag direct calls to open()
            if isinstance(node.func, ast.Name) and node.func.id == "open":
                io_calls.append("open()")
            # Flag attribute calls like .read_text(), .write_text(), etc.
            elif isinstance(node.func, ast.Attribute) and node.func.attr in IO_METHODS:
                io_calls.append(f".{node.func.attr}()")

    return io_calls


def test_core_imports_only_stdlib_and_itself():
    """Verify core imports only stdlib and wtr.* (no third-party)."""
    allowed = _allowed_roots()
    offenders = {}
    for py in _core_modules():
        imports = _imported_roots(py)
        bad = imports - allowed
        if bad:
            offenders[py.name] = sorted(bad)
    assert offenders == {}, f"wtr/core must only import stdlib and wtr, found: {offenders}"


def test_core_purity_guard_catches_forbidden_imports(tmp_path):
    """Verify the stdlib guard actually catches non-stdlib imports."""
    offender = tmp_path / "test_forbidden.py"
    offender.write_text(
        "import openpyxl\nfrom pydantic import BaseModel\n",
        encoding="utf-8"
    )

    imports = _imported_roots(offender)
    assert "openpyxl" in imports
    assert "pydantic" in imports

    bad = imports - _allowed_roots()
    assert bad == {"openpyxl", "pydantic"}, f"Guard should detect both, got: {bad}"


def test_core_does_no_file_io():
    """Verify core modules do not perform filesystem I/O via AST inspection."""
    offenders = {}

    for py in _core_modules():
        calls = _io_calls(py)
        if calls:
            offenders[py.name] = calls

    assert offenders == {}, f"wtr/core must not perform filesystem I/O: {offenders}"


def test_io_guard_docstring_no_false_positive(tmp_path):
    """Verify docstrings mentioning I/O methods do not trigger false positives."""
    test_file = tmp_path / "test_docstring.py"
    test_file.write_text(
        '"""Module docstring.\n\n'
        'Uses open() and read_text() internally.\n'
        '"""\n\n'
        'def dummy():\n'
        '    pass\n',
        encoding="utf-8"
    )

    calls = _io_calls(test_file)
    assert calls == [], f"Docstrings should not trigger I/O detection, got: {calls}"


def test_io_guard_detects_listdir_and_stat(tmp_path):
    """Verify the guard detects os.listdir() and Path.stat() calls."""
    test_file = tmp_path / "test_io_calls.py"
    test_file.write_text(
        "import os\n"
        "from pathlib import Path\n\n"
        "result = os.listdir('.')\n"
        "stat_info = Path('f.txt').stat()\n",
        encoding="utf-8"
    )

    calls = _io_calls(test_file)
    assert ".listdir()" in calls, f"Should detect .listdir() call, got: {calls}"
    assert ".stat()" in calls, f"Should detect .stat() call, got: {calls}"
