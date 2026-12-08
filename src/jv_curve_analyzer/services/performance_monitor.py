"""Lightweight operation timing and development event-loop stall diagnostics."""

from __future__ import annotations

import ctypes
import faulthandler
import logging
import os
import tempfile
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from ctypes import wintypes
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import wraps
from threading import (
    Event,
    RLock,
    Thread,
    active_count,
    current_thread,
    get_ident,
)
from threading import enumerate as enumerate_threads
from time import perf_counter, process_time
from typing import TYPE_CHECKING, Final, ParamSpec, TypeVar, cast

if TYPE_CHECKING:
    from PySide6.QtCore import QObject, QTimer

logger = logging.getLogger(__name__)

DIAGNOSTICS_ENV: Final = "JV_CURVE_ANALYZER_DIAGNOSTICS"
PERFORMANCE_DEBUG_ENV: Final = "JV_CURVE_ANALYZER_PERFORMANCE_DEBUG"
DEFAULT_WATCHDOG_INTERVAL_MS: Final = 100
DEFAULT_STALL_THRESHOLD_MS: Final = 750
DEFAULT_STACK_DUMP_RATE_LIMIT_MS: Final = 5_000
DEFAULT_HEALTH_SUMMARY_INTERVAL_MS: Final = 60_000
RECENT_OPERATION_MAX_AGE_MS: Final = 2_000
RECENT_OPERATION_THREAD_LIMIT: Final = 128
DEFAULT_IDLE_EVENT_LIMIT: Final = 200
USER_IDLE_THRESHOLD_MS: Final = 2_000

type PerformanceValue = str | int | float | bool | None
P = ParamSpec("P")
R = TypeVar("R")


@dataclass(frozen=True, slots=True)
class ActiveOperation:
    """Immutable snapshot of an operation currently running on this thread."""

    name: str
    started_at: float
    fields: tuple[tuple[str, PerformanceValue], ...]
    thread_id: int


@dataclass(frozen=True, slots=True)
class PerformanceSample:
    """Immutable result retained for diagnostics after an operation finishes."""

    name: str
    elapsed_ms: float
    completed_at: float
    fields: tuple[tuple[str, PerformanceValue], ...]
    thread_id: int
    failed: bool = False


@dataclass(frozen=True, slots=True)
class IdleDiagnosticEvent:
    """One compact metadata-only event retained for stall reconstruction."""

    sequence: int
    timestamp_utc: str
    monotonic_at: float
    name: str
    thread_name: str
    fields: tuple[tuple[str, PerformanceValue], ...]


class PerformanceMeasurement:
    """Mutable fields for one active timing context."""

    def __init__(
        self,
        name: str,
        fields: dict[str, PerformanceValue],
        *,
        clock: Callable[[], float],
    ) -> None:
        normalized_name = name.strip()
        if not normalized_name:
            raise ValueError("Performance operation name cannot be empty")
        self.name = normalized_name
        self.started_at = clock()
        self.thread_id = get_ident()
        self._clock = clock
        self._fields = dict(fields)

    @property
    def elapsed_ms(self) -> float:
        """Return elapsed milliseconds without completing the measurement."""
        return max(0.0, (self._clock() - self.started_at) * 1_000.0)

    def add_fields(self, **fields: PerformanceValue) -> None:
        """Attach result metadata that was not known when the operation began."""
        self._fields.update(fields)

    def snapshot(self) -> ActiveOperation:
        """Return the current immutable operation state."""
        return ActiveOperation(
            name=self.name,
            started_at=self.started_at,
            fields=_ordered_fields(self._fields),
            thread_id=self.thread_id,
        )


_current_measurement: ContextVar[PerformanceMeasurement | None] = ContextVar(
    "jv_curve_analyzer_current_performance_measurement",
    default=None,
)
_recent_samples: dict[int, PerformanceSample] = {}
_recent_samples_lock = RLock()
_active_measurements: dict[int, list[PerformanceMeasurement]] = {}
_active_measurements_lock = RLock()
_idle_diagnostics_lock = RLock()
_idle_diagnostics_enabled = False
_idle_trace_callbacks = False
_idle_events: deque[IdleDiagnosticEvent] = deque(maxlen=DEFAULT_IDLE_EVENT_LIMIT)
_idle_event_sequence = 0
_idle_event_counts: dict[str, int] = {}
_idle_started_at: float | None = None
_idle_cpu_started_at: float | None = None
_idle_rss_started_bytes: int | None = None
_idle_owner_thread_id: int | None = None
_last_user_input_at: float | None = None
_last_heartbeat_at: float | None = None
_last_heartbeat_delay_ms = 0.0
_longest_heartbeat_delay_ms = 0.0
_last_plot_render_at: float | None = None
_last_settings_save_at: float | None = None
_last_filesystem_event_at: float | None = None
_last_worker_result_at: float | None = None


