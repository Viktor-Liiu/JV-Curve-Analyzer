from __future__ import annotations

from pathlib import Path
from threading import Event, current_thread
from time import perf_counter

import pytest
import shiboken6
from PySide6.QtCore import QDir, QItemSelectionModel, QModelIndex, QSettings, Qt
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSlider,
    QApplication,
    QFileSystemModel,
    QHeaderView,
    QTreeView,
)

from jv_curve_analyzer.services.settings_service import SettingsService
from jv_curve_analyzer.ui.folder_explorer import (
    DEFAULT_FILE_SYSTEM_MODEL_POLICY,
    FileSystemModelPolicy,
    FolderExplorer,
)


def test_folder_explorer_uses_directory_only_file_system_model(qapp: QApplication) -> None:
    explorer = FolderExplorer()

    assert DEFAULT_FILE_SYSTEM_MODEL_POLICY == FileSystemModelPolicy(
        watch_for_changes=False,
        use_custom_directory_icons=False,
        resolve_symlinks=False,
    )
    assert isinstance(explorer.file_system_model, QFileSystemModel)
    assert isinstance(explorer.tree_view, QTreeView)
    filters = explorer.file_system_model.filter()
    assert filters & QDir.Filter.Dirs
    assert filters & QDir.Filter.Drives
    assert filters & QDir.Filter.AllDirs
    assert filters & QDir.Filter.NoDotAndDotDot
    assert not filters & QDir.Filter.Files
    assert all(explorer.tree_view.isColumnHidden(column) for column in range(1, 4))
    assert explorer.tree_view.textElideMode() == Qt.TextElideMode.ElideNone
    assert explorer.tree_view.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
    assert explorer.tree_view.horizontalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerPixel
    assert not explorer.tree_view.header().stretchLastSection()
    assert explorer.tree_view.header().sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive
    assert explorer.file_system_model.testOption(QFileSystemModel.Option.DontWatchForChanges)
    assert explorer.file_system_model.testOption(
        QFileSystemModel.Option.DontUseCustomDirectoryIcons
    )
    assert explorer.file_system_model.testOption(QFileSystemModel.Option.DontResolveSymlinks)


def test_file_system_model_policy_maps_each_qt_model_option(qapp: QApplication) -> None:
    explorer = FolderExplorer(
        file_model_policy=FileSystemModelPolicy(
            watch_for_changes=True,
            use_custom_directory_icons=True,
            resolve_symlinks=False,
        )
    )

    assert not explorer.file_system_model.testOption(QFileSystemModel.Option.DontWatchForChanges)
    assert not explorer.file_system_model.testOption(
        QFileSystemModel.Option.DontUseCustomDirectoryIcons
    )
    assert explorer.file_system_model.testOption(QFileSystemModel.Option.DontResolveSymlinks)


def test_refresh_reloads_new_child_when_file_system_watching_is_disabled(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
) -> None:
    selected = tmp_path / "selected"
    existing = selected / "existing"
    existing.mkdir(parents=True)
    explorer = FolderExplorer()
    qtbot.addWidget(explorer)
    explorer.show()
    model = explorer.file_system_model

    assert model.rootPath() == ""
    selected_index = model.index(str(selected))
    assert selected_index.isValid()
    explorer.tree_view.setRootIndex(selected_index)
    explorer.tree_view.expand(selected_index)
    if model.canFetchMore(selected_index):
        model.fetchMore(selected_index)

    def child_names() -> set[str]:
        parent_index = model.index(str(selected))
        return {
            model.fileName(model.index(row, 0, parent_index))
            for row in range(model.rowCount(parent_index))
        }

    qtbot.waitUntil(lambda: existing.name in child_names(), timeout=5_000)
    assert explorer.set_current_folder(selected)

    added = selected / "added after initial load"
    added.mkdir()
    assert model.testOption(QFileSystemModel.Option.DontWatchForChanges)

    root_changes = QSignalSpy(model.rootPathChanged)
    assert explorer.refresh_current_folder_visibility()
    qtbot.waitUntil(lambda: root_changes.count() >= 2, timeout=5_000)
    assert Path(str(root_changes.at(0)[0])).resolve() == selected.resolve()
    assert str(root_changes.at(1)[0]) == ""
    qtbot.waitUntil(lambda: added.name in child_names(), timeout=5_000)


