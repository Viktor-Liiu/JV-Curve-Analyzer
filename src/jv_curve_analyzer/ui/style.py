"""Compact palette-aware desktop styling."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

APPLICATION_STYLESHEET = """
QMainWindow {
    background: palette(window);
}
QToolBar {
    spacing: 4px;
    padding: 4px 6px;
    border: 0;
    border-bottom: 1px solid palette(mid);
}
QToolButton, QPushButton {
    padding: 4px 8px;
    border: 1px solid palette(mid);
    border-radius: 4px;
}
QToolButton:hover, QPushButton:hover {
    background: palette(midlight);
}
QTreeView, QTableView, QPlainTextEdit {
    border: 1px solid palette(mid);
    selection-background-color: palette(highlight);
    selection-color: palette(highlighted-text);
}
/* The Windows 11 style can draw normal text on a selected row. Set the
   foreground and background together so system contrast choices stay paired. */
QTableView::item:selected {
    color: palette(highlighted-text);
    background-color: palette(highlight);
}
QHeaderView::section {
    padding: 5px 7px;
    border: 0;
    border-right: 1px solid palette(mid);
    border-bottom: 1px solid palette(mid);
    background: palette(midlight);
}
QSplitter::handle {
    background: palette(mid);
}
QStatusBar {
    border-top: 1px solid palette(mid);
}
QToolTip {
    padding: 3px;
}
""".strip()


def apply_application_style(app: QApplication) -> None:
    """Apply restrained spacing while retaining the platform palette and font."""
    app.setStyleSheet(APPLICATION_STYLESHEET)