def configure_idle_diagnostics(
    enabled: bool,
    *,
    trace_callbacks: bool = False,
    event_limit: int = DEFAULT_IDLE_EVENT_LIMIT,
) -> None:
    """Enable or reset the bounded idle event/state recorder."""
    if event_limit <= 0:
        raise ValueError("Idle diagnostic event limit must be positive")
    now = perf_counter()
    with _idle_diagnostics_lock:
        global _idle_diagnostics_enabled
        global _idle_trace_callbacks
        global _idle_events
        global _idle_event_sequence
        global _idle_event_counts
        global _idle_started_at
        global _idle_cpu_started_at
        global _idle_rss_started_bytes
        global _idle_owner_thread_id
        global _last_user_input_at
        global _last_heartbeat_at
        global _last_heartbeat_delay_ms
        global _longest_heartbeat_delay_ms
        global _last_plot_render_at
        global _last_settings_save_at
        global _last_filesystem_event_at
        global _last_worker_result_at

        _idle_diagnostics_enabled = bool(enabled)
        _idle_trace_callbacks = bool(enabled and trace_callbacks)
        _idle_events = deque(maxlen=event_limit)
        _idle_event_sequence = 0
        _idle_event_counts = {}
        _idle_started_at = now if enabled else None
        _idle_cpu_started_at = process_time() if enabled else None
        _idle_rss_started_bytes = _process_rss_bytes() if enabled else None
        _idle_owner_thread_id = get_ident() if enabled else None
        _last_user_input_at = now if enabled else None
        _last_heartbeat_at = None
        _last_heartbeat_delay_ms = 0.0
        _longest_heartbeat_delay_ms = 0.0
        _last_plot_render_at = None
        _last_settings_save_at = None
        _last_filesystem_event_at = None
        _last_worker_result_at = None


def idle_diagnostics_enabled() -> bool:
    with _idle_diagnostics_lock:
        return _idle_diagnostics_enabled


def record_idle_event(name: str, **fields: PerformanceValue) -> None:
    """Record one safe metadata event and optionally emit trace-mode logging."""
    normalized_name = name.strip()
    if not normalized_name:
        raise ValueError("Idle diagnostic event name cannot be empty")
    now = perf_counter()
    event: IdleDiagnosticEvent | None = None
    trace_callbacks = False
    with _idle_diagnostics_lock:
        if not _idle_diagnostics_enabled:
            return
        global _idle_event_sequence
        global _last_plot_render_at
        global _last_settings_save_at
        global _last_filesystem_event_at
        global _last_worker_result_at

        _idle_event_sequence += 1
        ordered_fields = _ordered_fields(fields)
        event = IdleDiagnosticEvent(
            sequence=_idle_event_sequence,
            timestamp_utc=datetime.now(UTC).isoformat(timespec="milliseconds"),
            monotonic_at=now,
            name=normalized_name,
            thread_name=current_thread().name,
            fields=ordered_fields,
        )
        _idle_events.append(event)
        count_key = normalized_name
        operation = fields.get("operation")
        if normalized_name == "operation_end" and isinstance(operation, str):
            count_key = f"{normalized_name}:{operation}"
            if operation == "canvas_draw":
                _last_plot_render_at = now
            elif operation == "settings_save":
                _last_settings_save_at = now
        elif normalized_name.startswith("filesystem_"):
            _last_filesystem_event_at = now
        elif normalized_name == "worker_result":
            _last_worker_result_at = now
        _idle_event_counts[count_key] = _idle_event_counts.get(count_key, 0) + 1
        trace_callbacks = _idle_trace_callbacks

    if event is not None and trace_callbacks:
        field_text = _format_fields(event.fields)
        suffix = f" {field_text}" if field_text else ""
        logger.info(
            "[IDLE_EVENT] seq=%s event=%s thread=%s%s",
            event.sequence,
            event.name,
            event.thread_name,
            suffix,
        )


