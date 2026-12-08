from __future__ import annotations

from threading import Event

from PySide6.QtCore import QThreadPool, QTimer

from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.services.analysis_service import AnalysisCancelled, AnalysisService
from jv_curve_analyzer.workers.scan_worker import (
    ProgressCallback,
    ScanWorker,
    create_folder_scan_worker,
)


def test_worker_carries_request_id_and_progress_off_main_thread(qtbot) -> None:  # type: ignore[no-untyped-def]
    worker = ScanWorker(17, lambda progress: _successful_scan(progress))
    thread_pool = QThreadPool()
    progress_events: list[tuple[int, int, int]] = []
    finished: list[tuple[int, tuple[object, ...]]] = []
    completed: list[int] = []
    worker.signals.progress.connect(
        lambda request_id, current, total: progress_events.append((request_id, current, total))
    )
    worker.signals.finished.connect(
        lambda request_id, records: finished.append((request_id, tuple(records)))
    )
    worker.signals.completed.connect(completed.append)

    thread_pool.start(worker)
    assert thread_pool.waitForDone(3_000)
    qtbot.waitUntil(lambda: completed == [17], timeout=3_000)

    assert progress_events == [(17, 1, 2), (17, 2, 2)]
    assert finished == [(17, ())]


def test_worker_reports_unexpected_failure_without_raising(qtbot) -> None:  # type: ignore[no-untyped-def]
    def fail(_progress: ProgressCallback) -> tuple[AnalysisRecord, ...]:
        raise RuntimeError("synthetic failure")

    worker = ScanWorker(23, fail)
    thread_pool = QThreadPool()
    failures: list[tuple[int, str, str]] = []
    completed: list[int] = []
    worker.signals.failed.connect(
        lambda request_id, message, details: failures.append((request_id, message, details))
    )
    worker.signals.completed.connect(completed.append)

    thread_pool.start(worker)
    assert thread_pool.waitForDone(3_000)
    qtbot.waitUntil(lambda: completed == [23], timeout=3_000)

    assert failures[0][0] == 23
    assert "synthetic failure" in failures[0][1]
    assert "RuntimeError" in failures[0][2]


def test_worker_cancellation_suppresses_progress_finished_and_failed(qtbot) -> None:  # type: ignore[no-untyped-def]
    started = Event()
    release = Event()

    def cancellable_scan(progress: ProgressCallback) -> tuple[AnalysisRecord, ...]:
        started.set()
        assert release.wait(3.0)
        progress(1, 1)
        return ()

    worker = ScanWorker(29, cancellable_scan)
    thread_pool = QThreadPool()
    progress_events: list[tuple[int, int, int]] = []
    finished: list[int] = []
    failures: list[int] = []
    completed: list[int] = []
    worker.signals.progress.connect(
        lambda request_id, current, total: progress_events.append((request_id, current, total))
    )
    worker.signals.finished.connect(lambda request_id, _records: finished.append(request_id))
    worker.signals.failed.connect(
        lambda request_id, _message, _details: failures.append(request_id)
    )
    worker.signals.completed.connect(completed.append)

    thread_pool.start(worker)
    qtbot.waitUntil(started.is_set, timeout=3_000)
    worker.cancel()
    release.set()
    assert thread_pool.waitForDone(3_000)
    qtbot.waitUntil(lambda: completed == [29], timeout=3_000)

    assert worker.cancel_requested
    assert progress_events == []
    assert finished == []
    assert failures == []


