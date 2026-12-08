"""Non-interactive scientific smoke used by source and packaged release checks."""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING
from xml.etree import ElementTree

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

    from jv_curve_analyzer.services.plot_export import PlotExportFormat, PlotExportRequest
    from jv_curve_analyzer.ui.main_window import MainWindow

REFERENCE_AREA_CM2 = 0.049
REFERENCE_METRICS = {
    "voc_v": 0.786888898397,
    "jsc_ma_cm2": 32.97681915581352,
    "vmpp_v": 0.65647,
    "jmpp_ma_cm2": 30.793877551020408,
    "pmax_mw_cm2": 20.215256795918368,
    "pce_percent": 20.215256795918368,
    "ff": 0.7790352007778868,
}


def validate_reference_release_fixture(file_path: str | Path) -> AnalysisRecord:
    """Analyze the release fixture and raise if any pinned behavior changed."""
    path = Path(file_path).resolve(strict=True)
    record = analyze_file(path, pixel_area_cm2=REFERENCE_AREA_CM2, root_folder=path.parent)
    if record.status is not AnalysisStatus.WARNING:
        raise RuntimeError(f"Reference fixture status changed: {record.status.value}")
    if record.point_count != 91:
        raise RuntimeError(f"Reference fixture point count changed: {record.point_count}")
    if record.scan_order != "DECREASING":
        raise RuntimeError(f"Reference fixture scan order changed: {record.scan_order}")
    for attribute, expected in REFERENCE_METRICS.items():
        actual = getattr(record, attribute)
        if actual is None or not math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12):
            raise RuntimeError(
                f"Reference fixture {attribute} changed: expected {expected!r}, got {actual!r}"
            )
    issue_codes = (
        {issue.code for issue in record.qc_report.issues} if record.qc_report is not None else set()
    )
    if "QC_SUSTAINED_STEEP_SLOPE" not in issue_codes:
        raise RuntimeError("Reference fixture QC warning changed")
    return record


def validate_preview_exports(request: PlotExportRequest | None, directory: Path) -> None:
    """Decode real packaged PNG/SVG output from the current GUI presentation snapshot."""
    from PySide6.QtGui import QImage

    from jv_curve_analyzer.services.plot_export import (
        PlotExportFormat,
        PreparedPlotExport,
        export_plot_request,
    )

    if request is None:
        raise RuntimeError("The packaged preview has no export snapshot")
    for image_format in PlotExportFormat:
        destination = directory / f"preview-{len(request.records)}.{image_format.value}"
        export_plot_request(request, PreparedPlotExport(destination, image_format))
        payload = destination.read_bytes()
        if image_format is PlotExportFormat.PNG:
            if QImage.fromData(payload).isNull():
                raise RuntimeError("Packaged PNG export did not decode")
        elif ElementTree.fromstring(payload).tag != "{http://www.w3.org/2000/svg}svg":
            raise RuntimeError("Packaged SVG export has no SVG root")


def validate_languages(app: QApplication) -> None:
    """Check that UI catalogs and Qt's own translations ship together."""
    from jv_curve_analyzer.i18n import LANGUAGES, current_language, install_language, tr

    previous = current_language()
    try:
        for language in LANGUAGES:
            install_language(app, language)
            examples = ("Refresh", "Plot Settings", "Quick Access", "Technical details")
            texts = [tr(source) for source in examples]
            texts.append(app.translate("QPlatformTheme", "Cancel"))
            for source, label in zip((*examples, "Cancel"), texts, strict=True):
                if (source == label) != (language == "en"):
                    raise RuntimeError(f"Unexpected {language} translation for {source}")
    finally:
        install_language(app, previous)


def validate_box_workspace(window: MainWindow, directory: Path) -> None:
    """Exercise the same selection, project reload and export paths used by the frozen app."""
    from PySide6.QtGui import QImage

    from jv_curve_analyzer.core.box import BoxProject
    from jv_curve_analyzer.services.box_files import save_document

    window.open_box_analyzer()
    box = window.box_window
    if box is None:
        raise RuntimeError("Could not open Box Plot Analyzer")
    try:
        paths = [r.absolute_path for r in window.records]
        for index, (name, color) in enumerate((("A", "#247d91"), ("B", "#df8543"))):
            box.project.create_group(name, color)
            box.project.assign(paths[index:6:2], name)
        box.panel.refresh()
        box.options.update(label_min=True, label_max=True, label_mean=True)
        box.refresh()
        if len(box.canvas.panels) != 4 or len(box.project.values("B", "ff", True)) != 3:
            raise RuntimeError("Unexpected grouped box plot results")
        path = directory / "sample.jvbox"
        save_document(path, box.project.to_json(box.options).encode("utf-8"))
        project, options = BoxProject.from_json(path.read_text(encoding="utf-8"))
        if options != box.options:
            raise RuntimeError("Reopened box plot options changed")
        if project.csv_bytes(options, raw=False) != box.project.csv_bytes(box.options, raw=False):
            raise RuntimeError("Reopened box plot statistics changed")
        if QImage.fromData(box.image_bytes(None, "png")).isNull():
            raise RuntimeError("Box plot PNG did not decode")
        if (
            ElementTree.fromstring(box.image_bytes("pce", "svg")).tag
            != "{http://www.w3.org/2000/svg}svg"
        ):
            raise RuntimeError("Box plot SVG did not decode")
    finally:
        box.dirty = False
        box.close()


def validate_clipboard_plot(app: QApplication, image_format: PlotExportFormat) -> None:
    """Read back the result of the real copy action on a private Qt clipboard."""
    from PySide6.QtGui import QImage

    mime = app.clipboard().mimeData()
    if mime is None:
        raise RuntimeError("Packaged clipboard is empty")
    if image_format.value == "png":
        image = QImage.fromData(mime.data("image/png"))
        if image.isNull() or not mime.hasImage() or abs(image.dotsPerMeterX() * 0.0254 - 300) > 1:
            raise RuntimeError("Packaged clipboard PNG is missing or has incorrect resolution")
    else:
        root = ElementTree.fromstring(mime.data("image/svg+xml").data())
        if root.tag != "{http://www.w3.org/2000/svg}svg" or root.findall(".//{*}image"):
            raise RuntimeError("Packaged clipboard SVG is missing or contains a raster image")


def validate_settings_round_trip(directory: Path, measurements: Path) -> None:
    """Check persistence without using the current Windows user's settings."""
    from PySide6.QtCore import QSettings

    from jv_curve_analyzer.services.settings_service import SettingsService

    path = str(directory / "round-trip.ini")
    saved = SettingsService(QSettings(path, QSettings.Format.IniFormat))
    saved.set_pixel_area_cm2(0.075)
    saved.set_quick_access_custom_paths([measurements])
    saved.sync()
    if saved.settings.status() != QSettings.Status.NoError or not Path(path).is_file():
        raise RuntimeError("Could not write the isolated settings file")
    loaded = SettingsService(QSettings(path, QSettings.Format.IniFormat))
    if loaded.pixel_area_cm2() != 0.075 or loaded.quick_access_custom_paths() != (measurements,):
        raise RuntimeError("Pixel area or Quick Access did not survive a settings round trip")
