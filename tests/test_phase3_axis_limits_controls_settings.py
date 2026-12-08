"""Phase 3 axis-limit control and persistence contracts."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QSignalSpy

from jv_curve_analyzer.plotting.plot_limits import PlotLimits
from jv_curve_analyzer.plotting.plot_renderer import EffectivePlotLimits
from jv_curve_analyzer.services.settings_service import SettingsService
from jv_curve_analyzer.ui.axis_limits_controls import AxisLimitsControls

MANUAL_BOUNDS = (-0.5, 1.5, -50.0, 45.0)


def test_axis_limit_controls_apply_manual_values_and_restore_auto(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    controls = AxisLimitsControls()
    qtbot.addWidget(controls)
    effective = EffectivePlotLimits(-0.2, 1.0, -42.0, 37.0)
    controls.set_plot_limits(PlotLimits.auto_limits())
    controls.update_effective_limits(effective)

    assert _spinbox_values(controls) == pytest.approx(
        (effective.x_min, effective.x_max, effective.y_min, effective.y_max)
    )
    controls.x_min_spin.setValue(-99.0)
    qtbot.mouseClick(controls.auto_button, Qt.MouseButton.LeftButton)
    assert _spinbox_values(controls) == pytest.approx(
        (effective.x_min, effective.x_max, effective.y_min, effective.y_max)
    )

    spy = QSignalSpy(controls.limits_changed)
    _set_spinbox_values(controls, MANUAL_BOUNDS)
    qtbot.mouseClick(controls.apply_button, Qt.MouseButton.LeftButton)

    assert spy.count() == 1
    assert spy.at(0) == [PlotLimits.manual(*MANUAL_BOUNDS)]

    qtbot.mouseClick(controls.auto_button, Qt.MouseButton.LeftButton)
    assert spy.count() == 2
    assert spy.at(1) == [PlotLimits.auto_limits()]


def test_axis_limit_controls_show_validation_without_emitting_invalid_order(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    controls = AxisLimitsControls()
    qtbot.addWidget(controls)
    spy = QSignalSpy(controls.limits_changed)

    _set_spinbox_values(controls, (2.0, 1.0, -5.0, 5.0))
    qtbot.mouseClick(controls.apply_button, Qt.MouseButton.LeftButton)

    assert spy.count() == 0
    assert controls.validation_label.text().strip()

    _set_spinbox_values(controls, (-1.0, 2.0, -5.0, 5.0))
    qtbot.mouseClick(controls.apply_button, Qt.MouseButton.LeftButton)
    assert spy.count() == 1
    assert spy.at(0) == [PlotLimits.manual(-1.0, 2.0, -5.0, 5.0)]


def test_axis_limit_controls_preserve_large_finite_restored_bounds(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    expected = PlotLimits.manual(
        -2_000_000.25,
        3_000_000.5,
        -4_000_000.75,
        5_000_000.875,
    )
    controls = AxisLimitsControls(expected)
    qtbot.addWidget(controls)
    spy = QSignalSpy(controls.limits_changed)

    assert _spinbox_values(controls) == pytest.approx(
        (expected.x_min, expected.x_max, expected.y_min, expected.y_max)
    )
    qtbot.mouseClick(controls.apply_button, Qt.MouseButton.LeftButton)

    assert spy.count() == 1
    assert spy.at(0) == [expected]


def test_plot_limits_settings_default_and_manual_round_trip(tmp_path: Path) -> None:
    settings_path = tmp_path / "axis-limits.ini"
    service = SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))

    assert service.plot_limits() == PlotLimits.auto_limits()

    expected = PlotLimits.manual(*MANUAL_BOUNDS)
    service.set_plot_limits(expected)
    service.sync()

    reopened = SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))
    assert reopened.plot_limits() == expected

    reopened.set_plot_limits(PlotLimits.auto_limits())
    reopened.sync()
    restored_auto = SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))
    assert restored_auto.plot_limits() == PlotLimits.auto_limits()
    assert restored_auto.last_manual_plot_limits() == expected


def test_corrupt_plot_limit_settings_fall_back_to_safe_auto_mode(tmp_path: Path) -> None:
    settings_path = tmp_path / "corrupt-axis-limits.ini"
    settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    service = SettingsService(settings)
    service.set_plot_limits(PlotLimits.manual(*MANUAL_BOUNDS))
    service.sync()

    stored_keys = settings.allKeys()
    assert stored_keys
    for key in stored_keys:
        settings.setValue(key, "not-a-valid-axis-limit")
    settings.sync()

    reopened = SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))
    assert reopened.plot_limits() == PlotLimits.auto_limits()


def test_set_plot_limits_requires_a_typed_value(tmp_path: Path) -> None:
    service = SettingsService(
        QSettings(str(tmp_path / "typed-axis-limits.ini"), QSettings.Format.IniFormat)
    )

    with pytest.raises(TypeError, match="PlotLimits"):
        service.set_plot_limits("manual")  # type: ignore[arg-type]


def _spinbox_values(controls: AxisLimitsControls) -> tuple[float, float, float, float]:
    x_min_spin, x_max_spin, y_min_spin, y_max_spin = controls.spin_boxes
    return (
        x_min_spin.value(),
        x_max_spin.value(),
        y_min_spin.value(),
        y_max_spin.value(),
    )


def _set_spinbox_values(
    controls: AxisLimitsControls,
    values: tuple[float, float, float, float],
) -> None:
    for spinbox, value in zip(controls.spin_boxes, values, strict=True):
        spinbox.setValue(value)
