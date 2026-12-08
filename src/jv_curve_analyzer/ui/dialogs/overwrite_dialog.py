"""Explicit overwrite confirmation shared by CSV and plot exports."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QMessageBox, QWidget


def confirm_file_overwrite(parent: QWidget, target: str | Path) -> bool:
    """Return whether an existing target may be replaced."""
    path = Path(target)
    answer = QMessageBox.question(
        parent,
        "Replace Existing File?",
        f"The file already exists:\n\n{path}\n\nReplace it?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return answer == QMessageBox.StandardButton.Yes
