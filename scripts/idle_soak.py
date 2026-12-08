"""Run a finite J-V Curve Analyzer idle soak and emit a machine-readable report."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QModelIndex, QSettings, QTimer
from PySide6.QtWidgets import QFileSystemModel

from jv_curve_analyzer.app import configure_logging, create_application
from jv_curve_analyzer.services.performance_monitor import (
    PerformanceValue,
    configure_idle_diagnostics,
    idle_diagnostic_snapshot,
    idle_event_counts,
    log_idle_trace_summary,
    record_idle_event,
)
from jv_curve_analyzer.ui.main_window import MainWindow

logger = logging.getLogger(__name__)


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run a finite source-application idle soak and print JSON results."
    )
    parser.add_argument("--duration", type=_positive_seconds, default=120.0)
    parser.add_argument("--settle-seconds", type=_positive_seconds, default=3.0)
    parser.add_argument("--ready-timeout", type=_positive_seconds, default=60.0)
    parser.add_argument("--folder", type=Path)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--select-first", action="store_true")
    selection.add_argument("--select-count", type=_selection_count)
    parser.add_argument(
        "--details",
        choices=("default", "expanded", "collapsed"),
        default="default",
    )
    parser.add_argument(
        "--diagnostics",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="enable or disable the production idle-diagnostics observer",
    )
    parser.add_argument("--output", type=Path)
    return parser


def _positive_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("duration must be a number") from error
    if not 0.0 < seconds <= 86_400.0:
        raise argparse.ArgumentTypeError(
            "duration must be greater than zero and no more than 86400 seconds"
        )
    return seconds


def _selection_count(value: str) -> int:
    try:
        count = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("selection count must be an integer") from error
    if not 1 <= count <= 100:
        raise argparse.ArgumentTypeError("selection count must be between 1 and 100")
    return count


def main(argv: Sequence[str] | None = None) -> int:
    parser = _argument_parser()
    options = parser.parse_args(argv)
    requested_select_count = 1 if options.select_first else options.select_count or 0
    if requested_select_count and options.folder is None:
        parser.error("--select-first/--select-count requires --folder")

    output = options.output.resolve(strict=False) if options.output is not None else None
    log_directory = output.parent if output is not None else None
    configure_logging(log_directory)
    app = create_application([sys.argv[0]])
    configure_idle_diagnostics(options.diagnostics)
    requested_folder = (
        options.folder.expanduser().resolve(strict=False) if options.folder is not None else None
    )

    with tempfile.TemporaryDirectory(prefix="jv_curve_analyzer_idle_soak_") as temporary:
        settings = QSettings(
            str(Path(temporary) / "idle-soak.ini"),
            QSettings.Format.IniFormat,
        )
        window = MainWindow(settings=settings, diagnostics=options.diagnostics)
        if options.details != "default":
            window.detail_panel.set_details_preference(options.details == "expanded")
        window.show()

        if requested_folder is not None and not window.folder_explorer.request_current_folder(
            requested_folder
        ):
            logger.error("Idle soak could not request folder: %s", requested_folder)
            window.close()
            configure_idle_diagnostics(False)
            return 2

        readiness_timer = QTimer(window)
        readiness_timer.setObjectName("idle_soak_readiness_timer")
        readiness_timer.setInterval(100)

        readiness_deadline_timer = QTimer(window)
        readiness_deadline_timer.setObjectName("idle_soak_readiness_deadline_timer")
        readiness_deadline_timer.setSingleShot(True)
        readiness_deadline_timer.setInterval(round(options.ready_timeout * 1_000.0))

        completion_timer = QTimer(window)
        completion_timer.setObjectName("idle_soak_completion_timer")
        completion_timer.setSingleShot(True)
        completion_timer.setInterval(round(options.duration * 1_000.0))

        baseline_snapshot: dict[str, PerformanceValue] = {}
        baseline_counts: dict[str, int] = {}
        readiness_started = monotonic()
        ready_since: float | None = None
        selection_applied = False
        readiness_wait_s = 0.0
        last_readiness_reason = "waiting for the first readiness poll"

        def write_report(report: Mapping[str, object]) -> None:
            logger.info("Idle soak report:\n%s", json.dumps(report, indent=2, sort_keys=True))
            if output is not None:
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_text(
                    json.dumps(report, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )

        def begin_measurement() -> None:
            nonlocal baseline_snapshot, baseline_counts, readiness_wait_s
            readiness_timer.stop()
            readiness_deadline_timer.stop()
            readiness_wait_s = monotonic() - readiness_started
            # Startup/model settlement has its own trace path. Reset here so
            # idle-only counters and longest-heartbeat evidence are not polluted
            # by initial Qt/Matplotlib construction.
            configure_idle_diagnostics(options.diagnostics)
            record_idle_event(
                "idle_soak_measurement_start",
                duration_s=options.duration,
                active_workers=len(window._scan_workers),
            )
            baseline_snapshot = idle_diagnostic_snapshot()
            baseline_counts = idle_event_counts()
            completion_timer.start()

        def finish_measurement() -> None:
            record_idle_event("idle_soak_measurement_complete", duration_s=options.duration)
            final_snapshot = idle_diagnostic_snapshot()
            final_counts = idle_event_counts()
            report = _build_report(
                window,
                options=options,
                baseline_snapshot=baseline_snapshot,
                final_snapshot=final_snapshot,
                event_deltas=_count_deltas(baseline_counts, final_counts),
                readiness_wait_s=readiness_wait_s,
                requested_select_count=requested_select_count,
            )
            write_report(report)
            log_idle_trace_summary(reason="idle_soak_complete")
            window.close()
            configure_idle_diagnostics(False)
            app.exit(0)

        def fail_readiness(error_message: str = "idle soak readiness timed out") -> None:
            readiness_timer.stop()
            readiness_deadline_timer.stop()
            elapsed = monotonic() - readiness_started
            report: dict[str, object] = {
                "error": error_message,
                "ready_timeout_s": options.ready_timeout,
                "readiness_wait_s": elapsed,
                "last_readiness_reason": last_readiness_reason,
                "folder_requested": (
                    str(requested_folder) if requested_folder is not None else None
                ),
                "requested_select_count": requested_select_count,
                "rows_available": window.results_panel.proxy_model.rowCount(),
                "selected_records": len(window.results_panel.selected_records()),
                "active_workers": len(window._scan_workers),
            }
            write_report(report)
            window.close()
            configure_idle_diagnostics(False)
            app.exit(1)

        def poll_readiness() -> None:
            nonlocal ready_since, selection_applied, last_readiness_reason
            load_ready, reason = _folder_load_ready(window, requested_folder)
            last_readiness_reason = reason
            if not load_ready:
                ready_since = None
                return

            if requested_select_count and not selection_applied:
                available = window.results_panel.proxy_model.rowCount()
                if available < requested_select_count:
                    last_readiness_reason = (
                        f"folder finished with {available} rows; "
                        f"{requested_select_count} were requested"
                    )
                    fail_readiness("idle soak selection count exceeds the analyzed rows")
                    return
                _select_first_records(window, requested_select_count)
                selection_applied = True
                ready_since = None
                last_readiness_reason = "waiting for the selected preview to settle"
                return

            ready, reason = _measurement_ready(window, requested_select_count)
            last_readiness_reason = reason
            if not ready:
                ready_since = None
                return

            now = monotonic()
            if ready_since is None:
                ready_since = now
                return
            if now - ready_since >= options.settle_seconds:
                begin_measurement()

        readiness_timer.timeout.connect(poll_readiness)
        readiness_deadline_timer.timeout.connect(fail_readiness)
        completion_timer.timeout.connect(finish_measurement)
        readiness_timer.start()
        readiness_deadline_timer.start()
        return app.exec()


def _folder_load_ready(window: MainWindow, requested_folder: Path | None) -> tuple[bool, str]:
    explorer = window.folder_explorer
    if explorer._pending_path_probe is not None or explorer._path_probe_threads:
        return (False, "folder path validation is still active")
    if requested_folder is not None:
        if window.selected_folder is None or not _same_path(
            window.selected_folder, requested_folder
        ):
            return (False, "requested folder has not become current")
        if window.scan_debounce_timer.isActive() or window._scan_workers:
            return (False, "folder analysis is still active")
        if not window._dataset_is_fresh:
            return (False, "folder analysis has not produced a fresh dataset")
    return (True, "folder state is ready")


def _measurement_ready(window: MainWindow, requested_select_count: int) -> tuple[bool, str]:
    if not window.isVisible():
        return (False, "main window is not visible")
    if window.scan_debounce_timer.isActive() or window._scan_workers:
        return (False, "scan work is still pending")
    if window.selection_preview_timer.isActive():
        return (False, "selection preview debounce is still active")
    if window.settings_save_timer.isActive():
        return (False, "settings-save debounce is still active")
    if window.detail_panel.plot_widget.canvas.resize_draw_timer.isActive():
        return (False, "single-plot resize draw is still pending")
    if window.detail_panel.overlay_plot_widget.canvas.resize_draw_timer.isActive():
        return (False, "overlay resize draw is still pending")

    selected_count = len(window.results_panel.selected_records())
    if selected_count != requested_select_count:
        return (
            False,
            f"selection has {selected_count} records; {requested_select_count} were requested",
        )
    if len(window.detail_panel.current_records) != requested_select_count:
        return (False, "the plot/details preview has not applied the final selection")
    return (True, "all requested state is ready and quiet")


def _select_first_records(window: MainWindow, count: int) -> None:
    table = window.results_panel.table_view
    proxy = window.results_panel.proxy_model
    selection_model = table.selectionModel()
    selection = QItemSelection()
    last_column = proxy.columnCount() - 1
    for row in range(count):
        selection.select(proxy.index(row, 0), proxy.index(row, last_column))
    selection_model.select(
        selection,
        QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
    )
    selection_model.setCurrentIndex(
        proxy.index(0, 0) if count else QModelIndex(),
        QItemSelectionModel.SelectionFlag.NoUpdate,
    )


def _same_path(left: Path, right: Path) -> bool:
    return os.path.normcase(os.path.abspath(os.fspath(left))) == os.path.normcase(
        os.path.abspath(os.fspath(right))
    )


def _count_deltas(
    baseline: Mapping[str, int],
    final: Mapping[str, int],
) -> dict[str, int]:
    return {
        key: final.get(key, 0) - baseline.get(key, 0)
        for key in sorted(set(baseline) | set(final))
        if final.get(key, 0) - baseline.get(key, 0)
    }


def _build_report(
    window: MainWindow,
    *,
    options: argparse.Namespace,
    baseline_snapshot: Mapping[str, PerformanceValue],
    final_snapshot: Mapping[str, PerformanceValue],
    event_deltas: Mapping[str, int],
    readiness_wait_s: float,
    requested_select_count: int,
) -> dict[str, object]:
    active_timers = sorted(
        timer.objectName() or "<unnamed>"
        for timer in window.findChildren(QTimer)
        if timer.isActive()
    )
    figure_count = len(
        {
            id(window.detail_panel.plot_widget.figure),
            id(window.detail_panel.overlay_plot_widget.figure),
        }
    )
    model = window.folder_explorer.file_system_model
    return {
        "automated_observation": (
            "Heartbeat/counter evidence only; native Windows Not Responding state "
            "requires separate desktop observation."
        ),
        "duration_s": options.duration,
        "ready_quiet_s": options.settle_seconds,
        "ready_timeout_s": options.ready_timeout,
        "readiness_wait_s": round(readiness_wait_s, 3),
        "diagnostics_enabled": options.diagnostics,
        "folder_requested": str(options.folder) if options.folder is not None else None,
        "requested_select_count": requested_select_count,
        "selected_records": len(window.results_panel.selected_records()),
        "preview_records": len(window.detail_panel.current_records),
        "overlay_plotted_curves": len(window.detail_panel.overlay_plot_widget.plotted_records),
        "details_expanded": window.detail_panel.details_expanded,
        "details_body_visible": window.detail_panel.details_stack.isVisible(),
        "details_body_height": window.detail_panel.details_stack.height(),
        "details_section_height": window.detail_panel.details_container.height(),
        "detail_splitter_sizes": window.detail_panel.splitter.sizes(),
        "file_model_options": {
            "dont_watch_for_changes": model.testOption(QFileSystemModel.Option.DontWatchForChanges),
            "dont_use_custom_directory_icons": model.testOption(
                QFileSystemModel.Option.DontUseCustomDirectoryIcons
            ),
            "dont_resolve_symlinks": model.testOption(QFileSystemModel.Option.DontResolveSymlinks),
        },
        "event_deltas": dict(event_deltas),
        "draw_count_delta": _numeric_delta(
            baseline_snapshot.get("draw_count"),
            final_snapshot.get("draw_count"),
        ),
        "settings_save_count_delta": _numeric_delta(
            baseline_snapshot.get("settings_save_count"),
            final_snapshot.get("settings_save_count"),
        ),
        "filesystem_event_count_delta": _numeric_delta(
            baseline_snapshot.get("filesystem_event_count"),
            final_snapshot.get("filesystem_event_count"),
        ),
        "worker_start_count_delta": _numeric_delta(
            baseline_snapshot.get("worker_start_count"),
            final_snapshot.get("worker_start_count"),
        ),
        "worker_end_count_delta": _numeric_delta(
            baseline_snapshot.get("worker_end_count"),
            final_snapshot.get("worker_end_count"),
        ),
        "active_worker_count_end": len(window._scan_workers),
        "matplotlib_figure_count_end": figure_count,
        "owned_timer_count_end": len(window.findChildren(QTimer)),
        "pending_scan_timer_end": window.scan_debounce_timer.isActive(),
        "pending_selection_timer_end": window.selection_preview_timer.isActive(),
        "pending_settings_timer_end": window.settings_save_timer.isActive(),
        "active_timers_end": active_timers,
        "longest_heartbeat_delay_ms": final_snapshot.get("longest_heartbeat_delay_ms"),
        "cpu_time_delta_s": _numeric_delta(
            baseline_snapshot.get("cpu_time_s"),
            final_snapshot.get("cpu_time_s"),
        ),
        "rss_delta_bytes": _numeric_delta(
            baseline_snapshot.get("rss_bytes"),
            final_snapshot.get("rss_bytes"),
        ),
        "python_thread_count_start": baseline_snapshot.get("python_thread_count"),
        "python_thread_count_end": final_snapshot.get("python_thread_count"),
        "process_thread_count_start": baseline_snapshot.get("process_thread_count"),
        "process_thread_count_end": final_snapshot.get("process_thread_count"),
    }


def _numeric_delta(
    baseline: PerformanceValue,
    final: PerformanceValue,
) -> int | float | None:
    if isinstance(baseline, bool) or isinstance(final, bool):
        return None
    if not isinstance(baseline, int | float) or not isinstance(final, int | float):
        return None
    return final - baseline


if __name__ == "__main__":
    raise SystemExit(main())
