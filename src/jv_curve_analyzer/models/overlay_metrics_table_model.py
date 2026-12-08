"""Compact read-only table model for selected overlay records."""

from __future__ import annotations

from collections.abc import Sequence
from enum import IntEnum

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    Qt,
)

from jv_curve_analyzer.core.formatting import format_ff, format_jsc, format_pce, format_voc
from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.i18n import tr


class OverlayMetricColumn(IntEnum):
    FILE = 0
    VOC = 1
    JSC = 2
    FF = 3
    PCE = 4


_ROOT_INDEX = QModelIndex()


class OverlayMetricsTableModel(QAbstractTableModel):
    """Expose selected metrics in the exact order supplied by the main table."""

    HEADERS = ("File", "Voc", "Jsc", "FF", "PCE")

    def __init__(
        self,
        records: Sequence[AnalysisRecord] = (),
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._records = list(records)

    @property
    def records(self) -> tuple[AnalysisRecord, ...]:
        return tuple(self._records)

    def set_records(self, records: Sequence[AnalysisRecord]) -> None:
        self.beginResetModel()
        self._records = list(records)
        self.endResetModel()

    def rowCount(  # noqa: N802
        self, parent: QModelIndex | QPersistentModelIndex = _ROOT_INDEX
    ) -> int:
        return 0 if parent.isValid() else len(self._records)

    def columnCount(  # noqa: N802
        self, parent: QModelIndex | QPersistentModelIndex = _ROOT_INDEX
    ) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(  # noqa: N802
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = int(Qt.ItemDataRole.DisplayRole),
    ) -> object | None:
        if (
            role == int(Qt.ItemDataRole.DisplayRole)
            and orientation == Qt.Orientation.Horizontal
            and 0 <= section < len(self.HEADERS)
        ):
            return tr(self.HEADERS[section]) if section == 0 else self.HEADERS[section]
        return None

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = int(Qt.ItemDataRole.DisplayRole),
    ) -> object | None:
        if not index.isValid() or not 0 <= index.row() < len(self._records):
            return None
        if not 0 <= index.column() < len(self.HEADERS):
            return None

        record = self._records[index.row()]
        column = OverlayMetricColumn(index.column())
        if role == int(Qt.ItemDataRole.DisplayRole):
            return _display_value(record, column)
        if role == int(Qt.ItemDataRole.ToolTipRole):
            return str(record.absolute_path)
        if role == int(Qt.ItemDataRole.TextAlignmentRole):
            alignment = Qt.AlignmentFlag.AlignVCenter
            alignment |= (
                Qt.AlignmentFlag.AlignLeft
                if column is OverlayMetricColumn.FILE
                else Qt.AlignmentFlag.AlignRight
            )
            return int(alignment)
        return None

    def flags(self, index: QModelIndex | QPersistentModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled


def _display_value(record: AnalysisRecord, column: OverlayMetricColumn) -> str:
    if column is OverlayMetricColumn.FILE:
        return record.display_name
    if column is OverlayMetricColumn.VOC:
        return format_voc(record.voc_v)
    if column is OverlayMetricColumn.JSC:
        return format_jsc(record.jsc_ma_cm2)
    if column is OverlayMetricColumn.FF:
        return format_ff(record.ff)
    return format_pce(record.pce_percent)
