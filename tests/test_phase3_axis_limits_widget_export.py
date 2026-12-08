"""Phase 3 integration contracts for previews, detail state, and clean export."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QSignalSpy

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.core.overlay import build_overlay_plan
from jv_curve_analyzer.plotting.plot_limits import PlotLimits
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS
from jv_curve_analyzer.plotting.plot_renderer import EffectivePlotLimits, calculate_plot_limits
from jv_curve_analyzer.services.plot_export import (
    PlotExportRequest,
    render_export_figure,
    render_png_bytes,
    render_svg_bytes,
)
from jv_curve_analyzer.ui.axis_limits_controls import AxisLimitsControls
from jv_curve_analyzer.ui.detail_panel import DetailPanel
from jv_curve_analyzer.ui.main_window import MainWindow
from jv_curve_analyzer.ui.overlay_plot import OverlayPlotWidget
from jv_curve_analyzer.ui.single_curve_plot import SingleCurvePlotWidget

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"
INITIAL_BOUNDS = (-0.25, 1.25, -45.0, 40.0)
UPDATED_BOUNDS = (-0.4, 1.4, -48.0, 44.0)


def test_single_widget_preserves_cached_analysis_and_manual_limits_across_renders(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    limits = PlotLimits.manual(*INITIAL_BOUNDS)
    widget = SingleCurvePlotWidget(plot_limits=limits)
    qtbot.addWidget(widget)
    record = _reference_record()
    original_curve = record.curve
    original_metrics = record.metrics

    assert widget.set_record(record)
    assert widget.plot_limits == limits
    assert widget.effective_limits == EffectivePlotLimits(*INITIAL_BOUNDS)
    _assert_axes_limits(widget, INITIAL_BOUNDS)

    widget.set_options(replace(DEFAULT_PLOT_OPTIONS, show_grid=False))
    assert widget.current_record is record
    assert widget.current_record.curve is original_curve
    assert widget.current_record.metrics is original_metrics
    assert widget.plot_limits == limits
    assert widget.effective_limits == EffectivePlotLimits(*INITIAL_BOUNDS)
    _assert_axes_limits(widget, INITIAL_BOUNDS)

    automatic = PlotLimits.auto_limits()
    widget.set_plot_limits(automatic)
    assert widget.plot_limits == automatic
    assert widget.current_record is record
    assert widget.effective_limits is not None
    assert widget.axes is not None
    assert widget.axes.get_xlim() == pytest.approx(
        (widget.effective_limits.x_min, widget.effective_limits.x_max)
    )
    assert widget.axes.get_ylim() == pytest.approx(
        (widget.effective_limits.y_min, widget.effective_limits.y_max)
    )


def test_overlay_widget_preserves_selection_summary_and_manual_limits(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    reference = _reference_record()
    records = (_clone(reference, 1), _clone(reference, 2))
    limits = PlotLimits.manual(*INITIAL_BOUNDS)
    widget = OverlayPlotWidget(plot_limits=limits)
    qtbot.addWidget(widget)

    summary = widget.set_records(records)
    assert summary is not None
    original_curves = tuple(record.curve for record in records)
    assert widget.plot_limits == limits
    assert widget.effective_limits == EffectivePlotLimits(*INITIAL_BOUNDS)
    _assert_axes_limits(widget, INITIAL_BOUNDS)

    widget.set_plot_limits(PlotLimits.manual(*UPDATED_BOUNDS))
    assert widget.selected_records == records
    assert widget.preview_records == records
    assert widget.plotted_records == records
    assert widget.render_summary is summary
    assert tuple(record.curve for record in widget.plotted_records) == original_curves
    assert widget.effective_limits == EffectivePlotLimits(*UPDATED_BOUNDS)
    _assert_axes_limits(widget, UPDATED_BOUNDS)

    widget.set_options(replace(DEFAULT_PLOT_OPTIONS, show_grid=False))
    assert widget.selected_records == records
    assert widget.render_summary is summary
    assert widget.plot_limits == PlotLimits.manual(*UPDATED_BOUNDS)
    _assert_axes_limits(widget, UPDATED_BOUNDS)


def test_manual_limits_survive_different_single_records_and_single_overlay_switching(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    reference = _reference_record()
    second = _clone(reference, 2)
    limits = PlotLimits.manual(*INITIAL_BOUNDS)
    panel = DetailPanel(plot_limits=limits)
    qtbot.addWidget(panel)

    panel.show_records((reference,))
    _assert_axes_limits(panel.plot_widget, INITIAL_BOUNDS)
    panel.show_records((second,))
    assert panel.plot_widget.current_record is second
    _assert_axes_limits(panel.plot_widget, INITIAL_BOUNDS)
    panel.show_records((reference, second))
    assert panel.plot_stack.currentWidget() is panel.overlay_plot_widget
    _assert_axes_limits(panel.overlay_plot_widget, INITIAL_BOUNDS)
    panel.show_records((reference,))
    assert panel.plot_stack.currentWidget() is panel.plot_widget
    _assert_axes_limits(panel.plot_widget, INITIAL_BOUNDS)


def test_refresh_and_pixel_area_recalculation_do_not_reset_manual_limits(
    qtbot, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    settings = QSettings(str(tmp_path / "limits-window.ini"), QSettings.Format.IniFormat)
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)
    limits = PlotLimits.manual(*INITIAL_BOUNDS)
    window.detail_panel.set_plot_limits(limits)
    window._plot_limits_changed(limits)
    window._selected_folder = tmp_path

    window.refresh()
    window.scan_debounce_timer.stop()
    assert window.detail_panel.plot_widget.plot_limits == limits
    assert window.detail_panel.overlay_plot_widget.plot_limits == limits

    window._pixel_area_changed(0.075)
    window.scan_debounce_timer.stop()
    assert window.detail_panel.plot_widget.plot_limits == limits
    assert window.detail_panel.overlay_plot_widget.plot_limits == limits
    assert window.settings_service.plot_limits() == limits


def test_detail_controls_propagate_limits_and_single_export_uses_exact_preview(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    initial = PlotLimits.manual(*INITIAL_BOUNDS)
    panel = DetailPanel(plot_limits=initial)
    qtbot.addWidget(panel)
    record = _reference_record()
    panel.show_records((record,))

    assert panel.plot_widget.plot_limits == initial
    assert panel.overlay_plot_widget.plot_limits == initial
    controls = panel.findChild(AxisLimitsControls)
    assert controls is not None
    signal_spy = QSignalSpy(panel.plot_limits_changed)
    _set_control_values(controls, UPDATED_BOUNDS)
    qtbot.mouseClick(controls.apply_button, Qt.MouseButton.LeftButton)

    assert signal_spy.count() == 1
    assert signal_spy.at(0) == [PlotLimits.manual(*UPDATED_BOUNDS)]
    assert panel.plot_widget.plot_limits == PlotLimits.manual(*UPDATED_BOUNDS)
    assert panel.overlay_plot_widget.plot_limits == PlotLimits.manual(*UPDATED_BOUNDS)

    live_figure = panel.plot_widget.figure
    live_axes = panel.plot_widget.axes
    assert live_axes is not None
    live_size = tuple(float(value) for value in live_figure.get_size_inches())
    live_limits = (live_axes.get_xlim(), live_axes.get_ylim())
    request = panel.current_export_request
    assert request is not None
    assert request.limits == panel.plot_widget.effective_limits
    assert request.limits == EffectivePlotLimits(*UPDATED_BOUNDS)

    export_figure = render_export_figure(request)
    try:
        assert export_figure.axes[0].get_xlim() == pytest.approx(UPDATED_BOUNDS[:2])
        assert export_figure.axes[0].get_ylim() == pytest.approx(UPDATED_BOUNDS[2:])
    finally:
        export_figure.clear()

    assert panel.plot_widget.figure is live_figure
    assert panel.plot_widget.axes is live_axes
    assert tuple(float(value) for value in live_figure.get_size_inches()) == live_size
    assert live_axes.get_xlim() == pytest.approx(live_limits[0])
    assert live_axes.get_ylim() == pytest.approx(live_limits[1])


def test_overlay_export_captures_effective_preview_limits_without_live_mutation(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    reference = _reference_record()
    records = (_clone(reference, 1), _clone(reference, 2))
    panel = DetailPanel(plot_limits=PlotLimits.auto_limits())
    qtbot.addWidget(panel)
    panel.show_records(records)

    widget = panel.overlay_plot_widget
    effective = widget.effective_limits
    assert effective is not None
    live_figure = widget.figure
    live_axes = widget.axes
    assert live_axes is not None
    live_size = tuple(float(value) for value in live_figure.get_size_inches())
    live_limits = (live_axes.get_xlim(), live_axes.get_ylim())

    request = panel.current_export_request
    assert request is not None
    assert request.records == records
    assert request.limits == effective

    export_figure = render_export_figure(request)
    try:
        assert export_figure.axes[0].get_xlim() == pytest.approx((effective.x_min, effective.x_max))
        assert export_figure.axes[0].get_ylim() == pytest.approx((effective.y_min, effective.y_max))
    finally:
        export_figure.clear()

    assert widget.figure is live_figure
    assert widget.axes is live_axes
    assert tuple(float(value) for value in live_figure.get_size_inches()) == live_size
    assert live_axes.get_xlim() == pytest.approx(live_limits[0])
    assert live_axes.get_ylim() == pytest.approx(live_limits[1])


def test_manual_limits_flow_through_real_png_and_svg_encoders() -> None:
    record = _reference_record()
    limits = EffectivePlotLimits(*INITIAL_BOUNDS)
    request = PlotExportRequest.single(record, limits=limits)

    rendered = render_export_figure(request)
    try:
        assert rendered.axes[0].get_xlim() == pytest.approx(INITIAL_BOUNDS[:2])
        assert rendered.axes[0].get_ylim() == pytest.approx(INITIAL_BOUNDS[2:])
    finally:
        rendered.clear()

    png = render_png_bytes(request)
    svg = render_svg_bytes(request)
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert b"<svg" in svg


def test_large_auto_overlay_limits_use_only_the_approved_top_100_preview(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    reference = _reference_record()
    assert reference.curve is not None
    regular_records = tuple(_clone(reference, index) for index in range(100))
    outlier_curve = replace(
        reference.curve,
        current_density_ma_cm2=reference.curve.current_density_ma_cm2 * 100.0,
    )
    assert reference.metrics is not None
    outlier = replace(
        _clone(reference, 100),
        curve=outlier_curve,
        metrics=replace(reference.metrics, pce_percent=-1.0),
    )
    plan = build_overlay_plan((*regular_records, outlier), approve_large_preview=True)
    assert len(plan.preview_records) == 100
    assert outlier.absolute_path not in {record.absolute_path for record in plan.preview_records}

    panel = DetailPanel(plot_limits=PlotLimits.auto_limits())
    qtbot.addWidget(panel)
    panel.show_overlay_plan(plan)

    voltage = [
        float(value)
        for record in plan.preview_records
        if record.curve is not None
        for value in record.curve.voltage_v
    ]
    current = [
        float(value)
        for record in plan.preview_records
        if record.curve is not None
        for value in record.curve.current_density_ma_cm2
    ]
    expected = calculate_plot_limits(voltage, current)
    assert panel.overlay_plot_widget.effective_limits == expected
    assert panel.overlay_plot_widget.effective_limits is not None
    assert panel.overlay_plot_widget.effective_limits.y_max < float(
        outlier_curve.current_density_ma_cm2.max()
    )


def _reference_record() -> AnalysisRecord:
    return analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)


def _clone(reference: AnalysisRecord, index: int) -> AnalysisRecord:
    relative_path = Path(f"Pixel {index}.csv")
    return replace(
        reference,
        absolute_path=Path("C:/data") / relative_path,
        relative_path=relative_path,
        display_name=relative_path.name,
    )


def _assert_axes_limits(
    widget: SingleCurvePlotWidget | OverlayPlotWidget,
    bounds: tuple[float, float, float, float],
) -> None:
    assert widget.axes is not None
    assert widget.axes.get_xlim() == pytest.approx(bounds[:2])
    assert widget.axes.get_ylim() == pytest.approx(bounds[2:])


def _set_control_values(
    controls: AxisLimitsControls,
    values: tuple[float, float, float, float],
) -> None:
    for spinbox, value in zip(controls.spin_boxes, values, strict=True):
        spinbox.setValue(value)
