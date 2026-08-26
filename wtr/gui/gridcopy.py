"""Make every grid in the app copyable to the clipboard.

Qt's tables are selectable out of the box but copy nothing: Ctrl+C does not exist
until you write it. That makes a grid you can read but cannot get out of, which is
why every number in this app previously had to be retyped or re-exported.

Tab-separated, one line per row, because that is what Excel, Google Sheets and every
other spreadsheet pastes as columns. A leading "=" is neutralised on the way out, for
the same reason the workbook writer does it: the export sheet really did contain a
ticket description that began "=?iso-8859-1?Q?...", and pasting that into Excel makes
it a broken formula.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import QAbstractItemView, QTableWidget, QTreeWidget


def enable_copy(widget) -> None:
    """Give `widget` a working Ctrl+C and a right-click Copy, in place.

    Also switches selection to per-cell rather than whole-row where the widget
    allows it, so a single figure can be lifted without its whole row.
    """
    widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    action = QAction("Copy", widget)
    action.setShortcut(QKeySequence.StandardKey.Copy)
    # WidgetWithChildrenShortcut, not ApplicationShortcut: several of these grids
    # are open at once, and an application-wide Ctrl+C would fire them all and let
    # whichever ran last win the clipboard.
    action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
    action.triggered.connect(lambda: copy_selection(widget))
    widget.addAction(action)
    widget.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)


def copy_selection(widget) -> str:
    """Copy the selection (or the whole grid, if nothing is selected) as TSV.

    Returns the text as well as setting the clipboard, so a test can read exactly
    what a user would paste without touching a real clipboard.
    """
    text = selection_as_tsv(widget)
    if text:
        QGuiApplication.clipboard().setText(text)
    return text


def selection_as_tsv(widget) -> str:
    if isinstance(widget, QTreeWidget):
        return _tree_tsv(widget)
    if isinstance(widget, QTableWidget):
        return _table_tsv(widget)
    return ""


def _table_tsv(table: QTableWidget) -> str:
    ranges = table.selectedRanges()
    if not ranges:
        # Nothing selected: copy everything. Someone pressing Ctrl+C on a grid they
        # have not clicked into wants the grid, not silence.
        rows = range(table.rowCount())
        columns = range(table.columnCount())
    else:
        rows = range(min(r.topRow() for r in ranges),
                     max(r.bottomRow() for r in ranges) + 1)
        columns = range(min(r.leftColumn() for r in ranges),
                        max(r.rightColumn() for r in ranges) + 1)

    header = [_header_text(table, c) for c in columns]
    lines = ["\t".join(header)]
    for row in rows:
        if table.isRowHidden(row):
            continue
        cells = []
        for column in columns:
            item = table.item(row, column)
            cells.append(_safe(item.text() if item is not None else ""))
        lines.append("\t".join(cells))
    return "\n".join(lines)


def _tree_tsv(tree: QTreeWidget) -> str:
    """Flatten a tree depth-first, indenting children so the shape survives."""
    lines = []

    def walk(item, depth: int) -> None:
        text = "\t".join(_safe(item.text(c)) for c in range(tree.columnCount()))
        lines.append(("    " * depth) + text)
        for index in range(item.childCount()):
            walk(item.child(index), depth + 1)

    selected = tree.selectedItems()
    if selected:
        for item in selected:
            walk(item, 0)
    else:
        for index in range(tree.topLevelItemCount()):
            walk(tree.topLevelItem(index), 0)
    return "\n".join(lines)


def _header_text(table: QTableWidget, column: int) -> str:
    item = table.horizontalHeaderItem(column)
    return _safe(item.text() if item is not None else "")


def _safe(text: str) -> str:
    """Keep a pasted cell from becoming a formula, and keep TSV parseable.

    Tabs and newlines inside a cell would otherwise split it into new columns and
    rows when pasted, silently corrupting the shape of what was copied.
    """
    text = (text or "").replace("\t", " ").replace("\r", " ").replace("\n", " ")
    return ("'" + text) if text.startswith("=") else text