def test_concrete_folder_worker_forwards_cancellation_to_analysis_service(
    qtbot,
    tmp_path,
) -> None:  # type: ignore[no-untyped-def]
    started = Event()
    release = Event()
    cancellation_seen: list[bool] = []

    class CancellationAwareAnalysisService:
        def analyze_folder(self, *_args, cancel_requested=None, **_kwargs):  # type: ignore[no-untyped-def]
            assert cancel_requested is not None
            started.set()
            assert release.wait(3.0)
            cancellation_seen.append(cancel_requested())
            if cancel_requested():
                raise AnalysisCancelled
            return ()

    worker = create_folder_scan_worker(
        30,
        tmp_path,
        pixel_area_cm2=0.049,
        include_subfolders=True,
        analysis_service=CancellationAwareAnalysisService(),  # type: ignore[arg-type]
    )
    thread_pool = QThreadPool()
    finished: list[int] = []
    failures: list[int] = []
    completed: list[int] = []
    worker.signals.finished.connect(lambda request_id, _records: finished.append(request_id))
    worker.signals.failed.connect(
        lambda request_id, _message, _details: failures.append(request_id)
    )
    worker.signals.completed.connect(completed.append)

    thread_pool.start(worker)
    qtbot.waitUntil(started.is_set, timeout=3_000)
    worker.cancel()
    release.set()
    assert thread_pool.waitForDone(3_000)
    qtbot.waitUntil(lambda: completed == [30], timeout=3_000)

    assert cancellation_seen == [True]
    assert finished == []
    assert failures == []


def test_concrete_folder_worker_isolates_invalid_files_and_reports_progress(
    qtbot, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    (tmp_path / "good.csv").write_text(
        "V (V),I (A)\n0,0.001\n-0.2,0.0009\n-0.5,0.0006\n-0.8,0\n-0.9,-0.0001\n",
        encoding="utf-8",
    )
    (tmp_path / "bad.csv").write_text("wrong,columns\n1,2\n", encoding="utf-8")
    worker = create_folder_scan_worker(
        31,
        tmp_path,
        pixel_area_cm2=0.049,
        include_subfolders=False,
        analysis_service=AnalysisService(),
    )
    thread_pool = QThreadPool()
    progress_events: list[tuple[int, int, int]] = []
    finished: list[tuple[int, tuple[AnalysisRecord, ...]]] = []
    completed: list[int] = []
    worker.signals.progress.connect(
        lambda request_id, current, total: progress_events.append((request_id, current, total))
    )
    worker.signals.finished.connect(
        lambda request_id, records: finished.append((request_id, tuple(records)))
    )
    worker.signals.completed.connect(completed.append)

    thread_pool.start(worker)
    assert thread_pool.waitForDone(5_000)
    qtbot.waitUntil(lambda: completed == [31], timeout=5_000)

    assert progress_events == [(31, 1, 2), (31, 2, 2)]
    assert finished[0][0] == 31
    assert len(finished[0][1]) == 2
    assert {record.status.value for record in finished[0][1]} >= {"invalid"}


def test_larger_synthetic_scan_keeps_main_event_loop_responsive(
    qtbot, tmp_path
) -> None:  # type: ignore[no-untyped-def]
    curve_text = "V (V),I (A)\n0,0.001\n-0.2,0.0009\n-0.5,0.0006\n-0.8,0\n-0.9,-0.0001\n"
    for index in range(120):
        (tmp_path / f"Pixel {index + 1}.csv").write_text(curve_text, encoding="utf-8")

    worker = create_folder_scan_worker(
        41,
        tmp_path,
        pixel_area_cm2=0.049,
        include_subfolders=False,
        analysis_service=AnalysisService(),
    )
    thread_pool = QThreadPool()
    event_loop_ticks: list[bool] = []
    finished_counts: list[int] = []
    completed: list[int] = []
    worker.signals.finished.connect(
        lambda _request_id, records: finished_counts.append(len(records))
    )
    worker.signals.completed.connect(completed.append)
    QTimer.singleShot(0, lambda: event_loop_ticks.append(True))

    thread_pool.start(worker)
    qtbot.waitUntil(lambda: completed == [41], timeout=15_000)
    assert thread_pool.waitForDone(3_000)

    assert event_loop_ticks == [True]
    assert finished_counts == [120]


def _successful_scan(progress: ProgressCallback) -> tuple[AnalysisRecord, ...]:
    progress(1, 2)
    progress(2, 2)
    return ()
