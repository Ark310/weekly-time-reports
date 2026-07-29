from __future__ import annotations

import ast
import sys
from pathlib import Path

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
    """Verify core imports only stdlib and wtr.* (no third-party)."""
    allowed = sys.stdlib_module_names | {"wtr"}
    offenders = {}
    for py in CORE.rglob("*.py"):
        imports = _imported_roots(py)
        bad = imports - allowed
        if bad:
            offenders[py.name] = sorted(bad)
    assert offenders == {}, f"wtr/core must only import stdlib and wtr, found: {offenders}"


def test_core_purity_guard_catches_forbidden_imports(tmp_path):
    """Verify the stdlib guard actually catches non-stdlib imports."""
    test_file = tmp_path / "test_forbidden.py"
    test_file.write_text("import openpyxl\n")

    imports = _imported_roots(test_file)
    assert "openpyxl" in imports

    allowed = sys.stdlib_module_names | {"wtr"}
    bad = imports - allowed
    assert bad == {"openpyxl"}, f"Guard should detect openpyxl as forbidden, got: {bad}"


def test_core_does_no_file_io():
    """Verify core modules do not perform filesystem I/O via AST inspection."""
    IO_METHODS = {"open", "read_text", "write_text", "read_bytes", "write_bytes", "listdir", "stat"}
    offenders = {}

    for py in CORE.rglob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        io_calls = []

        for node in ast.walk(tree):
            # Flag direct calls to open()
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id == "open":
                    io_calls.append(f"open()")
                # Flag attribute calls like .read_text(), .write_text(), etc.
                elif isinstance(node.func, ast.Attribute) and node.func.attr in IO_METHODS:
                    io_calls.append(f".{node.func.attr}()")

        if io_calls:
            offenders[py.name] = io_calls

    assert offenders == {}, f"wtr/core must not perform filesystem I/O: {offenders}"
