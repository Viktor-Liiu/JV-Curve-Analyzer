"""Integration coverage for persistent plot controls and export snapshots."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.overlay import OverlayMode
from jv_curve_analyzer.plotting.plot_options import PlotOptions
from jv_curve_analyzer.ui.detail_panel import DetailPanel

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_detail_controls_update_cached_single_plot_without_changing_metrics(qtbot) -> None:  # type: ignore[no-untyped-def]
    restored = replace(
        PlotOptions(),
        show_metric_ff=False,
        show_pmax_area=False,
    )
    panel = DetailPanel(options=restored)
    qtbot.addWidget(panel)
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    original_metrics = record.metrics
    panel.show_records((record,))
    options_spy = QSignalSpy(panel.plot_options_changed)

    panel.plot_controls.grid_checkbox.setChecked(False)

    assert options_spy.count() == 1
    assert panel.plot_widget.current_record is record
    assert panel.plot_widget.current_record.metrics is original_metrics
    assert not panel.plot_widget.options.show_grid
    assert not panel.plot_controls.options.show_metric_ff
    request = panel.current_export_request
    assert request is not None
    assert request.records == (record,)
    assert request.mode is None
    assert request.options == panel.plot_controls.options


def test_overlay_export_snapshot_uses_displayed_scope_and_mode(
    qtbot, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    first = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    records = tuple(
        replace(
            first,
            absolute_path=tmp_path / f"curve-{index:02d}.csv",
            relative_path=Path(f"curve-{index:02d}.csv"),
            display_name=f"curve-{index:02d}.csv",
        )
        for index in range(51)
    )
    panel = DetailPanel()
    qtbot.addWidget(panel)

    panel.show_records(records)

    request = panel.current_export_request
    assert request is not None
    assert request.mode is OverlayMode.SIMPLIFIED
    assert request.records == panel.overlay_plot_widget.plotted_records
    assert request.selected_count == 51
    assert panel.plot_controls.overlay_mode
    assert panel.plot_controls.voc_marker_checkbox.isHidden()
    assert panel.plot_controls.legend_checkbox.isVisibleTo(panel.plot_controls)


def test_75_curve_detail_overlay_keeps_axes_usable_and_summary_available(
    qtbot,
    tmp_path: Path,
) -> None:  # type: ignore[no-untyped-def]
    first = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    records = tuple(
        replace(
            first,
            absolute_path=tmp_path / f"curve-{index:02d}.csv",
            relative_path=Path(f"curve-{index:02d}.csv"),
            display_name=f"curve-{index:02d}.csv",
        )
        for index in range(75)
    )
    panel = DetailPanel()
    qtbot.addWidget(panel)

    panel.show_records(records)

    overlay = panel.overlay_plot_widget
    axes = overlay.axes
    summary = panel.overlay_details_widget.current_summary
    assert overlay.mode is OverlayMode.SIMPLIFIED
    assert len(overlay.curve_lines) == 75
    assert overlay.legend_model.rowCount() == 75
    assert overlay.legend_view.isHidden()
    assert not overlay.legend_toggle.isChecked()
    assert axes is not None
    assert axes.get_legend() is None
    assert axes.get_position().x1 >= 0.94
    assert axes.get_position().width >= 0.65
    assert summary is not None
    assert summary.selected_count == 75
    assert summary.plottable_count == 75
    assert summary.previewed_count == 75
    assert panel.overlay_details_widget.summary_labels["selected"].text() == "75"
    assert panel.overlay_details_widget.metrics_model.rowCount() == 75


def test_detail_panel_forwards_distinct_export_actions_only_when_enabled(qtbot) -> None:  # type: ignore[no-untyped-def]
    panel = DetailPanel()
    qtbot.addWidget(panel)
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    panel.show_records((record,))
    spies = (
        QSignalSpy(panel.copy_png_requested),
        QSignalSpy(panel.save_png_requested),
        QSignalSpy(panel.copy_svg_requested),
        QSignalSpy(panel.save_svg_requested),
    )

    assert all(not button.isEnabled() for button in panel.plot_controls.export_buttons)
    panel.set_export_enabled(True)
    for button in panel.plot_controls.export_buttons:
        qtbot.mouseClick(button, Qt.MouseButton.LeftButton)

    assert [spy.count() for spy in spies] == [1, 1, 1, 1]
    panel.show_empty()
    assert panel.current_export_request is None
    assert all(not button.isEnabled() for button in panel.plot_controls.export_buttons)


def test_mode_switches_and_empty_state_release_hidden_plot_resources(
    qtbot,
    tmp_path: Path,
) -> None:  # type: ignore[no-untyped-def]
    base = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    records = tuple(
        replace(
            base,
            absolute_path=tmp_path / f"curve-{index:02d}.csv",
            relative_path=Path(f"curve-{index:02d}.csv"),
            display_name=f"curve-{index:02d}.csv",
        )
        for index in range(50)
    )
    panel = DetailPanel()
    qtbot.addWidget(panel)

    panel.show_records(records)
    assert len(panel.overlay_plot_widget.plotted_records) == 50
    assert len(panel.overlay_plot_widget.curve_lines) == 50

    panel.show_records((base,))
    assert panel.overlay_plot_widget.plotted_records == ()
    assert panel.overlay_plot_widget.curve_lines == []
    assert panel.overlay_plot_widget.legend_model.rowCount() == 0

    panel.show_records(records)
    assert panel.plot_widget.current_record is None
    assert panel.plot_widget.axes is None
    assert panel.details_widget.current_record is None
    panel.show_empty()
    assert panel.overlay_plot_widget.selected_records == ()
    assert panel.overlay_plot_widget.curve_lines == []
    assert panel.overlay_details_widget.current_plan is None
