from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QAbstractItemView, QHeaderView

from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus, MetricResults
from jv_curve_analyzer.models.results_table_model import ResultColumn
from jv_curve_analyzer.ui.results_panel import ResultsPanel


def test_panel_has_exact_columns_selection_modes_and_default_sort(qtbot) -> None:  # type: ignore[no-untyped-def]
    panel = ResultsPanel()
    qtbot.addWidget(panel)
    records = [
        _record("Pixel 1.csv", pce=9.0),
        _record("Pixel 2.csv", pce=21.0),
        _record("Pixel 3.csv", pce=15.0),
    ]

    panel.set_records(records)

    assert panel.source_model.HEADERS == ("File name", "Voc", "Jsc", "FF", "PCE")
    assert panel.proxy_model.columnCount() == 5
    assert panel.table_view.selectionMode() is QAbstractItemView.SelectionMode.ExtendedSelection
    assert panel.table_view.selectionBehavior() is QAbstractItemView.SelectionBehavior.SelectRows
    assert panel.table_view.isSortingEnabled()
    assert panel.proxy_model.sortColumn() == int(ResultColumn.PCE)
    assert panel.proxy_model.sortOrder() is Qt.SortOrder.DescendingOrder
    assert _visible_names(panel) == ["Pixel 2.csv", "Pixel 3.csv", "Pixel 1.csv"]
    assert panel.source_model.records == tuple(records)
    header = panel.table_view.horizontalHeader()
    assert header.sectionResizeMode(int(ResultColumn.FILE_NAME)) is QHeaderView.ResizeMode.Stretch
    tooltip = panel.proxy_model.index(0, int(ResultColumn.FILE_NAME)).data(
        int(Qt.ItemDataRole.ToolTipRole)
    )
    assert str(records[1].absolute_path) in str(tooltip)


def test_each_refresh_restores_pce_descending_without_reordering_source(qtbot) -> None:  # type: ignore[no-untyped-def]
    panel = ResultsPanel()
    qtbot.addWidget(panel)
    panel.set_records([_record("B.csv", pce=10.0), _record("A.csv", pce=20.0)])
    panel.table_view.sortByColumn(
        int(ResultColumn.FILE_NAME),
        Qt.SortOrder.AscendingOrder,
    )
    refreshed = [_record("C.csv", pce=12.0), _record("D.csv", pce=30.0)]

    panel.set_records(refreshed)

    assert panel.proxy_model.sortColumn() == int(ResultColumn.PCE)
    assert panel.proxy_model.sortOrder() is Qt.SortOrder.DescendingOrder
    assert _visible_names(panel) == ["D.csv", "C.csv"]
    assert panel.source_model.records == tuple(refreshed)


def test_selected_records_and_paths_follow_proxy_display_order(qtbot) -> None:  # type: ignore[no-untyped-def]
    panel = ResultsPanel()
    qtbot.addWidget(panel)
    records = [
        _record("low.csv", pce=5.0),
        _record("high.csv", pce=30.0),
        _record("middle.csv", pce=15.0),
    ]
    panel.set_records(records)
    selection_model = panel.table_view.selectionModel()
    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    selection_model.select(panel.proxy_model.index(0, 0), flags)
    selection_model.select(panel.proxy_model.index(2, 0), flags)

    assert panel.selected_records() == (records[1], records[0])
    assert panel.selected_paths() == (records[1].absolute_path, records[0].absolute_path)

    panel.select_all()
    assert panel.selected_records() == (records[1], records[2], records[0])
    panel.clear_selection()
    assert panel.selected_records() == ()


def test_restore_and_preserve_selection_use_absolute_paths(qtbot) -> None:  # type: ignore[no-untyped-def]
    panel = ResultsPanel()
    qtbot.addWidget(panel)
    first = _record("first.csv", pce=10.0)
    kept = _record("kept.csv", pce=20.0)
    panel.set_records([first, kept])

    panel.restore_selection([kept.absolute_path, Path("C:/missing.csv")])
    assert panel.selected_paths() == (kept.absolute_path,)

    replacement = _record("kept.csv", pce=5.0)
    added = _record("added.csv", pce=30.0)
    panel.set_records([replacement, added], preserve_selection=True)
    assert panel.selected_records() == (replacement,)

    panel.set_records([replacement, added], preserve_selection=False)
    assert panel.selected_records() == ()


def test_selection_changed_signal_is_emitted(qtbot) -> None:  # type: ignore[no-untyped-def]
    panel = ResultsPanel()
    qtbot.addWidget(panel)
    panel.set_records([_record("one.csv", pce=10.0), _record("two.csv", pce=20.0)])
    spy = QSignalSpy(panel.selection_changed)

    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    panel.table_view.selectionModel().select(panel.proxy_model.index(0, 0), flags)

    assert spy.count() == 1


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


def _visible_names(panel: ResultsPanel) -> list[str]:
    return [
        str(panel.proxy_model.index(row, int(ResultColumn.FILE_NAME)).data())
        for row in range(panel.proxy_model.rowCount())
    ]
