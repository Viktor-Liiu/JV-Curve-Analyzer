"""Natural, numeric sorting for the visible J-V results table."""

from __future__ import annotations

from PySide6.QtCore import (
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
)

from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.models.results_table_model import (
    RECORD_ROLE,
    SORT_VALUE_ROLE,
    ResultColumn,
    ResultsTableModel,
)


class ResultsSortProxyModel(QSortFilterProxyModel):
    """Keep bad rows last while sorting complete metrics numerically."""

    def __init__(
        self,
        source_model: ResultsTableModel | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._requested_sort_order = Qt.SortOrder.DescendingOrder
        self.setDynamicSortFilter(True)
        self.setSortRole(SORT_VALUE_ROLE)
        if source_model is not None:
            self.setSourceModel(source_model)
        self.sort(int(ResultColumn.PCE), Qt.SortOrder.DescendingOrder)

    def sort(  # noqa: A003
        self,
        column: int,
        order: Qt.SortOrder = Qt.SortOrder.AscendingOrder,
    ) -> None:
        """Remember the requested direction before Qt invokes ``lessThan``."""
        direction_changed = self.sortColumn() == column and self.sortOrder() != order
        if direction_changed:
            # Qt can optimize a direction-only change by reversing the existing
            # proxy rows, which would also move the invalid tail to the front.
            # Clearing the active sort forces a fresh comparison pass.
            super().sort(-1, Qt.SortOrder.AscendingOrder)
            alternate_column = (column + 1) % len(ResultsTableModel.HEADERS)
            super().sort(alternate_column, Qt.SortOrder.AscendingOrder)
        self._requested_sort_order = order
        super().sort(column, order)

    def lessThan(  # noqa: N802
        self,
        left: QModelIndex | QPersistentModelIndex,
        right: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        """Use the immutable source keys without repeatedly traversing Qt data roles."""
        source = left.model()
        if not isinstance(source, ResultsTableModel):
            return super().lessThan(left, right)
        a = source.sort_row(left.row())
        b = source.sort_row(right.row())
        column = left.column()
        descending = self._requested_sort_order == Qt.SortOrder.DescendingOrder
        if column == ResultColumn.FILE_NAME:
            if a.valid != b.valid:
                return b.valid if descending else a.valid
            if a.valid:
                return a.name < b.name
        else:
            av = a.metrics[column - 1] if a.valid else None
            bv = b.metrics[column - 1] if b.valid else None
            # Qt reverses this comparison on descending sorts. Keep missing
            # values at the tail and equal metrics in natural name order.
            if (av is None) != (bv is None):
                return av is None if descending else bv is None
            if av is not None and bv is not None and av != bv:
                return av < bv
        return a.name > b.name if descending else a.name < b.name

    def record_for_index(self, proxy_index: QModelIndex) -> AnalysisRecord | None:
        """Return the source record represented by a proxy index."""
        if not proxy_index.isValid():
            return None
        record = self.mapToSource(proxy_index).data(RECORD_ROLE)
        return record if isinstance(record, AnalysisRecord) else None
