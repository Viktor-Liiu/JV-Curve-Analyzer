"""Read-only Qt model for the interactive overlay curve legend."""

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
from PySide6.QtGui import QColor

from jv_curve_analyzer.core.formatting import format_pce
from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.i18n import tr


@dataclass(frozen=True, slots=True)
class OverlayLegendEntry:
    """One immutable curve-to-color mapping in plotted order."""

    color: str
    display_name: str
    pce_percent: float | None

    def __post_init__(self) -> None:
        if not isinstance(self.color, str) or not QColor(self.color).isValid():
            raise ValueError(f"Invalid overlay legend color: {self.color!r}")
        if not isinstance(self.display_name, str) or not self.display_name.strip():
            raise ValueError("Overlay legend display names must not be empty")
        if self.pce_percent is not None and not math.isfinite(self.pce_percent):
            raise ValueError("Overlay legend PCE must be finite or None")


class OverlayLegendColumn(IntEnum):
    """Stable columns in the compact interactive legend."""

    COLOR = 0
    CURVE = 1
    PCE = 2


class OverlayLegendRole(IntEnum):
    """Typed roles for exact, non-display legend data."""

    COLOR = int(Qt.ItemDataRole.UserRole)
    ENTRY = COLOR + 1
    PCE_VALUE = COLOR + 2


COLOR_ROLE = int(OverlayLegendRole.COLOR)
ENTRY_ROLE = int(OverlayLegendRole.ENTRY)
PCE_VALUE_ROLE = int(OverlayLegendRole.PCE_VALUE)
_ROOT_INDEX = QModelIndex()


class OverlayLegendTableModel(QAbstractTableModel):
    """Expose immutable legend entries without changing their plotted order."""

    HEADERS = ("", "Curve", "PCE")

    def __init__(
        self,
        entries: Sequence[OverlayLegendEntry] = (),
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._entries = _validated_entries(entries)

    @property
    def entries(self) -> tuple[OverlayLegendEntry, ...]:
        return self._entries

    def set_entries(self, entries: Sequence[OverlayLegendEntry]) -> None:
        """Replace all rows in one model reset while preserving supplied order."""
        validated = _validated_entries(entries)
        self.beginResetModel()
        self._entries = validated
        self.endResetModel()

    def entry_at(self, row: int) -> OverlayLegendEntry | None:
        if 0 <= row < len(self._entries):
            return self._entries[row]
        return None

    def rowCount(  # noqa: N802 - Qt API name
        self,
        parent: QModelIndex | QPersistentModelIndex = _ROOT_INDEX,
    ) -> int:
        return 0 if parent.isValid() else len(self._entries)

    def columnCount(  # noqa: N802 - Qt API name
        self,
        parent: QModelIndex | QPersistentModelIndex = _ROOT_INDEX,
    ) -> int:
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(  # noqa: N802 - Qt API name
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
            return tr(self.HEADERS[section]) if section == 1 else self.HEADERS[section]
        return None

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = int(Qt.ItemDataRole.DisplayRole),
    ) -> object | None:
        entry = self.entry_at(index.row()) if index.isValid() else None
        if entry is None or not 0 <= index.column() < len(self.HEADERS):
            return None

        column = OverlayLegendColumn(index.column())
        if role == int(Qt.ItemDataRole.DisplayRole):
            if column is OverlayLegendColumn.CURVE:
                return entry.display_name
            if column is OverlayLegendColumn.PCE:
                return format_pce(entry.pce_percent)
            return ""
        if role == int(Qt.ItemDataRole.BackgroundRole) and column is OverlayLegendColumn.COLOR:
            return QColor(entry.color)
        if role == int(Qt.ItemDataRole.ToolTipRole):
            return f"{entry.display_name}\n" f"PCE: {format_pce(entry.pce_percent)}\n" + tr(
                "Curve color: {color}"
            ).format(color=entry.color)
        if role == int(Qt.ItemDataRole.TextAlignmentRole):
            alignment = Qt.AlignmentFlag.AlignVCenter
            alignment |= (
                Qt.AlignmentFlag.AlignRight
                if column is OverlayLegendColumn.PCE
                else Qt.AlignmentFlag.AlignLeft
            )
            return int(alignment)
        if role == COLOR_ROLE:
            return entry.color
        if role == ENTRY_ROLE:
            return entry
        if role == PCE_VALUE_ROLE:
            return entry.pce_percent
        return None

    def flags(self, index: QModelIndex | QPersistentModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled


def build_overlay_legend_entries(
    records: Sequence[AnalysisRecord],
    display_names: Sequence[str],
    colors: Sequence[str],
) -> tuple[OverlayLegendEntry, ...]:
    """Build exact ordered entries from the shared overlay renderer result."""
    if len(records) != len(display_names) or len(records) != len(colors):
        raise ValueError("Overlay records, names, and colors must have the same length")
    return _validated_entries(
        tuple(
            OverlayLegendEntry(
                color=color,
                display_name=display_name,
                pce_percent=_finite_pce(record.pce_percent),
            )
            for record, display_name, color in zip(
                records,
                display_names,
                colors,
                strict=True,
            )
        )
    )


def _validated_entries(
    entries: Sequence[OverlayLegendEntry],
) -> tuple[OverlayLegendEntry, ...]:
    result = tuple(entries)
    if any(not isinstance(entry, OverlayLegendEntry) for entry in result):
        raise TypeError("Overlay legend rows must be OverlayLegendEntry instances")
    normalized_names = [entry.display_name.casefold() for entry in result]
    if len(normalized_names) != len(set(normalized_names)):
        raise ValueError("Overlay legend display names must be unique")
    return result


def _finite_pce(value: float | None) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return value


__all__ = [
    "COLOR_ROLE",
    "ENTRY_ROLE",
    "PCE_VALUE_ROLE",
    "OverlayLegendColumn",
    "OverlayLegendEntry",
    "OverlayLegendRole",
    "OverlayLegendTableModel",
    "build_overlay_legend_entries",
]
