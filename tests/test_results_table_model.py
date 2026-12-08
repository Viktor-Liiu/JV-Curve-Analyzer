from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from jv_curve_analyzer.core.formatting import MISSING_VALUE
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus, MetricResults
from jv_curve_analyzer.models.results_sort_proxy import ResultsSortProxyModel
from jv_curve_analyzer.models.results_table_model import (
    ABSOLUTE_PATH_ROLE,
    RELATIVE_PATH_ROLE,
    SORT_VALUE_ROLE,
    STATUS_ROLE,
    ResultColumn,
    ResultsTableModel,
)


def test_table_has_exact_columns_typed_roles_and_invalid_tooltip(
    qapp: QApplication,
) -> None:
    valid = _record("Pixel 2.csv", pce=20.2152568)
    invalid = _record(
        "bad.csv",
        pce=None,
        status=AnalysisStatus.INVALID,
        errors=("Missing required column: I (A)",),
    )
    model = ResultsTableModel([valid, invalid])

    headers = [
        model.headerData(column, Qt.Orientation.Horizontal) for column in range(model.columnCount())
    ]
    assert headers == ["File name", "Voc", "Jsc", "FF", "PCE"]
    assert model.data(model.index(0, ResultColumn.VOC)) == "0.7869 V"
    assert model.data(model.index(0, ResultColumn.JSC)) == "32.98 mA cm⁻²"
    assert model.data(model.index(0, ResultColumn.FF)) == "0.7790"
    assert model.data(model.index(0, ResultColumn.PCE)) == "20.22%"
    assert model.data(model.index(0, ResultColumn.PCE), SORT_VALUE_ROLE) == 20.2152568
    assert model.data(model.index(0, 0), ABSOLUTE_PATH_ROLE) == valid.absolute_path
    assert model.data(model.index(0, 0), RELATIVE_PATH_ROLE) == valid.relative_path
    assert model.data(model.index(1, 0), STATUS_ROLE) is AnalysisStatus.INVALID
    assert model.data(model.index(1, ResultColumn.PCE)) == MISSING_VALUE
    tooltip = model.data(model.index(1, 0), int(Qt.ItemDataRole.ToolTipRole))
    assert isinstance(tooltip, str)
    assert str(invalid.absolute_path) in tooltip
    assert "Missing required column" in tooltip


def test_pce_descending_is_numeric_and_does_not_reorder_source(qapp: QApplication) -> None:
    records = [
        _record("Pixel 1.csv", pce=9.5),
        _record("Pixel 2.csv", pce=100.0),
        _record("Pixel 3.csv", pce=20.0),
    ]
    model = ResultsTableModel(records)
    proxy = ResultsSortProxyModel(model)
    proxy.sort(int(ResultColumn.PCE), Qt.SortOrder.DescendingOrder)

    assert _proxy_names(proxy) == ["Pixel 2.csv", "Pixel 3.csv", "Pixel 1.csv"]
    assert [record.display_name for record in model.records] == [
        "Pixel 1.csv",
        "Pixel 2.csv",
        "Pixel 3.csv",
    ]


def test_invalid_and_incomplete_metrics_sort_last_in_both_directions(
    qapp: QApplication,
) -> None:
    model = ResultsTableModel(
        [
            _record("valid 10.csv", pce=10.0),
            _record("invalid.csv", pce=999.0, status=AnalysisStatus.INVALID),
            _record("warning 5.csv", pce=5.0, status=AnalysisStatus.WARNING),
            _record("incomplete.csv", pce=None),
        ]
    )
    proxy = ResultsSortProxyModel(model)

    proxy.sort(int(ResultColumn.PCE), Qt.SortOrder.AscendingOrder)
    assert _proxy_names(proxy)[:2] == ["warning 5.csv", "valid 10.csv"]
    assert set(_proxy_names(proxy)[2:]) == {"incomplete.csv", "invalid.csv"}

    proxy.sort(int(ResultColumn.PCE), Qt.SortOrder.DescendingOrder)
    assert _proxy_names(proxy)[:2] == ["valid 10.csv", "warning 5.csv"]
    assert set(_proxy_names(proxy)[2:]) == {"incomplete.csv", "invalid.csv"}


