"""Confirmation shown before reducing a very large overlay preview."""

from __future__ import annotations

from PySide6.QtWidgets import QMessageBox, QWidget

from jv_curve_analyzer.i18n import tr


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
    dialog.setWindowTitle(tr("Large Overlay Selection"))
    dialog.setText(
        tr("{plottable_count} plottable curves are selected.").format(
            plottable_count=plottable_count
        )
    )
    dialog.setInformativeText(
        tr(
            "Plotting more than 100 curves may reduce responsiveness. "
            "The table selection of all {selected_count} records will be preserved."
        ).format(selected_count=selected_count)
    )
    preview_button = dialog.addButton(
        tr("Plot highest-PCE 100"),
        QMessageBox.ButtonRole.AcceptRole,
    )
    dialog.addButton(tr("Cancel preview update"), QMessageBox.ButtonRole.RejectRole)
    dialog.setDefaultButton(preview_button)
    dialog.exec()
    return dialog.clickedButton() is preview_button
