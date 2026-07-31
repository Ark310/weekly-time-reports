from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parent.parent / "wtr" / "core"
IO_METHODS = {
    "open", "read_text", "write_text", "read_bytes", "write_bytes", "listdir", "stat",
    "mkdir", "unlink", "iterdir", "glob", "rmtree", "remove", "makedirs", "rename",
    "urlopen", "run", "connect",
}
# Real stdlib modules whose entire purpose is an external effect (process, network,
# filesystem, DB). Being in sys.stdlib_module_names does not make them pure, so the
# plain "is it stdlib" allowlist below is not enough on its own to keep them out.
IMPURE_STDLIB_ROOTS = {
    "subprocess", "socket", "shutil", "sqlite3", "ctypes", "urllib", "http",
    "multiprocessing",
}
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
    """Every root import name allowed in wtr/core: stdlib, plus our own package,
    minus IMPURE_STDLIB_ROOTS.

    This enforces "stdlib or wtr" — nothing more. That does NOT imply purity of
    effect: subprocess, urllib, socket, shutil, sqlite3 and ctypes are all real
    stdlib, so a plain stdlib check would wave every one of them through. The
    IMPURE_STDLIB_ROOTS subtraction is what actually keeps them out; without it
    this function's name would overstate what it does.
    """
    return (set(sys.stdlib_module_names) | {"wtr"}) - IMPURE_STDLIB_ROOTS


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


def test_core_modules_contain_no_calls_to_the_known_io_method_list():
    """Verify core modules call none of the names in IO_METHODS (an AST scan of a
    fixed method-name list; it detects known offenders, it is not a formal proof
    of purity — anything named differently, or called indirectly, is invisible
    to it). See test_io_guard_detects_subprocess_run_and_path_mkdir for what
    the extended list actually catches."""
    offenders = {}

    for py in _core_modules():
        calls = _io_calls(py)
        if calls:
            offenders[py.name] = calls

    assert offenders == {}, f"wtr/core must not call known I/O methods: {offenders}"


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


def test_io_guard_detects_subprocess_run_and_path_mkdir(tmp_path):
    """Before this fix-wave item, a core module calling subprocess.run() or
    Path().mkdir() produced zero hits from IO_METHODS and passed green — the
    exact shape the guard's own (since-corrected) docstring criticised in a
    blocklist. Prove the extended list actually bites on both."""
    test_file = tmp_path / "test_effectful_calls.py"
    test_file.write_text(
        "import subprocess\n"
        "from pathlib import Path\n\n"
        "subprocess.run(['echo', 'hi'])\n"
        "Path('d').mkdir()\n",
        encoding="utf-8"
    )

    calls = _io_calls(test_file)
    assert ".run()" in calls, f"Should detect .run() call, got: {calls}"
    assert ".mkdir()" in calls, f"Should detect .mkdir() call, got: {calls}"


def test_allowed_roots_denies_impure_stdlib_despite_being_real_stdlib():
    """subprocess, socket, shutil, sqlite3, ctypes, urllib, http and
    multiprocessing are genuine stdlib — sys.stdlib_module_names alone would
    let every one of them into wtr/core. IMPURE_STDLIB_ROOTS is what actually
    keeps them out."""
    allowed = _allowed_roots()
    for name in IMPURE_STDLIB_ROOTS:
        assert name not in allowed, f"{name} is stdlib but must not be allowed in wtr/core"
    assert "os" in allowed, "os stays allowed; AST call-detection covers its I/O methods"
