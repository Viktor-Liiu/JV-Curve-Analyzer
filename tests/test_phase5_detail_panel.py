from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import shiboken6
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QSplitter, QWidget

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisStatus
from jv_curve_analyzer.ui.detail_panel import (
    DETAILS_BODY_MINIMUM_HEIGHT,
    DETAILS_HEADER_HEIGHT,
    DETAILS_LAYOUT_SPACING,
    PLOT_MINIMUM_HEIGHT,
    PLOT_MINIMUM_WIDTH,
    DetailPanel,
)
from jv_curve_analyzer.ui.main_window import MainWindow
from jv_curve_analyzer.ui.overlay_plot import OverlayPlotState
from jv_curve_analyzer.ui.single_curve_plot import PlotState

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_detail_panel_renders_one_cached_valid_record(qtbot) -> None:  # type: ignore[no-untyped-def]
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    panel = DetailPanel()
    qtbot.addWidget(panel)

    panel.show_records((record,))

    assert panel.current_records == (record,)
    assert panel.can_export
    assert panel.plot_widget.state is PlotState.CURVE
    assert panel.plot_widget.current_record is record
    assert panel.plot_widget.title_label.text() == record.display_name
    assert panel.details_widget.current_record is record
    assert panel.splitter.count() == 2


def test_qc_invalid_record_with_arrays_is_never_plotted(qtbot) -> None:  # type: ignore[no-untyped-def]
    valid = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    invalid = replace(
        valid,
        status=AnalysisStatus.INVALID,
        errors=("QC rejected this curve.",),
    )
    panel = DetailPanel()
    qtbot.addWidget(panel)
    panel.show_records((valid,))

    panel.show_records((invalid,))

    assert invalid.curve is not None
    assert not panel.can_export
    assert panel.plot_widget.state is PlotState.ERROR
    assert panel.plot_widget.curve_line is None
    assert panel.details_widget.current_record is invalid
    assert "QC rejected" in panel.details_widget.record_messages_text.toPlainText()


def test_multiple_records_enter_overlay_without_changing_records(qtbot) -> None:  # type: ignore[no-untyped-def]
    first = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    second = replace(
        first,
        absolute_path=FIXTURE.with_name("copy.csv"),
        relative_path=Path("copy.csv"),
        display_name="copy.csv",
    )
    panel = DetailPanel()
    qtbot.addWidget(panel)

    panel.show_records((first, second))

    assert panel.current_records == (first, second)
    assert panel.plot_stack.currentWidget() is panel.overlay_plot_widget
    assert panel.overlay_plot_widget.state is OverlayPlotState.CURVES
    assert panel.can_export
    assert len(panel.overlay_plot_widget.curve_lines) == 2
    assert panel.overlay_details_widget.summary_labels["selected"].text() == "2"


def test_detail_panel_keeps_persistent_pages_and_plot_minimum_under_table_pressure(
    qtbot,
) -> None:  # type: ignore[no-untyped-def]
    base = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    records = tuple(
        replace(
            base,
            absolute_path=Path(f"C:/overlay/curve-{index:03d}.csv"),
            relative_path=Path(f"curve-{index:03d}.csv"),
            display_name=f"curve-{index:03d}.csv",
        )
        for index in range(60)
    )
    panel = DetailPanel()
    qtbot.addWidget(panel)
    persistent_widgets = (
        panel.plot_stack,
        panel.plot_widget,
        panel.overlay_plot_widget,
        panel.details_stack,
        panel.details_scroll,
        panel.details_widget,
        panel.overlay_details_scroll,
        panel.overlay_details_widget,
        panel.overlay_details_widget.tabs,
        panel.overlay_details_widget.summary_tab,
        panel.overlay_details_widget.selected_curves_tab,
    )

    panel.resize(700, 720)
    panel.show()
    qtbot.wait(10)
    panel.splitter.setSizes([430, 250])
    custom_splitter_state = bytes(panel.splitter.saveState())

    panel.show_records((base,))
    panel.show_records(records)
    panel.show_empty()
    panel.show_records(records)

    current_widgets = (
        panel.plot_stack,
        panel.plot_widget,
        panel.overlay_plot_widget,
        panel.details_stack,
        panel.details_scroll,
        panel.details_widget,
        panel.overlay_details_scroll,
        panel.overlay_details_widget,
        panel.overlay_details_widget.tabs,
        panel.overlay_details_widget.summary_tab,
        panel.overlay_details_widget.selected_curves_tab,
    )
    assert all(
        current is original
        for current, original in zip(current_widgets, persistent_widgets, strict=True)
    )
    assert bytes(panel.splitter.saveState()) == custom_splitter_state
    assert panel.plot_stack.count() == 2
    assert panel.details_stack.count() == 2
    assert not panel.splitter.childrenCollapsible()
    assert not panel.splitter.isCollapsible(0)
    assert not panel.splitter.isCollapsible(1)
    assert panel.plot_stack.minimumWidth() == PLOT_MINIMUM_WIDTH
    assert panel.plot_stack.minimumHeight() == PLOT_MINIMUM_HEIGHT
    assert panel.plot_widget.minimumWidth() == PLOT_MINIMUM_WIDTH
    assert panel.plot_widget.minimumHeight() == PLOT_MINIMUM_HEIGHT
    assert panel.overlay_plot_widget.minimumWidth() == PLOT_MINIMUM_WIDTH
    assert panel.overlay_plot_widget.minimumHeight() == PLOT_MINIMUM_HEIGHT
    assert panel.details_stack.minimumHeight() == DETAILS_BODY_MINIMUM_HEIGHT
    assert panel.overlay_details_widget.metrics_model.rowCount() == 60

    panel.splitter.setSizes([0, 10_000])
    qtbot.wait(10)

    plot_height, details_height = panel.splitter.sizes()
    assert plot_height >= PLOT_MINIMUM_HEIGHT
    assert (
        details_height
        >= DETAILS_HEADER_HEIGHT + DETAILS_LAYOUT_SPACING + DETAILS_BODY_MINIMUM_HEIGHT
    )
    assert panel.details_stack.height() >= DETAILS_BODY_MINIMUM_HEIGHT
    panel.close()


