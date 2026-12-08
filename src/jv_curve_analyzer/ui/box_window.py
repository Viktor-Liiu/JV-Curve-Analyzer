"""Interactive desktop workspace for grouped measurements and publication figures."""

from __future__ import annotations

import csv
import hashlib
import io
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QMimeData, QPoint, QSettings, Qt, QThread, Signal
from PySide6.QtGui import QAction, QCloseEvent, QImage, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.core.box import METRICS, BoxProject
from jv_curve_analyzer.core.box_style import normalize_style
from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.plotting.box_plot import MAX_PNG_PIXELS, export_box
from jv_curve_analyzer.services.analysis_service import AnalysisService
from jv_curve_analyzer.services.box_files import document_digest, save_document
from jv_curve_analyzer.services.folder_scanner import is_supported_measurement_csv
from jv_curve_analyzer.services.plot_export import (
    PlotExportFormat,
    PreparedPlotExport,
    publish_plot_bytes,
    snapshot_plot_export_target,
)
from jv_curve_analyzer.ui.analysis_details_widget import AnalysisDetailsWidget
from jv_curve_analyzer.ui.box_canvas import BoxCanvas
from jv_curve_analyzer.ui.box_groups import GroupPanel
from jv_curve_analyzer.ui.box_settings import BoxSettingsDialog
from jv_curve_analyzer.ui.branding import application_icon
from jv_curve_analyzer.ui.dialogs.overwrite_dialog import confirm_file_overwrite
from jv_curve_analyzer.ui.dialogs.plot_export_dialog import choose_plot_export_target
from jv_curve_analyzer.ui.single_curve_plot import SingleCurvePlotWidget
from jv_curve_analyzer.ui.widgets import NoWheelComboBox, NoWheelDoubleSpinBox

LABELS = ("Voc", "Jsc", "FF", "PCE")
PROJECT_FILTER = "Box plot project (*.jvbox)"


def _whisker_title(code: str) -> str:
    return {
        "iqr": tr("1.5 × IQR"),
        "minmax": tr("Min–Max"),
        "p5": "5–95%",
        "p10": "10–90%",
        "sd": tr("Mean ± SD"),
        "se": tr("Mean ± SE"),
    }[code]


class _ReadTask(QThread):
    """Read and analyze files without sharing the main window's mutable result cache."""

    def __init__(self, read: Callable[[], Any], parent: QWidget) -> None:
        super().__init__(parent)
        self.read = read
        self.result: Any = None
        self.error = ""

    def run(self) -> None:
        try:
            self.result = self.read()
        except Exception as error:
            self.error = str(error) or type(error).__name__


