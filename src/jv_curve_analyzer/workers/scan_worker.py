"""Folder-analysis worker with Qt signals for a bounded background thread."""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.services.analysis_service import AnalysisService
from jv_curve_analyzer.services.performance_monitor import measure_performance

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int], None]
ScanCallable = Callable[[ProgressCallback], Sequence[AnalysisRecord]]


class ScanWorkerSignals(QObject):
    """Thread-safe signals carrying the request generation with every result."""

    progress = Signal(int, int, int)
    finished = Signal(int, object)
    failed = Signal(int, str, str)
    completed = Signal(int)


class ScanWorker(QRunnable):
    """Run injected discovery/analysis work outside the Qt main thread."""

    def __init__(self, request_id: int, scan: ScanCallable) -> None:
        super().__init__()
        self.request_id = request_id
        self._scan = scan
        self._cancel_requested = Event()
        self.signals = ScanWorkerSignals()
        self.setAutoDelete(False)

    @property
    def cancel_requested(self) -> bool:
        """Whether the owner has asked this worker to stop at the next safe boundary."""
        return self._cancel_requested.is_set()

    def cancel(self) -> None:
        """Request cooperative cancellation without terminating the worker thread."""
        self._cancel_requested.set()

    @Slot()
    def run(self) -> None:
        with measure_performance("worker_batch", request_id=self.request_id) as measurement:
            try:
                self._raise_if_cancelled()
                records = tuple(self._scan(self._report_progress))
                self._raise_if_cancelled()
            except _ScanCancelled:
                measurement.add_fields(outcome="cancelled")
                logger.info("Scan worker %s cancelled", self.request_id)
            except Exception as error:  # worker boundary: preserve traceback and protect the GUI
                if self.cancel_requested:
                    measurement.add_fields(outcome="cancelled")
                    logger.info("Scan worker %s cancelled during analysis", self.request_id)
                else:
                    measurement.add_fields(outcome="failed")
                    technical_details = traceback.format_exc()
                    logger.exception(
                        "Unexpected scan worker failure for request %s",
                        self.request_id,
                    )
                    self._emit_failed(
                        f"Folder analysis failed: {error}",
                        technical_details,
                    )
            else:
                measurement.add_fields(outcome="finished", records=len(records))
                self._emit_finished(records)
            finally:
                self._emit_completed()

    def _report_progress(self, current: int, total: int) -> None:
        self._raise_if_cancelled()
        try:
            self.signals.progress.emit(self.request_id, current, total)
        except RuntimeError as error:
            if self.cancel_requested:
                raise _ScanCancelled from error
            raise

    def _raise_if_cancelled(self) -> None:
        if self.cancel_requested:
            raise _ScanCancelled

    def _emit_finished(self, records: tuple[AnalysisRecord, ...]) -> None:
        if self.cancel_requested:
            return
        try:
            self.signals.finished.emit(self.request_id, records)
        except RuntimeError:
            logger.debug(
                "Could not emit scan-finished signal for request %s during Qt teardown",
                self.request_id,
                exc_info=True,
            )

    def _emit_failed(self, message: str, technical_details: str) -> None:
        if self.cancel_requested:
            return
        try:
            self.signals.failed.emit(self.request_id, message, technical_details)
        except RuntimeError:
            logger.debug(
                "Could not emit scan-failed signal for request %s during Qt teardown",
                self.request_id,
                exc_info=True,
            )

    def _emit_completed(self) -> None:
        try:
            self.signals.completed.emit(self.request_id)
        except RuntimeError:
            logger.debug(
                "Could not emit scan-completed signal for request %s during Qt teardown",
                self.request_id,
                exc_info=True,
            )


class _ScanCancelled(Exception):
    """Private control-flow signal used at safe cancellation boundaries."""


def create_folder_scan_worker(
    request_id: int,
    folder: str | Path,
    *,
    pixel_area_cm2: float,
    include_subfolders: bool,
    analysis_service: AnalysisService,
) -> ScanWorker:
    """Bind a cached folder analysis to a request-aware Qt worker."""
    selected_folder = Path(folder)
    worker: ScanWorker | None = None

    def cancellation_requested() -> bool:
        return worker.cancel_requested if worker is not None else False

    def scan(progress: ProgressCallback) -> Sequence[AnalysisRecord]:
        return analysis_service.analyze_folder(
            selected_folder,
            pixel_area_cm2=pixel_area_cm2,
            include_subfolders=include_subfolders,
            progress_callback=lambda completed, total, _record: progress(completed, total),
            cancel_requested=cancellation_requested,
        )

    worker = ScanWorker(request_id, scan)
    return worker
