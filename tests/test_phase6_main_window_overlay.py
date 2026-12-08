from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSettings

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.ui.detail_panel import DetailPanel
from jv_curve_analyzer.ui.main_window import MainWindow

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_one_plottable_plus_invalid_keeps_single_plot_and_reports_invalid(qtbot) -> None:  # type: ignore[no-untyped-def]
    valid = _records(1)[0]
    invalid = AnalysisRecord(
        absolute_path=Path("C:/overlay/broken.csv"),
        relative_path=Path("broken.csv"),
        display_name="broken.csv",
        pixel_area_cm2=0.049,
        status=AnalysisStatus.INVALID,
        errors=("Missing required columns.",),
    )
    panel = DetailPanel()
    qtbot.addWidget(panel)

    panel.show_records((valid, invalid))

    assert panel.plot_stack.currentWidget() is panel.plot_widget
    assert panel.plot_widget.current_record is valid
    assert panel.details_stack.currentWidget() is panel.overlay_details_scroll
    assert panel.overlay_details_widget.summary_labels["selected"].text() == "2"
    assert panel.overlay_details_widget.summary_labels["invalid"].text() == "1"


def test_approved_large_preview_keeps_all_rows_selected_and_plots_top_100(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    records = _records(101)
    calls: list[tuple[int, int]] = []

    def approve(_parent, *, selected_count: int, plottable_count: int) -> bool:  # type: ignore[no-untyped-def]
        calls.append((selected_count, plottable_count))
        return True

    monkeypatch.setattr("jv_curve_analyzer.ui.main_window.confirm_top_100_preview", approve)
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._scan_finished(window.scan_generation, records)

    window.results_panel.select_all()
    qtbot.waitUntil(lambda: calls == [(101, 101)])

    assert calls == [(101, 101)]
    assert len(window.results_panel.selected_records()) == 101
    assert window.detail_panel.current_records == window.results_panel.selected_records()
    assert len(window.detail_panel.overlay_plot_widget.curve_lines) == 100
    assert window.detail_panel.overlay_details_widget.metrics_model.rowCount() == 101
    assert (
        window.detail_panel.overlay_details_widget.notice_label.text()
        == "Previewing 100 of 101 selected curves."
    )
    assert (
        min(
            record.pce_percent or 0.0
            for record in window.detail_panel.overlay_plot_widget.plotted_records
        )
        == 1.0
    )
    plot_export_request = window.detail_panel.current_export_request
    assert plot_export_request is not None
    assert plot_export_request.selected_count == 101
    export_paths = tuple(record.absolute_path for record in plot_export_request.records)
    assert export_paths == tuple(
        record.absolute_path for record in window.detail_panel.overlay_plot_widget.plotted_records
    )
    assert set(export_paths) == {record.absolute_path for record in records[1:]}
    assert window.records == records
    assert window.toolbar.export_plot_action.isEnabled()


def test_cancelled_large_preview_preserves_prior_preview_and_full_selection(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    records = _records(101)
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._scan_finished(window.scan_generation, records)
    window.results_panel.restore_selection((records[0].absolute_path, records[1].absolute_path))
    qtbot.waitUntil(lambda: len(window.detail_panel.current_records) == 2)
    previous_records = window.detail_panel.current_records
    previous_lines = tuple(window.detail_panel.overlay_plot_widget.curve_lines)
    previous_request = window.detail_panel.current_export_request
    assert previous_request is not None
    assert window.toolbar.export_plot_action.isEnabled()

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.confirm_top_100_preview",
        lambda *_args, **_kwargs: False,
    )
    window.results_panel.select_all()
    qtbot.waitUntil(lambda: "preview unchanged" in window.statusBar().currentMessage().lower())

    assert len(window.results_panel.selected_records()) == 101
    assert window.detail_panel.current_records == previous_records
    assert tuple(window.detail_panel.overlay_plot_widget.curve_lines) == previous_lines
    assert "preview unchanged" in window.statusBar().currentMessage().lower()
    current_request = window.detail_panel.current_export_request
    assert current_request is not None
    assert current_request.mode is previous_request.mode
    assert current_request.options == previous_request.options
    assert current_request.selected_count == previous_request.selected_count
    assert tuple(record.absolute_path for record in current_request.records) == tuple(
        record.absolute_path for record in previous_request.records
    )
    assert window.toolbar.export_plot_action.isEnabled()
    assert all(button.isEnabled() for button in window.detail_panel.plot_controls.export_buttons)


def _records(count: int) -> tuple[AnalysisRecord, ...]:
    base = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    assert base.metrics is not None
    return tuple(
        replace(
            base,
            absolute_path=Path(f"C:/overlay/curve-{index:03d}.csv"),
            relative_path=Path(f"curve-{index:03d}.csv"),
            display_name=f"curve-{index:03d}.csv",
            metrics=replace(base.metrics, pce_percent=float(index)),
        )
        for index in range(count)
    )


def _settings(tmp_path: Path) -> QSettings:
    settings = QSettings(str(tmp_path / "overlay.ini"), QSettings.Format.IniFormat)
    settings.clear()
    return settings
