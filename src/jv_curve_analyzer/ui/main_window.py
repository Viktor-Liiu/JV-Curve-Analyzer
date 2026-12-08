"""Three-panel main window and responsive scan coordination."""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import Event, Thread
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QEvent,
    QObject,
    QPoint,
    QSettings,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QKeySequence, QResizeEvent, QShowEvent
from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QMessageBox, QSplitter

from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.core.overlay import build_overlay_plan
from jv_curve_analyzer.i18n import (
    LANGUAGE_KEY,
    LANGUAGES,
    current_language,
    preferred_language,
    tr,
    translate_for,
)
from jv_curve_analyzer.plotting.plot_limits import PlotLimits
from jv_curve_analyzer.plotting.plot_options import PlotOptions
from jv_curve_analyzer.services.analysis_service import (
    AnalysisService,
    summarize_records,
)
from jv_curve_analyzer.services.csv_export_service import (
    DEFAULT_CSV_FILENAME,
    CsvExportCancelled,
    CsvExportExistsError,
    CsvTargetSnapshot,
    export_analysis_records_csv,
)
from jv_curve_analyzer.services.performance_monitor import (
    QtEventLoopStallWatchdog,
    configure_idle_diagnostics,
    idle_diagnostics_enabled,
    mark_user_input,
    measure_performance,
    performance_debug_enabled,
    record_idle_event,
    trace_idle_callback,
)
from jv_curve_analyzer.services.plot_export import (
    EncodedPng,
    PlotExportCancelled,
    PlotExportExistsError,
    PlotExportFormat,
    PlotExportRequest,
    PlotTargetSnapshot,
    PreparedPlotExport,
    capture_png_raster,
    copy_plot_to_clipboard,
    encode_png,
    publish_plot_bytes,
    render_plot_bytes,
)
from jv_curve_analyzer.services.qc_diagnostics import (
    WarningReasonAggregation,
    aggregate_warning_reasons,
)
from jv_curve_analyzer.services.settings_service import (
    CURRENT_UI_LAYOUT_VERSION,
    MAIN_WINDOW_GEOMETRY_KEY,
    SettingsService,
)
from jv_curve_analyzer.ui.branding import application_icon
from jv_curve_analyzer.ui.detail_panel import DetailPanel
from jv_curve_analyzer.ui.dialogs.about_dialog import AboutDialog
from jv_curve_analyzer.ui.dialogs.csv_export_dialog import choose_csv_export_target
from jv_curve_analyzer.ui.dialogs.overlay_limit_dialog import confirm_top_100_preview
from jv_curve_analyzer.ui.dialogs.overwrite_dialog import confirm_file_overwrite
from jv_curve_analyzer.ui.dialogs.plot_export_dialog import choose_plot_export_target
from jv_curve_analyzer.ui.folder_explorer import FolderExplorer
from jv_curve_analyzer.ui.results_panel import ResultsPanel
from jv_curve_analyzer.ui.toolbar import AnalyzerToolbar
from jv_curve_analyzer.ui.updates import UpdateController
from jv_curve_analyzer.ui.window_geometry import restore_window_geometry_safely
from jv_curve_analyzer.workers.scan_worker import (
    ScanWorker,
    create_folder_scan_worker,
)

if TYPE_CHECKING:
    from jv_curve_analyzer.ui.box_window import BoxWindow

logger = logging.getLogger(__name__)

SCAN_DEBOUNCE_MS = 250
SELECTION_PREVIEW_DEBOUNCE_MS = 150
PIXEL_AREA_DEBOUNCE_MS = 300
SETTINGS_SAVE_DEBOUNCE_MS = 550
MAX_CONCURRENT_SCAN_THREADS = 2


@dataclass(frozen=True, slots=True)
class _CsvExportJob:
    """Immutable inputs captured before a CSV export leaves the GUI thread."""

    request_id: int
    records: tuple[AnalysisRecord, ...]
    target: Path
    expected_target: CsvTargetSnapshot | None = None
    cancel_event: Event = field(default_factory=Event, compare=False, repr=False)


class _CsvExportSignals(QObject):
    """Return CSV worker outcomes to the owning window's GUI thread."""

    completed = Signal(int, object)
    overwrite_required = Signal(int, object)
    failed = Signal(int, str)


@dataclass(frozen=True, slots=True)
class _PlotExportJob:
    """One bounded copy or save, including the PNG encoding stage."""

    request_id: int
    prepared: PreparedPlotExport | None
    payload: bytes = b""
    copy_request: PlotExportRequest | None = None
    expected_target: PlotTargetSnapshot | None = None
    cancel_event: Event = field(default_factory=Event, compare=False, repr=False)


class _PlotExportSignals(QObject):
    """Return plot-publish worker outcomes to the owning GUI thread."""

    encoded = Signal(int, object)
    completed = Signal(int, object)
    overwrite_required = Signal(int, object)
    failed = Signal(int, str)


