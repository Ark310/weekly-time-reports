from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).resolve().parent.parent / "wtr" / "core"
REPO_ROOT = CORE.parent.parent
IO_METHODS = {
    "open", "read_text", "write_text", "read_bytes", "write_bytes", "listdir", "stat",
    "mkdir", "unlink", "iterdir", "glob", "rmtree", "remove", "makedirs", "rename",
    "urlopen", "run", "connect",
}
EXPECTED_MODULES = {"model.py", "normalize.py", "calendar.py", "absence.py", "metrics.py", "assemble.py"}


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


def _module_dotted_name(path: Path) -> str:
    """Dotted module name for a .py file inside the repo, e.g.
    wtr/core/metrics.py -> "wtr.core.metrics", wtr/core/__init__.py -> "wtr.core".
    """
    rel = path.relative_to(REPO_ROOT).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _package_of(path: Path) -> str:
    """The __package__ a relative import inside this file resolves against —
    itself for a package's __init__.py, its dotted name minus itself otherwise.
    """
    dotted = _module_dotted_name(path)
    if path.name == "__init__.py":
        return dotted
    parts = dotted.split(".")
    return ".".join(parts[:-1])


def _resolve_relative_module(package: str, level: int, module: str | None) -> str:
    """Resolve `from . import x` / `from ..y import z` to an absolute dotted
    path, the same way Python itself resolves a relative import at runtime,
    given the importing file's own package.
    """
    parts = package.split(".") if package else []
    levels_up = level - 1
    base_parts = parts[: len(parts) - levels_up] if levels_up < len(parts) else []
    base = ".".join(base_parts)
    if module:
        return f"{base}.{module}" if base else module
    return base


def _imported_modules(path: Path, *, package: str | None = None) -> set[str]:
    """Every module this file imports, as a FULL dotted path — not just its
    root segment — and never skipping a relative import.

    Both gaps were real and were found by an independent review: keeping only
    the first dotted segment reads `from wtr.report.excel_writer import
    write_workbook` as importing root "wtr" and waves it through; skipping
    node.level > 0 never even examines `from ..report import brand`. Neither
    omission is hypothetical — a relative import out of wtr/core is exactly
    how a contributor would naturally write the escape.

    `package` overrides the package used to resolve a relative import; when
    omitted it is inferred from `path`'s location under the repo (only
    meaningful for files actually under wtr/core).
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    pkg = package if package is not None else _package_of(path)
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                if node.module:
                    modules.add(node.module)
            else:
                modules.add(_resolve_relative_module(pkg, node.level, node.module))
    return modules


def _is_allowed_module(dotted: str) -> bool:
    """stdlib, or wtr.core itself / anything nested under it.

    Never any other wtr.* package — wtr.report, a future wtr.gui — and never
    bare "wtr" either. Checking the FULL dotted path is the point: a root-only
    check reads "wtr.report.brand" as root "wtr" and allows it, which is
    exactly the hole an independent review found in the previous version of
    this guard.
    """
    if dotted == "wtr.core" or dotted.startswith("wtr.core."):
        return True
    root = dotted.split(".", 1)[0]
    if root == "wtr":
        return False
    return root in sys.stdlib_module_names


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


def test_core_imports_only_stdlib_and_wtr_core():
    """wtr/core may import stdlib and wtr.core (itself) only — no third-party,
    and no escape to another wtr.* package, written as either an absolute or
    a relative import."""
    offenders = {}
    for py in _core_modules():
        bad = {m for m in _imported_modules(py) if not _is_allowed_module(m)}
        if bad:
            offenders[py.name] = sorted(bad)
    assert offenders == {}, f"wtr/core must only import stdlib and wtr.core, found: {offenders}"


def test_import_guard_catches_a_third_party_absolute_import(tmp_path):
    """Verify the guard actually catches non-stdlib, non-wtr.core imports."""
    offender = tmp_path / "test_forbidden.py"
    offender.write_text(
        "import openpyxl\nfrom pydantic import BaseModel\n",
        encoding="utf-8",
    )
    modules = _imported_modules(offender, package="wtr.core")
    assert {"openpyxl", "pydantic"} <= modules

    bad = {m for m in modules if not _is_allowed_module(m)}
    assert bad == {"openpyxl", "pydantic"}, f"Guard should detect both, got: {bad}"


def test_import_guard_catches_an_absolute_import_of_a_sibling_wtr_package(tmp_path):
    """The hole an independent review found: a root-only check reads
    `from wtr.report import brand` as importing root "wtr" and allows it."""
    offender = tmp_path / "test_absolute_escape.py"
    offender.write_text("from wtr.report import brand\n", encoding="utf-8")

    modules = _imported_modules(offender, package="wtr.core")
    assert "wtr.report" in modules
    assert not _is_allowed_module("wtr.report")


def test_import_guard_catches_a_relative_import_of_a_sibling_wtr_package(tmp_path):
    """The other hole: node.level == 0 used to skip this import entirely, so
    `from ..report import brand` was never even examined."""
    offender = tmp_path / "test_relative_escape.py"
    offender.write_text("from ..report import brand\n", encoding="utf-8")

    modules = _imported_modules(offender, package="wtr.core")
    assert "wtr.report" in modules
    assert not _is_allowed_module("wtr.report")


def test_relative_imports_within_wtr_core_are_still_allowed():
    """A sibling-module relative import (`from . import absence`, or
    `from .model import Settings`) must resolve inside wtr.core and NOT be
    flagged — only an escape out of it should be."""
    assert _is_allowed_module(_resolve_relative_module("wtr.core", 1, "model"))
    assert _is_allowed_module(_resolve_relative_module("wtr.core", 1, None))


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
