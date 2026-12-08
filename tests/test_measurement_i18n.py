"""Localized desktop text must leave numerical and file identities unchanged."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from string import Formatter

import pytest
from PySide6.QtCore import QSettings, Qt
from pytestqt.qtbot import QtBot

from jv_curve_analyzer import i18n
from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.overlay import build_overlay_plan
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.models.results_table_model import STATUS_ROLE, ResultsTableModel
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS
from jv_curve_analyzer.services.settings_service import SettingsService
from jv_curve_analyzer.translations.measurements import MESSAGES, localized_message
from jv_curve_analyzer.ui.analysis_details_widget import AnalysisDetailsWidget
from jv_curve_analyzer.ui.axis_limits_controls import AxisLimitsControls
from jv_curve_analyzer.ui.overlay_details_widget import OverlayDetailsWidget
from jv_curve_analyzer.ui.overlay_plot import OverlayPlotWidget
from jv_curve_analyzer.ui.plot_controls import PlotControls
from jv_curve_analyzer.ui.quick_access import PATH_ROLE, QuickAccessModel
from jv_curve_analyzer.ui.single_curve_plot import SingleCurvePlotWidget

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


@pytest.fixture(params=("en", "zh_CN", "zh_TW", "ru", "ja"))
def language(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    language = str(request.param)
    monkeypatch.setattr(i18n, "_language", language)
    return language


def test_catalog_preserves_format_fields() -> None:
    def fields(value: str) -> list[str]:
        return sorted(key for _, key, _, _ in Formatter().parse(value) if key)

    for source, translations in MESSAGES.items():
        assert len(translations) == 4
        for text in translations:
            assert text.strip() and fields(text) == fields(source), source


def test_measurement_details_and_tooltips_keep_codes_values_and_paths(
    language: str, qtbot: QtBot
) -> None:
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    details = AnalysisDetailsWidget()
    qtbot.addWidget(details)
    details.set_record(record)
    assert (
        details.tabs.tabText(0)
        == {
            "en": "Metrics",
            "zh_CN": "参数",
            "zh_TW": "參數",
            "ru": "Параметры",
            "ja": "特性値",
        }[language]
    )
    assert details.filename_label.text() == FIXTURE.name
    assert details.analysis_status_label.text() == tr("Warning")
    assert details.qc_status_label.text() == tr("Valid With Warnings")
    assert details.scan_direction_label.text() == tr("Reverse")
    assert details.acquisition_order_label.text() == tr("DECREASING")
    assert details.value_labels["jsc"].text() == "32.98 mA cm⁻²"
    assert details.value_labels["pce"].text() == "20.22%"
    issue = details.qc_issues_text.toPlainText()
    assert "QC_SUSTAINED_STEEP_SLOPE" in issue
    assert localized_message(record.warnings[0]) in issue
    assert (record.warnings[0] in issue) == (language == "en")
    table = ResultsTableModel()
    table.set_records([record])
    assert table.headerData(0, Qt.Orientation.Horizontal) == tr("File name")
    assert table.headerData(1, Qt.Orientation.Horizontal) == "Voc"
    row = table.index(0, 0)
    assert table.data(row, STATUS_ROLE) is record.status
    assert row.data(STATUS_ROLE) == record.status.value
    assert row.data() == record.display_name
    assert localized_message(record.warnings[0]) in row.data(Qt.ItemDataRole.ToolTipRole)


def test_parameterized_diagnostics_preserve_user_text(language: str) -> None:
    diagnostics = [
        ("Missing required column(s): V (V), I (A).", ["V (V), I (A)"]),
        ("Too few valid numeric J-V points: found 1, require at least 3.", ["1", "3"]),
        ("Could not read CSV data: {é試験}.csv", ["{é試験}.csv"]),
        ("Ignored 17 row(s) with non-numeric, NaN, or infinite required values.", ["17", "NaN"]),
    ]
    for source, fields in diagnostics:
        result = localized_message(source)
        assert all(field in result for field in fields)
        assert (result == source) == (language == "en")
    unknown = "Instrument processing diagnostic #41: {file}"
    assert localized_message(unknown) == unknown


def test_display_options_and_preview_preserve_scientific_plot(language: str, qtbot: QtBot) -> None:
    controls = PlotControls()
    limits = AxisLimitsControls()
    single = SingleCurvePlotWidget()
    for widget in (controls, limits, single):
        qtbot.addWidget(widget)
    assert controls.options == DEFAULT_PLOT_OPTIONS
    assert controls.grid_checkbox.text() == tr("Grid")
    assert controls.grid_checkbox.property("plotOptionName") == "show_grid"
    assert controls.save_png_button.text() == tr("Save PNG")
    assert "300 DPI" in controls.save_png_button.toolTip()
    assert tr("vector") in controls.copy_svg_button.toolTip()
    assert limits.x_min_spin.objectName() == "x_minimum_in_volts"
    assert limits.x_min_spin.toolTip() == tr("X minimum in volts")
    limits.x_min_spin.setValue(5)
    limits.x_max_spin.setValue(1)
    limits.apply_button.click()
    assert tr("X minimum must be smaller than X maximum.") in limits.validation_label.text()
    assert single.axes is not None
    assert single.axes.texts[0].get_text() == tr("Select one analyzed file to preview.")
    assert single.set_record(analyze_file(FIXTURE, pixel_area_cm2=0.049))
    assert single.axes.get_xlabel() == "Voltage / V"
    assert single.axes.get_ylabel() == "Current density / mA cm$^{-2}$"


def test_overlay_counts_and_legend_keep_curve_names(language: str, qtbot: QtBot) -> None:
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    records = [
        replace(record, absolute_path=FIXTURE.with_name(f"{n}.csv"), display_name=f"{n}.csv")
        for n in range(101)
    ]
    overlay = OverlayPlotWidget()
    details = OverlayDetailsWidget()
    qtbot.addWidget(overlay)
    qtbot.addWidget(details)
    details.set_plan(build_overlay_plan(records, approve_large_preview=True))
    assert details.notice_label.text() == tr(
        "Previewing {preview} of {selected} selected curves."
    ).format(preview=100, selected=101)
    assert details.metrics_model.headerData(0, Qt.Orientation.Horizontal) == tr("File")
    overlay.set_records(records[:2])
    assert overlay.legend_model.headerData(1, Qt.Orientation.Horizontal) == tr("Curve")
    assert "0.csv" in overlay.legend_model.index(0, 1).data(Qt.ItemDataRole.ToolTipRole)
    assert "2" in overlay.status_label.text()
    assert ("curves" in overlay.status_label.text()) == (language == "en")
    assert overlay.axes is not None and overlay.axes.get_xlabel() == "Voltage / V"


def test_only_standard_folder_labels_are_translated(
    language: str, tmp_path: Path, qtbot: QtBot
) -> None:
    settings = SettingsService(QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat))
    system = tmp_path / "Home directory"
    model = QuickAccessModel(settings, system_locations=[("Home", system)])
    assert model.pin_path(tmp_path / "Home")
    assert model.index(0, 0).data() == tr("Home")
    assert model.index(0, 0).data(PATH_ROLE) == system
    assert model.index(1, 0).data() == "Home"
    assert (model.index(0, 0).data() == model.index(1, 0).data()) == (language == "en")
