"""Asynchronous GitHub updates. All prompts and settings stay on the Qt thread."""

from __future__ import annotations

import logging
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from threading import Event, Thread

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import QMainWindow, QMenu, QMessageBox, QProgressDialog

from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.services import update_feed, update_install
from jv_curve_analyzer.services.update_feed import Release, UpdateCancelled, UpdateError
from jv_curve_analyzer.version import __version__

logger = logging.getLogger(__name__)
AUTO = "updates/check_on_start"
LAST = "updates/last_success_utc"
DAY = 86400


def portable() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def _discard(path: Path) -> None:
    try:
        update_install.discard_update(path)
    except Exception:
        logger.warning("Could not remove cancelled update staging directory", exc_info=True)


def _prepare(release: Release, root: Path, cancel: Event) -> Path:
    with tempfile.TemporaryDirectory(prefix="jv-download-") as directory:
        archive = update_feed.download_update(
            release, Path(directory) / "release.zip", cancel_requested=cancel.is_set
        )
        if cancel.is_set():
            raise UpdateCancelled("Download cancelled.")
        return update_install.prepare_update(
            archive,
            root,
            release.version,
            expected_sha256=release.sha256,
            cancel_requested=cancel.is_set,
        )


class UpdateController(QObject):
    finished = Signal(object, object)

    def __init__(
        self, window: QMainWindow, menu: QMenu, settings: QSettings, busy: Callable[[], bool]
    ) -> None:
        super().__init__(window)
        self.window = window
        self.settings = settings
        self.busy = busy
        self.closed = False
        self.phase = ""
        self.manual = False
        self.cancel = Event()
        self.progress: QProgressDialog | None = None
        self.root = Path(sys.executable).parent
        self.check_action = QAction(tr("Check for &Updates…"), self)
        self.check_action.triggered.connect(self.check)
        menu.addAction(self.check_action)
        self.automatic = QAction(tr("Automatically check for updates"), self)
        self.automatic.setCheckable(True)
        self.automatic.setChecked(str(settings.value(AUTO, "true")).lower() in {"true", "1"})
        self.automatic.setEnabled(portable())
        self.automatic.toggled.connect(self._toggle)
        menu.addAction(self.automatic)
        menu.addSeparator()
        self.finished.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self._scheduled = QTimer(self)
        self._scheduled.setSingleShot(True)
        self._scheduled.timeout.connect(self._automatic_check)

    def _toggle(self, value: bool) -> None:
        self.settings.setValue(AUTO, value)
        if value:
            self.schedule()
        else:
            self._scheduled.stop()
            if not self.manual and self.phase == "check":
                self.cancel.set()

    def schedule(self) -> None:
        if portable() and self.automatic.isChecked():
            self._scheduled.start(5000)

    def _automatic_check(self) -> None:
        if self.closed or self.phase or not self.automatic.isChecked() or not portable():
            return
        try:
            age = time.time() - int(str(self.settings.value(LAST, 0)))
        except TypeError, ValueError, OverflowError:
            age = DAY
        if not 0 <= age < DAY:
            self._check(False)

    @Slot()
    def check(self) -> None:
        self._check(True)

    def _check(self, manual: bool) -> None:
        if self.closed or self.phase:
            return
        self.manual = manual
        self.cancel = Event()
        if manual:
            self.window.statusBar().showMessage(tr("Checking GitHub for updates…"), 10000)
        self._start("check", update_feed.check_for_update)

    def _start(self, phase: str, work: Callable[[], object]) -> None:
        self.phase = phase
        self.check_action.setEnabled(False)
        cancel = self.cancel

        def worker() -> None:
            result: object = None
            error: Exception | None = None
            try:
                result = work()
            except Exception as exc:
                error = exc
            if phase == "download" and cancel.is_set() and isinstance(result, Path):
                _discard(result)
                result = None
            try:
                self.finished.emit(result, error)
            except RuntimeError:
                if isinstance(result, Path):
                    _discard(result)

        try:
            Thread(target=worker, name=f"update-{phase}", daemon=True).start()
        except RuntimeError as exc:
            self._finish(None, exc)

    def _clear_progress(self) -> None:
        if self.progress is not None:
            self.progress.reset()
            self.progress.deleteLater()
            self.progress = None

    def _cleanup(self, path: Path) -> None:
        Thread(target=_discard, args=(path,), name="update-discard", daemon=True).start()

    @Slot(object, object)
    def _finish(self, result: object, error: object) -> None:
        phase, self.phase = self.phase, ""
        if self.closed:
            if isinstance(result, Path):
                self._cleanup(result)
            return
        self.check_action.setEnabled(True)
        if phase == "check" and self.manual:
            self.window.statusBar().clearMessage()
        if phase != "launch" and (self.cancel.is_set() or isinstance(error, UpdateCancelled)):
            if isinstance(result, Path):
                self._cleanup(result)
            self._clear_progress()
            return
        if error is not None:
            self._clear_progress()
            logger.warning("Update %s failed: %s", phase, error)
            if self.manual or phase != "check":
                message = (
                    tr(str(error))
                    if isinstance(error, UpdateError)
                    else tr("Please try again later.")
                )
                QMessageBox.warning(self.window, tr("Update unavailable"), message)
            return
        if phase == "check":
            self.settings.setValue(LAST, int(time.time()))
            if isinstance(result, Release):
                self._offer(result)
            elif self.manual:
                QMessageBox.information(
                    self.window,
                    tr("Software update"),
                    tr("Version {version} is up to date.").format(version=__version__),
                )
        elif phase == "download" and isinstance(result, Path):
            if self.busy():
                self._cleanup(result)
                self._clear_progress()
                QMessageBox.information(
                    self.window,
                    tr("Update postponed"),
                    tr("Finish active exports and close Box Plot Analyzer first."),
                )
                return
            if self.progress is not None:
                self.progress.setLabelText(tr("Preparing to restart…"))
                self.progress.setCancelButton(None)
            root = self.root

            def launch() -> None:
                try:
                    update_install.launch_update(result, root)
                except Exception:
                    _discard(result)
                    raise

            self._start("launch", launch)
        elif phase == "launch":
            self._clear_progress()
            self.window.close()

    def _offer(self, release: Release) -> None:
        if self.closed:
            return
        if self.busy() or self.window.isMinimized() or self.window.isHidden():
            if not self.manual:
                QTimer.singleShot(5000, self, lambda: self._defer(release))
            else:
                QMessageBox.information(
                    self.window,
                    tr("Update available"),
                    tr("Finish active exports and close Box Plot Analyzer first."),
                )
            return
        prompt = tr("Version {latest} is available. You have {version}.\n\n").format(
            latest=release.version, version=__version__
        ) + (
            tr(
                "Download {size:.1f} MB from GitHub, verify the package and restart now? "
                "Your settings and measurements will be preserved."
            ).format(size=release.size / 1024**2)
            if portable()
            else tr("Open the release page? Source checkouts must be updated separately.")
        )
        if release.notes:
            prompt += tr("\n\nRelease notes\n{notes}").format(notes=release.notes)
        answer = QMessageBox.question(
            self.window,
            tr("Software update"),
            prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes or self.closed:
            return
        if not portable():
            QDesktopServices.openUrl(QUrl(release.page_url))
            return
        self.progress = QProgressDialog(
            tr("Downloading and verifying version {latest}…").format(latest=release.version),
            tr("Cancel"),
            0,
            0,
            self.window,
        )
        self.progress.setWindowTitle(tr("Software update"))
        self.progress.setWindowModality(Qt.WindowModality.WindowModal)
        self.progress.canceled.connect(self.cancel.set)
        self.progress.show()
        root, cancel = self.root, self.cancel
        self._start("download", lambda: _prepare(release, root, cancel))

    def _defer(self, release: Release) -> None:
        if not self.closed and not self.phase and not self.manual and self.automatic.isChecked():
            self._offer(release)

    def shutdown(self) -> None:
        self.closed = True
        self._scheduled.stop()
        self.cancel.set()
        self._clear_progress()
