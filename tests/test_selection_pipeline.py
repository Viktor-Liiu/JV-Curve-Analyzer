from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, QSettings, Qt
from PySide6.QtTest import QSignalSpy

from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus, MetricResults
from jv_curve_analyzer.models.results_table_model import ResultColumn
from jv_curve_analyzer.ui.main_window import (
    PIXEL_AREA_DEBOUNCE_MS,
    SELECTION_PREVIEW_DEBOUNCE_MS,
    MainWindow,
)
from jv_curve_analyzer.ui.results_panel import ResultsPanel


def test_rapid_selection_changes_render_only_the_final_request(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    records = tuple(_record(f"curve-{index}.csv", pce=float(index)) for index in range(3))
    window._scan_finished(window.scan_generation, records)
    window._invalidate_pending_selection_preview(reset_last_selection=True)

    rendered: list[tuple[AnalysisRecord, ...]] = []
    monkeypatch.setattr(
        window.detail_panel,
        "show_overlay_plan",
        lambda plan: rendered.append(plan.selected_records),
    )
    selection_model = window.results_panel.table.selectionModel()
    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows

    selection_model.select(window.results_panel.proxy_model.index(0, 0), flags)
    stale_request_id = window.preview_request_id
    selection_model.select(window.results_panel.proxy_model.index(1, 0), flags)
    selection_model.select(window.results_panel.proxy_model.index(2, 0), flags)

    assert window.selection_preview_timer.interval() == SELECTION_PREVIEW_DEBOUNCE_MS
    assert window.selection_preview_timer.isActive()
    assert not window._apply_selection_preview(stale_request_id)
    assert rendered == []

    qtbot.waitUntil(lambda: len(rendered) == 1, timeout=1_000)
    assert rendered == [window.results_panel.selected_records()]

    # Repeated signals for the already-rendered selection are ignored entirely.
    window.results_panel.selection_changed.emit()
    window.results_panel.selection_changed.emit()
    qtbot.wait(SELECTION_PREVIEW_DEBOUNCE_MS + 30)
    assert rendered == [window.results_panel.selected_records()]


def test_selection_clearing_is_debounced_and_updates_once(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    record = _record("curve.csv", pce=20.0)
    window._scan_finished(window.scan_generation, (record,))
    window._invalidate_pending_selection_preview(reset_last_selection=True)

    rendered: list[tuple[AnalysisRecord, ...]] = []
    monkeypatch.setattr(
        window.detail_panel,
        "show_records",
        lambda selected: rendered.append(tuple(selected)),
    )
    window.results_panel.table.selectRow(0)
    assert window.selection_preview_timer.interval() == SELECTION_PREVIEW_DEBOUNCE_MS
    assert window.selection_preview_timer.isActive()
    # Keep the production debounce exact while allowing for a starved native
    # Windows event loop when tests share a heavily loaded build host.
    qtbot.waitUntil(lambda: rendered == [(record,)], timeout=3_000)

    window.results_panel.clear_selection()
    assert window.selection_preview_timer.isActive()
    qtbot.waitUntil(lambda: rendered == [(record,), ()], timeout=3_000)
    qtbot.wait(SELECTION_PREVIEW_DEBOUNCE_MS + 30)
    assert rendered == [(record,), ()]


def test_pixel_area_changes_restart_one_300_ms_scan_timer(
    qtbot, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._selected_folder = tmp_path
    starts: list[bool] = []
    window.scan_debounce_timer.timeout.disconnect(window._start_pending_scan)
    window.scan_debounce_timer.timeout.connect(lambda: starts.append(True))

    window._pixel_area_changed(0.051)
    qtbot.wait(80)
    window._pixel_area_changed(0.052)
    qtbot.wait(80)
    window._pixel_area_changed(0.053)

    assert window.scan_debounce_timer.interval() == PIXEL_AREA_DEBOUNCE_MS
    assert window.scan_debounce_timer.isActive()
    qtbot.wait(PIXEL_AREA_DEBOUNCE_MS - 80)
    assert starts == []
    qtbot.waitUntil(lambda: starts == [True], timeout=500)


def test_batch_replacement_sorts_once_and_emits_one_final_selection(
    qtbot, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    panel = ResultsPanel()
    qtbot.addWidget(panel)
    first = _record("first.csv", pce=10.0)
    kept = _record("kept.csv", pce=20.0)
    panel.set_records((first, kept))
    panel.restore_selection((kept.absolute_path,))

    replacement = _record("kept.csv", pce=5.0)
    added = _record("added.csv", pce=30.0)
    sort_calls: list[bool] = []
    dynamic_states: list[bool] = []
    original_sort = panel._sort_by_default
    original_dynamic = panel.proxy_model.setDynamicSortFilter

    def counted_sort() -> None:
        sort_calls.append(True)
        original_sort()

    def record_dynamic(enabled: bool) -> None:
        dynamic_states.append(enabled)
        original_dynamic(enabled)

    monkeypatch.setattr(panel, "_sort_by_default", counted_sort)
    monkeypatch.setattr(panel.proxy_model, "setDynamicSortFilter", record_dynamic)
    selection_spy = QSignalSpy(panel.selection_changed)

    panel.set_records((replacement, added), restore_paths=(kept.absolute_path,))

    assert sort_calls == [True]
    assert dynamic_states == [False, True]
    assert selection_spy.count() == 1
    assert panel.source_model.records == (replacement, added)
    assert panel.selected_records() == (replacement,)
    assert panel.proxy_model.sortColumn() == int(ResultColumn.PCE)
    assert panel.proxy_model.sortOrder() is Qt.SortOrder.DescendingOrder


def _settings(tmp_path: Path) -> QSettings:
    settings = QSettings(str(tmp_path / "selection-pipeline.ini"), QSettings.Format.IniFormat)
    settings.clear()
    return settings


def _record(name: str, *, pce: float) -> AnalysisRecord:
    return AnalysisRecord(
        absolute_path=Path("C:/measurements") / name,
        relative_path=Path(name),
        display_name=name,
        pixel_area_cm2=0.049,
        status=AnalysisStatus.VALID,
        metrics=MetricResults(
            voc_v=0.8,
            jsc_ma_cm2=30.0,
            ff=0.75,
            pce_percent=pce,
            vmpp_v=0.65,
            jmpp_ma_cm2=28.0,
            pmax_mw_cm2=pce,
        ),
    )