def mark_user_input() -> None:
    """Update the monotonic input marker without adding high-volume events."""
    with _idle_diagnostics_lock:
        if not _idle_diagnostics_enabled:
            return
        global _last_user_input_at
        _last_user_input_at = perf_counter()


def mark_ui_heartbeat(delay_ms: float) -> None:
    """Update cheap heartbeat state without logging each repeating tick."""
    now = perf_counter()
    with _idle_diagnostics_lock:
        if not _idle_diagnostics_enabled:
            return
        global _last_heartbeat_at
        global _last_heartbeat_delay_ms
        global _longest_heartbeat_delay_ms
        _last_heartbeat_at = now
        _last_heartbeat_delay_ms = max(0.0, float(delay_ms))
        _longest_heartbeat_delay_ms = max(
            _longest_heartbeat_delay_ms,
            _last_heartbeat_delay_ms,
        )


def recent_idle_events() -> tuple[IdleDiagnosticEvent, ...]:
    with _idle_diagnostics_lock:
        return tuple(_idle_events)


def idle_diagnostic_snapshot() -> dict[str, PerformanceValue]:
    """Return a thread-safe summary suitable for logs and soak reports."""
    now = perf_counter()
    rss_now = _process_rss_bytes()
    process_thread_count_now = _process_thread_count()
    owner_operation = (
        active_operation(_idle_owner_thread_id) if _idle_owner_thread_id is not None else None
    )
    with _idle_diagnostics_lock:
        started_at = _idle_started_at
        cpu_started_at = _idle_cpu_started_at
        rss_started = _idle_rss_started_bytes
        user_input_at = _last_user_input_at
        snapshot: dict[str, PerformanceValue] = {
            "enabled": _idle_diagnostics_enabled,
            "elapsed_s": (max(0.0, now - started_at) if started_at is not None else 0.0),
            "cpu_time_s": (
                max(0.0, process_time() - cpu_started_at) if cpu_started_at is not None else 0.0
            ),
            "python_thread_count": active_count(),
            "process_thread_count": process_thread_count_now,
            "event_count": len(_idle_events),
            "events_dropped": max(0, _idle_event_sequence - len(_idle_events)),
            "idle": (
                user_input_at is None or (now - user_input_at) * 1_000.0 >= USER_IDLE_THRESHOLD_MS
            ),
            "current_operation": (owner_operation.name if owner_operation is not None else "none"),
            "last_user_input_age_ms": _age_ms(now, user_input_at),
            "last_heartbeat_age_ms": _age_ms(now, _last_heartbeat_at),
            "last_heartbeat_delay_ms": _last_heartbeat_delay_ms,
            "longest_heartbeat_delay_ms": _longest_heartbeat_delay_ms,
            "last_plot_render_age_ms": _age_ms(now, _last_plot_render_at),
            "last_settings_save_age_ms": _age_ms(now, _last_settings_save_at),
            "last_filesystem_event_age_ms": _age_ms(now, _last_filesystem_event_at),
            "last_worker_result_age_ms": _age_ms(now, _last_worker_result_at),
            "draw_count": _idle_event_counts.get("operation_end:canvas_draw", 0),
            "settings_save_count": _idle_event_counts.get(
                "operation_end:settings_save",
                0,
            ),
            "filesystem_event_count": sum(
                count for key, count in _idle_event_counts.items() if key.startswith("filesystem_")
            ),
            "worker_start_count": _idle_event_counts.get("worker_start", 0),
            "worker_result_count": _idle_event_counts.get("worker_result", 0),
            "worker_end_count": _idle_event_counts.get("worker_end", 0),
            "rss_bytes": rss_now,
            "rss_delta_bytes": (
                rss_now - rss_started if rss_now is not None and rss_started is not None else None
            ),
        }
        return snapshot


def idle_event_counts() -> dict[str, int]:
    with _idle_diagnostics_lock:
        return dict(_idle_event_counts)


def format_recent_idle_events() -> str:
    events = recent_idle_events()
    if not events:
        return "(no recorded events)"
    lines: list[str] = []
    for event in events:
        fields = _format_fields(event.fields)
        suffix = f" {fields}" if fields else ""
        lines.append(
            f"{event.timestamp_utc} seq={event.sequence} "
            f"event={event.name} thread={event.thread_name}{suffix}"
        )
    return "\n".join(lines)