def test_refresh_forces_reload_when_model_is_already_rooted_at_selected_folder(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
) -> None:
    selected = tmp_path / "selected"
    selected.mkdir()
    explorer = FolderExplorer()
    qtbot.addWidget(explorer)
    explorer.show()
    model = explorer.file_system_model

    model.setRootPath(str(selected))
    assert explorer.set_current_folder(selected)
    assert Path(model.rootPath()).resolve() == selected.resolve()
    root_changes = QSignalSpy(model.rootPathChanged)

    assert explorer.refresh_current_folder_visibility()
    qtbot.waitUntil(lambda: root_changes.count() >= 2, timeout=5_000)
    assert str(root_changes.at(0)[0]) == ""
    assert Path(str(root_changes.at(1)[0])).resolve() == selected.resolve()


def test_blocked_path_validation_does_not_block_the_newest_folder_request(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SettingsService(
        QSettings(str(tmp_path / "async-path.ini"), QSettings.Format.IniFormat)
    )
    explorer = FolderExplorer(settings_service=service)
    qtbot.addWidget(explorer)
    requested = tmp_path / "Disconnected drive" / "Measurements"
    different = tmp_path / "Another drive"
    different.mkdir()
    assert explorer.pin_folder(requested)
    requested_index = explorer.quick_access_model.index_for_path(requested)
    assert requested_index.isValid()

    sync_calls: list[object] = []
    monkeypatch.setattr(service, "sync", lambda: sync_calls.append(object()))
    blocked_probe_entered = Event()
    release_blocked_probe = Event()
    probe_threads: list[tuple[Path, str]] = []
    original_is_dir = Path.is_dir

    def selectively_blocked_is_dir(path: Path) -> bool:
        probe_threads.append((path, current_thread().name))
        if path == requested:
            blocked_probe_entered.set()
            release_blocked_probe.wait(timeout=5.0)
            return False
        return original_is_dir(path)

    monkeypatch.setattr(Path, "is_dir", selectively_blocked_is_dir)
    started = QSignalSpy(explorer.path_validation_started)
    finished = QSignalSpy(explorer.path_validation_finished)
    started_at = perf_counter()
    probe_threads_to_join = []
    try:
        assert explorer.open_quick_access(requested_index)
        elapsed = perf_counter() - started_at

        assert elapsed < 1.0
        assert blocked_probe_entered.wait(timeout=1.0)
        assert started.count() == 1
        assert explorer.current_folder is None
        assert explorer.request_current_folder(requested)
        second_started_at = perf_counter()
        assert explorer.request_current_folder(different)
        assert perf_counter() - second_started_at < 1.0
        qtbot.waitUntil(lambda: started.count() == 2, timeout=1_000)
        qtbot.waitUntil(lambda: finished.count() == 1, timeout=2_000)
        qtbot.waitUntil(lambda: explorer.current_folder == different.resolve(), timeout=5_000)

        assert finished.at(0)[0] == str(different.resolve())
        assert finished.at(0)[1] is True
        assert len(explorer._path_probe_threads) <= 2
        assert sync_calls == []
        probe_threads_to_join = list(explorer._path_probe_threads.values())
    finally:
        release_blocked_probe.set()
        for probe_thread in probe_threads_to_join:
            probe_thread.join(timeout=2.0)

    qtbot.waitUntil(lambda: not explorer._path_probe_threads)
    assert finished.count() == 1
    assert {path for path, _thread_name in probe_threads} == {requested, different}
    assert all(name.startswith("jv-path-probe-") for _path, name in probe_threads)
    assert explorer.quick_access_model.entry_for_index(requested_index).is_available is None
    assert sync_calls == []


def test_path_validation_is_bounded_and_runs_the_latest_queued_request(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    explorer = FolderExplorer()
    qtbot.addWidget(explorer)
    first = tmp_path / "blocked first"
    second = tmp_path / "blocked second"
    latest = tmp_path / "latest local folder"
    latest.mkdir()
    entered = {first: Event(), second: Event()}
    releases = {first: Event(), second: Event()}
    original_is_dir = Path.is_dir

    def selectively_blocked_is_dir(path: Path) -> bool:
        if path in entered:
            entered[path].set()
            releases[path].wait(timeout=5.0)
            return False
        return original_is_dir(path)

    monkeypatch.setattr(Path, "is_dir", selectively_blocked_is_dir)
    started = QSignalSpy(explorer.path_validation_started)
    finished = QSignalSpy(explorer.path_validation_finished)
    try:
        assert explorer.request_current_folder(first)
        assert entered[first].wait(timeout=1.0)
        assert explorer.request_current_folder(second)
        assert entered[second].wait(timeout=1.0)
        assert explorer.request_current_folder(latest)

        assert started.count() == 2
        assert len(explorer._path_probe_threads) == 2
        assert explorer._pending_path_probe is not None
        assert explorer._pending_path_probe[1] == str(latest.resolve())

        releases[second].set()
        qtbot.waitUntil(lambda: started.count() == 3, timeout=2_000)
        qtbot.waitUntil(lambda: finished.count() == 1, timeout=2_000)
        qtbot.waitUntil(lambda: explorer.current_folder == latest.resolve(), timeout=5_000)

        assert len(explorer._path_probe_threads) <= 2
        assert finished.at(0)[0] == str(latest.resolve())
        assert finished.at(0)[1] is True
    finally:
        releases[first].set()
        releases[second].set()
        for probe_thread in tuple(explorer._path_probe_threads.values()):
            probe_thread.join(timeout=2.0)

    qtbot.waitUntil(lambda: not explorer._path_probe_threads)
    assert finished.count() == 1


def test_unselected_model_current_index_does_not_activate_a_folder(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
) -> None:
    folder = tmp_path / "folder"
    folder.mkdir()
    explorer = FolderExplorer()
    qtbot.addWidget(explorer)
    explorer.show()
    index = explorer.file_system_model.index(str(folder))
    assert index.isValid()
    selected = QSignalSpy(explorer.selected_folder)

    explorer.tree_view.selectionModel().setCurrentIndex(
        index,
        QItemSelectionModel.SelectionFlag.NoUpdate,
    )
    QApplication.processEvents()

    assert explorer.current_folder is None
    assert selected.count() == 0

    explorer.tree_view.selectionModel().setCurrentIndex(
        index,
        QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
    )
    qtbot.waitUntil(lambda: selected.count() == 1)
    assert explorer.current_folder == folder.resolve()


def test_files_are_hidden_and_set_current_folder_emits_selection(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
) -> None:
    child = tmp_path / "Sample 01"
    child.mkdir()
    (tmp_path / "ordinary.csv").write_text("V (V),I (A)\n", encoding="utf-8")
    explorer = FolderExplorer()
    qtbot.addWidget(explorer)
    explorer.file_system_model.setRootPath(str(child))
    explorer.show()

    assert not explorer.file_system_model.filter() & QDir.Filter.Files
    spy = QSignalSpy(explorer.selected_folder)
    assert explorer.set_current_folder(child)
    qtbot.waitUntil(lambda: spy.count() == 1)
    assert Path(spy.at(0)[0]) == child.resolve()
    assert explorer.current_folder == child.resolve()
    assert not explorer.set_current_folder(tmp_path / "missing")


def test_selected_folder_width_is_cached_and_column_grows_incrementally(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:
    parent = tmp_path / "Campaign" / "Batch" / "Nested exports"
    first = parent / "20260805 selected folder with a long descriptive suffix"
    short = parent / "B"
    longer = parent / (
        "20260805 selected folder with a substantially longer descriptive suffix "
        "that requires another incremental width increase"
    )
    first.mkdir(parents=True)
    short.mkdir()
    longer.mkdir()

    explorer = FolderExplorer()
    qtbot.addWidget(explorer)
    explorer.resize(230, 420)
    explorer.show()
    tree = explorer.tree_view
    original_size_hint = tree.sizeHintForIndex
    measured_paths: list[Path] = []

    def counting_size_hint(index: QModelIndex):
        measured_paths.append(Path(explorer.file_system_model.filePath(index)).resolve())
        return original_size_hint(index)

    monkeypatch.setattr(tree, "sizeHintForIndex", counting_size_hint)

    assert explorer.set_current_folder(first)
    qtbot.waitUntil(lambda: explorer._pending_visibility_path is None, timeout=5_000)
    first_width = tree.columnWidth(0)
    assert measured_paths == [first.resolve()]

    first_index = explorer.file_system_model.index(str(first.resolve()))
    explorer.ensure_current_folder_name_visible(first_index)
    qtbot.waitUntil(lambda: explorer._pending_visibility_path is None, timeout=5_000)
    assert measured_paths == [first.resolve()]

    assert explorer.set_current_folder(short)
    qtbot.waitUntil(lambda: explorer._pending_visibility_path is None, timeout=5_000)
    short_width = tree.columnWidth(0)
    assert short_width >= first_width

    assert explorer.set_current_folder(longer)
    qtbot.waitUntil(lambda: explorer._pending_visibility_path is None, timeout=5_000)
    assert tree.columnWidth(0) > short_width
    assert measured_paths == [first.resolve(), short.resolve(), longer.resolve()]


def test_narrow_deep_selection_reveals_full_basename_and_retains_manual_scroll(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
) -> None:
    parent = (
        tmp_path
        / "Long experiment campaign"
        / "Batch with a deliberately long descriptive name"
        / "Nested measurement exports"
    )
    first = parent / "20260619 selected folder with a long suffix"
    second = parent / "20260620 manually selected folder with a long suffix"
    first.mkdir(parents=True)
    second.mkdir()
    explorer = FolderExplorer()
    qtbot.addWidget(explorer)
    explorer.resize(230, 420)
    explorer.show()

    assert explorer.set_current_folder(first)
    first_index = explorer.file_system_model.index(str(first.resolve()))
    qtbot.waitUntil(
        lambda: explorer._pending_visibility_path is None,
        timeout=5_000,
    )

    tree = explorer.tree_view
    horizontal_bar = tree.horizontalScrollBar()
    assert horizontal_bar.maximum() > 0
    assert horizontal_bar.value() > 0
    assert (
        explorer.file_system_model.data(first_index, int(Qt.ItemDataRole.DisplayRole)) == first.name
    )
    assert explorer.file_system_model.data(first_index, int(Qt.ItemDataRole.ToolTipRole)) == str(
        first.resolve()
    )
    _assert_folder_name_and_row_are_visible(explorer, first_index)

    tree.setColumnWidth(0, tree.columnWidth(0) + 100)
    QApplication.processEvents()
    item_width = tree.sizeHintForIndex(first_index).width() + 4
    content_right = tree.visualRect(first_index).left() + horizontal_bar.value() + item_width
    exact_target = content_right - tree.viewport().width()
    assert 15 < exact_target < horizontal_bar.maximum()
    horizontal_bar.setValue(exact_target - 15)
    explorer.ensure_current_folder_name_visible(first_index)
    qtbot.waitUntil(lambda: explorer._pending_visibility_path is None, timeout=5_000)
    assert horizontal_bar.value() == exact_target
    assert horizontal_bar.value() < horizontal_bar.maximum()

    second_index = explorer.file_system_model.index(str(second.resolve()))
    tree.selectionModel().setCurrentIndex(
        second_index,
        QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
    )
    qtbot.waitUntil(lambda: explorer.current_folder == second.resolve(), timeout=5_000)
    qtbot.waitUntil(
        lambda: explorer._pending_visibility_path is None,
        timeout=5_000,
    )
    _assert_folder_name_and_row_are_visible(explorer, second_index)

    horizontal_bar.setValue(horizontal_bar.minimum())
    tree.viewport().update()
    QApplication.processEvents()
    qtbot.wait(100)
    assert horizontal_bar.value() == horizontal_bar.minimum()


def test_manual_horizontal_action_cancels_a_pending_late_layout_reveal(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
) -> None:
    selected = (
        tmp_path
        / "Long campaign"
        / "Long batch name"
        / "Long nested export name"
        / "20260729 selected folder with a deliberately long suffix"
    )
    selected.mkdir(parents=True)
    explorer = FolderExplorer()
    qtbot.addWidget(explorer)
    explorer.resize(230, 420)
    explorer.show()
    assert explorer.set_current_folder(selected)
    qtbot.waitUntil(lambda: explorer._pending_visibility_path is None, timeout=5_000)

    index = explorer.file_system_model.index(str(selected.resolve()))
    horizontal_bar = explorer.tree_view.horizontalScrollBar()
    assert horizontal_bar.maximum() > 0
    explorer.ensure_current_folder_name_visible(index)
    pending_generation = explorer._folder_visibility_generation
    assert explorer._pending_visibility_path is not None
    assert Path(explorer._pending_visibility_path) == selected.resolve()

    horizontal_bar.triggerAction(QAbstractSlider.SliderAction.SliderToMinimum)
    assert explorer._pending_visibility_path is None
    assert explorer._folder_visibility_generation > pending_generation
    qtbot.wait(25)
    explorer._directory_loaded_for_visibility(str(selected.parent))
    qtbot.wait(25)

    assert horizontal_bar.value() == horizontal_bar.minimum()


def test_deferred_visibility_callbacks_are_cancelled_when_explorer_is_deleted(
    qapp: QApplication,
    qtbot,
    tmp_path: Path,
) -> None:
    selected = tmp_path / "selected"
    selected.mkdir()
    explorer = FolderExplorer()
    explorer.show()

    assert explorer.set_current_folder(selected)
    index = explorer.file_system_model.index(str(selected.resolve()))
    explorer.ensure_current_folder_name_visible(index)
    assert explorer._pending_visibility_path is not None

    shiboken6.delete(explorer)
    assert not shiboken6.isValid(explorer)
    qtbot.wait(50)


def _assert_folder_name_and_row_are_visible(
    explorer: FolderExplorer,
    index: QModelIndex,
) -> None:
    tree = explorer.tree_view
    visual_rect = tree.visualRect(index)
    item_right = visual_rect.left() + tree.sizeHintForIndex(index).width() + 4
    viewport_rect = tree.viewport().rect()

    assert item_right <= viewport_rect.width()
    assert visual_rect.top() >= viewport_rect.top()
    assert visual_rect.bottom() <= viewport_rect.bottom()


def test_direct_tree_selection_supersedes_a_slow_quick_access_probe(
    qtbot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    explorer = FolderExplorer()
    qtbot.addWidget(explorer)
    slow = tmp_path / "slow"
    latest = tmp_path / "latest"
    slow.mkdir()
    latest.mkdir()
    entered = Event()
    release = Event()
    original_is_dir = Path.is_dir

    def deferred_is_dir(path: Path) -> bool:
        if path == slow:
            entered.set()
            release.wait(timeout=5.0)
        return original_is_dir(path)

    monkeypatch.setattr(Path, "is_dir", deferred_is_dir)
    selected = QSignalSpy(explorer.selected_folder)
    try:
        assert explorer.request_current_folder(slow)
        assert entered.wait(timeout=2.0)
        assert explorer.set_current_folder(latest)
        assert explorer.current_folder == latest
    finally:
        release.set()
    qtbot.waitUntil(lambda: not explorer._path_probe_threads)
    assert explorer.current_folder == latest
    assert selected.count() == 1


def test_pending_model_load_cannot_override_newer_folder(qtbot, tmp_path: Path) -> None:
    explorer = FolderExplorer()
    qtbot.addWidget(explorer)
    delayed = tmp_path / "delayed"
    latest = tmp_path / "latest"
    delayed.mkdir()
    latest.mkdir()
    explorer._pending_validated_path = str(delayed)
    assert explorer.set_current_folder(latest)
    explorer._directory_loaded_for_visibility(str(delayed))
    assert explorer.current_folder == latest
