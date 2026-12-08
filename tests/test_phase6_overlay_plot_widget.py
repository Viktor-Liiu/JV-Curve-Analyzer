"""Focused Phase 6 tests for reusable multi-curve overlay plotting."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS
from jv_curve_analyzer.ui.overlay_plot import (
    NORMAL_LINE_WIDTH,
    SIMPLIFIED_LINE_WIDTH,
    OverlayMode,
    OverlayPlotState,
    OverlayPlotWidget,
    distinct_curve_colors,
    unique_concise_record_names,
)

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_preview_has_no_layout_engine_and_idle_draws_stop_after_teardown(
    qtbot,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    widget = OverlayPlotWidget()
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
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    records = (_clone(reference, 1), _clone(reference, 2))
    assert widget.set_records(records) is not None
    assert scheduled_draws == [widget.canvas]
    assert synchronous_draws == []

    widget.close()
    assert widget.canvas._teardown_started
    widget.canvas.draw_idle()
    assert scheduled_draws == [widget.canvas]


def test_set_options_rerenders_cached_overlay_without_reanalysis(
    qtbot,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    records = (_clone(reference, 1), _clone(reference, 2))
    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)
    summary = widget.set_records(records)
    assert summary is not None

    queued_draws: list[object] = []
    monkeypatch.setattr(
        widget.canvas,
        "draw_idle",
        lambda: queued_draws.append(widget.canvas),
    )
    options = replace(
        DEFAULT_PLOT_OPTIONS,
        show_grid=False,
        show_legend=False,
        transparent_background=True,
    )
    widget.set_options(options)

    assert widget.options is options
    assert widget.render_summary is summary
    assert widget.selected_records == records
    assert widget.preview_records == records
    assert widget.plotted_records == records
    assert all(record.curve is reference.curve for record in widget.plotted_records)
    assert widget.legend is None
    assert widget.axes is not None
    assert not any(line.get_visible() for line in widget.axes.get_xgridlines())
    assert widget.figure.patch.get_alpha() == pytest.approx(0.0)
    assert queued_draws == [widget.canvas]

    widget.set_options(options)
    assert queued_draws == [widget.canvas]
    widget.close()


def test_normal_overlay_draws_only_plottable_records_with_unique_pce_legend(qtbot) -> None:  # type: ignore[no-untyped-def]
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    valid = _clone(reference, 1, status=AnalysisStatus.VALID, relative=Path("A/Pixel.csv"))
    warning = _clone(
        reference,
        2,
        status=AnalysisStatus.WARNING,
        relative=Path("B/Pixel.csv"),
    )
    invalid = AnalysisRecord(
        absolute_path=Path("C:/data/C/Pixel.csv"),
        relative_path=Path("C/Pixel.csv"),
        display_name="Pixel.csv",
        pixel_area_cm2=0.049,
        status=AnalysisStatus.INVALID,
        errors=("Missing required columns",),
    )
    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)

    summary = widget.set_records((valid, warning, invalid))

    assert summary is not None
    assert summary.mode is OverlayMode.NORMAL
    assert summary.plotted_count == 2
    assert summary.valid_count == 1
    assert summary.warning_count == 1
    assert summary.excluded_invalid_count == 1
    assert widget.state is OverlayPlotState.CURVES
    assert widget.can_export
    assert widget.plotted_records == (valid, warning)
    assert len(widget.curve_lines) == 2
    assert all(
        line.get_linewidth() == pytest.approx(NORMAL_LINE_WIDTH) for line in widget.curve_lines
    )
    assert len({line.get_color() for line in widget.curve_lines}) == 2
    assert widget.legend is None
    assert widget.axes is not None
    assert widget.axes.get_legend() is None
    assert [entry.display_name for entry in widget.legend_model.entries] == [
        "A\\Pixel.csv",
        "B\\Pixel.csv",
    ]
    assert [entry.pce_percent for entry in widget.legend_model.entries] == [
        pytest.approx(20.22, abs=0.01),
        pytest.approx(20.22, abs=0.01),
    ]
    assert [entry.color for entry in widget.legend_model.entries] == [
        line.get_color() for line in widget.curve_lines
    ]
    assert not widget.legend_view.isHidden()
    assert widget.legend_toggle.isChecked()
    assert "1 invalid excluded" in widget.status_label.text()
    assert "1 invalid/unplottable excluded" in widget.status_label.toolTip()
    assert widget.axes.get_title() == "J-V Curve Overlay"
    assert widget.axes.get_xlabel() == "Voltage / V"
    assert widget.axes.get_ylabel() == "Current density / mA cm$^{-2}$"
    gids = {artist.get_gid() for artist in widget.axes.get_children()}
    assert {"zero-current-axis", "zero-voltage-axis"} <= gids
    widget.close()


def test_simplified_overlay_uses_thin_unannotated_lines_and_no_full_legend(qtbot) -> None:  # type: ignore[no-untyped-def]
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    records = tuple(_clone(reference, index) for index in range(1, 52))
    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)

    summary = widget.set_records(records)

    assert summary is not None
    assert summary.mode is OverlayMode.SIMPLIFIED
    assert summary.plotted_count == 51
    assert widget.mode is OverlayMode.SIMPLIFIED
    assert len(widget.curve_lines) == 51
    assert all(
        line.get_linewidth() == pytest.approx(SIMPLIFIED_LINE_WIDTH) for line in widget.curve_lines
    )
    assert all(line.get_marker() == "None" for line in widget.curve_lines)
    assert all(line.get_label() == "_nolegend_" for line in widget.curve_lines)
    assert widget.legend is None
    assert widget.axes is not None
    assert widget.axes.get_legend() is None
    assert widget.axes.get_title() == "J-V Curve Overlay (simplified)"
    assert not widget.axes.patches
    assert not widget.axes.collections
    assert not widget.axes.texts
    assert widget.status_label.text().startswith("51 curves (simplified)")
    widget.close()


def test_confirmed_top_100_preview_tracks_full_selection_without_reparsing(qtbot) -> None:  # type: ignore[no-untyped-def]
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    selected = tuple(_clone(reference, index) for index in range(1, 121))
    preview = selected[:100]
    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)

    with pytest.raises(ValueError, match="explicit confirmed preview"):
        widget.set_records(selected)

    summary = widget.set_records(
        selected,
        preview_records=preview,
        mode=OverlayMode.SIMPLIFIED,
    )

    assert summary is not None
    assert summary.selected_count == 120
    assert summary.preview_count == 100
    assert summary.plotted_count == 100
    assert summary.omitted_count == 20
    assert widget.selected_records == selected
    assert widget.preview_records == preview
    assert "preview 100/120" in widget.status_label.text()
    assert "100-of-120 confirmed preview" in widget.status_label.toolTip()
    assert all(record.curve is reference.curve for record in widget.plotted_records)
    widget.close()


def test_preview_membership_mode_validation_and_empty_invalid_state(qtbot) -> None:  # type: ignore[no-untyped-def]
    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    selected = tuple(_clone(reference, index) for index in range(1, 4))
    outsider = _clone(reference, 99)
    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)

    with pytest.raises(ValueError, match="belong to the selection"):
        widget.set_records(selected, preview_records=(*selected, outsider))
    with pytest.raises(ValueError, match="require 'normal'"):
        widget.set_records(selected, mode=OverlayMode.SIMPLIFIED)

    invalid = replace(selected[0], status=AnalysisStatus.INVALID, errors=("Unreadable",))
    summary = widget.set_records((invalid,))
    assert summary is not None
    assert summary.plotted_count == 0
    assert widget.state is OverlayPlotState.ERROR
    assert not widget.can_export
    assert widget.axes is not None
    assert any("No valid or warning curves" in text.get_text() for text in widget.axes.texts)
    widget.close()


def test_overlay_helpers_are_deterministic_unique_and_export_ready(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    colors = distinct_curve_colors(50)
    assert len(colors) == 50
    assert len(set(colors)) == 50

    reference = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
    records = (
        _clone(reference, 1, relative=Path("Batch A/Pixel.csv")),
        _clone(reference, 2, relative=Path("Batch B/Pixel.csv")),
    )
    assert unique_concise_record_names(records) == (
        "Batch A\\Pixel.csv",
        "Batch B\\Pixel.csv",
    )

    widget = OverlayPlotWidget()
    qtbot.addWidget(widget)
    with pytest.raises(RuntimeError, match="No J-V curve overlay"):
        widget.save_figure(tmp_path / "empty.svg")
    widget.set_records(records)
    target = tmp_path / "overlay.svg"
    widget.save_figure(target)
    assert target.is_file()
    assert target.stat().st_size > 10_000
    widget.close()


def _clone(
    reference: AnalysisRecord,
    index: int,
    *,
    status: AnalysisStatus | None = None,
    relative: Path | None = None,
) -> AnalysisRecord:
    relative_path = relative or Path(f"Pixel {index}.csv")
    return replace(
        reference,
        absolute_path=Path("C:/data") / relative_path,
        relative_path=relative_path,
        display_name=relative_path.name,
        status=status or reference.status,
    )