def test_file_names_sort_naturally(qapp: QApplication) -> None:
    model = ResultsTableModel(
        [
            _record("Pixel 10.csv", pce=10.0),
            _record("Pixel 2.csv", pce=10.0),
            _record("Pixel 1.csv", pce=10.0),
        ]
    )
    proxy = ResultsSortProxyModel(model)
    proxy.sort(int(ResultColumn.FILE_NAME), Qt.SortOrder.AscendingOrder)

    assert _proxy_names(proxy) == ["Pixel 1.csv", "Pixel 2.csv", "Pixel 10.csv"]


def test_equal_pce_uses_natural_name_then_relative_path(qapp: QApplication) -> None:
    model = ResultsTableModel(
        [
            _record("Pixel 2.csv", pce=20.0, relative_path=Path("B/Pixel 2.csv")),
            _record("Pixel 10.csv", pce=20.0),
            _record("Pixel 2.csv", pce=20.0, relative_path=Path("A/Pixel 2.csv")),
            _record("Pixel 1.csv", pce=20.0),
        ]
    )
    proxy = ResultsSortProxyModel(model)
    proxy.sort(int(ResultColumn.PCE), Qt.SortOrder.DescendingOrder)

    assert [
        proxy.record_for_index(proxy.index(row, 0)).relative_path
        for row in range(proxy.rowCount())
        if proxy.record_for_index(proxy.index(row, 0)) is not None
    ] == [
        Path("Pixel 1.csv"),
        Path("A/Pixel 2.csv"),
        Path("B/Pixel 2.csv"),
        Path("Pixel 10.csv"),
    ]


def _record(
    name: str,
    *,
    pce: float | None,
    status: AnalysisStatus = AnalysisStatus.VALID,
    relative_path: Path | None = None,
    errors: tuple[str, ...] = (),
) -> AnalysisRecord:
    metrics = MetricResults(
        voc_v=0.7868889,
        jsc_ma_cm2=32.9768192,
        ff=0.7790352,
        pce_percent=pce,
        vmpp_v=0.65647,
        jmpp_ma_cm2=30.7938776,
        pmax_mw_cm2=pce,
    )
    return AnalysisRecord(
        absolute_path=Path("C:/measurements") / name,
        relative_path=relative_path or Path(name),
        display_name=name,
        pixel_area_cm2=0.049,
        status=status,
        metrics=metrics,
        errors=errors,
    )


def _proxy_names(proxy: ResultsSortProxyModel) -> list[str]:
    return [str(proxy.index(row, ResultColumn.FILE_NAME).data()) for row in range(proxy.rowCount())]


def test_sort_inputs_refresh_with_model_and_nonfinite_values_stay_last(
    qapp: QApplication,
) -> None:
    model = ResultsTableModel([_record("A.csv", pce=1.0), _record("B.csv", pce=2.0)])
    proxy = ResultsSortProxyModel(model)
    assert _proxy_names(proxy) == ["B.csv", "A.csv"]
    model.set_records(
        [
            _record("A.csv", pce=12.0),
            _record("B.csv", pce=5.0),
            _record("nan.csv", pce=float("nan")),
            _record("infinite.csv", pce=float("inf")),
            _record("invalid.csv", pce=999.0, status=AnalysisStatus.INVALID),
        ]
    )
    tail = ["infinite.csv", "invalid.csv", "nan.csv"]
    assert _proxy_names(proxy) == ["A.csv", "B.csv", *tail]
    proxy.sort(int(ResultColumn.PCE), Qt.SortOrder.AscendingOrder)
    assert _proxy_names(proxy) == ["B.csv", "A.csv", *tail]
    proxy.sort(int(ResultColumn.FILE_NAME), Qt.SortOrder.DescendingOrder)
    assert _proxy_names(proxy) == ["nan.csv", "infinite.csv", "B.csv", "A.csv", "invalid.csv"]
