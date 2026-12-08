"""Focused tests for lightweight timing and Qt event-loop stall diagnostics."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from threading import Event, Thread

import pytest
from PySide6.QtCore import QSettings

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.services.analysis_service import AnalysisService
from jv_curve_analyzer.services.performance_monitor import (
    DIAGNOSTICS_ENV,
    PERFORMANCE_DEBUG_ENV,
    QtEventLoopStallWatchdog,
    active_operation,
    configure_idle_diagnostics,
    current_operation,
    format_recent_idle_events,
    idle_diagnostic_snapshot,
    idle_event_counts,
    mark_ui_heartbeat,
    measure_performance,
    performance_debug_enabled,
    recent_idle_events,
    recent_operation,
    record_idle_event,
)
from jv_curve_analyzer.ui.main_window import SETTINGS_SAVE_DEBOUNCE_MS, MainWindow
from jv_curve_analyzer.ui.widgets.matplotlib_canvas import RESIZE_DRAW_DEBOUNCE_MS

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"
PERFORMANCE_LOGGER = "jv_curve_analyzer.services.performance_monitor"


class _FakeClock:
    def __init__(self, value: float = 0.0) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class _ScriptedStopEvent:
    def __init__(self, *wait_results: bool) -> None:
        self._wait_results = iter(wait_results)

    def wait(self, _timeout: float) -> bool:
        return next(self._wait_results)


def test_measurement_tracks_active_and_recent_operation(caplog) -> None:  # type: ignore[no-untyped-def]
    clock = _FakeClock(10.0)

    with caplog.at_level(logging.INFO, logger=PERFORMANCE_LOGGER):
        with measure_performance(
            "overlay_render",
            clock=clock,
            curves=18,
        ) as measurement:
            active = current_operation()
            assert active is not None
            assert active.name == "overlay_render"
            assert dict(active.fields) == {"curves": 18}
            measurement.add_fields(plotted=17)
            clock.advance(0.125)

    assert current_operation() is None
    sample = recent_operation()
    assert sample is not None
    assert sample.name == "overlay_render"
    assert sample.elapsed_ms == pytest.approx(125.0)
    assert dict(sample.fields) == {"curves": 18, "plotted": 17}
    assert not sample.failed
    assert "[PERF] overlay_render curves=18 plotted=17 elapsed_ms=125.0" in caplog.text


def test_failed_measurement_is_logged_without_suppressing_error(
    caplog,  # type: ignore[no-untyped-def]
) -> None:
    clock = _FakeClock()

    with caplog.at_level(logging.INFO, logger=PERFORMANCE_LOGGER):
        with pytest.raises(RuntimeError, match="synthetic failure"):
            with measure_performance("failing_operation", clock=clock):
                clock.advance(0.02)
                raise RuntimeError("synthetic failure")

    sample = recent_operation()
    assert sample is not None
    assert sample.failed
    assert sample.elapsed_ms == pytest.approx(20.0)
    assert "failed=true" in caplog.text


def test_recent_operations_are_bounded_across_thread_identity_churn(monkeypatch) -> None:
    from jv_curve_analyzer.services import performance_monitor as monitor

    monkeypatch.setattr(monitor, "_recent_samples", {})
    identities = iter(range(monitor.RECENT_OPERATION_THREAD_LIMIT * 4))
    monkeypatch.setattr(monitor, "get_ident", lambda: next(identities))
    for _ in range(monitor.RECENT_OPERATION_THREAD_LIMIT * 4):
        with measure_performance("short_lived_worker"):
            pass

    assert len(monitor._recent_samples) == monitor.RECENT_OPERATION_THREAD_LIMIT
    assert recent_operation(0) is None
    newest = monitor.RECENT_OPERATION_THREAD_LIMIT * 4 - 1
    assert recent_operation(newest).name == "short_lived_worker"
    assert active_operation(newest) is None


def test_watchdog_reports_late_tick_with_active_operation(
    qtbot,  # type: ignore[no-untyped-def]
    caplog,  # type: ignore[no-untyped-def]
) -> None:
    del qtbot  # QApplication ownership is the only fixture behavior needed here.
    clock = _FakeClock()
    watchdog = QtEventLoopStallWatchdog(
        interval_ms=100,
        stall_threshold_ms=500,
        enabled=False,
        clock=clock,
    )
    watchdog.start()

    with caplog.at_level(logging.WARNING, logger=PERFORMANCE_LOGGER):
        with measure_performance(
            "overlay_render",
            clock=clock,
            curves=18,
            log_level=logging.DEBUG,
        ):
            clock.advance(0.7)
            assert watchdog.check_now() == pytest.approx(600.0)

    watchdog.stop()
    assert not watchdog.is_active
    assert "[UI_STALL] delay_ms=600.0 operation=overlay_render curves=18" in caplog.text


def test_stack_watchdog_retains_late_tick_fallback_when_observer_misses_race(
    qtbot,  # type: ignore[no-untyped-def]
    caplog,  # type: ignore[no-untyped-def]
) -> None:
    del qtbot
    clock = _FakeClock(0.7)
    watchdog = QtEventLoopStallWatchdog(
        interval_ms=100,
        stall_threshold_ms=500,
        dump_stacks=True,
        enabled=False,
        clock=clock,
    )
    watchdog._expected_tick = 0.1
    watchdog._heartbeat_at = 0.0

    with caplog.at_level(logging.WARNING, logger=PERFORMANCE_LOGGER):
        assert watchdog.check_now() == pytest.approx(600.0)

    assert "[UI_STALL] delay_ms=600.0" in caplog.text
    assert "stack_dump=" not in caplog.text


def test_watchdog_default_is_disabled_for_frozen_release_unless_overridden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root_logger = logging.getLogger()
    monkeypatch.delenv(DIAGNOSTICS_ENV, raising=False)
    monkeypatch.delenv(PERFORMANCE_DEBUG_ENV, raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(root_logger, "isEnabledFor", lambda _level: False)
    assert not performance_debug_enabled()

    monkeypatch.setenv(DIAGNOSTICS_ENV, "yes")
    assert performance_debug_enabled()
    monkeypatch.setenv(DIAGNOSTICS_ENV, "off")
    assert not performance_debug_enabled()

    monkeypatch.delenv(DIAGNOSTICS_ENV)
    monkeypatch.setenv(PERFORMANCE_DEBUG_ENV, "true")
    assert performance_debug_enabled()
    monkeypatch.setenv(PERFORMANCE_DEBUG_ENV, "off")
    assert not performance_debug_enabled()


def test_default_watchdog_does_not_start_stack_monitor(
    qtbot,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del qtbot
    root_logger = logging.getLogger()
    monkeypatch.delenv(DIAGNOSTICS_ENV, raising=False)
    monkeypatch.delenv(PERFORMANCE_DEBUG_ENV, raising=False)
    monkeypatch.setattr(root_logger, "isEnabledFor", lambda _level: False)

    watchdog = QtEventLoopStallWatchdog(dump_stacks=True)
    try:
        assert not watchdog.is_active
        assert watchdog.monitor_thread is None
        assert not watchdog.monitor_is_alive
    finally:
        watchdog.stop()


def test_diagnostics_monitor_thread_starts_and_stops_cleanly(
    qtbot,  # type: ignore[no-untyped-def]
) -> None:
    watchdog = QtEventLoopStallWatchdog(
        interval_ms=10,
        stall_threshold_ms=10_000,
        dump_stacks=True,
        enabled=False,
    )

    watchdog.start()
    qtbot.waitUntil(lambda: watchdog.monitor_is_alive)
    monitor_thread = watchdog.monitor_thread
    assert monitor_thread is not None
    assert monitor_thread.name == "jv-ui-stall-monitor"
    assert watchdog.is_active

    watchdog.stop()

    assert not watchdog.is_active
    qtbot.waitUntil(lambda: not watchdog.monitor_is_alive)
    assert watchdog.monitor_thread is None
    assert not watchdog.monitor_is_alive
    assert not monitor_thread.is_alive()


def test_blocked_monitor_thread_is_retained_and_not_duplicated(
    qtbot,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
    caplog,  # type: ignore[no-untyped-def]
) -> None:
    release_monitor = Event()
    release_restarted_monitor = Event()
    restarted_monitor_entered = Event()
    monitor_run_count = 0
    watchdog = QtEventLoopStallWatchdog(
        interval_ms=10,
        stall_threshold_ms=10_000,
        dump_stacks=True,
        enabled=False,
    )

    def blocked_monitor() -> None:
        nonlocal monitor_run_count
        monitor_run_count += 1
        if monitor_run_count == 1:
            release_monitor.wait(timeout=5.0)
            return
        restarted_monitor_entered.set()
        release_restarted_monitor.wait(timeout=5.0)

    monkeypatch.setattr(watchdog, "_monitor_heartbeat", blocked_monitor)

    watchdog.start()
    qtbot.waitUntil(lambda: watchdog.monitor_is_alive)
    original_monitor = watchdog.monitor_thread
    assert original_monitor is not None
    try:

        def forbidden_gui_join(*_args, **_kwargs) -> None:  # type: ignore[no-untyped-def]
            raise AssertionError("Stopping diagnostics must never wait on the GUI thread")

        with monkeypatch.context() as patch:
            patch.setattr(original_monitor, "join", forbidden_gui_join)
            watchdog.stop()
            assert watchdog.monitor_thread is original_monitor
            assert watchdog.monitor_is_alive

        with caplog.at_level(logging.WARNING, logger=PERFORMANCE_LOGGER):
            watchdog.start()
            assert watchdog.monitor_thread is original_monitor
            assert watchdog.monitor_is_alive
            assert not watchdog.is_active

        messages = tuple(record.getMessage() for record in caplog.records)
        assert any("restart deferred" in message for message in messages)

        release_monitor.set()
        original_monitor.join(timeout=2.0)
        assert not original_monitor.is_alive()
        watchdog.start()
        assert restarted_monitor_entered.wait(timeout=2.0)
        assert watchdog.monitor_thread is not original_monitor
        assert watchdog.monitor_is_alive
        assert watchdog.is_active
    finally:
        release_monitor.set()
        release_restarted_monitor.set()
        original_monitor.join(timeout=2.0)
        watchdog.stop()

    qtbot.waitUntil(lambda: not watchdog.monitor_is_alive)
    assert watchdog.monitor_thread is None
    assert not watchdog.monitor_is_alive


def test_named_active_operation_is_visible_cross_thread() -> None:
    operation_started = Event()
    release_operation = Event()

    def run_named_operation() -> None:
        with measure_performance(
            "selection_update",
            log_level=logging.DEBUG,
            selected=18,
        ):
            operation_started.set()
            release_operation.wait(timeout=2.0)

    worker = Thread(target=run_named_operation, name="named-operation-test")
    worker.start()
    try:
        assert operation_started.wait(timeout=2.0)
        assert worker.ident is not None
        active = active_operation(worker.ident)
        assert active is not None
        assert active.name == "selection_update"
        assert active.thread_id == worker.ident
        assert dict(active.fields) == {"selected": 18}
    finally:
        release_operation.set()
        worker.join(timeout=2.0)

    assert not worker.is_alive()
    assert worker.ident is not None
    assert active_operation(worker.ident) is None


def test_stack_dumps_are_logged_with_faulthandler_and_rate_limited(
    qtbot,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
    caplog,  # type: ignore[no-untyped-def]
) -> None:
    del qtbot
    sample_times = iter((1.0, 2.0, 7.0))
    watchdog = QtEventLoopStallWatchdog(
        interval_ms=100,
        stall_threshold_ms=750,
        stack_dump_rate_limit_ms=5_000,
        dump_stacks=True,
        enabled=False,
        clock=lambda: next(sample_times),
    )
    watchdog._heartbeat_at = 0.0
    watchdog._monitor_stop = _ScriptedStopEvent(False, False, False, True)  # type: ignore[assignment]
    monkeypatch.setattr(
        watchdog,
        "_operation_for_stall",
        lambda _now: ("canvas_resize", ()),
    )
    dump_calls: list[bool] = []

    def fake_dump_traceback(*, file, all_threads: bool) -> None:  # type: ignore[no-untyped-def]
        dump_calls.append(all_threads)
        file.write(b"deterministic faulthandler stack")

    monkeypatch.setattr(
        "jv_curve_analyzer.services.performance_monitor.faulthandler.dump_traceback",
        fake_dump_traceback,
    )

    class FakeDiagnosticThread:
        def __init__(
            self,
            name: str,
            *,
            ident: int,
            native_id: int,
            alive: bool,
            daemon: bool,
        ) -> None:
            self.name = name
            self.ident = ident
            self.native_id = native_id
            self._alive = alive
            self.daemon = daemon

        def is_alive(self) -> bool:
            return self._alive

    monkeypatch.setattr(
        "jv_curve_analyzer.services.performance_monitor.enumerate_threads",
        lambda: (
            FakeDiagnosticThread(
                "zeta-worker",
                ident=202,
                native_id=302,
                alive=False,
                daemon=True,
            ),
            FakeDiagnosticThread(
                "alpha-worker",
                ident=101,
                native_id=301,
                alive=True,
                daemon=False,
            ),
        ),
    )

    with caplog.at_level(logging.WARNING, logger=PERFORMANCE_LOGGER):
        watchdog._monitor_heartbeat()

    messages = tuple(record.getMessage() for record in caplog.records)
    stall_messages = tuple(
        message for message in messages if message.startswith("[UI_STALL] delay_ms=")
    )
    stack_messages = tuple(
        message for message in messages if message.startswith("[UI_STALL] stack_dump=")
    )
    thread_map_messages = tuple(
        message for message in messages if message.startswith("[UI_STALL] python_threads=")
    )
    assert len(stall_messages) == 2
    assert all("operation=canvas_resize" in message for message in stall_messages)
    assert len(thread_map_messages) == 2
    assert all(
        "name='alpha-worker' ident=101 native_id=301 alive=true daemon=false" in message
        for message in thread_map_messages
    )
    assert all(
        "name='zeta-worker' ident=202 native_id=302 alive=false daemon=true" in message
        for message in thread_map_messages
    )
    assert all(
        message.index("name='alpha-worker'") < message.index("name='zeta-worker'")
        for message in thread_map_messages
    )
    assert len(stack_messages) == 2
    assert all("deterministic faulthandler stack" in message for message in stack_messages)
    thread_map_positions = tuple(
        index
        for index, message in enumerate(messages)
        if message.startswith("[UI_STALL] python_threads=")
    )
    stack_positions = tuple(
        index
        for index, message in enumerate(messages)
        if message.startswith("[UI_STALL] stack_dump=")
    )
    assert all(
        thread_map_position < stack_position
        for thread_map_position, stack_position in zip(
            thread_map_positions,
            stack_positions,
            strict=True,
        )
    )
    assert dump_calls == [True, True]


def test_watchdog_rejects_nonpositive_configuration(qtbot) -> None:  # type: ignore[no-untyped-def]
    del qtbot
    with pytest.raises(ValueError, match="interval"):
        QtEventLoopStallWatchdog(interval_ms=0, enabled=False)
    with pytest.raises(ValueError, match="threshold"):
        QtEventLoopStallWatchdog(stall_threshold_ms=0, enabled=False)
    with pytest.raises(ValueError, match="summary"):
        QtEventLoopStallWatchdog(health_summary_interval_ms=0, enabled=False)


def test_analysis_boundaries_emit_named_performance_measurements(
    caplog,  # type: ignore[no-untyped-def]
) -> None:
    with caplog.at_level(logging.INFO, logger=PERFORMANCE_LOGGER):
        record = analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
        records = AnalysisService().analyze_folder(
            REFERENCE_CURVE.parent,
            pixel_area_cm2=0.049,
        )

    assert record.is_plottable
    assert records
    messages = tuple(record.getMessage() for record in caplog.records)
    for operation in (
        "csv_parsing",
        "curve_processing",
        "metric_calculation",
        "qc_processing",
        "folder_discovery",
        "analyze_batch",
    ):
        assert any(f"[PERF] {operation}" in message for message in messages)


def test_idle_event_ring_is_bounded_but_counts_dropped_history() -> None:
    try:
        configure_idle_diagnostics(True, event_limit=3)
        for index in range(5):
            record_idle_event("bounded_probe", index=index)

        events = recent_idle_events()
        snapshot = idle_diagnostic_snapshot()

        assert tuple(event.sequence for event in events) == (3, 4, 5)
        assert tuple(dict(event.fields)["index"] for event in events) == (2, 3, 4)
        assert idle_event_counts()["bounded_probe"] == 5
        assert snapshot["event_count"] == 3
        assert snapshot["events_dropped"] == 2
        formatted = format_recent_idle_events()
        assert "seq=3 event=bounded_probe" in formatted
        assert "seq=5 event=bounded_probe" in formatted
    finally:
        configure_idle_diagnostics(False)


def test_idle_snapshot_tracks_heartbeat_draw_settings_filesystem_and_workers() -> None:
    try:
        configure_idle_diagnostics(True, event_limit=30)
        mark_ui_heartbeat(125.0)
        with measure_performance("canvas_draw", log_level=logging.DEBUG):
            pass
        with measure_performance("settings_save", log_level=logging.DEBUG):
            pass
        record_idle_event("filesystem_model_event", signal="rowsInserted")
        record_idle_event("worker_start", request_id=1)
        record_idle_event("worker_result", request_id=1)
        record_idle_event("worker_end", request_id=1)

        snapshot = idle_diagnostic_snapshot()

        assert snapshot["last_heartbeat_delay_ms"] == 125.0
        assert snapshot["longest_heartbeat_delay_ms"] == 125.0
        assert snapshot["draw_count"] == 1
        assert snapshot["settings_save_count"] == 1
        assert snapshot["filesystem_event_count"] == 1
        assert snapshot["worker_start_count"] == 1
        assert snapshot["worker_result_count"] == 1
        assert snapshot["worker_end_count"] == 1
    finally:
        configure_idle_diagnostics(False)


def test_native_process_snapshot_does_not_hold_the_idle_event_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native_probe_entered = Event()
    release_native_probe = Event()
    event_recorded = Event()
    snapshot_finished = Event()

    def blocked_process_thread_count() -> int:
        native_probe_entered.set()
        release_native_probe.wait(timeout=2.0)
        return 7

    monkeypatch.setattr(
        "jv_curve_analyzer.services.performance_monitor._process_thread_count",
        blocked_process_thread_count,
    )
    configure_idle_diagnostics(True)

    def take_snapshot() -> None:
        idle_diagnostic_snapshot()
        snapshot_finished.set()

    snapshot_thread = Thread(target=take_snapshot, name="blocked-native-snapshot")
    snapshot_thread.start()
    try:
        assert native_probe_entered.wait(timeout=1.0)
        recorder = Thread(
            target=lambda: (
                record_idle_event("lock_probe"),
                event_recorded.set(),
            ),
            name="idle-event-recorder",
        )
        recorder.start()
        assert event_recorded.wait(timeout=0.5)
        recorder.join(timeout=1.0)
    finally:
        release_native_probe.set()
        snapshot_thread.join(timeout=2.0)
        configure_idle_diagnostics(False)

    assert snapshot_finished.is_set()


def test_idle_main_window_debounce_timers_settle_without_repeat_sync(
    qtbot,  # type: ignore[no-untyped-def]
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = QSettings(str(tmp_path / "idle-timers.ini"), QSettings.Format.IniFormat)
    settings.clear()
    window = MainWindow(settings=settings, diagnostics=False)
    qtbot.addWidget(window)
    window.resize(1400, 850)
    window.show()
    qtbot.wait(SETTINGS_SAVE_DEBOUNCE_MS + RESIZE_DRAW_DEBOUNCE_MS + 200)
    sync_calls: list[object] = []
    monkeypatch.setattr(window.settings_service, "sync", lambda: sync_calls.append(object()))

    try:
        configure_idle_diagnostics(True, event_limit=50)
        qtbot.wait(SETTINGS_SAVE_DEBOUNCE_MS + 200)
        snapshot = idle_diagnostic_snapshot()

        for timer in (
            window.scan_debounce_timer,
            window.selection_preview_timer,
            window.settings_save_timer,
            window.detail_panel.plot_widget.canvas.resize_draw_timer,
            window.detail_panel.overlay_plot_widget.canvas.resize_draw_timer,
        ):
            assert timer.isSingleShot()
            assert not timer.isActive()
        assert not window.ui_stall_watchdog.is_active
        assert sync_calls == []
        assert snapshot["draw_count"] == 0
        assert snapshot["settings_save_count"] == 0
        assert snapshot["worker_start_count"] == 0
        assert snapshot["worker_result_count"] == 0
        assert snapshot["worker_end_count"] == 0
    finally:
        configure_idle_diagnostics(False)
        window.close()
