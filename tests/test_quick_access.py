from __future__ import annotations

import os
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, QStandardPaths, Qt
from PySide6.QtGui import QIcon
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication

from jv_curve_analyzer.services.settings_service import SettingsService
from jv_curve_analyzer.ui.folder_explorer import FolderExplorer
from jv_curve_analyzer.ui.quick_access import (
    AVAILABLE_ROLE,
    PATH_ROLE,
    REMOVABLE_ROLE,
    SYSTEM_LOCATION_ORDER,
    SYSTEM_ROLE,
    QuickAccessModel,
    normalize_quick_access_path,
    quick_access_path_key,
)


def _service(tmp_path: Path, name: str = "quick-access.ini") -> SettingsService:
    settings = QSettings(str(tmp_path / name), QSettings.Format.IniFormat)
    settings.clear()
    return SettingsService(settings)


def _system_locations(tmp_path: Path) -> tuple[tuple[str, Path], ...]:
    locations: list[tuple[str, Path]] = []
    for name in ("Home", "Desktop", "Documents", "Downloads"):
        path = tmp_path / name
        path.mkdir(exist_ok=True)
        locations.append((name, path))
    return tuple(locations)


def test_default_locations_use_stable_qstandardpaths_order(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    model = QuickAccessModel(service)

    home_text = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.HomeLocation)
    home = normalize_quick_access_path(home_text or Path.home())
    expected: list[tuple[str, Path]] = []
    seen: set[str] = set()
    for name, location in SYSTEM_LOCATION_ORDER:
        raw_path = QStandardPaths.writableLocation(location)
        fallback = home if name == "Home" else home / name
        path = normalize_quick_access_path(raw_path or fallback)
        key = quick_access_path_key(path)
        if key in seen:
            continue
        seen.add(key)
        expected.append((name, path))

    entries = model.entries
    assert tuple((entry.display_name, entry.path) for entry in entries) == tuple(expected)
    assert all(entry.is_system and not entry.is_removable for entry in entries)
    assert all(isinstance(entry.icon, QIcon) for entry in entries)


def test_entries_are_immutable_and_expose_typed_model_roles(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    model = QuickAccessModel(
        _service(tmp_path),
        system_locations=_system_locations(tmp_path),
    )
    entry = model.entries[0]
    index = model.index(0, 0)

    assert model.data(index, PATH_ROLE) == entry.path
    assert model.data(index, AVAILABLE_ROLE) is None
    assert model.data(index, SYSTEM_ROLE) is True
    assert model.data(index, REMOVABLE_ROLE) is False
    assert model.data(index, int(Qt.ItemDataRole.DisplayRole)) == "Home"
    with pytest.raises(FrozenInstanceError):
        entry.display_name = "Changed"  # type: ignore[misc]


def test_custom_paths_persist_deduplicate_and_retain_unavailable_locations(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    settings_path = tmp_path / "persistence.ini"
    service = SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))
    pinned = tmp_path / "Pinned data"
    pinned.mkdir()
    unavailable = tmp_path / "Disconnected drive" / "Measurements"
    service.set_quick_access_custom_paths((pinned, pinned, unavailable))
    service.sync()

    reopened = SettingsService(QSettings(str(settings_path), QSettings.Format.IniFormat))
    assert reopened.quick_access_custom_paths() == (
        pinned.resolve(),
        unavailable.resolve(),
    )
    model = QuickAccessModel(reopened, system_locations=_system_locations(tmp_path))
    custom_entries = model.entries[4:]
    assert tuple(entry.path for entry in custom_entries) == (
        pinned.resolve(),
        unavailable.resolve(),
    )
    assert all(entry.is_available is None for entry in custom_entries)
    assert custom_entries[1].is_removable
    unavailable_index = model.index(5, 0)
    assert "Availability will be checked when opened" in str(
        model.data(unavailable_index, int(Qt.ItemDataRole.ToolTipRole))
    )

    assert model.set_path_availability(unavailable, False)
    assert model.data(unavailable_index, AVAILABLE_ROLE) is False
    assert "Unavailable" in str(model.data(unavailable_index, int(Qt.ItemDataRole.ToolTipRole)))


