"""Immutable Quick Access entries and their read-only Qt list model."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import IntEnum
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QStandardPaths,
    Qt,
)
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import QApplication, QStyle

from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.services.settings_service import SettingsService


@dataclass(frozen=True, slots=True)
class QuickAccessEntry:
    """One stable Quick Access row with lazy availability state."""

    display_name: str
    path: Path
    icon: QIcon
    is_system: bool
    is_available: bool | None

    @property
    def is_removable(self) -> bool:
        """Only user-pinned locations can be removed."""
        return not self.is_system

    @property
    def is_valid(self) -> bool:
        """Compatibility alias; only a confirmed failure is invalid."""
        return self.is_available is not False


class QuickAccessRole(IntEnum):
    """Typed roles used by the explorer and focused UI tests."""

    PATH = int(Qt.ItemDataRole.UserRole)
    ENTRY = PATH + 1
    AVAILABLE = PATH + 2
    SYSTEM = PATH + 3
    REMOVABLE = PATH + 4


PATH_ROLE = int(QuickAccessRole.PATH)
ENTRY_ROLE = int(QuickAccessRole.ENTRY)
AVAILABLE_ROLE = int(QuickAccessRole.AVAILABLE)
VALID_ROLE = AVAILABLE_ROLE
SYSTEM_ROLE = int(QuickAccessRole.SYSTEM)
REMOVABLE_ROLE = int(QuickAccessRole.REMOVABLE)
_ROOT_INDEX = QModelIndex()

SYSTEM_LOCATION_ORDER = (
    ("Home", QStandardPaths.StandardLocation.HomeLocation),
    ("Desktop", QStandardPaths.StandardLocation.DesktopLocation),
    ("Documents", QStandardPaths.StandardLocation.DocumentsLocation),
    ("Downloads", QStandardPaths.StandardLocation.DownloadLocation),
)


class QuickAccessModel(QAbstractListModel):
    """Expose system and user-pinned folders in deterministic order."""

    def __init__(
        self,
        settings_service: SettingsService,
        parent: QObject | None = None,
        *,
        system_locations: Sequence[tuple[str, str | Path]] | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings_service = settings_service
        self._system_locations = (
            tuple(system_locations) if system_locations is not None else _standard_locations()
        )
        self._entries = self._build_entries()

    @property
    def entries(self) -> tuple[QuickAccessEntry, ...]:
        """Return the current immutable entry snapshots."""
        return self._entries

    def entry_at(self, row: int) -> QuickAccessEntry | None:
        if 0 <= row < len(self._entries):
            return self._entries[row]
        return None

    def entry_for_index(
        self,
        index: QModelIndex | QPersistentModelIndex,
    ) -> QuickAccessEntry | None:
        return self.entry_at(index.row()) if index.isValid() else None

    def index_for_path(self, path: str | Path) -> QModelIndex:
        """Return the first row matching a path with Windows-safe comparison."""
        key = quick_access_path_key(path)
        for row, entry in enumerate(self._entries):
            if quick_access_path_key(entry.path) == key:
                return self.index(row, 0)
        return QModelIndex()

    def contains_path(self, path: str | Path) -> bool:
        return self.index_for_path(path).isValid()

    def pin_path(self, path: str | Path) -> bool:
        """Append a custom path unless a system or custom row already matches."""
        try:
            normalized = normalize_quick_access_path(path)
        except OSError, TypeError, ValueError:
            return False
        if self.contains_path(normalized):
            return False
        custom_paths = (*self._settings_service.quick_access_custom_paths(), normalized)
        self._settings_service.set_quick_access_custom_paths(custom_paths)
        self._settings_service.sync()
        self.refresh()
        return True

    def remove_path(self, path: str | Path) -> bool:
        """Remove a custom path; system rows are deliberately immutable."""
        key = quick_access_path_key(path)
        matching = next(
            (entry for entry in self._entries if quick_access_path_key(entry.path) == key),
            None,
        )
        if matching is None or matching.is_system:
            return False
        remaining = tuple(
            custom
            for custom in self._settings_service.quick_access_custom_paths()
            if quick_access_path_key(custom) != key
        )
        self._settings_service.set_quick_access_custom_paths(remaining)
        self._settings_service.sync()
        self.refresh()
        return True

    def remove_index(self, index: QModelIndex | QPersistentModelIndex) -> bool:
        entry = self.entry_for_index(index)
        return entry is not None and self.remove_path(entry.path)

    def refresh(self) -> None:
        """Reload persistence without probing any saved filesystem path."""
        entries = self._build_entries()
        self.beginResetModel()
        self._entries = entries
        self.endResetModel()

    def rowCount(  # noqa: N802 - Qt API name
        self,
        parent: QModelIndex | QPersistentModelIndex = _ROOT_INDEX,
    ) -> int:
        return 0 if parent.isValid() else len(self._entries)

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = int(Qt.ItemDataRole.DisplayRole),
    ) -> object | None:
        entry = self.entry_for_index(index)
        if entry is None:
            return None
        if role == int(Qt.ItemDataRole.DisplayRole):
            return tr(entry.display_name) if entry.is_system else entry.display_name
        if role == int(Qt.ItemDataRole.DecorationRole):
            return QIcon(entry.icon)
        if role == int(Qt.ItemDataRole.ToolTipRole):
            suffix = (
                "\n" + tr("Unavailable - the location is retained")
                if entry.is_available is False
                else (
                    "\n" + tr("Availability will be checked when opened")
                    if entry.is_available is None
                    else ""
                )
            )
            return f"{entry.path}{suffix}"
        if role == int(Qt.ItemDataRole.ForegroundRole) and entry.is_available is False:
            return QColor("#777777")
        if role == PATH_ROLE:
            return entry.path
        if role == ENTRY_ROLE:
            return entry
        if role == AVAILABLE_ROLE:
            return entry.is_available
        if role == SYSTEM_ROLE:
            return entry.is_system
        if role == REMOVABLE_ROLE:
            return entry.is_removable
        return None

    def flags(self, index: QModelIndex | QPersistentModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        # Unavailable custom folders stay selectable so their tooltip and Remove
        # action remain accessible.
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def set_path_availability(self, path: str | Path, available: bool) -> bool:
        """Publish one explicit background validation result."""
        index = self.index_for_path(path)
        if not index.isValid():
            return False
        row = index.row()
        entry = self._entries[row]
        updated = replace(entry, is_available=bool(available))
        if updated == entry:
            return False
        mutable = list(self._entries)
        mutable[row] = updated
        self._entries = tuple(mutable)
        self.dataChanged.emit(
            index,
            index,
            [
                int(Qt.ItemDataRole.ToolTipRole),
                int(Qt.ItemDataRole.ForegroundRole),
                AVAILABLE_ROLE,
                ENTRY_ROLE,
            ],
        )
        return True

    def _build_entries(self) -> tuple[QuickAccessEntry, ...]:
        entries: list[QuickAccessEntry] = []
        known_paths: set[str] = set()
        for display_name, raw_path in self._system_locations:
            try:
                path = normalize_quick_access_path(raw_path)
            except OSError, TypeError, ValueError:
                continue
            key = quick_access_path_key(path)
            if key in known_paths:
                continue
            known_paths.add(key)
            entries.append(_make_entry(display_name, path, is_system=True))

        for path in self._settings_service.quick_access_custom_paths():
            key = quick_access_path_key(path)
            if key in known_paths:
                continue
            known_paths.add(key)
            display_name = path.name or path.anchor or str(path)
            entries.append(_make_entry(display_name, path, is_system=False))
        return tuple(entries)


def normalize_quick_access_path(path: str | Path) -> Path:
    """Return a normalized absolute path without requiring it to exist."""
    if isinstance(path, str) and not path.strip():
        raise ValueError("Quick Access paths must not be empty")
    value = os.path.expanduser(os.fspath(path))
    if not value:
        raise ValueError("Quick Access paths must not be empty")
    return Path(os.path.normpath(os.path.abspath(value)))


def quick_access_path_key(path: str | Path) -> str:
    """Return a case-insensitive comparison key on Windows."""
    normalized = str(normalize_quick_access_path(path))
    key = os.path.normcase(normalized)
    return key.casefold() if os.name == "nt" else key


def _standard_locations() -> tuple[tuple[str, Path], ...]:
    home_text = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.HomeLocation)
    home = normalize_quick_access_path(home_text or Path.home())
    locations: list[tuple[str, Path]] = []
    for display_name, location in SYSTEM_LOCATION_ORDER:
        value = QStandardPaths.writableLocation(location)
        fallback = home if display_name == "Home" else home / display_name
        locations.append((display_name, normalize_quick_access_path(value or fallback)))
    return tuple(locations)


def _make_entry(display_name: str, path: Path, *, is_system: bool) -> QuickAccessEntry:
    return QuickAccessEntry(
        display_name=display_name,
        path=path,
        icon=_generic_folder_icon(),
        is_system=is_system,
        is_available=None,
    )


def _generic_folder_icon() -> QIcon:
    application = QApplication.instance()
    if isinstance(application, QApplication):
        return QIcon(application.style().standardIcon(QStyle.StandardPixmap.SP_DirIcon))
    return QIcon()
