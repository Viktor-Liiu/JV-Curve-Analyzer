from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from jv_curve_analyzer.ui.toolbar import AnalyzerToolbar
from jv_curve_analyzer.ui.widgets import NoWheelDoubleSpinBox


def test_toolbar_exposes_required_actions_and_pixel_area(qapp: QApplication) -> None:
    toolbar = AnalyzerToolbar()

    assert toolbar.refresh_action.text() == "Refresh"
    assert toolbar.include_subfolders_action.text() == "Include subfolders"
    assert toolbar.include_subfolders_action.isCheckable()
    assert not toolbar.include_subfolders_action.isChecked()
    assert toolbar.export_csv_action.text() == "Export CSV"
    assert toolbar.export_plot_action.text() == "Export Plot"
    assert isinstance(toolbar.pixel_area_spin, NoWheelDoubleSpinBox)
    assert toolbar.pixel_area_spin.value() == 0.049
    assert toolbar.pixel_area_spin.minimum() == 0.000001
    assert toolbar.pixel_area_spin.maximum() == 100.0
    assert toolbar.pixel_area_spin.decimals() == 6
    assert toolbar.pixel_area_spin.suffix() == " cm²"


def test_toolbar_forwards_control_signals(qapp: QApplication) -> None:
    toolbar = AnalyzerToolbar()
    refresh_spy = QSignalSpy(toolbar.refresh_requested)
    recursive_spy = QSignalSpy(toolbar.include_subfolders_changed)
    area_spy = QSignalSpy(toolbar.pixel_area_changed)
    csv_spy = QSignalSpy(toolbar.export_csv_requested)
    plot_spy = QSignalSpy(toolbar.export_plot_requested)

    toolbar.refresh_action.trigger()
    toolbar.include_subfolders_action.setChecked(True)
    toolbar.pixel_area_spin.setValue(0.055)
    toolbar.export_csv_action.trigger()
    toolbar.export_plot_action.trigger()

    assert refresh_spy.count() == 1
    assert recursive_spy.count() == 1
    assert recursive_spy.at(0) == [True]
    assert area_spy.count() == 1
    assert area_spy.at(0) == [0.055]
    assert csv_spy.count() == 1
    assert plot_spy.count() == 1


def test_pixel_area_ignores_wheel_changes(qapp: QApplication) -> None:
    toolbar = AnalyzerToolbar()
    spin = toolbar.pixel_area_spin
    spin.setValue(0.049)
    local = QPointF(spin.rect().center())
    global_position = QPointF(spin.mapToGlobal(spin.rect().center()))
    event = QWheelEvent(
        local,
        global_position,
        QPoint(),
        QPoint(0, 120),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.ScrollUpdate,
        False,
    )

    QApplication.sendEvent(spin, event)

    assert event.isAccepted()
    assert spin.value() == 0.049
