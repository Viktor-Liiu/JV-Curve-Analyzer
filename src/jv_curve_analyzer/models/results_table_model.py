"""Read-only Qt table model for analyzed J-V files."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    Qt,
)

from jv_curve_analyzer.core.formatting import format_ff, format_jsc, format_pce, format_voc
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.core.natural_sort import NaturalSortKey, natural_sort_key
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.services.performance_monitor import measure_performance
from jv_curve_analyzer.translations.measurements import localized_message


class ResultColumn(IntEnum):
    """Stable visible result-table columns."""

    FILE_NAME = 0
    VOC = 1
    JSC = 2
    FF = 3
    PCE = 4


class ResultRole(IntEnum):
    """Typed roles consumed by sorting and selection-aware UI code."""

    SORT_VALUE = int(Qt.ItemDataRole.UserRole)
    ABSOLUTE_PATH = SORT_VALUE + 1
    RELATIVE_PATH = SORT_VALUE + 2
    STATUS = SORT_VALUE + 3
    RECORD = SORT_VALUE + 4


SORT_VALUE_ROLE = int(ResultRole.SORT_VALUE)
ABSOLUTE_PATH_ROLE = int(ResultRole.ABSOLUTE_PATH)
RELATIVE_PATH_ROLE = int(ResultRole.RELATIVE_PATH)
STATUS_ROLE = int(ResultRole.STATUS)
RECORD_ROLE = int(ResultRole.RECORD)
_ROOT_INDEX = QModelIndex()


@dataclass(frozen=True, slots=True)
class _SortRow:
    """Typed sort inputs, calculated once for each immutable source row."""

    name: tuple[NaturalSortKey, NaturalSortKey]
    valid: bool
    metrics: tuple[float | None, ...]

    @classmethod
    def from_record(cls, record: AnalysisRecord) -> _SortRow:
        name = natural_sort_key(record.display_name)
        path = str(record.relative_path)
        relative = name if path == record.display_name else natural_sort_key(path)
        metrics = (record.voc_v, record.jsc_ma_cm2, record.ff, record.pce_percent)
        return cls(
            (name, relative),
            record.status is not AnalysisStatus.INVALID,
            tuple(
                (
                    value
                    if isinstance(value, int | float)
                    and not isinstance(value, bool)
                    and math.isfinite(value)
                    else None
                )
                for value in metrics
            ),
        )


class ResultsTableModel(QAbstractTableModel):
    """Expose analysis records without changing their source order."""

    HEADERS = ("File name", "Voc", "Jsc", "FF", "PCE")

    def __init__(
        self,
        records: Sequence[AnalysisRecord] = (),
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._records = list(records)
        self._sort_rows = [_SortRow.from_record(record) for record in self._records]

    def sort_row(self, row: int) -> _SortRow:
        """Read a valid source row without re-entering Qt for each comparison."""
        return self._sort_rows[row]

    @property
    def records(self) -> tuple[AnalysisRecord, ...]:
        """Return records in unchanged source order."""
        return tuple(self._records)

    def set_records(self, records: Sequence[AnalysisRecord]) -> None:
        """Replace all rows while preserving the supplied order."""
        with measure_performance("table_model_reset", records=len(records)):
            replacement = list(records)
            sort_rows = [_SortRow.from_record(record) for record in replacement]
            self.beginResetModel()
            self._records = replacement
            self._sort_rows = sort_rows
            self.endResetModel()

    def reset_records(self, records: Sequence[AnalysisRecord] = ()) -> None:
        """Compatibility alias for an explicit model reset."""
        self.set_records(records)

    def record_at(self, row: int) -> AnalysisRecord | None:
        """Return the record at a source row, or ``None`` outside the model."""
        if 0 <= row < len(self._records):
            return self._records[row]
        return None

    def record_for_index(self, index: QModelIndex | QPersistentModelIndex) -> AnalysisRecord | None:
        """Return the source record represented by an index."""
        return self.record_at(index.row()) if index.isValid() else None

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
        record = self.record_for_index(index)
        if record is None or not 0 <= index.column() < len(self.HEADERS):
            return None

        column = ResultColumn(index.column())
        if role == int(Qt.ItemDataRole.DisplayRole):
            return _display_value(record, column)
        if role == int(Qt.ItemDataRole.ToolTipRole):
            return _tooltip(record, include_path=column is ResultColumn.FILE_NAME)
        if role == int(Qt.ItemDataRole.TextAlignmentRole):
            alignment = Qt.AlignmentFlag.AlignVCenter
            alignment |= (
                Qt.AlignmentFlag.AlignLeft
                if column is ResultColumn.FILE_NAME
                else Qt.AlignmentFlag.AlignRight
            )
            return int(alignment)
        if role == SORT_VALUE_ROLE:
            return _sort_value(record, column)
        if role == ABSOLUTE_PATH_ROLE:
            return record.absolute_path
        if role == RELATIVE_PATH_ROLE:
            return record.relative_path
        if role == STATUS_ROLE:
            return record.status
        if role == RECORD_ROLE:
            return record
        return None

    def flags(self, index: QModelIndex | QPersistentModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable


def _display_value(record: AnalysisRecord, column: ResultColumn) -> str:
    if column is ResultColumn.FILE_NAME:
        return record.display_name
    if column is ResultColumn.VOC:
        return format_voc(record.voc_v)
    if column is ResultColumn.JSC:
        return format_jsc(record.jsc_ma_cm2)
    if column is ResultColumn.FF:
        return format_ff(record.ff)
    return format_pce(record.pce_percent)


def _sort_value(record: AnalysisRecord, column: ResultColumn) -> str | float | None:
    if column is ResultColumn.FILE_NAME:
        return record.display_name
    if column is ResultColumn.VOC:
        return record.voc_v
    if column is ResultColumn.JSC:
        return record.jsc_ma_cm2
    if column is ResultColumn.FF:
        return record.ff
    return record.pce_percent


def _tooltip(record: AnalysisRecord, *, include_path: bool) -> str | None:
    sections: list[str] = []
    if include_path:
        sections.append(str(record.absolute_path))
    if record.errors:
        sections.append(
            tr("Errors:")
            + "\n"
            + "\n".join(f"- {localized_message(message)}" for message in record.errors)
        )
    if record.warnings and record.status is not AnalysisStatus.VALID:
        sections.append(
            tr("Warnings:")
            + "\n"
            + "\n".join(f"- {localized_message(message)}" for message in record.warnings)
        )
    return "\n\n".join(sections) or None