class BoxWindow(QMainWindow):
    """A modeless project remains independent of subsequent main-window scans."""

    closed = Signal()

    def __init__(self, settings: QSettings, area: float, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("box_window")
        self.setWindowIcon(application_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        available = self.screen().availableGeometry()
        self.resize(min(1310, available.width() - 24), min(825, available.height() - 56))
        self.settings = settings
        self.project = BoxProject()
        self.options = normalize_style({})
        self.project_path: Path | None = None
        self._project_digest: str | None = None
        self.dirty = False
        self.task: _ReadTask | None = None
        self._callback: Callable[[Any], None] | None = None
        self._build_actions(area)
        self._build_content()
        self._update_title()
        self.refresh()

    def _build_actions(self, area: float) -> None:
        self.bar = QToolBar(tr("Project"), self)
        self.bar.setMovable(False)
        self.addToolBar(self.bar)
        file = self.menuBar().addMenu(tr("&Project"))
        for title, shortcut, slot in (
            ("New project", "Ctrl+N", self.new_project),
            ("Open…", "Ctrl+O", self.open_project),
            ("Save", "Ctrl+S", self.save_project),
            ("Save as…", "Ctrl+Shift+S", self.save_as),
        ):
            action = QAction(tr(title), self)
            action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(slot)
            file.addAction(action)
            if title in ("Open…", "Save"):
                self.bar.addAction(action)
        self.bar.addSeparator()
        self.bar.addAction(tr("Add CSVs…"), self.add_files)
        self.bar.addAction(tr("Add folder…"), self.add_folder)
        self.subfolders = QCheckBox(tr("Subfolders"))
        self.subfolders.setToolTip(tr("Include subfolders when using Add folder"))
        self.bar.addWidget(self.subfolders)
        self.bar.addSeparator()
        self.bar.addWidget(QLabel(" " + tr("Area for new files") + " "))
        self.area = NoWheelDoubleSpinBox()
        self.area.setDecimals(6)
        self.area.setRange(0.000001, 100)
        self.area.setSingleStep(0.001)
        self.area.setSuffix(" cm²")
        self.area.setValue(area)
        self.area.setKeyboardTracking(False)
        self.bar.addWidget(self.area)
        self.bar.addSeparator()
        self.bar.addAction(tr("Plot settings…"), self.plot_settings)
        self.exports = self.menuBar().addMenu(tr("&Export"))
        self.dpi = NoWheelComboBox()
        self.dpi.addItems(["300 DPI", "600 DPI"])
        self.dpi.setToolTip(tr("PNG resolution"))
        self.bar.addWidget(self.dpi)
        self.export_button = QPushButton(tr("Export"))
        self.export_button.setMenu(self.exports)
        self.bar.addWidget(self.export_button)
        self.plot_actions: list[QAction] = []
        for label, mode in (
            (tr("Save current view"), "save"),
            (tr("Copy current view"), "copy"),
            (tr("Save four separate plots"), "split"),
        ):
            sub = self.exports.addMenu(label)
            self.plot_actions.append(sub.menuAction())
            for fmt in ("png", "svg"):
                action = sub.addAction(fmt.upper())
                action.triggered.connect(
                    lambda checked=False, mode=mode, fmt=fmt: self.output(mode, fmt)
                )
        self.exports.addSeparator()
        self.stats_action = self.exports.addAction(
            tr("Save statistics CSV…"), lambda: self.save_table(False)
        )
        self.raw_action = self.exports.addAction(
            tr("Save grouped measurements CSV…"), lambda: self.save_table(True)
        )

    def _build_content(self) -> None:
        splitter = QSplitter()
        splitter.setChildrenCollapsible(False)
        self.setCentralWidget(splitter)
        self.panel = GroupPanel(self.project)
        self.panel.changed.connect(self.changed)
        self.panel.inspect_path.connect(self.inspect)
        left = QWidget()
        layout = QVBoxLayout(left)
        layout.setContentsMargins(10, 10, 10, 8)
        layout.addWidget(self.panel)
        splitter.addWidget(left)
        right = QWidget()
        workspace = QVBoxLayout(right)
        workspace.setContentsMargins(8, 8, 10, 8)
        self.tabs = QTabWidget()
        workspace.addWidget(self.tabs)
        charts = QWidget()
        layout = QVBoxLayout(charts)
        tools = QHBoxLayout()
        self.view = NoWheelComboBox()
        self.view.addItem(tr("All four plots"), None)
        for key, label in zip(METRICS, LABELS, strict=True):
            self.view.addItem(label, key)
        self.view.currentIndexChanged.connect(self.draw)
        tools.addWidget(self.view)
        self.mode_label = QLabel()
        self.mode_label.setWordWrap(True)
        tools.addWidget(self.mode_label)
        tools.addStretch()
        self.background = QCheckBox(tr("Transparent background"))
        self.background.toggled.connect(self.set_background)
        tools.addWidget(self.background)
        layout.addLayout(tools)
        self.stack = QStackedWidget()
        self.canvas = BoxCanvas()
        self.canvas.point_clicked.connect(self.inspect)
        self.canvas.point_menu.connect(self.point_menu)
        self.canvas.metric_changed.connect(self.change_metric)
        self.stack.addWidget(self.canvas)
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        self.stack.addWidget(self.empty)
        layout.addWidget(self.stack, 1)
        self.tabs.addTab(charts, tr("Box plots"))
        self.stats = QTableWidget()
        self.stats.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.stats.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.stats.setAlternatingRowColors(True)
        self.stats.verticalHeader().hide()
        self.tabs.addTab(self.stats, tr("Statistics"))
        self.tabs.currentChanged.connect(self._tab_changed)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([405, 905])
        self.statusBar().showMessage(
            tr(
                "Ctrl/Shift-select curves, then choose + New group. "
                "Double-click a panel to enlarge it."
            )
        )

    @property
    def current_metric(self) -> str | None:
        return self.view.currentData() if self.view.currentIndex() > 0 else None

    def _update_title(self) -> None:
        name = self.project_path.name if self.project_path else tr("Untitled")
        self.setWindowTitle(f"{name}{' *' if self.dirty else ''} — {tr('Box Plot Analyzer')}")

    def changed(self) -> None:
        self.dirty = True
        self._update_title()
        self.refresh()

    def refresh(self) -> None:
        self.background.blockSignals(True)
        self.background.setChecked(self.options["transparent"])
        self.background.blockSignals(False)
        self.stats_action.setEnabled(bool(self.project.groups))
        self.raw_action.setEnabled(bool(self.project.items))
        self.draw()
        if self.tabs.currentIndex() == 1:
            self.populate_stats()

    def set_background(self, transparent: bool) -> None:
        self.options["transparent"] = transparent
        self.changed()

    def _tab_changed(self, index: int) -> None:
        if index == 1:
            self.populate_stats()
        else:
            self.draw()

    def change_metric(self, metric: str | None) -> None:
        self.view.setCurrentIndex(METRICS.index(metric) + 1 if metric in METRICS else 0)

    def draw(self) -> None:
        self._render(self.options)

    def _render(self, options: dict[str, Any]) -> None:
        active = any(s.group and s.usable for s in self.project.items.values())
        for action in self.plot_actions:
            action.setEnabled(active)
        self.mode_label.setText(
            "  "
            + _whisker_title(options["whisker"])
            + "   ·   FF "
            + ("%" if options["ff_percent"] else tr("fraction"))
        )
        if active:
            self.stack.setCurrentWidget(self.canvas)
            self.canvas.refresh(self.project, options, self.current_metric)
        else:
            self.stack.setCurrentWidget(self.empty)
            if not self.project.items:
                self.empty.setText(
                    tr(
                        "<h2>Compare J-V measurements</h2>Add CSV files or a folder to start."
                        "<br>Each file can belong to one group."
                    )
                )
            elif self.project.groups:
                self.empty.setText(
                    tr(
                        "<h2>No included measurements</h2>Assign curves to a group."
                        "<br>Double-click an excluded file to review its data."
                    )
                )
            else:
                self.empty.setText(
                    tr(
                        "<h2>Create your first group</h2>Ctrl-click individual curves"
                        " or Shift-click a range.<br>Choose <b>+ New group</b> to name the group."
                    )
                )

    def populate_stats(self) -> None:
        data = self.project.csv_bytes(self.options, raw=False).decode("utf-8-sig")
        rows = csv.reader(io.StringIO(data))
        header = next(rows)
        self.stats.setColumnCount(len(header))
        self.stats.setHorizontalHeaderLabels([tr(value) for value in header])
        self.stats.setRowCount(len(self.project.groups) * 4)
        for i, row in enumerate(rows):
            for j, cell in enumerate(row):
                if j == 0:
                    cell = self.project.groups[i // 4].name
                elif j == 2 and cell == "fraction":
                    cell = tr("fraction")
                elif j == 13:
                    cell = _whisker_title(cell)
                formatted = cell or "—"
                if cell and j in (*range(4, 13), 14, 15):
                    formatted = f"{float(cell):.7g}"
                item = QTableWidgetItem(formatted)
                item.setToolTip(cell)
                self.stats.setItem(i, j, item)
        self.stats.resizeColumnsToContents()

    def plot_settings(self) -> None:
        self.tabs.setCurrentIndex(0)
        editor = BoxSettingsDialog(self.options, self.settings, self)
        editor.preview_changed.connect(self._render)
        accepted = editor.exec()
        editor.preview_changed.disconnect(self._render)
        if accepted:
            options = editor.style_values()
            if options != self.options:
                self.options = options
                self.changed()
        self.refresh()
        editor.deleteLater()

    def inspect(self, path: Path) -> None:
        sample = self.project.items[path]
        self.panel.search.clear()
        self.panel.select_paths([path])
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{path.name} — {tr('J-V curve and quality review')}")
        dialog.resize(760, 710)
        layout = QVBoxLayout(dialog)
        if sample.notice or not sample.included:
            label = QLabel(tr(sample.notice) if sample.notice else tr("Excluded from statistics"))
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setWordWrap(True)
            layout.addWidget(label)
        plot = SingleCurvePlotWidget()
        if not plot.set_record(sample.record) and sample.record.curve is not None:
            # A failed quality check can still have measured points. Show these
            # without presenting a fitted curve or silently overriding QC.
            curve = sample.record.curve
            plot.figure.clear()
            ax = plot.figure.add_subplot()
            ax.plot(
                curve.acquisition_voltage_v,
                curve.acquisition_current_density_ma_cm2,
                ".-",
                color="#98452b",
            )
            ax.set(xlabel="Voltage (V)", ylabel="Current density (mA cm⁻²)")
            plot.figure.subplots_adjust(left=0.16, bottom=0.22)
            plot.title_label.setText(tr("Invalid scan · acquired points for review only"))
            plot.canvas.draw_idle()
        layout.addWidget(plot, 3)
        details = AnalysisDetailsWidget()
        details.set_record(sample.record)
        layout.addWidget(details, 2)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        toggle = buttons.addButton(
            tr("Exclude") if sample.included else tr("Review / restore"),
            QDialogButtonBox.ButtonRole.ActionRole,
        )
        toggle.clicked.connect(dialog.accept)
        layout.addWidget(buttons)
        if dialog.exec():
            self.panel.include(not sample.included)
        plot.close()
        dialog.deleteLater()

    def point_menu(self, path: Path, position: QPoint) -> None:
        self.panel.search.clear()
        self.panel.select_paths([path])
        self.panel.context_menu(position)

    def add_records(
        self,
        records: Sequence[AnalysisRecord],
        selected: Sequence[Path] = (),
        *,
        initial: bool = False,
    ) -> None:
        if not records:
            self.statusBar().showMessage(tr("No new measurement CSVs found."), 5000)
            return
        self.project.add(records)
        self.panel.search.clear()
        self.panel.refresh()
        self.panel.select_paths(selected)
        if initial:
            self.refresh()
        else:
            self.changed()
        flagged = sum(bool(s.notice) for s in self.project.items.values())
        self.statusBar().showMessage(
            tr("{count} sources.").format(count=len(self.project.items))
            + " "
            + (
                tr("{count} changed or unavailable. Review excluded rows.").format(count=flagged)
                if flagged
                else tr("Ctrl/Shift-select curves, then create or assign a group.")
            )
        )

    def _read(self, title: str, read: Callable[[], Any], callback: Callable[[Any], None]) -> None:
        if self.task is not None:
            return
        self.statusBar().showMessage(title)
        self._callback = callback
        self.task = _ReadTask(read, self)
        self.task.finished.connect(self._read_done)
        self.centralWidget().setEnabled(False)
        self.bar.setEnabled(False)
        self.menuBar().setEnabled(False)
        self.task.start()

    def _read_done(self) -> None:
        task, callback = self.task, self._callback
        self.task = self._callback = None
        self.centralWidget().setEnabled(True)
        self.bar.setEnabled(True)
        self.menuBar().setEnabled(True)
        self.statusBar().clearMessage()
        if task is None or callback is None:
            return
        task.deleteLater()
        try:
            if task.error:
                raise ValueError(task.error)
            callback(task.result)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Cannot read measurements"), tr(str(exc)))

    def add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, tr("Add J-V measurements"), "", tr("Measurements (*.csv)")
        )
        if paths:
            self.read_sources([Path(p) for p in paths])

    def add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, tr("Add measurement folder"))
        if folder:
            self.read_sources([], Path(folder))

    def read_sources(self, paths: list[Path], folder: Path | None = None) -> None:
        area, recursive = self.area.value(), self.subfolders.isChecked()

        def analyze() -> tuple[AnalysisRecord, ...]:
            service = AnalysisService()
            if folder:
                return service.analyze_folder(
                    folder, pixel_area_cm2=area, include_subfolders=recursive
                )
            return service.analyze_paths(
                (p for p in paths if is_supported_measurement_csv(p)), pixel_area_cm2=area
            )

        self._read(tr("Reading measurements…"), analyze, self.add_records)

    def _replace(
        self,
        project: BoxProject,
        options: dict[str, Any],
        target: Path | None,
        digest: str | None = None,
    ) -> None:
        self.panel.search.clear()
        self.project = self.panel.project = project
        self.options = normalize_style(options)
        self.project_path = target
        self._project_digest = digest
        self.dirty = False
        self.panel.refresh()
        self.panel.select_paths([])
        self.view.setCurrentIndex(0)
        self._update_title()
        self.refresh()
        flagged = sum(bool(s.notice) for s in project.items.values())
        self.statusBar().showMessage(
            tr("{count} unavailable or changed sources excluded. Review before use.").format(
                count=flagged
            )
            if flagged
            else tr("Project ready.")
        )

    def new_project(self) -> None:
        if self.can_replace():
            self._replace(BoxProject(), {}, None)

    def load_path(self, path: Path) -> None:
        def load() -> tuple[BoxProject, dict[str, Any], str]:
            payload = path.read_bytes()
            project, settings = BoxProject.from_json(payload.decode("utf-8-sig"))
            return project, settings, hashlib.sha256(payload).hexdigest()

        self._read(
            tr("Checking project sources…"),
            load,
            lambda result: self._replace(result[0], result[1], path, result[2]),
        )

    def open_project(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, tr("Open project"), "", tr(PROJECT_FILTER))
        if filename and self.can_replace():
            self.load_path(Path(filename))

    def save_as(self) -> bool:
        return self.save_project(True)

    def save_project(self, save_as: bool = False) -> bool:
        path = self.project_path
        expected = self._project_digest
        if path is None or save_as:
            target = self._target(
                tr("Save project"), path or Path("Experiment.jvbox"), tr(PROJECT_FILTER)
            )
            if target is None:
                return False
            path, expected = target
        try:
            self._project_digest = save_document(
                path, self.project.to_json(self.options).encode("utf-8"), expected_digest=expected
            )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Cannot save project"), tr(str(exc)))
            return False
        self.project_path = path
        self.dirty = False
        self._update_title()
        self.statusBar().showMessage(tr("Saved {path}").format(path=path), 5000)
        return True

    def can_replace(self) -> bool:
        if self.task is not None:
            self.statusBar().showMessage(tr("Wait for the current import to finish."), 4000)
            return False
        if not self.dirty:
            return True
        buttons = QMessageBox.StandardButton
        choice = QMessageBox.question(
            self,
            tr("Save project?"),
            tr("Save changes to this box plot project?"),
            buttons.Save | buttons.Discard | buttons.Cancel,
            buttons.Save,
        )
        return choice == buttons.Discard or (choice == buttons.Save and self.save_project())

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if not self.can_replace():
            event.ignore()
            return
        self.canvas.close()
        self.closed.emit()
        super().closeEvent(event)

    def _target(self, title: str, suggested: Path, pattern: str) -> tuple[Path, str | None] | None:
        filename, _ = QFileDialog.getSaveFileName(
            self, title, str(suggested), pattern, options=QFileDialog.Option.DontConfirmOverwrite
        )
        if not filename:
            return None
        target = Path(filename)
        if target.suffix.lower() != suggested.suffix.lower():
            target = Path(filename + suggested.suffix)
        try:
            digest = document_digest(target) if target.exists() else None
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, tr("Cannot save file"), tr(str(exc)))
            return None
        if digest and not confirm_file_overwrite(self, target):
            return None
        return target, digest

    def save_table(self, raw: bool) -> None:
        suggested = Path("jv_box_measurements.csv" if raw else "jv_box_statistics.csv")
        target = self._target(tr("Save table"), suggested, "CSV (*.csv)")
        if target is None:
            return
        path, digest = target
        try:
            save_document(
                path, self.project.csv_bytes(self.options, raw=raw), expected_digest=digest
            )
            self.statusBar().showMessage(tr("Saved {path}").format(path=path), 5000)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr("Cannot save table"), tr(str(exc)))

    def image_bytes(self, metric: str | None, fmt: str) -> bytes:
        width, height = map(float, self.canvas.figure.get_size_inches())
        if ratio := self.options["aspect"]:
            height = width / ratio
        dpi = 600 if self.dpi.currentIndex() else 300
        if fmt == "png" and width * height * dpi * dpi > MAX_PNG_PIXELS:
            raise ValueError(
                tr("The PNG exceeds 80 megapixels. Reduce the window size or choose 300 DPI.")
            )
        return export_box(self.project, self.options, metric, fmt, dpi, (width, height))

    def output(self, mode: str, fmt: str) -> None:
        try:
            if mode == "copy":
                payload = self.image_bytes(self.current_metric, fmt)
                mime = QMimeData()
                if fmt == "png":
                    mime.setData("image/png", payload)
                    mime.setImageData(QImage.fromData(payload))
                else:
                    mime.setData("image/svg+xml", payload)
                    mime.setText(payload.decode("utf-8"))
                QApplication.clipboard().setMimeData(mime)
                self.statusBar().showMessage(
                    tr("Copied {format} to clipboard.").format(format=fmt.upper()), 4000
                )
                return
            kind = PlotExportFormat(fmt)
            targets: list[tuple[str | None, PreparedPlotExport]] = []
            if mode == "split":
                folder = QFileDialog.getExistingDirectory(
                    self, tr("Choose folder for four figures")
                )
                if not folder:
                    return
                for key in METRICS:
                    targets.append(
                        (key, PreparedPlotExport(Path(folder) / f"jv_box_{key}.{fmt}", kind))
                    )
            else:
                prepared = choose_plot_export_target(
                    self,
                    f"jv_box_{self.current_metric or 'all'}.{fmt}",
                    default_format=kind,
                    fixed_format=True,
                )
                if not prepared:
                    return
                targets.append((self.current_metric, prepared))
            snapshots = {}
            for _, file in targets:
                if file.target.exists():
                    snapshots[file.target] = snapshot_plot_export_target(file.target)
                    if not confirm_file_overwrite(self, file.target):
                        return
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                for metric, file in targets:
                    snapshot = snapshots.get(file.target)
                    publish_plot_bytes(
                        self.image_bytes(metric, fmt),
                        file,
                        overwrite=snapshot is not None,
                        expected_target=snapshot,
                    )
            finally:
                QApplication.restoreOverrideCursor()
            self.statusBar().showMessage(
                tr("Saved {count} figure(s) in {path}").format(
                    count=len(targets), path=targets[0][1].target.parent
                ),
                5000,
            )
        except (OSError, RuntimeError, ValueError, MemoryError) as exc:
            QMessageBox.warning(
                self, tr("Cannot export figure"), tr(str(exc)) or tr("Insufficient memory.")
            )
