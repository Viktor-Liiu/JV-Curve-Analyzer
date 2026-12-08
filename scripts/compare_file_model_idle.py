"""Measure one QFileSystemModel option configuration during a finite idle window."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from time import process_time

from PySide6.QtCore import QTimer

from jv_curve_analyzer.app import create_application
from jv_curve_analyzer.services.performance_monitor import (
    QtEventLoopStallWatchdog,
    configure_idle_diagnostics,
    idle_diagnostic_snapshot,
)
from jv_curve_analyzer.ui.folder_explorer import (
    FileSystemModelPolicy,
    FolderExplorer,
)

POLICIES = {
    "A": FileSystemModelPolicy(
        watch_for_changes=True,
        use_custom_directory_icons=True,
    ),
    "B": FileSystemModelPolicy(
        watch_for_changes=False,
        use_custom_directory_icons=True,
    ),
    "C": FileSystemModelPolicy(
        watch_for_changes=True,
        use_custom_directory_icons=False,
    ),
    "D": FileSystemModelPolicy(
        watch_for_changes=False,
        use_custom_directory_icons=False,
    ),
    "E": FileSystemModelPolicy(
        watch_for_changes=False,
        use_custom_directory_icons=False,
    ),
    "F": FileSystemModelPolicy(
        watch_for_changes=False,
        use_custom_directory_icons=False,
    ),
    "G": FileSystemModelPolicy(
        watch_for_changes=False,
        use_custom_directory_icons=False,
    ),
}


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run one A-G QFileSystemModel idle comparison configuration."
    )
    parser.add_argument("configuration", choices=tuple(POLICIES))
    parser.add_argument("--duration", type=_positive_seconds, default=10.0)
    parser.add_argument("--settle-seconds", type=_positive_seconds, default=2.0)
    parser.add_argument("--local-root", type=Path)
    parser.add_argument("--remote-path")
    parser.add_argument("--output", type=Path)
    return parser


def _positive_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("duration must be a number") from error
    if not 0.0 < seconds <= 3_600.0:
        raise argparse.ArgumentTypeError(
            "duration must be greater than zero and no more than 3600 seconds"
        )
    return seconds


def main(argv: Sequence[str] | None = None) -> int:
    options = _argument_parser().parse_args(argv)
    if options.configuration == "E" and options.local_root is None:
        raise SystemExit("Configuration E requires --local-root")
    if options.configuration == "G" and not options.remote_path:
        raise SystemExit("Configuration G requires --remote-path")

    app = create_application([sys.argv[0]])
    configure_idle_diagnostics(True)
    explorer = FolderExplorer(file_model_policy=POLICIES[options.configuration])
    explorer.resize(420, 650)
    explorer.show()
    model = explorer.file_system_model
    if options.configuration == "E":
        root_text = str(options.local_root.resolve(strict=False))
        explorer.tree_view.setRootIndex(model.setRootPath(root_text))

    signal_counts = {
        "directoryLoaded": 0,
        "rootPathChanged": 0,
        "dataChanged": 0,
        "rowsInserted": 0,
        "rowsRemoved": 0,
        "layoutChanged": 0,
        "modelReset": 0,
    }

    def count(name: str) -> None:
        signal_counts[name] += 1

    model.directoryLoaded.connect(lambda _path: count("directoryLoaded"))
    model.rootPathChanged.connect(lambda _path: count("rootPathChanged"))
    model.dataChanged.connect(lambda *_args: count("dataChanged"))
    model.rowsInserted.connect(lambda *_args: count("rowsInserted"))
    model.rowsRemoved.connect(lambda *_args: count("rowsRemoved"))
    model.layoutChanged.connect(lambda *_args: count("layoutChanged"))
    model.modelReset.connect(lambda: count("modelReset"))

    watchdog = QtEventLoopStallWatchdog(
        explorer,
        enabled=True,
        dump_stacks=False,
    )
    settle_timer = QTimer(explorer)
    settle_timer.setObjectName("file_model_comparison_settle_timer")
    settle_timer.setSingleShot(True)
    settle_timer.setInterval(round(options.settle_seconds * 1_000.0))
    completion_timer = QTimer(explorer)
    completion_timer.setObjectName("file_model_comparison_completion_timer")
    completion_timer.setSingleShot(True)
    completion_timer.setInterval(round(options.duration * 1_000.0))

    baseline_cpu = 0.0
    baseline_snapshot: dict[str, object] = {}
    baseline_signals: dict[str, int] = {}

    def begin_measurement() -> None:
        nonlocal baseline_cpu, baseline_snapshot, baseline_signals
        baseline_cpu = process_time()
        baseline_snapshot = dict(idle_diagnostic_snapshot())
        baseline_signals = dict(signal_counts)
        if options.configuration == "G":
            explorer.request_current_folder(options.remote_path)
        completion_timer.start()

    def finish_measurement() -> None:
        final_snapshot = idle_diagnostic_snapshot()
        report = {
            "configuration": options.configuration,
            "duration_s": options.duration,
            "root": model.rootPath(),
            "remote_path_label": options.remote_path,
            "policy": {
                "watch_for_changes": POLICIES[options.configuration].watch_for_changes,
                "use_custom_directory_icons": POLICIES[
                    options.configuration
                ].use_custom_directory_icons,
                "resolve_symlinks": POLICIES[options.configuration].resolve_symlinks,
            },
            "cpu_time_delta_s": process_time() - baseline_cpu,
            "longest_heartbeat_delay_ms": final_snapshot["longest_heartbeat_delay_ms"],
            "process_thread_count_start": baseline_snapshot["process_thread_count"],
            "process_thread_count_end": final_snapshot["process_thread_count"],
            "rss_bytes_start": baseline_snapshot["rss_bytes"],
            "rss_bytes_end": final_snapshot["rss_bytes"],
            "signal_deltas": {
                name: count_value - baseline_signals.get(name, 0)
                for name, count_value in signal_counts.items()
            },
            "path_probe_pending_end": (
                explorer._path_probe_thread is not None and explorer._path_probe_thread.is_alive()
            ),
            "automated_observation": (
                "Heartbeat and model-signal evidence only; native Not Responding "
                "observation is a separate manual gate."
            ),
        }
        report_text = json.dumps(report, indent=2, sort_keys=True)
        print(report_text)
        if options.output is not None:
            output = options.output.resolve(strict=False)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(report_text + "\n", encoding="utf-8")
        watchdog.stop()
        explorer.close()
        app.exit(0)

    settle_timer.timeout.connect(begin_measurement)
    completion_timer.timeout.connect(finish_measurement)
    settle_timer.start()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
