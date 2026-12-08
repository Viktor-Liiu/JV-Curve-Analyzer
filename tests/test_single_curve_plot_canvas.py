"""Focused tests for the reusable Phase 5 single-curve plot canvas."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from matplotlib.patches import Rectangle

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS
from jv_curve_analyzer.ui.single_curve_plot import (
    CURVE_COLOR,
    PlotState,
    SingleCurvePlotWidget,
    calculate_plot_limits,
)

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_preview_has_no_layout_engine_and_idle_draws_stop_after_teardown(
    qtbot,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)
    assert widget.figure.get_layout_engine() is None

    scheduled_draws: list[object] = []
    synchronous_draws: list[object] = []
    original_draw_idle = widget.canvas.draw_idle

    def track_draw_idle() -> None:
        if not widget.canvas._teardown_started:
            scheduled_draws.append(widget.canvas)
        original_draw_idle()

    monkeypatch.setattr(widget.canvas, "draw_idle", track_draw_idle)
    monkeypatch.setattr(
        widget.canvas,
        "draw",
        lambda *args, **kwargs: synchronous_draws.append(widget.canvas),
    )
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    assert widget.set_record(record)
    assert scheduled_draws == [widget.canvas]
    assert synchronous_draws == []

    widget.close()
    assert widget.canvas._teardown_started
    widget.canvas.draw_idle()
    assert scheduled_draws == [widget.canvas]


def test_reference_record_renders_scientific_curve_and_measured_mpp(qtbot) -> None:  # type: ignore[no-untyped-def]
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)

    assert widget.set_record(record)
    assert widget.state is PlotState.CURVE
    assert widget.can_export
    assert widget.current_record is record
    assert widget.figure.dpi == pytest.approx(120.0)
    assert widget.axes is not None
    assert widget.curve_line is not None
    assert widget.curve_line.get_color() == CURVE_COLOR
    assert np.asarray(widget.curve_line.get_xdata()).tolist() == pytest.approx(
        record.curve.voltage_v.tolist()  # type: ignore[union-attr]
    )
    assert widget.axes.get_xlabel() == "Voltage / V"
    assert widget.axes.get_ylabel() == "Current density / mA cm$^{-2}$"

    gids = {artist.get_gid() for artist in widget.axes.get_children()}
    assert {"jv-curve", "zero-current-axis", "zero-voltage-axis"} <= gids
    assert {
        "voc-marker",
        "jsc-marker",
        "mpp-marker",
        "pmax-rectangle",
        "ideal-rectangle",
    } <= gids

    assert widget.mpp_marker is not None
    mpp_offset = widget.mpp_marker.get_offsets()[0]
    assert mpp_offset.tolist() == pytest.approx([record.vmpp_v, record.jmpp_ma_cm2])
    assert record.vmpp_v in record.curve.voltage_v  # type: ignore[union-attr]
    assert record.jmpp_ma_cm2 in record.curve.current_density_ma_cm2  # type: ignore[union-attr]

    assert isinstance(widget.mpp_rectangle, Rectangle)
    assert widget.mpp_rectangle.get_width() == pytest.approx(record.vmpp_v)
    assert widget.mpp_rectangle.get_height() == pytest.approx(record.jmpp_ma_cm2)
    assert isinstance(widget.ideal_rectangle, Rectangle)
    assert widget.ideal_rectangle.get_width() == pytest.approx(record.voc_v)
    assert widget.ideal_rectangle.get_height() == pytest.approx(record.jsc_ma_cm2)

    annotations = {text.get_text(): text for text in widget.axes.texts}
    assert {"Voc", "Jsc", "MPP"} <= annotations.keys()
    assert all(annotations[label].get_fontweight() == "bold" for label in ("Voc", "Jsc", "MPP"))
    assert widget.information_box is not None
    assert widget.information_box.get_gid() == "plot-information-box"
    assert widget.information_box.loc == 3
    widget.close()


def test_information_box_uses_reference_artist_labels(qtbot) -> None:  # type: ignore[no-untyped-def]
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)
    widget.set_record(record)

    assert widget.information_box is not None
    assert widget.information_legend_labels == (
        "J-V curve",
        "Pmax rectangle",
        "Ideal Voc x Jsc",
    )
    assert len(widget.information_metric_lines) == 4
    widget.close()


def test_set_options_rerenders_cached_record_without_reanalysis(
    qtbot,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    original_metrics = record.metrics
    original_curve = record.curve
    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)
    assert widget.set_record(record)

    queued_draws: list[object] = []
    monkeypatch.setattr(
        widget.canvas,
        "draw_idle",
        lambda: queued_draws.append(widget.canvas),
    )
    options = replace(
        DEFAULT_PLOT_OPTIONS,
        show_voc_marker=False,
        show_metric_pce=False,
    )
    widget.set_options(options)

    assert widget.options is options
    assert widget.current_record is record
    assert widget.current_record.metrics is original_metrics
    assert widget.current_record.curve is original_curve
    assert widget.voc_marker is None
    assert widget.information_box is not None
    assert all("PCE =" not in line for line in widget.information_metric_lines)
    assert queued_draws == [widget.canvas]

    widget.set_options(options)
    assert queued_draws == [widget.canvas]
    widget.close()


def test_plot_limits_include_data_zero_and_metric_points() -> None:
    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    assert record.curve is not None
    limits = calculate_plot_limits(
        record.curve.voltage_v,
        record.curve.current_density_ma_cm2,
        record.metrics,
    )

    assert limits.x_min < min(0.0, float(record.curve.voltage_v.min()))
    assert limits.x_max > max(record.voc_v or 0.0, float(record.curve.voltage_v.max()))
    assert limits.y_min < min(0.0, float(record.curve.current_density_ma_cm2.min()))
    assert limits.y_max > max(
        record.jsc_ma_cm2 or 0.0, float(record.curve.current_density_ma_cm2.max())
    )
    assert (limits.x_min, limits.x_max) == pytest.approx((-0.127, 0.953), abs=1e-10)
    assert (limits.y_min, limits.y_max) == pytest.approx(
        (-16.055935406269164, 36.71560759863886), abs=1e-10
    )

    degenerate = calculate_plot_limits([0.0, 0.0], [0.0, 0.0])
    assert degenerate.x_min < 0.0 < degenerate.x_max
    assert degenerate.y_min < 0.0 < degenerate.y_max


def test_empty_and_invalid_states_clear_previous_curve(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)
    valid_record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    assert widget.set_record(valid_record)

    invalid_record = AnalysisRecord(
        absolute_path=tmp_path / "invalid.csv",
        relative_path=Path("invalid.csv"),
        display_name="invalid.csv",
        pixel_area_cm2=0.049,
        status=AnalysisStatus.INVALID,
        errors=("Missing required columns",),
    )
    assert not widget.set_record(invalid_record)
    assert widget.state is PlotState.ERROR
    assert not widget.can_export
    assert widget.current_record is None
    assert widget.curve_line is None
    assert widget.information_box is None
    assert widget.title_label.toolTip() == str(invalid_record.absolute_path)
    assert widget.axes is not None
    assert any("Missing required columns" in text.get_text() for text in widget.axes.texts)

    assert not widget.set_record(None)
    assert widget.state is PlotState.EMPTY
    assert widget.information_box is None
    assert widget.title_label.toolTip() == ""
    assert any("Select one analyzed file" in text.get_text() for text in widget.axes.texts)
    widget.close()


def test_export_requires_a_curve_and_writes_high_resolution_png(
    qtbot, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    widget = SingleCurvePlotWidget()
    qtbot.addWidget(widget)
    with pytest.raises(RuntimeError, match="No valid J-V curve"):
        widget.save_figure(tmp_path / "empty.png")

    record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    widget.set_record(record)
    target = tmp_path / "reference.png"
    widget.save_figure(target, dpi=300)

    assert target.is_file()
    assert target.stat().st_size > 10_000
    widget.close()
