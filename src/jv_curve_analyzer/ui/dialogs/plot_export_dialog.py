"""Qt save-dialog adapter for PNG and SVG plot exports."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QWidget

from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.services.plot_export import (
    PLOT_EXPORT_FILE_FILTERS,
    PlotExportFormat,
    PreparedPlotExport,
    prepare_plot_export_target,
)


def choose_plot_export_target(
    parent: QWidget,
    suggested_path: str | Path,
    *,
    default_format: PlotExportFormat = PlotExportFormat.PNG,
    title: str = "Export Current Plot",
    fixed_format: bool = False,
) -> PreparedPlotExport | None:
    """Ask for a PNG/SVG destination, returning ``None`` when cancelled."""
    export_format = PlotExportFormat(default_format)
    initial_path = Path(suggested_path).with_suffix(export_format.suffix)
    available_filters = export_format.file_filter if fixed_format else PLOT_EXPORT_FILE_FILTERS
    filters = {tr(item): item for item in available_filters.split(";;")}
    path_text, selected_filter = QFileDialog.getSaveFileName(
        parent,
        tr(title),
        str(initial_path),
        ";;".join(filters),
        tr(export_format.file_filter),
        QFileDialog.Option.DontConfirmOverwrite,
    )
    if not path_text:
        return None
    return prepare_plot_export_target(
        path_text,
        selected_filter=filters.get(selected_filter, selected_filter) or None,
        default_format=export_format,
    )