def log_idle_trace_summary(*, reason: str = "complete") -> dict[str, PerformanceValue]:
    """Log a finite trace summary and its bounded recent-event buffer."""
    snapshot = idle_diagnostic_snapshot()
    logger.info(
        "[IDLE_TRACE] reason=%s %s",
        reason,
        _format_fields(tuple(sorted(snapshot.items()))),
    )
    counts = idle_event_counts()
    logger.info(
        "[IDLE_TRACE] event_counts=%s",
        ",".join(f"{key}:{value}" for key, value in sorted(counts.items())) or "none",
    )
    logger.info("[IDLE_TRACE] recent_events=\n%s", format_recent_idle_events())
    _flush_log_handlers()
    return snapshot


def trace_idle_callback(
    callback_name: str,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Decorate a timer/deferred callback with bounded start/end events."""

    def decorate(callback: Callable[P, R]) -> Callable[P, R]:
        @wraps(callback)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            record_idle_event("timer_callback_start", callback=callback_name)
            try:
                return callback(*args, **kwargs)
            finally:
                record_idle_event("timer_callback_end", callback=callback_name)

        return wrapped

    return decorate


@contextmanager
def measure_performance(
    operation: str,
    *,
    log_level: int = logging.INFO,
    clock: Callable[[], float] = perf_counter,
    **fields: PerformanceValue,
) -> Iterator[PerformanceMeasurement]:
    """Measure one operation, log a stable ``[PERF]`` line, and retain its result.

    The context never suppresses failures. Failed operations are timed and marked so
    diagnostics remain useful without changing the caller's error behavior.
    """
    measurement = PerformanceMeasurement(operation, fields, clock=clock)
    record_idle_event("operation_start", operation=measurement.name)
    token = _current_measurement.set(measurement)
    with _active_measurements_lock:
        _active_measurements.setdefault(measurement.thread_id, []).append(measurement)
    failed = False
    try:
        yield measurement
    except BaseException:
        failed = True
        raise
    finally:
        elapsed_ms = measurement.elapsed_ms
        sample = PerformanceSample(
            name=measurement.name,
            elapsed_ms=elapsed_ms,
            completed_at=clock(),
            fields=measurement.snapshot().fields,
            thread_id=measurement.thread_id,
            failed=failed,
        )
        with _recent_samples_lock:
            _recent_samples.pop(sample.thread_id, None)
            _recent_samples[sample.thread_id] = sample
            while len(_recent_samples) > RECENT_OPERATION_THREAD_LIMIT:
                _recent_samples.pop(next(iter(_recent_samples)))
        with _active_measurements_lock:
            active_stack = _active_measurements.get(measurement.thread_id)
            if active_stack is not None:
                if active_stack and active_stack[-1] is measurement:
                    active_stack.pop()
                else:
                    active_stack[:] = [
                        active for active in active_stack if active is not measurement
                    ]
                if not active_stack:
                    _active_measurements.pop(measurement.thread_id, None)
        _current_measurement.reset(token)
        record_idle_event(
            "operation_end",
            operation=sample.name,
            elapsed_ms=sample.elapsed_ms,
            failed=sample.failed,
        )
        logger.log(log_level, _performance_log_message(sample))


def current_operation() -> ActiveOperation | None:
    """Return the active operation on the calling thread, when one exists."""
    measurement = _current_measurement.get()
    return measurement.snapshot() if measurement is not None else None


def active_operation(thread_id: int) -> ActiveOperation | None:
    """Return the innermost active operation for another named thread."""
    with _active_measurements_lock:
        active_stack = _active_measurements.get(thread_id)
        if not active_stack:
            return None
        return active_stack[-1].snapshot()


def recent_operation(thread_id: int | None = None) -> PerformanceSample | None:
    """Return the most recently completed operation for one thread."""
    requested_thread = get_ident() if thread_id is None else thread_id
    with _recent_samples_lock:
        return _recent_samples.get(requested_thread)


def performance_debug_enabled() -> bool:
    """Return whether opt-in diagnostics or debug logging enables monitoring."""
    for variable_name in (DIAGNOSTICS_ENV, PERFORMANCE_DEBUG_ENV):
        configured = os.environ.get(variable_name)
        if configured is not None:
            return configured.strip().casefold() in {"1", "true", "yes", "on"}
    return logging.getLogger().isEnabledFor(logging.DEBUG)


class QtEventLoopStallWatchdog:
    """Monitor a Qt heartbeat and optionally dump stacks from a Python thread."""

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        interval_ms: int = DEFAULT_WATCHDOG_INTERVAL_MS,
        stall_threshold_ms: int = DEFAULT_STALL_THRESHOLD_MS,
        stack_dump_rate_limit_ms: int = DEFAULT_STACK_DUMP_RATE_LIMIT_MS,
        health_summary_interval_ms: int = DEFAULT_HEALTH_SUMMARY_INTERVAL_MS,
        dump_stacks: bool = False,
        enabled: bool | None = None,
        clock: Callable[[], float] = perf_counter,
    ) -> None:
        if interval_ms <= 0:
            raise ValueError("Watchdog interval must be positive")
        if stall_threshold_ms <= 0:
            raise ValueError("Stall threshold must be positive")
        if stack_dump_rate_limit_ms <= 0:
            raise ValueError("Stack-dump rate limit must be positive")
        if health_summary_interval_ms <= 0:
            raise ValueError("Health-summary interval must be positive")

        from PySide6.QtCore import QTimer

        self.interval_ms = int(interval_ms)
        self.stall_threshold_ms = int(stall_threshold_ms)
        self.stack_dump_rate_limit_ms = int(stack_dump_rate_limit_ms)
        self.health_summary_interval_ms = int(health_summary_interval_ms)
        self.dump_stacks = bool(dump_stacks)
        self._clock = clock
        self._thread_id = get_ident()
        self._expected_tick: float | None = None
        self._heartbeat_at: float | None = None
        self._last_stack_dump_at: float | None = None
        self._last_stall_report_at: float | None = None
        self._last_health_summary_at: float | None = None
        self._monitor_stop = Event()
        self._monitor_thread: Thread | None = None
        self._timer: QTimer = QTimer(parent)
        self._timer.setObjectName("ui_stall_watchdog_timer")
        self._timer.setInterval(self.interval_ms)
        self._timer.timeout.connect(self.check_now)
        if performance_debug_enabled() if enabled is None else enabled:
            self.start()

    @property
    def timer(self) -> QTimer:
        """Expose the owned timer for lifecycle inspection and focused tests."""
        return self._timer

    @property
    def is_active(self) -> bool:
        return self._timer.isActive()

    @property
    def monitor_thread(self) -> Thread | None:
        """Expose the diagnostics thread for lifecycle verification."""
        if self._monitor_thread is not None and not self._monitor_thread.is_alive():
            self._monitor_thread = None
        return self._monitor_thread

    @property
    def monitor_is_alive(self) -> bool:
        thread = self.monitor_thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        """Begin monitoring from a fresh expected tick."""
        if self._timer.isActive():
            return
        if self.dump_stacks:
            existing_monitor = self._monitor_thread
            if existing_monitor is not None and existing_monitor.is_alive():
                logger.warning(
                    "UI stall monitor restart deferred because the previous "
                    "diagnostic thread has not stopped"
                )
                return
            self._monitor_thread = None
        if not idle_diagnostics_enabled():
            configure_idle_diagnostics(True)
        now = self._clock()
        self._expected_tick = now + (self.interval_ms / 1_000.0)
        self._heartbeat_at = now
        self._last_stack_dump_at = None
        self._last_stall_report_at = None
        self._last_health_summary_at = now
        self._timer.start()
        if self.dump_stacks:
            self._monitor_stop.clear()
            self._monitor_thread = Thread(
                target=self._monitor_heartbeat,
                name="jv-ui-stall-monitor",
                daemon=True,
            )
            self._monitor_thread.start()

    def stop(self) -> None:
        """Stop monitoring and discard the previous timing baseline."""
        self._timer.stop()
        self._expected_tick = None
        self._heartbeat_at = None
        self._last_stall_report_at = None
        self._last_health_summary_at = None
        self._monitor_stop.set()
        thread = self._monitor_thread
        if thread is None or not thread.is_alive():
            self._monitor_thread = None
        else:
            logger.debug(
                "UI stall monitor stop requested; retaining its lifecycle reference "
                "until the daemon observer exits without waiting on the GUI thread"
            )

    def check_now(self) -> float:
        """Check timer lateness now and return the non-negative delay in milliseconds."""
        now = self._clock()
        expected = self._expected_tick
        self._expected_tick = now + (self.interval_ms / 1_000.0)
        self._heartbeat_at = now
        if expected is None:
            mark_ui_heartbeat(0.0)
            return 0.0

        delay_ms = max(0.0, (now - expected) * 1_000.0)
        mark_ui_heartbeat(delay_ms)
        if delay_ms >= self.stall_threshold_ms:
            last_report = self._last_stall_report_at
            # The observer normally reports while the UI is blocked. Retain the
            # original timer-based recovery report as a race-safe fallback when
            # that Python thread did not run before the delayed Qt tick resumed.
            if last_report is None or last_report < expected:
                self._last_stall_report_at = now
                self._log_stall(delay_ms, now, include_stack_dump=False)
        return delay_ms

    def _log_periodic_health_summary(self, now: float) -> None:
        previous = self._last_health_summary_at
        if previous is None:
            self._last_health_summary_at = now
            return
        if (now - previous) * 1_000.0 < self.health_summary_interval_ms:
            return
        self._last_health_summary_at = now
        snapshot = idle_diagnostic_snapshot()
        logger.info(
            "[IDLE_HEALTH] %s",
            _format_fields(tuple(sorted(snapshot.items()))),
        )

    def _monitor_heartbeat(self) -> None:
        interval_seconds = self.interval_ms / 1_000.0
        while not self._monitor_stop.wait(interval_seconds):
            now = self._clock()
            self._log_periodic_health_summary(now)
            heartbeat_at = self._heartbeat_at
            if heartbeat_at is None:
                continue
            delay_ms = max(0.0, (now - heartbeat_at) * 1_000.0)
            if delay_ms < self.stall_threshold_ms:
                continue
            last_dump = self._last_stack_dump_at
            if (
                last_dump is not None
                and (now - last_dump) * 1_000.0 < self.stack_dump_rate_limit_ms
            ):
                continue
            self._last_stack_dump_at = now
            self._last_stall_report_at = now
            self._log_stall(delay_ms, now, include_stack_dump=True)

    def _log_stall(
        self,
        delay_ms: float,
        now: float,
        *,
        include_stack_dump: bool,
    ) -> None:
        operation, fields = self._operation_for_stall(now)
        field_text = _format_fields(fields)
        suffix = f" {field_text}" if field_text else ""
        logger.warning(
            "[UI_STALL] delay_ms=%.1f operation=%s%s",
            delay_ms,
            operation,
            suffix,
        )
        state = idle_diagnostic_snapshot()
        logger.warning(
            "[UI_STALL] state=%s",
            _format_fields(tuple(sorted(state.items()))),
        )
        logger.warning("[UI_STALL] recent_events=\n%s", format_recent_idle_events())
        if include_stack_dump:
            logger.warning("[UI_STALL] python_threads=%s", _format_python_thread_map())
            logger.warning("[UI_STALL] stack_dump=\n%s", _dump_python_thread_stacks())
        _flush_log_handlers()

    def _operation_for_stall(
        self,
        now: float,
    ) -> tuple[str, tuple[tuple[str, PerformanceValue], ...]]:
        active = active_operation(self._thread_id)
        if active is not None:
            return active.name, active.fields

        recent = recent_operation(self._thread_id)
        if recent is None:
            return "unknown", ()
        age_ms = max(0.0, (now - recent.completed_at) * 1_000.0)
        if age_ms > RECENT_OPERATION_MAX_AGE_MS:
            return "unknown", ()
        return recent.name, recent.fields


def _format_python_thread_map() -> str:
    """Return stable scheduler metadata that maps Python thread names to IDs."""
    snapshots = tuple(
        (
            thread.name,
            thread.ident,
            thread.native_id,
            thread.is_alive(),
            thread.daemon,
        )
        for thread in enumerate_threads()
    )
    ordered = sorted(
        snapshots,
        key=lambda snapshot: (
            snapshot[0],
            snapshot[1] is None,
            snapshot[1] if snapshot[1] is not None else -1,
            snapshot[2] is None,
            snapshot[2] if snapshot[2] is not None else -1,
        ),
    )
    if not ordered:
        return "(no Python threads enumerated)"
    return " | ".join(
        " ".join(
            (
                f"name={name!r}",
                f"ident={_format_value(ident)}",
                f"native_id={_format_value(native_id)}",
                f"alive={_format_value(alive)}",
                f"daemon={_format_value(daemon)}",
            )
        )
        for name, ident, native_id, alive, daemon in ordered
    )


def _dump_python_thread_stacks() -> str:
    """Capture faulthandler's all-thread dump as one log payload."""
    try:
        with tempfile.TemporaryFile(mode="w+b") as stack_file:
            faulthandler.dump_traceback(file=stack_file, all_threads=True)
            stack_file.seek(0)
            stack_dump = stack_file.read().decode("utf-8", errors="replace").strip()
    except (OSError, RuntimeError, ValueError) as error:
        return f"faulthandler stack capture failed: {error}"
    return stack_dump or "faulthandler produced an empty stack dump"


def _performance_log_message(sample: PerformanceSample) -> str:
    fields = list(sample.fields)
    if sample.failed:
        fields.append(("failed", True))
    field_text = _format_fields(tuple(fields))
    suffix = f" {field_text}" if field_text else ""
    return f"[PERF] {sample.name}{suffix} elapsed_ms={sample.elapsed_ms:.1f}"


def _ordered_fields(
    fields: dict[str, PerformanceValue],
) -> tuple[tuple[str, PerformanceValue], ...]:
    return tuple(sorted(fields.items()))


def _format_fields(fields: tuple[tuple[str, PerformanceValue], ...]) -> str:
    return " ".join(f"{key}={_format_value(value)}" for key, value in fields)


def _format_value(value: PerformanceValue) -> str:
    if value is None:
        return "none"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return f"{value:.6g}"
    text = str(value)
    if any(character.isspace() for character in text) or "=" in text:
        return repr(text)
    return text


def _age_ms(now: float, timestamp: float | None) -> float | None:
    if timestamp is None:
        return None
    return max(0.0, (now - timestamp) * 1_000.0)


def _flush_log_handlers() -> None:
    for handler in logging.getLogger().handlers:
        try:
            handler.flush()
        except OSError, ValueError:
            continue


def _process_rss_bytes() -> int | None:
    """Return Windows working-set bytes without adding a runtime dependency."""
    if os.name != "nt":
        return None

    class _ProcessMemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.argtypes = []
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        process_handle = kernel32.GetCurrentProcess()
        succeeded = psapi.GetProcessMemoryInfo(
            process_handle,
            ctypes.byref(counters),
            counters.cb,
        )
    except AttributeError, OSError, TypeError, ValueError:
        return None
    return int(counters.WorkingSetSize) if succeeded else None


def _process_thread_count() -> int | None:
    """Return the Windows process's native thread count for soak diagnostics."""
    if os.name != "nt":
        return None

    class _ThreadEntry32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ThreadID", wintypes.DWORD),
            ("th32OwnerProcessID", wintypes.DWORD),
            ("tpBasePri", wintypes.LONG),
            ("tpDeltaPri", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
        ]

    snapshot_handle: int | None = None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateToolhelp32Snapshot.argtypes = [
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.GetCurrentProcessId.argtypes = []
        kernel32.GetCurrentProcessId.restype = wintypes.DWORD
        kernel32.Thread32First.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ThreadEntry32),
        ]
        kernel32.Thread32First.restype = wintypes.BOOL
        kernel32.Thread32Next.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ThreadEntry32),
        ]
        kernel32.Thread32Next.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        snapshot_handle = cast(
            int | None,
            kernel32.CreateToolhelp32Snapshot(0x00000004, 0),
        )
        invalid_handle = wintypes.HANDLE(-1).value
        if snapshot_handle == invalid_handle:
            return None

        process_id = kernel32.GetCurrentProcessId()
        entry = _ThreadEntry32()
        entry.dwSize = ctypes.sizeof(entry)
        if not kernel32.Thread32First(snapshot_handle, ctypes.byref(entry)):
            return None

        count = 0
        while True:
            if entry.th32OwnerProcessID == process_id:
                count += 1
            entry.dwSize = ctypes.sizeof(entry)
            if not kernel32.Thread32Next(snapshot_handle, ctypes.byref(entry)):
                break
        return count
    except AttributeError, OSError, TypeError, ValueError:
        return None
    finally:
        if snapshot_handle not in (None, wintypes.HANDLE(-1).value):
            try:
                kernel32.CloseHandle(snapshot_handle)
            except AttributeError, OSError, TypeError, ValueError, UnboundLocalError:
                pass