class MainWindow(QMainWindow):
    """Top-level analyzer window with generation-safe background scanning."""

    def __init__(
        self,
        *,
        settings: QSettings | None = None,
        analysis_service: AnalysisService | None = None,
        diagnostics: bool | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("main_window")
        self.setWindowTitle("J-V Curve Analyzer")
        self.setWindowIcon(application_icon())

        self.settings_service = SettingsService(settings)
        self.analysis_service = analysis_service or AnalysisService()
        self.box_window: BoxWindow | None = None
        self._selected_folder: Path | None = None
        self._scan_generation = 0
        self._pending_request_id = 0
        self._last_started_scan_request_id = 0
        self._scan_workers: dict[int, ScanWorker] = {}
        self._scan_threads: dict[int, Thread] = {}
        self._selection_by_request: dict[int, tuple[Path, ...]] = {}
        self._dataset_is_fresh = False
        self._closing_after_workers = False
        self._preview_request_id = 0
        self._pending_preview_request_id = 0
        self._pending_selection_paths: tuple[Path, ...] | None = None
        self._last_preview_selection_paths: tuple[Path, ...] | None = None
        self._startup_restore_queued = False
        self._startup_restore_completed = False
        self._restoring_settings = True
        self._pending_plot_options: PlotOptions | None = None
        self._csv_export_generation = 0
        self._active_csv_export: _CsvExportJob | None = None
        self._csv_export_thread: Thread | None = None
        self._csv_export_signals = _CsvExportSignals(self)
        self._csv_export_signals.completed.connect(self._csv_export_completed)
        self._csv_export_signals.overwrite_required.connect(self._csv_export_overwrite_required)
        self._csv_export_signals.failed.connect(self._csv_export_failed)
        self._plot_export_generation = 0
        self._active_plot_export: _PlotExportJob | None = None
        self._plot_export_thread: Thread | None = None
        self._plot_export_signals = _PlotExportSignals(self)
        self._plot_export_signals.encoded.connect(self._png_encoded)
        self._plot_export_signals.completed.connect(self._plot_export_completed)
        self._plot_export_signals.overwrite_required.connect(self._plot_export_overwrite_required)
        self._plot_export_signals.failed.connect(self._plot_export_failed)
        self.warning_diagnostics = aggregate_warning_reasons(())

        self.folder_explorer = FolderExplorer(
            self,
            settings_service=self.settings_service,
        )
        self.results_panel = ResultsPanel(self)
        self.detail_panel = DetailPanel(
            self,
            options=self.settings_service.plot_options(),
            plot_limits=self.settings_service.plot_limits(),
            last_manual_limits=self.settings_service.last_manual_plot_limits(),
        )
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.main_splitter.setObjectName("main_splitter")
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.addWidget(self.folder_explorer)
        self.main_splitter.addWidget(self.results_panel)
        self.main_splitter.addWidget(self.detail_panel)
        self.main_splitter.setStretchFactor(0, 20)
        self.main_splitter.setStretchFactor(1, 35)
        self.main_splitter.setStretchFactor(2, 45)
        self.main_splitter.setSizes([280, 490, 630])
        self.setCentralWidget(self.main_splitter)

        self.toolbar = AnalyzerToolbar(self)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.toolbar)
        self._build_menus()

        self.scan_debounce_timer = QTimer(self)
        self.scan_debounce_timer.setObjectName("scan_debounce_timer")
        self.scan_debounce_timer.setSingleShot(True)
        self.scan_debounce_timer.setInterval(SCAN_DEBOUNCE_MS)
        self.scan_debounce_timer.timeout.connect(self._start_pending_scan)

        self.selection_preview_timer = QTimer(self)
        self.selection_preview_timer.setObjectName("selection_preview_timer")
        self.selection_preview_timer.setSingleShot(True)
        self.selection_preview_timer.setInterval(SELECTION_PREVIEW_DEBOUNCE_MS)
        self.selection_preview_timer.timeout.connect(self._apply_pending_selection_preview)
        self.settings_save_timer = QTimer(self)
        self.settings_save_timer.setObjectName("settings_save_timer")
        self.settings_save_timer.setSingleShot(True)
        self.settings_save_timer.setInterval(SETTINGS_SAVE_DEBOUNCE_MS)
        self.settings_save_timer.timeout.connect(self._save_settings)
        diagnostics_enabled = (
            performance_debug_enabled() if diagnostics is None else bool(diagnostics)
        )
        self._diagnostics_enabled = diagnostics_enabled
        if diagnostics_enabled and not idle_diagnostics_enabled():
            configure_idle_diagnostics(True)
        self.ui_stall_watchdog = QtEventLoopStallWatchdog(
            self,
            enabled=False,
            dump_stacks=diagnostics_enabled,
        )
        application = QApplication.instance()
        if application is not None:
            application.aboutToQuit.connect(self._stop_diagnostics)
            if diagnostics_enabled:
                application.installEventFilter(self)

        self._connect_signals()
        self._restore_settings()
        self._restoring_settings = False
        self.statusBar().showMessage(tr("Select a folder containing J-V CSV files"))

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        """Begin remembered-folder restoration only after the window is visible."""
        super().showEvent(event)
        if self._diagnostics_enabled and not self.ui_stall_watchdog.is_active:
            self.ui_stall_watchdog.start()
        if not self._startup_restore_completed and not self._startup_restore_queued:
            self._startup_restore_queued = True
            QTimer.singleShot(0, self, self._restore_remembered_folder_after_show)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        """Coalesce final geometry persistence during native window resizing."""
        super().resizeEvent(event)
        self._schedule_settings_save()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if self._diagnostics_enabled and event.type() in {
            QEvent.Type.KeyPress,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.TabletPress,
            QEvent.Type.TouchBegin,
            QEvent.Type.Wheel,
        }:
            mark_user_input()
        return super().eventFilter(watched, event)

    @trace_idle_callback("remembered_folder_restore")
    def _restore_remembered_folder_after_show(self) -> None:
        self._startup_restore_queued = False
        if self._startup_restore_completed or not self.isVisible():
            return
        self._startup_restore_completed = True
        remembered_folder = self.settings_service.last_folder()
        if remembered_folder is not None:
            self.folder_explorer.request_current_folder(remembered_folder)

    @property
    def selected_folder(self) -> Path | None:
        return self._selected_folder

    @property
    def records(self) -> tuple[AnalysisRecord, ...]:
        return self.results_panel.source_model.records

    @property
    def scan_generation(self) -> int:
        return self._scan_generation

    @property
    def preview_request_id(self) -> int:
        """Return the newest selection-preview generation."""
        return self._preview_request_id

    def select_folder(self, folder: str | Path) -> bool:
        """Select a directory already known to the explorer's model."""
        try:
            path = Path(os.path.normpath(os.path.abspath(os.path.expanduser(os.fspath(folder)))))
        except OSError, TypeError, ValueError:
            return False
        if self.folder_explorer.set_current_folder(path):
            if self._selected_folder != path:
                self._folder_selected(str(path))
            return True
        return False

    def refresh(self) -> None:
        """Request an immediate generation-safe refresh of the active folder."""
        if self._selected_folder is not None:
            self.folder_explorer.refresh_current_folder_visibility()
            self._schedule_scan(delay_ms=0)

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu(tr("&File"))
        self.toolbar.export_csv_action.setShortcut(QKeySequence.StandardKey.SaveAs)
        file_menu.addAction(self.toolbar.export_csv_action)
        file_menu.addAction(self.toolbar.export_plot_action)
        file_menu.addSeparator()
        exit_action = QAction(tr("E&xit"), self)
        exit_action.setShortcut(QKeySequence.StandardKey.Quit)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        view_menu = self.menuBar().addMenu(tr("&View"))
        self.toolbar.refresh_action.setShortcut(QKeySequence.StandardKey.Refresh)
        view_menu.addAction(self.toolbar.refresh_action)
        view_menu.addAction(self.toolbar.include_subfolders_action)

        selection_menu = self.menuBar().addMenu(tr("&Selection"))
        self.select_all_action = QAction(tr("Select &All"), self)
        self.select_all_action.setShortcut(QKeySequence.StandardKey.SelectAll)
        self.select_all_action.triggered.connect(self.results_panel.select_all)
        self.clear_selection_action = QAction(tr("&Clear Selection"), self)
        self.clear_selection_action.setShortcut(QKeySequence(Qt.Key.Key_Escape))
        self.clear_selection_action.triggered.connect(self.results_panel.clear_selection)
        selection_menu.addAction(self.select_all_action)
        selection_menu.addAction(self.clear_selection_action)
        self.box_action = QAction(tr("Box Plot Analyzer"), self)
        self.box_action.setObjectName("box_plot_action")
        self.box_action.setShortcut(QKeySequence("Ctrl+B"))
        self.box_action.triggered.connect(self.open_box_analyzer)
        self.toolbar.addSeparator()
        self.toolbar.addAction(self.box_action)
        selection_menu.addSeparator()
        selection_menu.addAction(self.box_action)
        group_action = QAction(tr("New box plot group from selection…"), self)
        group_action.triggered.connect(self._group_selection)
        selection_menu.addAction(group_action)
        table = self.results_panel.table
        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        def table_menu(pos: QPoint) -> None:
            menu = QMenu(self)
            menu.addAction(self.box_action)
            if self._dataset_is_fresh and self.results_panel.selected_paths():
                menu.addAction(group_action)
            menu.exec(table.viewport().mapToGlobal(pos))
            menu.deleteLater()

        table.customContextMenuRequested.connect(table_menu)

        self.language_menu = self.menuBar().addMenu(tr("&Language"))
        language_group = QActionGroup(self.language_menu)
        for code, name in LANGUAGES.items():
            action = self.language_menu.addAction(name)
            language_group.addAction(action)
            action.setData(code)
            action.setCheckable(True)
            action.setChecked(code == preferred_language(self.settings_service.settings))
        language_group.triggered.connect(self._save_language)

        help_menu = self.menuBar().addMenu(tr("&Help"))
        self.updates = UpdateController(
            self,
            help_menu,
            self.settings_service.settings,
            lambda: self._active_csv_export is not None
            or self._active_plot_export is not None
            or self.box_window is not None,
        )
        self.about_action = QAction(tr("&About J-V Curve Analyzer"), self)
        self.about_action.triggered.connect(self._show_about)
        help_menu.addAction(self.about_action)

        self.toolbar.refresh_action.setEnabled(False)
        self._refresh_csv_export_enabled()
        self._set_plot_export_enabled(False)

    def _save_language(self, action: QAction) -> None:
        settings = self.settings_service.settings
        code = str(action.data())
        previous = preferred_language(settings)
        if previous == code:
            return
        settings.setValue(LANGUAGE_KEY, code)
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            settings.setValue(LANGUAGE_KEY, previous)
            for item in self.language_menu.actions():
                item.setChecked(item.data() == previous)
            QMessageBox.warning(
                self,
                tr("&Language").replace("&", ""),
                tr("Could not save the language setting. Check write permissions."),
            )
            return
        if code == current_language():
            self.statusBar().clearMessage()
            return
        QMessageBox.information(
            self,
            LANGUAGES[code],
            translate_for(code, "Restart the application to apply the language change."),
        )

    def open_box_analyzer(self) -> None:
        from jv_curve_analyzer.ui.box_window import BoxWindow

        if self.box_window is None:
            self.box_window = BoxWindow(
                self.settings_service.settings, self.toolbar.pixel_area_spin.value(), self
            )
            self.box_window.closed.connect(self._box_closed)
            if self._dataset_is_fresh:
                self.box_window.add_records(
                    self.records, self.results_panel.selected_paths(), initial=True
                )
        if self.box_window.isMinimized():
            self.box_window.showNormal()
        else:
            self.box_window.show()
        self.box_window.raise_()
        self.box_window.activateWindow()

    def _group_selection(self) -> None:
        selected = self.results_panel.selected_records()
        if not self._dataset_is_fresh or not selected:
            self.statusBar().showMessage(tr("Select analyzed curves first."), 4000)
            return
        existing = self.box_window is not None
        self.open_box_analyzer()
        window = self.box_window
        if window is None or window.task is not None:
            return
        if existing:
            window.add_records(selected, self.results_panel.selected_paths())
        window.panel.new_group()

    def _box_closed(self) -> None:
        self.box_window = None

    def _connect_signals(self) -> None:
        self.folder_explorer.selected_folder.connect(self._folder_selected)
        self.folder_explorer.path_validation_started.connect(self._path_validation_started)
        self.folder_explorer.path_validation_finished.connect(self._path_validation_finished)
        self.toolbar.refresh_requested.connect(self.refresh)
        self.toolbar.include_subfolders_changed.connect(self._include_subfolders_changed)
        self.toolbar.pixel_area_changed.connect(self._pixel_area_changed)
        self.toolbar.export_csv_requested.connect(self._export_csv)
        self.toolbar.export_plot_requested.connect(self._export_plot)
        self.results_panel.selection_changed.connect(self._selection_changed)
        self.detail_panel.plot_options_changed.connect(self._plot_options_changed)
        self.detail_panel.plot_limits_changed.connect(self._plot_limits_changed)
        self.detail_panel.details_preference_changed.connect(self._details_preference_changed)
        self.detail_panel.copy_png_requested.connect(lambda: self._copy_plot(PlotExportFormat.PNG))
        self.detail_panel.save_png_requested.connect(lambda: self._save_plot(PlotExportFormat.PNG))
        self.detail_panel.copy_svg_requested.connect(lambda: self._copy_plot(PlotExportFormat.SVG))
        self.detail_panel.save_svg_requested.connect(lambda: self._save_plot(PlotExportFormat.SVG))
        self.main_splitter.splitterMoved.connect(
            lambda _position, _index: self._schedule_settings_save()
        )
        self.detail_panel.splitter.splitterMoved.connect(
            lambda _position, _index: self._schedule_settings_save()
        )
        self.results_panel.table.horizontalHeader().sectionResized.connect(
            lambda _section, _old_size, _new_size: self._schedule_settings_save()
        )

    def _restore_settings(self) -> None:
        with QSignalBlocker(self.toolbar.pixel_area_spin):
            self.toolbar.pixel_area_spin.setValue(self.settings_service.pixel_area_cm2())

        restore_window_geometry_safely(
            self,
            self.settings_service.settings,
            MAIN_WINDOW_GEOMETRY_KEY,
            fallback_size=QSize(1400, 850),
            minimum_size=QSize(1000, 520),
            width_fraction=0.96,
            height_fraction=0.94,
        )
        self.detail_panel.set_last_expanded_body_height(
            self.settings_service.details_last_expanded_height()
        )
        self.detail_panel.set_details_preference(
            self.settings_service.details_expanded_preference()
        )
        with measure_performance("splitter_restore"):
            horizontal_state = self.settings_service.horizontal_splitter_state()
            if horizontal_state is None or not self.main_splitter.restoreState(horizontal_state):
                self.main_splitter.setSizes([280, 490, 630])
            detail_state = self.settings_service.detail_splitter_state()
            if (
                self.settings_service.layout_version() != CURRENT_UI_LAYOUT_VERSION
                or detail_state is None
                or not self.detail_panel.restore_splitter_state_safely(detail_state)
            ):
                self.detail_panel.set_default_splitter_sizes()
        widths = self.settings_service.table_column_widths()
        if widths is not None:
            for column, width in enumerate(widths):
                self.results_panel.table.setColumnWidth(column, width)

        # This launch-only preference is deliberately never read from QSettings.
        self.toolbar.include_subfolders_action.setChecked(False)

    def _folder_selected(self, folder_text: str) -> None:
        if self._closing_after_workers:
            return
        try:
            folder = Path(os.path.normpath(os.path.abspath(folder_text)))
        except OSError, TypeError, ValueError:
            return
        self._selected_folder = folder
        self.settings_service.set_last_folder(folder)
        self._schedule_settings_save()
        self.toolbar.refresh_action.setEnabled(True)
        logger.info("Selected folder: %s", folder)
        self._schedule_scan(delay_ms=SCAN_DEBOUNCE_MS)

    def _path_validation_started(self, path_text: str) -> None:
        if self._closing_after_workers:
            return
        record_idle_event(
            "filesystem_path_validation_start",
            path_kind=_path_kind(path_text),
        )
        self.statusBar().showMessage(tr("Checking folder availability…"))

    def _path_validation_finished(self, path_text: str, available: bool) -> None:
        if self._closing_after_workers:
            return
        record_idle_event(
            "filesystem_path_validation_end",
            path_kind=_path_kind(path_text),
            available=available,
        )
        if not available:
            self.statusBar().showMessage(
                tr("Folder is unavailable; the saved Quick Access entry was retained")
            )

    def _schedule_scan(self, *, delay_ms: int) -> None:
        if self._selected_folder is None or self._closing_after_workers:
            return
        self._invalidate_pending_selection_preview(reset_last_selection=False)
        self._scan_generation += 1
        self._pending_request_id = self._scan_generation
        self._mark_dataset_stale()
        for request_id, worker in tuple(self._scan_workers.items()):
            if request_id != self._pending_request_id:
                worker.cancel()
        self.scan_debounce_timer.stop()
        self.scan_debounce_timer.start(max(0, delay_ms))
        self.statusBar().showMessage(
            tr("Preparing scan: {folder}").format(folder=self._selected_folder)
        )

    @trace_idle_callback("scan_debounce_timer")
    def _start_pending_scan(self) -> None:
        folder = self._selected_folder
        if folder is None or self._closing_after_workers:
            return
        request_id = self._pending_request_id
        if request_id <= self._last_started_scan_request_id:
            return
        if request_id in self._scan_workers:
            return
        if len(self._scan_threads) >= MAX_CONCURRENT_SCAN_THREADS:
            self.statusBar().showMessage(
                tr("Waiting for an older scan to stop before starting the newest request")
            )
            return
        selected_paths = self.results_panel.selected_paths()
        self._selection_by_request[request_id] = selected_paths
        worker = create_folder_scan_worker(
            request_id,
            folder,
            pixel_area_cm2=self.toolbar.pixel_area_spin.value(),
            include_subfolders=self.toolbar.include_subfolders_action.isChecked(),
            analysis_service=self.analysis_service,
        )
        worker.signals.progress.connect(self._scan_progress)
        worker.signals.finished.connect(self._scan_finished)
        worker.signals.failed.connect(self._scan_failed)
        worker.signals.completed.connect(self._scan_completed)
        self._scan_workers[request_id] = worker
        self._last_started_scan_request_id = request_id
        scan_thread = Thread(
            target=worker.run,
            name=f"jv-folder-scan-{request_id}",
            daemon=True,
        )
        self._scan_threads[request_id] = scan_thread
        record_idle_event("worker_start", request_id=request_id)
        record_idle_event("thread_created", thread_role="folder_scan")
        self.statusBar().showMessage(tr("Scanning: {folder}").format(folder=folder))
        logger.info("Scan %s started: %s", request_id, folder)
        scan_thread.start()

    def _scan_progress(self, request_id: int, current: int, total: int) -> None:
        if request_id != self._scan_generation:
            return
        self.statusBar().showMessage(
            tr("Scanning {current} of {total} files…").format(current=current, total=total)
        )

    def _scan_finished(self, request_id: int, records_object: object) -> None:
        if request_id != self._scan_generation:
            logger.info("Discarded stale scan result %s", request_id)
            return
        if not isinstance(records_object, Sequence):
            self._scan_failed(request_id, tr("Folder analysis returned invalid data"), "")
            return
        with measure_performance(
            "folder_scan_result_apply",
            request_id=request_id,
        ) as measurement:
            records = tuple(
                record for record in records_object if isinstance(record, AnalysisRecord)
            )
            measurement.add_fields(records=len(records))
            previous_selection = self._selection_by_request.get(request_id, ())
            self._invalidate_pending_selection_preview(reset_last_selection=True)
            self._dataset_is_fresh = True
            self.results_panel.set_records(records, restore_paths=previous_selection)
            summary = summarize_records(records)
            self._update_warning_diagnostics(records)
            self._refresh_csv_export_enabled()
            # The previous figure does not represent the replacement model. Selection
            # restoration emits one stabilized preview request which re-enables export.
            self._set_plot_export_enabled(False)
            self.statusBar().showMessage(
                tr(
                    "Processed: {processed} | Valid: {valid} | "
                    "Warnings: {warnings} | Invalid: {invalid}"
                ).format(
                    processed=summary.processed,
                    valid=summary.valid,
                    warnings=summary.warnings,
                    invalid=summary.invalid,
                )
            )
            logger.info(
                "Scan %s finished: processed=%s valid=%s warnings=%s invalid=%s",
                request_id,
                summary.processed,
                summary.valid,
                summary.warnings,
                summary.invalid,
            )
            record_idle_event(
                "worker_result",
                request_id=request_id,
                records=len(records),
                outcome="finished",
            )

    def _scan_failed(self, request_id: int, message: str, technical_details: str) -> None:
        if request_id != self._scan_generation:
            return
        logger.error("Scan %s failed: %s\n%s", request_id, message, technical_details)
        record_idle_event(
            "worker_result",
            request_id=request_id,
            outcome="failed",
        )
        self._dataset_is_fresh = False
        self._invalidate_pending_selection_preview(reset_last_selection=True)
        self.results_panel.set_records(())
        self._invalidate_pending_selection_preview(reset_last_selection=True)
        self.detail_panel.show_empty(tr("Folder analysis failed. Resolve the error and refresh."))
        self._refresh_csv_export_enabled()
        self._set_plot_export_enabled(False)
        self.statusBar().showMessage(message)
        QMessageBox.critical(self, tr("Folder Analysis Error"), message)

    def _scan_completed(self, request_id: int) -> None:
        self._scan_workers.pop(request_id, None)
        self._scan_threads.pop(request_id, None)
        self._selection_by_request.pop(request_id, None)
        record_idle_event("worker_end", request_id=request_id)
        record_idle_event("thread_completed", thread_role="folder_scan")
        if (
            not self._closing_after_workers
            and request_id != self._pending_request_id
            and self._pending_request_id == self._scan_generation
            and self._pending_request_id > self._last_started_scan_request_id
            and self._pending_request_id not in self._scan_workers
        ):
            QTimer.singleShot(0, self, self._start_pending_scan)

    def _include_subfolders_changed(self, _enabled: bool) -> None:
        self.refresh()

    def _pixel_area_changed(self, value: float) -> None:
        self.settings_service.set_pixel_area_cm2(value)
        self._schedule_settings_save()
        if self._selected_folder is not None:
            self._schedule_scan(delay_ms=PIXEL_AREA_DEBOUNCE_MS)

    def _plot_options_changed(self, options_object: object) -> None:
        """Persist presentation-only options without recalculating analysis records."""
        if not isinstance(options_object, PlotOptions):
            return
        self._pending_plot_options = options_object
        self._schedule_settings_save()

    def _plot_limits_changed(self, limits_object: object) -> None:
        """Persist display-only axis bounds without recalculating analysis."""
        if not isinstance(limits_object, PlotLimits):
            return
        self.settings_service.set_plot_limits(limits_object)
        self._schedule_settings_save()

    def _details_preference_changed(self, expanded_object: object) -> None:
        if not isinstance(expanded_object, bool):
            return
        self.settings_service.set_details_expanded_preference(expanded_object)
        self._schedule_settings_save()

    def _selection_changed(self) -> None:
        with measure_performance("selection_collection") as measurement:
            selected_paths = self.results_panel.selected_paths()
            measurement.add_fields(selected_curves=len(selected_paths))
        record_idle_event(
            "selection_update_requested",
            selected_curves=len(selected_paths),
        )
        if self._pending_request_id == self._scan_generation:
            self._selection_by_request[self._pending_request_id] = selected_paths
        if (
            self.selection_preview_timer.isActive()
            and selected_paths == self._pending_selection_paths
        ):
            return
        if (
            not self.selection_preview_timer.isActive()
            and selected_paths == self._last_preview_selection_paths
        ):
            return

        self._preview_request_id += 1
        self._pending_preview_request_id = self._preview_request_id
        self._pending_selection_paths = selected_paths
        self._set_plot_export_enabled(False)
        self.selection_preview_timer.start(SELECTION_PREVIEW_DEBOUNCE_MS)

    @trace_idle_callback("selection_preview_timer")
    def _apply_pending_selection_preview(self) -> None:
        """Apply the final debounced selection if its generation is still current."""
        self._apply_selection_preview(self._pending_preview_request_id)

    def _apply_selection_preview(self, request_id: int) -> bool:
        """Render one authoritative selection and reject obsolete queued requests."""
        with measure_performance(
            "selection_update",
            request_id=request_id,
        ) as measurement:
            applied = self._apply_selection_preview_impl(request_id)
            measurement.add_fields(
                applied=applied,
                selected_curves=len(self._last_preview_selection_paths or ()),
            )
            return applied

    def _apply_selection_preview_impl(self, request_id: int) -> bool:
        if request_id != self._preview_request_id:
            return False

        selected = self.results_panel.selected_records()
        selected_paths = tuple(record.absolute_path for record in selected)
        if selected_paths != self._pending_selection_paths:
            # The selection model changed after this request was captured. Normally
            # its signal has already scheduled a newer generation; this fallback
            # also keeps programmatic model changes generation-safe.
            self._selection_changed()
            return False
        if selected_paths == self._last_preview_selection_paths:
            self._clear_pending_selection_preview()
            return False

        if len(selected) > 1:
            plan = build_overlay_plan(selected)
            if plan.confirmation_required:
                accepted = confirm_top_100_preview(
                    self,
                    selected_count=len(plan.selected_records),
                    plottable_count=len(plan.plottable_records),
                )
                if not accepted:
                    self.statusBar().showMessage(
                        tr(
                            "Overlay preview unchanged; {count} plottable curves remain selected"
                        ).format(count=len(plan.plottable_records))
                    )
                    self._last_preview_selection_paths = selected_paths
                    self._clear_pending_selection_preview()
                    self._set_plot_export_enabled(
                        self._dataset_is_fresh and self.detail_panel.can_export
                    )
                    return True
                if request_id != self._preview_request_id:
                    return False
                plan = build_overlay_plan(selected, approve_large_preview=True)
            with measure_performance(
                "overlay_preview_render",
                curves=len(plan.preview_records),
                selected_curves=len(plan.selected_records),
            ):
                self.detail_panel.show_overlay_plan(plan)
        else:
            with measure_performance("single_preview_render", curves=len(selected)):
                self.detail_panel.show_records(selected)
        if request_id != self._preview_request_id:
            return False
        self._last_preview_selection_paths = selected_paths
        self._clear_pending_selection_preview()
        self._set_plot_export_enabled(self._dataset_is_fresh and self.detail_panel.can_export)
        return True

    def _flush_pending_selection_preview(self) -> bool:
        """Render the final queued selection before an explicit dependent action."""
        if not self.selection_preview_timer.isActive():
            return False
        self.selection_preview_timer.stop()
        return self._apply_selection_preview(self._pending_preview_request_id)

    def _clear_pending_selection_preview(self) -> None:
        self.selection_preview_timer.stop()
        self._pending_selection_paths = None
        self._pending_preview_request_id = self._preview_request_id

    def _invalidate_pending_selection_preview(self, *, reset_last_selection: bool) -> None:
        """Invalidate queued callbacks without allowing a stale figure update."""
        self.selection_preview_timer.stop()
        self._preview_request_id += 1
        self._pending_preview_request_id = self._preview_request_id
        self._pending_selection_paths = None
        if reset_last_selection:
            self._last_preview_selection_paths = None

    def _export_csv(self) -> None:
        if self._closing_after_workers:
            return
        if self._active_csv_export is not None:
            self.statusBar().showMessage(tr("A CSV export is already in progress"))
            return
        folder = self._selected_folder
        records = self.records
        if not self._dataset_is_fresh:
            self.statusBar().showMessage(
                tr("Wait for the current folder analysis before exporting CSV")
            )
            return
        if folder is None or not records:
            self.statusBar().showMessage(tr("Select and analyze a folder before exporting CSV"))
            return
        target = choose_csv_export_target(self, folder / DEFAULT_CSV_FILENAME)
        if target is None or self._closing_after_workers or self._active_csv_export is not None:
            return
        self._csv_export_generation += 1
        job = _CsvExportJob(
            request_id=self._csv_export_generation,
            records=tuple(records),
            target=Path(target),
        )
        self._active_csv_export = job
        self._refresh_csv_export_enabled()
        self.statusBar().showMessage(tr("Exporting CSV…"))
        self._start_csv_export_worker(job, overwrite=False)

    def _start_csv_export_worker(self, job: _CsvExportJob, *, overwrite: bool) -> None:
        """Run one atomic CSV attempt without blocking the GUI event loop."""
        if self._closing_after_workers or self._active_csv_export is not job:
            return
        emitter = self._csv_export_signals

        def export_csv() -> None:
            try:
                exported = export_analysis_records_csv(
                    job.records,
                    job.target,
                    overwrite=overwrite,
                    expected_target=job.expected_target,
                    cancel_requested=job.cancel_event.is_set,
                )
            except CsvExportCancelled:
                return
            except CsvExportExistsError as error:
                try:
                    if overwrite:
                        emitter.failed.emit(job.request_id, str(error))
                    else:
                        emitter.overwrite_required.emit(job.request_id, error.snapshot)
                except RuntimeError:
                    return
            except (OSError, RuntimeError, ValueError) as error:
                logger.exception("CSV export failed: %s", job.target)
                try:
                    emitter.failed.emit(job.request_id, str(error))
                except RuntimeError:
                    return
            except Exception as error:  # worker boundary: keep failures out of the GUI loop
                logger.exception("Unexpected CSV export failure: %s", job.target)
                try:
                    emitter.failed.emit(
                        job.request_id, tr("CSV export failed: {error}").format(error=error)
                    )
                except RuntimeError:
                    return
            else:
                try:
                    emitter.completed.emit(job.request_id, exported)
                except RuntimeError:
                    return

        thread = Thread(
            target=export_csv,
            name=f"jv-csv-export-{job.request_id}",
            daemon=True,
        )
        self._csv_export_thread = thread
        try:
            thread.start()
        except RuntimeError as error:
            self._csv_export_failed(job.request_id, str(error))

    def _csv_export_overwrite_required(
        self,
        request_id: int,
        snapshot_object: object,
    ) -> None:
        """Ask on the GUI thread only after the worker found an existing target."""
        job = self._current_csv_export_job(request_id)
        if job is None or not isinstance(snapshot_object, CsvTargetSnapshot):
            return
        self._csv_export_thread = None
        confirmed = confirm_file_overwrite(self, job.target)
        if self._current_csv_export_job(request_id) is not job:
            return
        if not confirmed:
            self._finish_csv_export_job(request_id)
            self.statusBar().showMessage(tr("CSV export cancelled; existing file was not changed"))
            return
        confirmed_job = replace(job, expected_target=snapshot_object)
        self._active_csv_export = confirmed_job
        self.statusBar().showMessage(tr("Replacing existing CSV export…"))
        self._start_csv_export_worker(confirmed_job, overwrite=True)

    def _csv_export_completed(self, request_id: int, exported_object: object) -> None:
        job = self._current_csv_export_job(request_id)
        if job is None:
            return
        exported = exported_object if isinstance(exported_object, Path) else job.target
        self._finish_csv_export_job(request_id)
        self.statusBar().showMessage(
            tr("Exported {count} records to {exported}").format(
                count=len(job.records), exported=exported
            )
        )
        logger.info("Exported %s analysis records to %s", len(job.records), exported)

    def _csv_export_failed(self, request_id: int, message: str) -> None:
        job = self._current_csv_export_job(request_id)
        if job is None:
            return
        self._finish_csv_export_job(request_id)
        QMessageBox.critical(self, tr("CSV Export Error"), message)

    def _current_csv_export_job(self, request_id: int) -> _CsvExportJob | None:
        job = self._active_csv_export
        if (
            self._closing_after_workers
            or job is None
            or request_id != self._csv_export_generation
            or request_id != job.request_id
        ):
            return None
        return job

    def _finish_csv_export_job(self, request_id: int) -> None:
        if self._current_csv_export_job(request_id) is None:
            return
        self._active_csv_export = None
        self._csv_export_thread = None
        self._refresh_csv_export_enabled()

    def _refresh_csv_export_enabled(self) -> None:
        """Enable CSV export only for a fresh dataset with no active export."""
        toolbar = getattr(self, "toolbar", None)
        if toolbar is None:
            return
        toolbar.export_csv_action.setEnabled(
            not self._closing_after_workers
            and self._active_csv_export is None
            and self._dataset_is_fresh
            and bool(self.records)
        )

    def _export_plot(self) -> None:
        """Retain the toolbar's format-selectable save action using clean rendering."""
        self._save_plot(None)

    def _copy_plot(self, image_format: PlotExportFormat) -> None:
        if self._active_plot_export is not None or self._closing_after_workers:
            return
        request = self._current_plot_export_request()
        if request is None:
            return
        if image_format is PlotExportFormat.PNG:
            self._start_png_export(request, None)
            return
        self._publish_clipboard(request, image_format)

    def _publish_clipboard(
        self,
        request: PlotExportRequest,
        image_format: PlotExportFormat,
        png: EncodedPng | None = None,
    ) -> None:
        try:
            copy_plot_to_clipboard(request, image_format, png=png)
        except (OSError, RuntimeError, ValueError, MemoryError) as error:
            logger.exception("Plot clipboard export failed: %s", image_format.value)
            QMessageBox.critical(self, tr("Plot Copy Error"), str(error))
            return
        format_name = image_format.value.upper()
        self.statusBar().showMessage(
            tr("Copied current plot as {format_name}").format(format_name=format_name)
        )
        logger.info("Copied current plot as %s", format_name)

    def _save_plot(self, image_format: PlotExportFormat | None) -> None:
        if self._closing_after_workers:
            return
        if self._active_plot_export is not None:
            self.statusBar().showMessage(tr("A plot export is already in progress"))
            return
        request = self._current_plot_export_request()
        if request is None:
            return
        default_format = image_format or PlotExportFormat.PNG
        export_folder = (
            self.settings_service.plot_export_directory() or self._selected_folder or Path.cwd()
        )
        suggested_name = self._suggested_plot_filename(request, default_format)
        if image_format is None:
            prepared = choose_plot_export_target(self, export_folder / suggested_name)
        else:
            format_name = image_format.value.upper()
            prepared = choose_plot_export_target(
                self,
                export_folder / suggested_name,
                default_format=image_format,
                title=tr("Save {format_name} Plot").format(format_name=format_name),
                fixed_format=True,
            )
        if prepared is None or self._closing_after_workers or self._active_plot_export is not None:
            return
        if prepared.image_format is PlotExportFormat.PNG:
            self._start_png_export(request, prepared)
            return
        try:
            # Matplotlib rendering stays on the GUI thread, where its global
            # state is already owned.  The immutable result lets every target
            # probe and write run safely outside the Qt event loop.
            payload = render_plot_bytes(request, prepared.image_format)
        except (OSError, RuntimeError, ValueError) as error:
            logger.exception("Plot rendering failed: %s", prepared.target)
            QMessageBox.critical(self, tr("Plot Export Error"), str(error))
            return

        self._plot_export_generation += 1
        job = _PlotExportJob(self._plot_export_generation, prepared, payload)
        self._active_plot_export = job
        self._set_plot_export_enabled(False)
        self.statusBar().showMessage(tr("Saving plot…"))
        self._start_plot_export_worker(job, overwrite=False)

    def _start_png_export(
        self, request: PlotExportRequest, prepared: PreparedPlotExport | None
    ) -> None:
        """Capture pixels on the GUI thread and compress one snapshot at a time."""
        try:
            raster = capture_png_raster(request)
        except (OSError, RuntimeError, ValueError, MemoryError) as error:
            logger.exception("PNG rendering failed")
            QMessageBox.critical(
                self, tr("Plot Export Error"), str(error) or tr("Cannot render PNG")
            )
            return
        self._plot_export_generation += 1
        job = _PlotExportJob(
            self._plot_export_generation,
            prepared,
            copy_request=request if prepared is None else None,
        )
        self._active_plot_export = job
        self._set_plot_export_enabled(False)
        self.statusBar().showMessage(tr("Copying PNG…") if prepared is None else tr("Saving PNG…"))
        emitter = self._plot_export_signals

        def compress() -> None:
            try:
                png = encode_png(raster)
            except Exception as error:
                logger.exception("PNG encoding failed")
                try:
                    emitter.failed.emit(
                        job.request_id, tr("PNG encoding failed: {error}").format(error=error)
                    )
                except RuntimeError:
                    return  # the owning window was destroyed during compression
            else:
                if not job.cancel_event.is_set():
                    try:
                        emitter.encoded.emit(job.request_id, png)
                    except RuntimeError:
                        return

        self._plot_export_thread = Thread(
            target=compress, name=f"jv-png-encode-{job.request_id}", daemon=True
        )
        try:
            self._plot_export_thread.start()
        except RuntimeError as error:
            self._plot_export_failed(job.request_id, str(error))

    def _png_encoded(self, request_id: int, png: EncodedPng) -> None:
        job = self._current_plot_export_job(request_id)
        if job is None:
            return
        if job.copy_request is not None:
            try:
                self._publish_clipboard(job.copy_request, PlotExportFormat.PNG, png)
            finally:
                self._finish_plot_export_job(request_id)
            return
        publish_job = replace(job, payload=png.payload)
        self._active_plot_export = publish_job
        self._start_plot_export_worker(publish_job, overwrite=False)

    def _start_plot_export_worker(self, job: _PlotExportJob, *, overwrite: bool) -> None:
        """Publish one rendered plot without blocking the GUI event loop."""
        prepared = job.prepared
        if self._closing_after_workers or self._active_plot_export is not job or prepared is None:
            return
        emitter = self._plot_export_signals

        def publish_plot() -> None:
            try:
                exported = publish_plot_bytes(
                    job.payload,
                    prepared,
                    overwrite=overwrite,
                    expected_target=job.expected_target,
                    cancel_requested=job.cancel_event.is_set,
                )
            except PlotExportExistsError as error:
                try:
                    if overwrite:
                        emitter.failed.emit(job.request_id, str(error))
                    else:
                        emitter.overwrite_required.emit(job.request_id, error.snapshot)
                except RuntimeError:
                    return
            except PlotExportCancelled:
                return
            except (OSError, RuntimeError, TypeError, ValueError) as error:
                logger.exception("Plot export failed: %s", prepared.target)
                try:
                    emitter.failed.emit(job.request_id, str(error))
                except RuntimeError:
                    return
            except Exception as error:  # worker boundary: never escape into Qt
                logger.exception("Unexpected plot export failure: %s", prepared.target)
                try:
                    emitter.failed.emit(
                        job.request_id, tr("Plot export failed: {error}").format(error=error)
                    )
                except RuntimeError:
                    return
            else:
                try:
                    emitter.completed.emit(job.request_id, exported)
                except RuntimeError:
                    return

        thread = Thread(
            target=publish_plot,
            name=f"jv-plot-export-{job.request_id}",
            daemon=True,
        )
        self._plot_export_thread = thread
        try:
            thread.start()
        except RuntimeError as error:
            self._plot_export_failed(job.request_id, str(error))

    def _plot_export_overwrite_required(
        self,
        request_id: int,
        snapshot_object: object,
    ) -> None:
        """Confirm a worker-detected existing plot target on the GUI thread."""
        job = self._current_plot_export_job(request_id)
        if (
            job is None
            or job.prepared is None
            or not isinstance(snapshot_object, PlotTargetSnapshot)
        ):
            return
        self._plot_export_thread = None
        confirmed = confirm_file_overwrite(self, job.prepared.target)
        if self._current_plot_export_job(request_id) is not job:
            return
        if not confirmed:
            self._finish_plot_export_job(request_id)
            self.statusBar().showMessage(tr("Plot export cancelled; existing file was not changed"))
            return
        confirmed_job = replace(job, expected_target=snapshot_object)
        self._active_plot_export = confirmed_job
        self.statusBar().showMessage(tr("Replacing existing plot export…"))
        self._start_plot_export_worker(confirmed_job, overwrite=True)

    def _plot_export_completed(self, request_id: int, exported_object: object) -> None:
        job = self._current_plot_export_job(request_id)
        if job is None or job.prepared is None:
            return
        exported = exported_object if isinstance(exported_object, Path) else job.prepared.target
        self._finish_plot_export_job(request_id)
        self.settings_service.set_plot_export_directory(exported.parent)
        self._schedule_settings_save()
        self.statusBar().showMessage(tr("Exported plot to {exported}").format(exported=exported))
        logger.info("Exported current plot to %s", exported)

    def _plot_export_failed(self, request_id: int, message: str) -> None:
        if self._current_plot_export_job(request_id) is None:
            return
        self._finish_plot_export_job(request_id)
        QMessageBox.critical(self, tr("Plot Export Error"), message)

    def _current_plot_export_job(self, request_id: int) -> _PlotExportJob | None:
        job = self._active_plot_export
        if (
            self._closing_after_workers
            or job is None
            or request_id != self._plot_export_generation
            or request_id != job.request_id
        ):
            return None
        return job

    def _finish_plot_export_job(self, request_id: int) -> None:
        if self._current_plot_export_job(request_id) is None:
            return
        self._active_plot_export = None
        self._plot_export_thread = None
        self._set_plot_export_enabled(self._dataset_is_fresh and self.detail_panel.can_export)

    def _current_plot_export_request(self) -> PlotExportRequest | None:
        self._flush_pending_selection_preview()
        if not self._dataset_is_fresh:
            self.statusBar().showMessage(
                tr("Wait for the current folder analysis before exporting a plot")
            )
            return None
        request = self.detail_panel.current_export_request
        if request is None:
            self.statusBar().showMessage(
                tr("Select a valid curve or overlay before exporting a plot")
            )
            return None
        return request

    @staticmethod
    def _suggested_plot_filename(
        request: PlotExportRequest,
        image_format: PlotExportFormat,
    ) -> str:
        if request.mode is None:
            stem = request.records[0].absolute_path.stem
            return f"{stem}_jv_plot{image_format.suffix}"
        return f"jv_curve_overlay{image_format.suffix}"

    def _show_about(self) -> None:
        AboutDialog(
            self,
            settings=self.settings_service.settings,
            current_pixel_area_cm2=self.toolbar.pixel_area_spin.value(),
        ).exec()

    def _stop_diagnostics(self) -> None:
        """Stop the optional observer on either window close or app shutdown."""
        self.ui_stall_watchdog.stop()
        application = QApplication.instance()
        if application is not None and self._diagnostics_enabled:
            application.removeEventFilter(self)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.box_window is not None and not self.box_window.close():
            event.ignore()
            return
        self._closing_after_workers = True
        self.updates.shutdown()
        if self._active_csv_export is not None:
            self._active_csv_export.cancel_event.set()
        self._csv_export_generation += 1
        self._active_csv_export = None
        self._csv_export_thread = None
        self._plot_export_generation += 1
        if self._active_plot_export is not None:
            self._active_plot_export.cancel_event.set()
        self._active_plot_export = None
        self._plot_export_thread = None
        self._scan_generation += 1
        self.scan_debounce_timer.stop()
        self._invalidate_pending_selection_preview(reset_last_selection=False)
        self.folder_explorer.shutdown()
        self._stop_diagnostics()
        if self._scan_workers:
            self._mark_dataset_stale()
            logger.info(
                "Application close requested; cancelling %s active scan worker(s)",
                len(self._scan_workers),
            )
            for worker in tuple(self._scan_workers.values()):
                worker.cancel()

        self._save_settings()
        if self._diagnostics_enabled:
            record_idle_event("application_close")
            configure_idle_diagnostics(False)
        super().closeEvent(event)

    def _mark_dataset_stale(self) -> None:
        """Prevent export while displayed records do not match the pending request inputs."""
        self._dataset_is_fresh = False
        self.warning_diagnostics = aggregate_warning_reasons(())
        self.statusBar().setToolTip("")
        self._refresh_csv_export_enabled()
        self._set_plot_export_enabled(False)

    def _update_warning_diagnostics(
        self,
        records: Sequence[AnalysisRecord],
    ) -> WarningReasonAggregation:
        """Expose read-only, dataset-level warning causes in logs and the status bar."""
        aggregation = aggregate_warning_reasons(records)
        self.warning_diagnostics = aggregation
        if not aggregation.reasons:
            self.statusBar().setToolTip("")
            return aggregation

        tooltip_lines = [
            tr("Warning reasons ({count} warning records):").format(
                count=aggregation.warning_records
            )
        ]
        for reason in aggregation.reasons:
            label = reason.code or reason.message
            tooltip_lines.append(
                tr("{label}: {count} record(s)").format(label=label, count=reason.record_count)
            )
            logger.info(
                "Warning reason: source=%s code=%s records=%s affected_rows=%s message=%s",
                reason.source.value,
                reason.code or "-",
                reason.record_count,
                reason.affected_rows,
                reason.message,
            )
        self.statusBar().setToolTip("\n".join(tooltip_lines))
        return aggregation

    def _set_plot_export_enabled(self, enabled: bool) -> None:
        """Keep toolbar and explicit plot-copy/save controls in one state."""
        resolved = bool(
            enabled and not self._closing_after_workers and self._active_plot_export is None
        )
        self.toolbar.export_plot_action.setEnabled(resolved)
        self.detail_panel.set_export_enabled(resolved)

    def _schedule_settings_save(self) -> None:
        """Restart one coalesced persistence timer for high-frequency UI changes."""
        if getattr(self, "_restoring_settings", True) or self._closing_after_workers:
            return
        timer = getattr(self, "settings_save_timer", None)
        if isinstance(timer, QTimer):
            timer.start(SETTINGS_SAVE_DEBOUNCE_MS)

    @trace_idle_callback("settings_save_timer")
    def _save_settings(self) -> None:
        """Persist the final layout after background workers have drained."""
        self.settings_save_timer.stop()
        pending_plot_options = self._pending_plot_options
        with measure_performance(
            "settings_save",
            pending_plot_options=pending_plot_options is not None,
        ):
            if pending_plot_options is not None:
                self.settings_service.set_plot_options(pending_plot_options)
            self.settings_service.set_main_window_geometry(self.saveGeometry())
            self.settings_service.set_horizontal_splitter_state(self.main_splitter.saveState())
            self.settings_service.set_detail_splitter_state(self.detail_panel.splitter.saveState())
            self.settings_service.set_details_last_expanded_height(
                self.detail_panel.last_expanded_body_height
            )
            self.settings_service.set_layout_version()
            widths = tuple(
                self.results_panel.table.columnWidth(column)
                for column in range(self.results_panel.source_model.columnCount())
            )
            self.settings_service.set_table_column_widths(widths)
            self.settings_service.sync()
        self._pending_plot_options = None


def _path_kind(path_text: str) -> str:
    normalized = path_text.replace("/", "\\")
    if normalized.startswith("\\\\"):
        return "unc"
    if len(normalized) >= 2 and normalized[1] == ":":
        return "drive"
    return "other"
