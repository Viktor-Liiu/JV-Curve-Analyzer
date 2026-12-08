"""QSettings persistence tests for independent plot preferences."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSettings

from jv_curve_analyzer.plotting import DEFAULT_PLOT_OPTIONS, PlotOptions
from jv_curve_analyzer.services.settings_service import (
    PLOT_SHOW_GRID_KEY,
    PLOT_SHOW_LEGEND_KEY,
    PLOT_SHOW_METRIC_FF_KEY,
    PLOT_SHOW_VOC_MARKER_KEY,
    PLOT_TRANSPARENT_BACKGROUND_KEY,
    SettingsService,
)


def test_missing_plot_settings_return_defaults(tmp_path: Path) -> None:
    service = SettingsService(QSettings(str(tmp_path / "missing.ini"), QSettings.Format.IniFormat))

    assert service.plot_options() == DEFAULT_PLOT_OPTIONS


def test_plot_options_round_trip_every_independent_field(tmp_path: Path) -> None:
    settings_path = tmp_path / "plot-options.ini"
    settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    service = SettingsService(settings)
    expected = PlotOptions(
        show_voc_marker=False,
        show_jsc_marker=True,
        show_mpp_marker=False,
        show_pmax_area=True,
        show_ideal_rectangle=False,
        show_legend=True,
        show_grid=False,
        show_metrics_box=True,
        show_metric_voc=False,
        show_metric_jsc=True,
        show_metric_ff=False,
        show_metric_pce=True,
        transparent_background=True,
    )

    service.set_plot_options(expected)
    service.sync()

    reopened = SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))
    assert reopened.plot_options() == expected


def test_each_malformed_value_falls_back_without_discarding_valid_neighbors(
    tmp_path: Path,
) -> None:
    settings = QSettings(str(tmp_path / "malformed.ini"), QSettings.Format.IniFormat)
    settings.setValue(PLOT_SHOW_VOC_MARKER_KEY, 0)
    settings.setValue(PLOT_SHOW_LEGEND_KEY, "not-a-boolean")
    settings.setValue(PLOT_SHOW_GRID_KEY, "false")
    settings.setValue(PLOT_SHOW_METRIC_FF_KEY, object())
    settings.setValue(PLOT_TRANSPARENT_BACKGROUND_KEY, "on")
    settings.sync()

    options = SettingsService(settings).plot_options()

    assert options.show_voc_marker is False
    assert options.show_legend is DEFAULT_PLOT_OPTIONS.show_legend
    assert options.show_grid is False
    assert options.show_metric_ff is DEFAULT_PLOT_OPTIONS.show_metric_ff
    assert options.transparent_background is True
    assert options.show_jsc_marker is DEFAULT_PLOT_OPTIONS.show_jsc_marker


def test_set_plot_options_requires_typed_value(tmp_path: Path) -> None:
    service = SettingsService(QSettings(str(tmp_path / "typed.ini"), QSettings.Format.IniFormat))

    try:
        service.set_plot_options("invalid")  # type: ignore[arg-type]
    except TypeError as error:
        assert "PlotOptions" in str(error)
    else:
        raise AssertionError("Expected a typed PlotOptions requirement")

    service.set_plot_options(replace(DEFAULT_PLOT_OPTIONS, show_grid=False))
    assert service.plot_options().show_grid is False