@pytest.mark.skipif(os.name != "nt", reason="The desktop application targets Windows")
def test_custom_path_duplicate_comparison_is_case_insensitive_on_windows(
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    location = tmp_path / "Mixed Case Folder"
    service.set_quick_access_custom_paths((location, Path(str(location).swapcase())))

    assert service.quick_access_custom_paths() == (location.resolve(),)


def test_pin_unpin_duplicate_and_system_protection(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    model = QuickAccessModel(service, system_locations=_system_locations(tmp_path))
    pinned = tmp_path / "Experiments"
    pinned.mkdir()

    assert model.pin_path(pinned)
    assert not model.pin_path(pinned)
    assert model.rowCount() == 5
    custom_index = model.index_for_path(pinned)
    assert model.data(custom_index, REMOVABLE_ROLE) is True
    assert not model.remove_index(model.index(0, 0))
    assert model.remove_index(custom_index)
    assert model.rowCount() == 4
    assert service.quick_access_custom_paths() == ()


def test_pinned_path_stays_unknown_until_an_explicit_probe_result(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    service = _service(tmp_path)
    model = QuickAccessModel(service, system_locations=_system_locations(tmp_path))
    missing = tmp_path / "USB" / "Run 12"

    assert model.pin_path(missing)
    assert model.entries[-1].is_available is None
    missing.mkdir(parents=True)
    model.refresh()
    assert model.entries[-1].path == missing.resolve()
    assert model.entries[-1].is_available is None

    assert model.set_path_availability(missing, True)
    assert model.entries[-1].is_available is True


def test_build_refresh_and_availability_updates_do_not_probe_or_sync(
    qapp: QApplication,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = _service(tmp_path)
    locations = _system_locations(tmp_path)
    remote = tmp_path / "Disconnected remote" / "Measurements"
    service.set_quick_access_custom_paths((remote,))
    sync_calls: list[object] = []
    monkeypatch.setattr(service, "sync", lambda: sync_calls.append(object()))

    def unexpected_probe(_path: Path) -> bool:
        raise AssertionError("Quick Access refresh must remain syntactic and lazy")

    monkeypatch.setattr(Path, "exists", unexpected_probe)
    monkeypatch.setattr(Path, "is_dir", unexpected_probe)

    model = QuickAccessModel(service, system_locations=locations)
    remote_index = model.index_for_path(remote)
    assert remote_index.isValid()
    assert model.data(remote_index, AVAILABLE_ROLE) is None

    model.refresh()
    assert model.set_path_availability(remote, False)

    assert sync_calls == []
    assert model.data(model.index_for_path(remote), AVAILABLE_ROLE) is False


def test_folder_explorer_quick_access_and_tree_share_one_selection_signal(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    pinned = tmp_path / "Pinned"
    other = tmp_path / "Other"
    pinned.mkdir()
    other.mkdir()
    explorer = FolderExplorer(settings_service=_service(tmp_path))
    qtbot.addWidget(explorer)
    explorer.show()
    assert explorer.pin_folder(pinned)
    pinned_index = explorer.quick_access_model.index_for_path(pinned)
    spy = QSignalSpy(explorer.selected_folder)
    visibility_paths: list[Path] = []
    ensure_visible = explorer.ensure_current_folder_name_visible

    def record_visibility(index) -> None:  # type: ignore[no-untyped-def]
        visibility_paths.append(
            Path(explorer.file_system_model.filePath(index)).resolve(strict=False)
        )
        ensure_visible(index)

    monkeypatch.setattr(explorer, "ensure_current_folder_name_visible", record_visibility)

    assert explorer.open_quick_access(pinned_index)
    qtbot.waitUntil(lambda: spy.count() == 1)
    assert Path(spy.at(0)[0]) == pinned.resolve()
    assert explorer.current_folder == pinned.resolve()
    assert explorer.quick_access_view.currentIndex() == pinned_index
    assert pinned.resolve() in visibility_paths

    assert explorer.set_current_folder(other)
    qtbot.waitUntil(lambda: spy.count() == 2)
    assert Path(spy.at(1)[0]) == other.resolve()
    assert not explorer.quick_access_view.currentIndex().isValid()


def test_custom_path_matching_a_system_location_is_not_duplicated(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    locations = _system_locations(tmp_path)
    service = _service(tmp_path)
    service.set_quick_access_custom_paths((locations[0][1],))

    model = QuickAccessModel(service, system_locations=locations)

    assert model.rowCount() == 4
    assert not model.pin_path(locations[0][1])


def test_duplicate_system_locations_keep_first_stable_label_and_custom_rows(
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    shared = tmp_path / "User profile"
    downloads = tmp_path / "Downloads"
    unavailable = tmp_path / "Disconnected" / "Experiments"
    shared.mkdir()
    downloads.mkdir()
    service = _service(tmp_path)
    service.set_quick_access_custom_paths((shared, unavailable))

    model = QuickAccessModel(
        service,
        system_locations=(
            ("Home", shared),
            ("Desktop", shared),
            ("Documents", shared),
            ("Downloads", downloads),
        ),
    )

    assert tuple(entry.display_name for entry in model.entries) == (
        "Home",
        "Downloads",
        "Experiments",
    )
    assert tuple(entry.path for entry in model.entries) == (
        shared.resolve(),
        downloads.resolve(),
        unavailable.resolve(),
    )
    assert tuple(entry.is_system for entry in model.entries) == (True, True, False)
    assert model.entries[-1].is_available is None
    assert model.entries[-1].is_removable
    assert not model.pin_path(shared)
