"""Confirmation shown before reducing a very large overlay preview."""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget


def confirm_top_100_preview(
    parent: QWidget,
    *,
    selected_count: int,
    plottable_count: int,
) -> bool:
    """Return whether the user accepts a highest-PCE 100-curve preview."""
    dialog = QMessageBox(parent)
    dialog.setObjectName("overlay_limit_dialog")
    dialog.setIcon(QMessageBox.Icon.Warning)
    dialog.setWindowTitle("Large Overlay Selection")
    dialog.setText(f"{plottable_count} plottable curves are selected.")
    dialog.setInformativeText(
        "Plotting more than 100 curves may reduce responsiveness. "
        f"The table selection of all {selected_count} records will be preserved."
    )
    preview_button = dialog.addButton(
        "Plot highest-PCE 100",
        QMessageBox.ButtonRole.AcceptRole,
    )
    dialog.addButton("Cancel preview update", QMessageBox.ButtonRole.RejectRole)
    dialog.setDefaultButton(preview_button)
    dialog.exec()
    return dialog.clickedButton() is preview_button