def test_main_window_selection_drives_preview_and_export_availability(
    qtbot, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    settings = QSettings(str(tmp_path / "phase5.ini"), QSettings.Format.IniFormat)
    settings.clear()
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    window._scan_finished(window.scan_generation, (record,))

    window.results_panel.table.selectRow(0)
    qtbot.waitUntil(lambda: window.detail_panel.plot_widget.current_record is record)

    assert window.detail_panel.plot_widget.current_record is record
    assert window.toolbar.export_plot_action.isEnabled()

    window.results_panel.clear_selection()
    qtbot.waitUntil(lambda: window.detail_panel.plot_widget.state is PlotState.EMPTY)
    assert window.detail_panel.plot_widget.state is PlotState.EMPTY
    assert not window.toolbar.export_plot_action.isEnabled()


def test_foreign_horizontal_splitter_state_is_rejected_and_invariants_restored(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    foreign = QSplitter(Qt.Orientation.Horizontal)
    foreign.addWidget(QWidget())
    foreign.addWidget(QWidget())
    foreign.resize(700, 300)
    foreign.setSizes([500, 200])
    qtbot.addWidget(foreign)
    foreign.show()
    foreign_state = foreign.saveState()

    panel = DetailPanel()
    qtbot.addWidget(panel)
    panel.resize(900, 750)
    panel.show()
    qtbot.wait(10)

    assert not panel.restore_splitter_state_safely(foreign_state)
    assert panel.splitter.orientation() == Qt.Orientation.Vertical
    assert not panel.splitter.childrenCollapsible()
    assert not panel.splitter.isCollapsible(0)
    assert not panel.splitter.isCollapsible(1)
    assert panel.details_stack.height() >= DETAILS_BODY_MINIMUM_HEIGHT


def test_parseable_splitter_state_cannot_mutate_handle_or_collapsibility(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    foreign = QSplitter(Qt.Orientation.Vertical)
    foreign.addWidget(QWidget())
    foreign.addWidget(QWidget())
    foreign.setHandleWidth(80)
    foreign.setChildrenCollapsible(True)
    foreign.resize(700, 800)
    foreign.setSizes([500, 200])
    qtbot.addWidget(foreign)
    foreign.show()
    foreign_state = foreign.saveState()

    panel = DetailPanel()
    qtbot.addWidget(panel)
    expected_handle_width = panel.splitter.handleWidth()
    panel.resize(900, 750)
    panel.show()
    qtbot.wait(10)

    panel.restore_splitter_state_safely(foreign_state)
    assert panel.splitter.orientation() == Qt.Orientation.Vertical
    assert panel.splitter.handleWidth() == expected_handle_width
    assert not panel.splitter.childrenCollapsible()
    assert not panel.splitter.isCollapsible(0)
    assert not panel.splitter.isCollapsible(1)


def test_deferred_splitter_validation_is_cancelled_when_panel_is_deleted(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    panel = DetailPanel()
    state = panel.splitter.saveState()
    assert panel.restore_splitter_state_safely(state)
    assert panel._splitter_restore_pending_validation

    panel.show()
    assert panel._splitter_validation_queued
    shiboken6.delete(panel)
    assert not shiboken6.isValid(panel)
    qtbot.wait(50)
