"""Directory-only Windows filesystem explorer with persistent Quick Access."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from threading import Thread
from typing import cast

from PySide6.QtCore import (
    QDir,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QPoint,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSlider,
    QFileSystemModel,
    QHeaderView,
    QLabel,
    QListView,
    QMenu,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.services.performance_monitor import (
    record_idle_event,
    trace_idle_callback,
)
from jv_curve_analyzer.services.settings_service import SettingsService
from jv_curve_analyzer.ui.quick_access import QuickAccessModel

_VISIBILITY_LAYOUT_RETRIES = 8
_VISIBILITY_SETTLE_DELAY_MS = 50
_FOLDER_NAME_TRAILING_MARGIN = 4
# Windows path probes cannot be cancelled safely. Two daemon slots let a new
# local request bypass one stalled network call without allowing unbounded work;
# if both OS calls stall, only the newest later request is retained for a slot.
_MAX_CONCURRENT_PATH_PROBES = 2


@dataclass(frozen=True, slots=True)
class FileSystemModelPolicy:
    """Explicit QFileSystemModel policy used by release and comparison harnesses."""

    watch_for_changes: bool = False
    use_custom_directory_icons: bool = False
    resolve_symlinks: bool = False


DEFAULT_FILE_SYSTEM_MODEL_POLICY = FileSystemModelPolicy()


class _FolderFileSystemModel(QFileSystemModel):
    """Guarantee that every directory row exposes its complete absolute path."""

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = int(Qt.ItemDataRole.DisplayRole),
    ) -> object | None:
        if role == int(Qt.ItemDataRole.ToolTipRole) and index.isValid():
            path_text = self.filePath(index)
            if path_text:
                # QFileSystemModel already owns the canonical display path.
                # Resolving again here can synchronously touch a disconnected
                # mapped/UNC location merely because a tooltip was requested.
                return os.path.normpath(path_text)
        return cast(object | None, super().data(index, role))


class _PathProbeSignals(QObject):
    """Deliver one bounded background path-validation result to the GUI thread."""

    completed = Signal(int, str, bool, str)


class FolderExplorer(QWidget):
    """Show drives and directories and report the selected folder."""

    selected_folder = Signal(str)
    path_validation_started = Signal(str)
    path_validation_finished = Signal(str, bool)

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        settings_service: SettingsService | None = None,
        file_model_policy: FileSystemModelPolicy = DEFAULT_FILE_SYSTEM_MODEL_POLICY,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("folder_explorer")
        self._current_folder: Path | None = None
        self._folder_visibility_generation = 0
        self._pending_visibility_path: str | None = None
        self._positioning_folder_visibility = False
        self._shutting_down = False
        self._path_probe_generation = 0
        self._path_probe_path: str | None = None
        self._path_probe_threads: dict[int, Thread] = {}
        self._pending_path_probe: tuple[int, str] | None = None
        self._pending_validated_path: str | None = None
        self.settings_service = settings_service or SettingsService()
        self._path_probe_signals = _PathProbeSignals(self)
        self._path_probe_signals.completed.connect(self._path_probe_completed)

        self.quick_access_label = QLabel(tr("Quick Access"), self)
        self.quick_access_label.setObjectName("quick_access_label")
        self.quick_access_model = QuickAccessModel(self.settings_service, self)
        self.quick_access_view = QListView(self)
        self.quick_access_view.setObjectName("quick_access_view")
        self.quick_access_view.setModel(self.quick_access_model)
        self.quick_access_view.setIconSize(QSize(18, 18))
        self.quick_access_view.setUniformItemSizes(True)
        self.quick_access_view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.quick_access_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.quick_access_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.quick_access_view.setMinimumHeight(96)
        self.quick_access_view.setMaximumHeight(156)
        self.quick_access_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.quick_access_view.clicked.connect(self.open_quick_access)
        self.quick_access_view.activated.connect(self.open_quick_access)
        self.quick_access_view.customContextMenuRequested.connect(
            self._show_quick_access_context_menu
        )

        self.file_system_model = _FolderFileSystemModel(self)
        self.file_system_model.setObjectName("folder_file_system_model")
        self.file_system_model.setOption(
            QFileSystemModel.Option.DontWatchForChanges,
            not file_model_policy.watch_for_changes,
        )
        self.file_system_model.setOption(
            QFileSystemModel.Option.DontUseCustomDirectoryIcons,
            not file_model_policy.use_custom_directory_icons,
        )
        self.file_system_model.setOption(
            QFileSystemModel.Option.DontResolveSymlinks,
            not file_model_policy.resolve_symlinks,
        )
        self.file_system_model.setFilter(
            QDir.Filter.Dirs | QDir.Filter.Drives | QDir.Filter.AllDirs | QDir.Filter.NoDotAndDotDot
        )
        self.file_system_model.setRootPath("")
        self.file_system_model.directoryLoaded.connect(self._directory_loaded_for_visibility)
        self.file_system_model.directoryLoaded.connect(
            lambda _path: self._record_file_model_event("directoryLoaded")
        )
        self.file_system_model.rootPathChanged.connect(
            lambda _path: self._record_file_model_event("rootPathChanged")
        )
        self.file_system_model.dataChanged.connect(
            lambda *_args: self._record_file_model_event("dataChanged")
        )
        self.file_system_model.rowsInserted.connect(
            lambda *_args: self._record_file_model_event("rowsInserted")
        )
        self.file_system_model.rowsRemoved.connect(
            lambda *_args: self._record_file_model_event("rowsRemoved")
        )
        self.file_system_model.layoutChanged.connect(
            lambda *_args: self._record_file_model_event("layoutChanged")
        )
        self.file_system_model.modelReset.connect(
            lambda: self._record_file_model_event("modelReset")
        )

        self.tree_view = QTreeView(self)
        self.tree_view.setObjectName("folder_tree_view")
        self.tree_view.setModel(self.file_system_model)
        self.tree_view.setRootIndex(self.file_system_model.index(""))
        self.tree_view.setHeaderHidden(True)
        self.tree_view.setAnimated(False)
        self.tree_view.setUniformRowHeights(True)
        self.tree_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree_view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree_view.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.tree_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tree_view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tree_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree_view.horizontalScrollBar().actionTriggered.connect(
            self._horizontal_scroll_action_triggered
        )
        self._selected_folder_item_widths: dict[
            tuple[str, str, str, int, int, float],
            int,
        ] = {}
        self._folder_column_width_floor = self.tree_view.columnWidth(0)
        header = self.tree_view.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        for column in range(1, self.file_system_model.columnCount()):
            self.tree_view.hideColumn(column)

        selection_model = self.tree_view.selectionModel()
        selection_model.selectionChanged.connect(self._tree_selection_changed)
        self.tree_view.customContextMenuRequested.connect(self._show_tree_context_menu)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.quick_access_label)
        layout.addWidget(self.quick_access_view)
        layout.addWidget(self.tree_view, 1)

    @property
    def current_folder(self) -> Path | None:
        """Return the currently selected absolute folder."""
        return self._current_folder

    def set_current_folder(self, folder: str | Path) -> bool:
        """Select a folder already known to the filesystem model."""
        if self._shutting_down:
            return False
        try:
            path = _normalized_folder_path(folder)
        except OSError, TypeError, ValueError:
            return False

        index = self.file_system_model.index(str(path))
        if not index.isValid():
            self.file_system_model.setRootPath(str(path))
            index = self.file_system_model.index(str(path))
        if not index.isValid() or not self.file_system_model.isDir(index):
            return False

        self._expand_ancestors(index)
        self.tree_view.selectionModel().setCurrentIndex(
            index,
            QItemSelectionModel.SelectionFlag.ClearAndSelect
            | QItemSelectionModel.SelectionFlag.Rows,
        )
        self.ensure_current_folder_name_visible(index)
        # ``currentChanged`` is synchronous, except when Qt decides the index was
        # already current. Keep programmatic and Quick Access selection on the
        # same central emission path in that case too.
        self._activate_folder(path)
        return True

    def refresh_current_folder_visibility(self) -> bool:
        """Resynchronize and reveal the active folder without changing it."""
        if self._current_folder is None:
            return False
        # Watchers are intentionally disabled. Changing the model root and then
        # restoring it requests a fresh gather on explicit Refresh without
        # introducing background directory polling while idle.
        original_root = self.file_system_model.rootPath()
        selected_text = str(self._current_folder)
        if original_root and _path_key(original_root) == _path_key(selected_text):
            # QFileSystemModel treats setRootPath(the_current_root) as a no-op.
            # Force a distinct neutral root first so an explicit Refresh also
            # reloads a model already rooted at the selected directory.
            self.file_system_model.setRootPath("")
            self.file_system_model.setRootPath(selected_text)
        else:
            self.file_system_model.setRootPath(selected_text)
            self.file_system_model.setRootPath(original_root)
        return self.set_current_folder(self._current_folder)

    def ensure_current_folder_name_visible(self, index: QModelIndex) -> None:
        """Queue a minimal horizontal adjustment that reveals one folder name."""
        if self._shutting_down or not index.isValid() or not self.file_system_model.isDir(index):
            return
        path_text = self.file_system_model.filePath(index)
        if not path_text:
            return
        self._folder_visibility_generation += 1
        generation = self._folder_visibility_generation
        self._pending_visibility_path = path_text
        QTimer.singleShot(
            0,
            self,
            lambda: self._prepare_current_folder_visibility(
                path_text,
                generation,
                attempt=0,
            ),
        )

    def pin_folder(self, folder: str | Path) -> bool:
        """Pin a folder already selected through the filesystem model."""
        try:
            path = _normalized_folder_path(folder)
        except OSError, TypeError, ValueError:
            return False
        added = self.quick_access_model.pin_path(path)
        if added and self._current_folder is not None:
            self._synchronize_quick_access_selection(self._current_folder)
        return added

    def remove_quick_access(self, index: QModelIndex) -> bool:
        """Remove the custom Quick Access row represented by ``index``."""
        removed = self.quick_access_model.remove_index(index)
        if removed and self._current_folder is not None:
            self._synchronize_quick_access_selection(self._current_folder)
        return removed

    def open_quick_access(self, index: QModelIndex) -> bool:
        """Validate a Quick Access row off-thread, then select it normally."""
        entry = self.quick_access_model.entry_for_index(index)
        if entry is None:
            return False
        return self.request_current_folder(entry.path)

    def request_current_folder(self, folder: str | Path) -> bool:
        """Queue the newest folder validation without blocking the GUI thread."""
        if self._shutting_down:
            return False
        try:
            path = _normalized_folder_path(folder)
        except OSError, TypeError, ValueError:
            return False
        path_text = str(path)
        if self._path_probe_path == path_text:
            active = self._path_probe_threads.get(self._path_probe_generation)
            if active is not None and active.is_alive():
                return True
            pending = self._pending_path_probe
            if pending is not None and pending[0] == self._path_probe_generation:
                return True

        self._pending_validated_path = None
        self._path_probe_generation += 1
        generation = self._path_probe_generation
        self._path_probe_path = path_text
        self._pending_path_probe = (generation, path_text)
        record_idle_event(
            "filesystem_path_probe_requested",
            path_kind=_path_kind(path_text),
        )
        self._start_pending_path_probe()
        return True

    def _start_pending_path_probe(self) -> None:
        """Start the newest queued validation when a bounded slot is available."""
        if (
            self._shutting_down
            or self._pending_path_probe is None
            or len(self._path_probe_threads) >= _MAX_CONCURRENT_PATH_PROBES
        ):
            return
        generation, path_text = self._pending_path_probe
        self._pending_path_probe = None
        emitter = self._path_probe_signals
        record_idle_event("thread_created", thread_role="path_probe")
        self.path_validation_started.emit(path_text)

        def probe_path() -> None:
            available = False
            try:
                available = Path(path_text).is_dir()
            except OSError, RuntimeError, ValueError:
                available = False
            try:
                emitter.completed.emit(generation, path_text, available, path_text)
            except RuntimeError:
                # The widget can be torn down while an OS filesystem call is
                # still blocked. The daemon probe must then end silently.
                return

        thread = Thread(
            target=probe_path,
            name=f"jv-path-probe-{generation}",
            daemon=True,
        )
        self._path_probe_threads[generation] = thread
        thread.start()

    def shutdown(self) -> None:
        """Invalidate deferred UI work without waiting for uncancellable OS calls."""
        self._shutting_down = True
        self._folder_visibility_generation += 1
        self._pending_visibility_path = None
        self._invalidate_path_requests()

    def _invalidate_path_requests(self) -> None:
        """Ignore prior probes and model loads without waiting for filesystem I/O."""
        self._path_probe_generation += 1
        self._path_probe_path = None
        self._pending_path_probe = None
        self._pending_validated_path = None

    def show_quick_access_in_tree(self, index: QModelIndex) -> bool:
        """Reveal and select a Quick Access folder in the filesystem tree."""
        opened = self.open_quick_access(index)
        if opened:
            self.tree_view.setFocus(Qt.FocusReason.ShortcutFocusReason)
        return opened

    def _tree_selection_changed(self, _selected: object, _deselected: object) -> None:
        selection_model = self.tree_view.selectionModel()
        selected_rows = selection_model.selectedRows(0)
        if self._shutting_down or not selected_rows:
            return
        current = selection_model.currentIndex()
        index = (
            current
            if current.isValid() and selection_model.isSelected(current)
            else selected_rows[0]
        )
        if not self.file_system_model.isDir(index):
            return
        self.ensure_current_folder_name_visible(index)
        try:
            folder = _normalized_folder_path(self.file_system_model.filePath(index))
        except OSError, TypeError, ValueError:
            return
        self._activate_folder(folder)

    def _expand_ancestors(self, index: QModelIndex) -> None:
        ancestors: list[QModelIndex] = []
        ancestor = index.parent()
        while ancestor.isValid():
            ancestors.append(ancestor)
            ancestor = ancestor.parent()
        for ancestor in reversed(ancestors):
            self.tree_view.expand(ancestor)

    @trace_idle_callback("folder_visibility_prepare")
    def _prepare_current_folder_visibility(
        self,
        path_text: str,
        generation: int,
        *,
        attempt: int,
    ) -> None:
        index = self._current_visibility_index(path_text, generation)
        if not index.isValid():
            return

        self._expand_ancestors(index)
        horizontal_bar = self.tree_view.horizontalScrollBar()
        self._reveal_vertically_preserving_horizontal_position(index)

        visual_rect = self.tree_view.visualRect(index)
        # QTreeView can report a negative rectangle width when indentation is
        # already wider than a viewport-stretched column. Its left edge and
        # height are still usable to grow that column to the selected item.
        if visual_rect.height() <= 0:
            self._retry_current_folder_visibility(path_text, generation, attempt)
            return

        content_left = visual_rect.left() + horizontal_bar.value()
        item_width = self._selected_folder_item_width(index, path_text)
        required_column_width = content_left + item_width + _FOLDER_NAME_TRAILING_MARGIN
        self._grow_folder_column(required_column_width)

        QTimer.singleShot(
            0,
            self,
            lambda: self._position_current_folder_name(
                path_text,
                generation,
                attempt=attempt,
            ),
        )

    @trace_idle_callback("folder_visibility_position")
    def _position_current_folder_name(
        self,
        path_text: str,
        generation: int,
        *,
        attempt: int,
    ) -> None:
        index = self._current_visibility_index(path_text, generation)
        if not index.isValid():
            return

        horizontal_bar = self.tree_view.horizontalScrollBar()
        self._reveal_vertically_preserving_horizontal_position(index)

        visual_rect = self.tree_view.visualRect(index)
        viewport_width = self.tree_view.viewport().width()
        if visual_rect.height() <= 0 or viewport_width <= 0:
            self._retry_current_folder_visibility(path_text, generation, attempt)
            return
        if horizontal_bar.maximum() <= 0 and self.tree_view.columnWidth(0) > viewport_width:
            self._retry_current_folder_visibility(path_text, generation, attempt)
            return

        if horizontal_bar.maximum() > 0:
            item_width = (
                self._selected_folder_item_width(index, path_text) + _FOLDER_NAME_TRAILING_MARGIN
            )
            content_left = visual_rect.left() + horizontal_bar.value()
            content_right = content_left + item_width
            visible_left = horizontal_bar.value()
            visible_right = visible_left + viewport_width

            target = visible_left
            if item_width >= viewport_width:
                target = content_right - viewport_width
            elif content_right > visible_right:
                target += content_right - visible_right
            elif content_left < visible_left:
                target = content_left

            target = min(horizontal_bar.maximum(), max(horizontal_bar.minimum(), target))
            if target != horizontal_bar.value():
                self._positioning_folder_visibility = True
                try:
                    horizontal_bar.setValue(target)
                finally:
                    self._positioning_folder_visibility = False

        positioned_rect = self.tree_view.visualRect(index)
        viewport_rect = self.tree_view.viewport().rect()
        vertically_visible = (
            positioned_rect.height() > 0
            and positioned_rect.bottom() >= viewport_rect.top()
            and positioned_rect.top() <= viewport_rect.bottom()
        )
        if self._ancestor_directories_are_loading(index):
            self._retry_current_folder_visibility(path_text, generation, attempt)
            return
        if not vertically_visible:
            self._retry_current_folder_visibility(path_text, generation, attempt)
            return
        QTimer.singleShot(
            _VISIBILITY_SETTLE_DELAY_MS,
            self,
            lambda: self._confirm_current_folder_visibility(
                path_text,
                generation,
                attempt=attempt,
            ),
        )

    @trace_idle_callback("folder_visibility_confirm")
    def _confirm_current_folder_visibility(
        self,
        path_text: str,
        generation: int,
        *,
        attempt: int,
    ) -> None:
        """Confirm geometry after late scrollbars have changed the viewport."""
        index = self._current_visibility_index(path_text, generation)
        if not index.isValid():
            return
        if self._ancestor_directories_are_loading(index):
            self._retry_current_folder_visibility(path_text, generation, attempt)
            return

        visual_rect = self.tree_view.visualRect(index)
        viewport_rect = self.tree_view.viewport().rect()
        item_right = (
            visual_rect.left()
            + self._selected_folder_item_width(index, path_text)
            + _FOLDER_NAME_TRAILING_MARGIN
        )
        fully_visible = (
            visual_rect.height() > 0
            and visual_rect.top() >= viewport_rect.top()
            and visual_rect.bottom() <= viewport_rect.bottom()
            and item_right <= viewport_rect.width()
        )
        if not fully_visible:
            self._retry_current_folder_visibility(path_text, generation, attempt)
            return
        if (
            generation == self._folder_visibility_generation
            and self._pending_visibility_path == path_text
        ):
            self._pending_visibility_path = None

    def _selected_folder_item_width(
        self,
        index: QModelIndex,
        path_text: str,
    ) -> int:
        """Return one selected row's cached delegate width without scanning the tree."""
        display_text = str(
            self.file_system_model.data(index, int(Qt.ItemDataRole.DisplayRole)) or ""
        )
        icon_size = self.tree_view.iconSize()
        cache_key = (
            os.path.normcase(os.path.normpath(path_text)),
            display_text,
            self.tree_view.font().key(),
            icon_size.width(),
            icon_size.height(),
            self.tree_view.devicePixelRatioF(),
        )
        cached_width = self._selected_folder_item_widths.get(cache_key)
        if cached_width is not None:
            return cached_width

        measured_width = self.tree_view.sizeHintForIndex(index).width()
        if measured_width > 0:
            self._selected_folder_item_widths[cache_key] = measured_width
            return measured_width
        return 1

    def _grow_folder_column(self, required_width: int) -> None:
        """Increment the effective folder column width; never recompute or reduce it."""
        self._folder_column_width_floor = max(
            self._folder_column_width_floor,
            required_width,
        )
        if self._folder_column_width_floor > self.tree_view.columnWidth(0):
            self.tree_view.setColumnWidth(0, self._folder_column_width_floor)

    def _reveal_vertically_preserving_horizontal_position(self, index: QModelIndex) -> None:
        """Let Qt reveal a row vertically without treating its scroll as user input."""
        horizontal_bar = self.tree_view.horizontalScrollBar()
        horizontal_position = horizontal_bar.value()
        self._positioning_folder_visibility = True
        try:
            self.tree_view.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)
            horizontal_bar.setValue(horizontal_position)
        finally:
            self._positioning_folder_visibility = False

    def _horizontal_scroll_action_triggered(
        self,
        _action: QAbstractSlider.SliderAction,
    ) -> None:
        """Cancel a deferred reveal as soon as the user scrolls horizontally."""
        if self._positioning_folder_visibility or self._pending_visibility_path is None:
            return
        self._folder_visibility_generation += 1
        self._pending_visibility_path = None

    def _retry_current_folder_visibility(
        self,
        path_text: str,
        generation: int,
        attempt: int,
    ) -> None:
        if attempt >= _VISIBILITY_LAYOUT_RETRIES:
            if (
                generation == self._folder_visibility_generation
                and self._pending_visibility_path == path_text
                and not self._ancestor_directories_are_loading(
                    self.file_system_model.index(path_text)
                )
            ):
                self._pending_visibility_path = None
            return
        QTimer.singleShot(
            _VISIBILITY_SETTLE_DELAY_MS,
            self,
            lambda: self._prepare_current_folder_visibility(
                path_text,
                generation,
                attempt=attempt + 1,
            ),
        )

    def _current_visibility_index(self, path_text: str, generation: int) -> QModelIndex:
        if (
            generation != self._folder_visibility_generation
            or self._pending_visibility_path != path_text
        ):
            return QModelIndex()
        index = self.file_system_model.index(path_text)
        current = self.tree_view.currentIndex()
        if (
            not index.isValid()
            or not current.isValid()
            or self.file_system_model.filePath(current) != path_text
        ):
            return QModelIndex()
        return index

    @trace_idle_callback("folder_directory_loaded")
    def _directory_loaded_for_visibility(self, directory: str) -> None:
        if self._shutting_down:
            return
        pending_validated = self._pending_validated_path
        if pending_validated is not None and _path_key(directory) == _path_key(pending_validated):
            if self.set_current_folder(pending_validated):
                self._pending_validated_path = None

        path_text = self._pending_visibility_path
        if path_text is None:
            return
        index = self.file_system_model.index(path_text)
        if not index.isValid() or not self._is_ancestor_directory(directory, index):
            return
        generation = self._folder_visibility_generation
        QTimer.singleShot(
            0,
            self,
            lambda: self._prepare_current_folder_visibility(
                path_text,
                generation,
                attempt=0,
            ),
        )

    def _is_ancestor_directory(self, directory: str, index: QModelIndex) -> bool:
        directory_key = _path_key(directory)
        ancestor = index.parent()
        while ancestor.isValid():
            if _path_key(self.file_system_model.filePath(ancestor)) == directory_key:
                return True
            ancestor = ancestor.parent()
        return False

    def _ancestor_directories_are_loading(self, index: QModelIndex) -> bool:
        if not index.isValid():
            return False
        ancestor = index.parent()
        while ancestor.isValid():
            if self.file_system_model.canFetchMore(ancestor):
                return True
            ancestor = ancestor.parent()
        return False

    def _activate_folder(self, folder: Path) -> None:
        """Update both views and emit the one authoritative folder signal."""
        path = _normalized_folder_path(folder)
        # A direct tree choice supersedes even a still-blocked saved-folder probe.
        self._invalidate_path_requests()
        self._synchronize_quick_access_selection(path)
        if path == self._current_folder:
            return
        self._current_folder = path
        self.selected_folder.emit(str(path))

    def _synchronize_quick_access_selection(self, folder: Path) -> None:
        selection_model = self.quick_access_view.selectionModel()
        index = self.quick_access_model.index_for_path(folder)
        if index.isValid():
            selection_model.setCurrentIndex(
                index,
                QItemSelectionModel.SelectionFlag.ClearAndSelect,
            )
        else:
            selection_model.clearSelection()
            self.quick_access_view.setCurrentIndex(QModelIndex())

    def _show_tree_context_menu(self, position: QPoint) -> None:
        index = self.tree_view.indexAt(position)
        if not index.isValid() or not self.file_system_model.isDir(index):
            return
        path = _normalized_folder_path(self.file_system_model.filePath(index))
        menu = QMenu(self.tree_view)
        pin_action = menu.addAction(tr("Pin to Quick Access"))
        pin_action.setEnabled(not self.quick_access_model.contains_path(path))
        selected = menu.exec(self.tree_view.viewport().mapToGlobal(position))
        if selected is pin_action:
            self.pin_folder(path)

    def _show_quick_access_context_menu(self, position: QPoint) -> None:
        index = self.quick_access_view.indexAt(position)
        entry = self.quick_access_model.entry_for_index(index)
        if entry is None:
            return
        menu = QMenu(self.quick_access_view)
        open_action = menu.addAction(tr("Open"))
        show_action = menu.addAction(tr("Show in Folder Tree"))
        menu.addSeparator()
        remove_action = menu.addAction(tr("Remove"))
        open_action.setEnabled(True)
        show_action.setEnabled(True)
        remove_action.setEnabled(entry.is_removable)
        selected = menu.exec(self.quick_access_view.viewport().mapToGlobal(position))
        if selected is open_action:
            self.open_quick_access(index)
        elif selected is show_action:
            self.show_quick_access_in_tree(index)
        elif selected is remove_action:
            self.remove_quick_access(index)

    def _path_probe_completed(
        self,
        generation: int,
        path_text: str,
        available: bool,
        resolved_path: str,
    ) -> None:
        """Apply only the newest explicit validation result."""
        self._path_probe_threads.pop(generation, None)
        record_idle_event("thread_completed", thread_role="path_probe")
        self._start_pending_path_probe()
        if generation != self._path_probe_generation or path_text != self._path_probe_path:
            return
        self._path_probe_path = None
        self.quick_access_model.set_path_availability(path_text, available)
        record_idle_event(
            "filesystem_path_probe_result",
            path_kind=_path_kind(path_text),
            available=available,
        )
        self.path_validation_finished.emit(path_text, available)
        if not available or generation != self._path_probe_generation:
            return
        if self.set_current_folder(resolved_path):
            return
        self._pending_validated_path = resolved_path
        self.file_system_model.setRootPath(resolved_path)

    @staticmethod
    def _record_file_model_event(signal_name: str) -> None:
        record_idle_event(
            "filesystem_model_event",
            signal=signal_name,
        )


def _normalized_folder_path(folder: str | Path) -> Path:
    value = os.path.expanduser(os.fspath(folder))
    if not value:
        raise ValueError("Folder path cannot be empty")
    return Path(os.path.normpath(os.path.abspath(value)))


def _path_key(folder: str | Path) -> str:
    normalized = os.path.normcase(str(_normalized_folder_path(folder)))
    return normalized.casefold() if os.name == "nt" else normalized


def _path_kind(path_text: str) -> str:
    normalized = path_text.replace("/", "\\")
    if normalized.startswith("\\\\"):
        return "unc"
    if len(normalized) >= 2 and normalized[1] == ":":
        return "drive"
    return "other"
