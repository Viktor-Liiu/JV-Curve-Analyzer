"""Measure the analyzer's cached scan, preview, and export pipeline.

This developer utility is intentionally read-only with respect to the measurement
folder. It prints one JSON object so before/after measurements can be copied into
the performance audit without scraping log text.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from time import perf_counter
from typing import Any

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, QItemSelectionModel, QSettings, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from jv_curve_analyzer.core.models import AnalysisRecord  # noqa: E402
from jv_curve_analyzer.core.overlay import OverlayMode  # noqa: E402
from jv_curve_analyzer.services.analysis_service import (  # noqa: E402
    AnalysisService,
    summarize_records,
)
from jv_curve_analyzer.services.plot_export import (  # noqa: E402
    PlotExportRequest,
    render_png_bytes,
    render_svg_bytes,
)
from jv_curve_analyzer.services.qc_diagnostics import (  # noqa: E402
    aggregate_warning_reasons,
)
from jv_curve_analyzer.ui.main_window import MainWindow  # noqa: E402
from jv_curve_analyzer.ui.overlay_plot import OverlayPlotWidget  # noqa: E402
from jv_curve_analyzer.ui.single_curve_plot import (  # noqa: E402
    SingleCurvePlotWidget,
)

DEFAULT_PIXEL_AREA_CM2 = 0.049


def main() -> int:
    """Run the benchmark against one folder of source CSV files."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--repeats", type=int, default=3)
    options = parser.parse_args()
    folder = options.folder.resolve(strict=True)
    if not folder.is_dir():
        parser.error(f"Not a directory: {folder}")
    if options.repeats < 1:
        parser.error("--repeats must be positive")

    application = QApplication.instance() or QApplication([])
    service = AnalysisService()
    cold_ms, records = _timed_result(
        lambda: service.analyze_folder(
            folder,
            pixel_area_cm2=DEFAULT_PIXEL_AREA_CM2,
        )
    )
    warm_samples = [
        _timed_result(
            lambda: service.analyze_folder(
                folder,
                pixel_area_cm2=DEFAULT_PIXEL_AREA_CM2,
            )
        )[0]
        for _ in range(options.repeats)
    ]
    plottable = tuple(record for record in records if record.is_plottable)
    if not plottable:
        raise RuntimeError("The selected folder has no plottable J-V records")

    summary = summarize_records(records)
    diagnostics = aggregate_warning_reasons(records)
    results: dict[str, Any] = {
        "folder": str(folder),
        "records": len(records),
        "plottable_records": len(plottable),
        "valid": summary.valid,
        "warnings": summary.warnings,
        "invalid": summary.invalid,
        "cold_folder_analysis_ms": round(cold_ms, 2),
        "warm_folder_analysis_median_ms": round(statistics.median(warm_samples), 2),
        "warning_reasons": {
            reason.code or reason.message: reason.record_count for reason in diagnostics.reasons
        },
    }
    results.update(_preview_measurements(application, plottable, options.repeats))
    results.update(_selection_measurement(application, records))
    results.update(_export_measurements(plottable))
    print(json.dumps(results, indent=2, sort_keys=True))
    return 0


def _preview_measurements(
    application: QApplication,
    records: Sequence[AnalysisRecord],
    repeats: int,
) -> dict[str, float]:
    single = SingleCurvePlotWidget()
    overlays = {count: OverlayPlotWidget() for count in (18, 50, 75) if len(records) >= count}
    try:
        single_ms = _median_ms(
            lambda: _render_single(application, single, records[0]),
            repeats,
        )
        measurements = {"single_preview_render_ms": round(single_ms, 2)}
        for count, widget in overlays.items():
            render_ms = _median_ms(
                lambda count=count, widget=widget: _render_overlay(
                    application,
                    widget,
                    records[:count],
                ),
                repeats,
            )
            measurements[f"overlay_{count}_render_ms"] = round(render_ms, 2)
        return measurements
    finally:
        single.close()
        for widget in overlays.values():
            widget.close()
        application.processEvents()


def _render_single(
    application: QApplication,
    widget: SingleCurvePlotWidget,
    record: AnalysisRecord,
) -> None:
    application.processEvents()
    widget.set_record(record)
    widget.canvas.draw()


def _render_overlay(
    application: QApplication,
    widget: OverlayPlotWidget,
    records: Sequence[AnalysisRecord],
) -> None:
    application.processEvents()
    widget.set_records(records)
    widget.canvas.draw()


def _selection_measurement(
    application: QApplication,
    records: Sequence[AnalysisRecord],
) -> dict[str, float | int]:
    selected_count = min(18, len(records))
    if selected_count < 2:
        return {}
    with tempfile.TemporaryDirectory(prefix="jv_benchmark_") as temporary:
        settings = QSettings(
            str(Path(temporary) / "benchmark.ini"),
            QSettings.Format.IniFormat,
        )
        window = MainWindow(settings=settings)
        window._scan_finished(window.scan_generation, records)
        window._invalidate_pending_selection_preview(reset_last_selection=True)
        render_count = 0
        original_show_overlay = window.detail_panel.show_overlay_plan
        event_loop = QEventLoop()

        def counted_show_overlay(plan: Any) -> None:
            nonlocal render_count
            render_count += 1
            original_show_overlay(plan)
            event_loop.quit()

        window.detail_panel.show_overlay_plan = counted_show_overlay  # type: ignore[method-assign]
        selection_model = window.results_panel.table.selectionModel()
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        started = perf_counter()
        for row in range(selected_count):
            selection_model.select(window.results_panel.proxy_model.index(row, 0), flags)
        enqueue_ms = (perf_counter() - started) * 1_000.0
        QTimer.singleShot(10_000, event_loop.quit)
        event_loop.exec()
        settled_ms = (perf_counter() - started) * 1_000.0
        window.close()
        application.processEvents()
    return {
        "rapid_selection_rows": selected_count,
        "rapid_selection_enqueue_ms": round(enqueue_ms, 2),
        "rapid_selection_settled_ms": round(settled_ms, 2),
        "rapid_selection_final_renders": render_count,
    }


def _export_measurements(
    records: Sequence[AnalysisRecord],
) -> dict[str, float | int]:
    single = PlotExportRequest.single(records[0])
    png_ms, png = _timed_result(lambda: render_png_bytes(single))
    svg_ms, svg = _timed_result(lambda: render_svg_bytes(single))
    measurements: dict[str, float | int] = {
        "single_png_export_ms": round(png_ms, 2),
        "single_png_bytes": len(png),
        "single_svg_export_ms": round(svg_ms, 2),
        "single_svg_bytes": len(svg),
    }
    if len(records) >= 75:
        overlay = PlotExportRequest.overlay(
            records[:75],
            mode=OverlayMode.SIMPLIFIED,
            selected_count=75,
        )
        overlay_ms, overlay_png = _timed_result(lambda: render_png_bytes(overlay))
        measurements["overlay_75_png_export_ms"] = round(overlay_ms, 2)
        measurements["overlay_75_png_bytes"] = len(overlay_png)
    return measurements


def _median_ms(operation: Callable[[], None], repeats: int) -> float:
    return statistics.median(_timed_result(operation)[0] for _ in range(repeats))


def _timed_result(operation: Callable[[], Any]) -> tuple[float, Any]:
    started = perf_counter()
    result = operation()
    return (perf_counter() - started) * 1_000.0, result


if __name__ == "__main__":
    raise SystemExit(main())
