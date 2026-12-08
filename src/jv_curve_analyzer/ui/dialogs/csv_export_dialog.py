"""CSV save-dialog adapter with deterministic suffix handling."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QWidget


def choose_csv_export_target(parent: QWidget, suggested_path: str | Path) -> Path | None:
    """Return a normalized CSV target, or ``None`` when the user cancels."""
    path_text, _selected_filter = QFileDialog.getSaveFileName(
        parent,
        "Export J-V Analysis Results",
        str(Path(suggested_path).with_suffix(".csv")),
        "CSV Files (*.csv)",
        "CSV Files (*.csv)",
        QFileDialog.Option.DontConfirmOverwrite,
    )
    if not path_text:
        return None
    target = Path(path_text).expanduser()
    return target if target.suffix.casefold() == ".csv" else target.with_suffix(".csv")
