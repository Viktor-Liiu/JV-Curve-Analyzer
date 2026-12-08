"""Sortable, selection-aware table panel for analyzed J-V records."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from pathlib import Path

from PySide6.QtCore import (
    QItemSelection,
    QItemSelectionModel,
    QModelIndex,
    QSignalBlocker,
    Qt,
    Signal,
    Slot,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.models.results_sort_proxy import ResultsSortProxyModel
from jv_curve_analyzer.models.results_table_model import ResultColumn, ResultsTableModel
from jv_curve_analyzer.services.performance_monitor import measure_performance


class ResultsPanel(QWidget):
    """Display exactly the five primary result columns with stable selection helpers."""

    selection_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("results_panel")

        self.source_model = ResultsTableModel(parent=self)
        self.proxy_model = ResultsSortProxyModel(self.source_model, parent=self)
        self.table_view = QTableView(self)
        self.table_view.setObjectName("results_table")
        self.table_view.setModel(self.proxy_model)
        self.table_view.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table_view.setSortingEnabled(True)
        self.table_view.setAlternatingRowColors(True)
        self.table_view.setWordWrap(False)
        self.table_view.verticalHeader().setVisible(False)

        header = self.table_view.horizontalHeader()
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(True)
        # Measuring up to 1,000 rows per column on every layout pass can
        # stall the GUI. Limit automatic sizing to a viewport-sized sample.
        header.setResizeContentsPrecision(64)
        header.setSectionResizeMode(int(ResultColumn.FILE_NAME), QHeaderView.ResizeMode.Stretch)
        for column in (
            ResultColumn.VOC,
            ResultColumn.JSC,
            ResultColumn.FF,
            ResultColumn.PCE,
        ):
            header.setSectionResizeMode(int(column), QHeaderView.ResizeMode.ResizeToContents)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table_view)

        selection_model = self.table_view.selectionModel()
        selection_model.selectionChanged.connect(self._emit_selection_changed)
        self._sort_by_default()

    @property
    def table(self) -> QTableView:
        """Return the table view for toolbar and keyboard integrations."""
        return self.table_view

    def set_records(
        self,
        records: Sequence[AnalysisRecord],
        *,
        preserve_selection: bool = False,
        restore_paths: Iterable[str | Path] | None = None,
    ) -> None:
        """Replace, sort, and restore rows in one selection-signal transaction."""
        if preserve_selection and restore_paths is not None:
            raise ValueError("Use preserve_selection or restore_paths, not both")
        selected = (
            self.selected_paths()
            if preserve_selection
            else tuple(restore_paths) if restore_paths is not None else ()
        )
        selection_model = self.table_view.selectionModel()
        dynamic_sorting = self.proxy_model.dynamicSortFilter()
        with measure_performance("model_update", records=len(records)):
            self.table_view.setUpdatesEnabled(False)
            try:
                with QSignalBlocker(selection_model):
                    self.proxy_model.setDynamicSortFilter(False)
                    try:
                        self.source_model.set_records(records)
                        with measure_performance("proxy_sort", records=len(records)):
                            self._sort_by_default()
                    finally:
                        self.proxy_model.setDynamicSortFilter(dynamic_sorting)
                    self.restore_selection(selected)
            finally:
                self.table_view.setUpdatesEnabled(True)

        # Model reset and selection restoration can otherwise produce several
        # intermediate selectionChanged callbacks. Consumers receive one final,
        # authoritative notification after the proxy and selection are stable.
        self.selection_changed.emit()

    def selected_records(self) -> tuple[AnalysisRecord, ...]:
        """Return selected records in current proxy display order."""
        selected_rows = {index.row() for index in self.table_view.selectionModel().selectedRows(0)}
        records: list[AnalysisRecord] = []
        for row in range(self.proxy_model.rowCount()):
            if row not in selected_rows:
                continue
            record = self.proxy_model.record_for_index(
                self.proxy_model.index(row, int(ResultColumn.FILE_NAME))
            )
            if record is not None:
                records.append(record)
        return tuple(records)

    def selected_paths(self) -> tuple[Path, ...]:
        """Return selected absolute paths in current proxy display order."""
        return tuple(record.absolute_path for record in self.selected_records())

    def restore_selection(self, absolute_paths: Iterable[str | Path]) -> None:
        """Select all visible records whose normalized absolute paths match."""
        wanted = {_absolute_path_key(path) for path in absolute_paths}
        selection_model = self.table_view.selectionModel()
        if not wanted:
            self.clear_selection()
            return

        selection = QItemSelection()
        first_index = QModelIndex()
        last_column = self.proxy_model.columnCount() - 1
        for row in range(self.proxy_model.rowCount()):
            first = self.proxy_model.index(row, 0)
            record = self.proxy_model.record_for_index(first)
            if record is None or _absolute_path_key(record.absolute_path) not in wanted:
                continue
            last = self.proxy_model.index(row, last_column)
            selection.select(first, last)
            if not first_index.isValid():
                first_index = first

        flags = (
            QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QItemSelectionModel.SelectionFlag.Rows
        )
        selection_model.select(selection, flags)
        selection_model.setCurrentIndex(
            first_index,
            QItemSelectionModel.SelectionFlag.NoUpdate,
        )

    def clear_selection(self) -> None:
        """Clear all selected and current rows."""
        self.table_view.selectionModel().clearSelection()
        self.table_view.setCurrentIndex(QModelIndex())

    def select_all(self) -> None:
        """Select every visible row."""
        self.table_view.selectAll()

    def _sort_by_default(self) -> None:
        self.table_view.sortByColumn(
            int(ResultColumn.PCE),
            Qt.SortOrder.DescendingOrder,
        )

    @Slot(QItemSelection, QItemSelection)
    def _emit_selection_changed(
        self,
        _selected: QItemSelection,
        _deselected: QItemSelection,
    ) -> None:
        self.selection_changed.emit()


def _absolute_path_key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(os.fspath(path)))
