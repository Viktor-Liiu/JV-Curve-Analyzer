from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.formatting import MISSING_VALUE
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.core.overlay import build_overlay_plan
from jv_curve_analyzer.models.overlay_metrics_table_model import OverlayMetricsTableModel
from jv_curve_analyzer.ui.overlay_details_widget import OverlayDetailsWidget

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_overlay_metrics_model_preserves_supplied_order_and_formats_missing_values() -> None:
    records = (
        _record("third.csv", 23.456, AnalysisStatus.WARNING),
        _record("first.csv", 12.0, AnalysisStatus.VALID),
        _record("broken.csv", None, AnalysisStatus.INVALID),
    )
    model = OverlayMetricsTableModel(records)

    assert model.records == records
    assert model.rowCount() == 3
    assert [model.headerData(column, Qt.Orientation.Horizontal) for column in range(5)] == [
        "File",
        "Voc",
        "Jsc",
        "FF",
        "PCE",
    ]
    assert model.data(model.index(0, 0)) == "third.csv"
    assert model.data(model.index(1, 0)) == "first.csv"
    assert model.data(model.index(0, 4)) == "23.46%"
    assert model.data(model.index(2, 4)) == MISSING_VALUE


def test_overlay_details_shows_counts_statistics_and_all_selected_rows(qtbot) -> None:
    records = (
        _record("best.csv", 22.0, AnalysisStatus.VALID),
        _record("warning.csv", 18.0, AnalysisStatus.WARNING),
        _record("broken.csv", None, AnalysisStatus.INVALID),
    )
    widget = OverlayDetailsWidget()
    qtbot.addWidget(widget)

    widget.set_plan(build_overlay_plan(records))

    assert widget.current_summary is not None
    assert widget.summary_labels["selected"].text() == "3"
    assert widget.summary_labels["valid"].text() == "1"
    assert widget.summary_labels["warning"].text() == "1"
    assert widget.summary_labels["invalid"].text() == "1"
    assert widget.summary_labels["previewed"].text() == "2"
    assert widget.summary_labels["best_pce"].text() == "22.00%"
    assert widget.summary_labels["mean_pce"].text() == "20.00%"
    assert widget.summary_labels["median_pce"].text() == "20.00%"
    assert widget.summary_labels["minimum_pce"].text() == "18.00%"
    assert widget.summary_labels["pce_range"].text() == "4.00%"
    assert widget.metrics_model.records == records
    assert widget.metrics_model.rowCount() == 3
    assert widget.notice_label.isHidden()


def test_overlay_details_uses_two_persistent_tabs_without_recreating_content(qtbot) -> None:
    first_records = (
        _record("first.csv", 20.0, AnalysisStatus.VALID),
        _record("second.csv", 18.0, AnalysisStatus.WARNING),
    )
    replacement_records = (_record("replacement.csv", 19.0, AnalysisStatus.VALID),)
    widget = OverlayDetailsWidget()
    qtbot.addWidget(widget)

    assert widget.tabs is widget.tab_widget
    assert widget.tabs.count() == 2
    assert widget.tabs.widget(0) is widget.summary_tab
    assert widget.tabs.widget(1) is widget.selected_curves_tab
    assert widget.tabs.tabText(0) == "Summary"
    assert widget.tabs.tabText(1) == "Selected Curves"
    assert widget.summary_page is widget.summary_tab
    assert widget.selected_curves_page is widget.selected_curves_tab
    assert widget.summary_group.parentWidget() is widget.summary_tab
    assert widget.metrics_table.parentWidget() is widget.selected_curves_tab
    assert widget.summary_tab.layout().indexOf(widget.summary_group) >= 0
    assert widget.selected_curves_tab.layout().indexOf(widget.metrics_table) >= 0
    assert widget.layout().indexOf(widget.notice_label) == 0
    assert widget.layout().indexOf(widget.tabs) == 1
    assert set(widget.summary_labels) == {
        "selected",
        "valid",
        "warning",
        "invalid",
        "previewed",
        "best_pce",
        "mean_pce",
        "median_pce",
        "minimum_pce",
        "pce_range",
    }

    persistent_widgets = (
        widget.tabs,
        widget.summary_tab,
        widget.selected_curves_tab,
        widget.summary_group,
        widget.metrics_table,
        widget.metrics_model,
    )
    widget.tabs.setCurrentWidget(widget.selected_curves_tab)
    widget.set_plan(build_overlay_plan(first_records))
    widget.clear()
    widget.set_plan(build_overlay_plan(replacement_records))

    current_widgets = (
        widget.tabs,
        widget.summary_tab,
        widget.selected_curves_tab,
        widget.summary_group,
        widget.metrics_table,
        widget.metrics_model,
    )
    assert all(
        current is original
        for current, original in zip(current_widgets, persistent_widgets, strict=True)
    )
    assert widget.tabs.currentWidget() is widget.selected_curves_tab
    assert widget.metrics_model.records == replacement_records


def test_overlay_details_explicitly_reports_limited_top_100_preview(qtbot) -> None:
    records = tuple(
        _record(f"curve-{index}.csv", float(index), AnalysisStatus.VALID) for index in range(102)
    )
    widget = OverlayDetailsWidget()
    qtbot.addWidget(widget)

    widget.set_plan(build_overlay_plan(records, approve_large_preview=True))

    assert widget.summary_labels["selected"].text() == "102"
    assert widget.summary_labels["previewed"].text() == "100"
    assert widget.notice_label.text() == "Previewing 100 of 102 selected curves."
    assert not widget.notice_label.isHidden()
    assert widget.metrics_model.rowCount() == 102


def test_overlay_details_can_clear_existing_plan(qtbot) -> None:
    widget = OverlayDetailsWidget()
    qtbot.addWidget(widget)
    widget.set_plan(build_overlay_plan((_record("curve.csv", 20.0, AnalysisStatus.VALID),)))

    widget.clear()

    assert widget.current_plan is None
    assert widget.current_summary is None
    assert widget.metrics_model.rowCount() == 0
    assert widget.notice_label.isHidden()


def _record(name: str, pce: float | None, status: AnalysisStatus) -> AnalysisRecord:
    path = Path("C:/measurements") / name
    if status is AnalysisStatus.INVALID:
        return AnalysisRecord(
            absolute_path=path,
            relative_path=Path(name),
            display_name=name,
            pixel_area_cm2=0.049,
            status=status,
            errors=("Invalid test file.",),
        )
    base = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    assert base.metrics is not None
    return replace(
        base,
        absolute_path=path,
        relative_path=Path(name),
        display_name=name,
        status=status,
        metrics=replace(base.metrics, pce_percent=pce),
    )
