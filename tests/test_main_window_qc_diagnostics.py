"""Main-window exposure of immutable QC warning aggregation."""

from __future__ import annotations

import logging
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSettings

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.services.qc_diagnostics import WarningReasonSource
from jv_curve_analyzer.ui.main_window import MainWindow

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_scan_reports_unique_warning_reasons_without_changing_records(
    qtbot,
    tmp_path: Path,
    caplog,
) -> None:  # type: ignore[no-untyped-def]
    base = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    records = tuple(
        replace(
            base,
            absolute_path=tmp_path / f"curve-{index}.csv",
            relative_path=Path(f"curve-{index}.csv"),
            display_name=f"curve-{index}.csv",
        )
        for index in range(3)
    )
    scientific_state = tuple(
        (
            record.metrics,
            record.status,
            record.qc_report,
            record.semantic_scan_direction,
        )
        for record in records
    )
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)

    with caplog.at_level(
        logging.INFO,
        logger="jv_curve_analyzer.ui.main_window",
    ):
        window._scan_finished(window.scan_generation, records)

    aggregation = window.warning_diagnostics
    assert aggregation.warning_records == 3
    assert len(aggregation.reasons) == 1
    reason = aggregation.reasons[0]
    assert reason.source is WarningReasonSource.QC_ISSUE
    assert reason.code == "QC_SUSTAINED_STEEP_SLOPE"
    assert reason.record_count == 3
    assert "QC_SUSTAINED_STEEP_SLOPE: 3 record(s)" in window.statusBar().toolTip()
    assert "records=3" in caplog.text
    assert (
        tuple(
            (
                record.metrics,
                record.status,
                record.qc_report,
                record.semantic_scan_direction,
            )
            for record in window.records
        )
        == scientific_state
    )


def test_starting_a_replacement_scan_clears_stale_warning_diagnostics(
    qtbot,
    tmp_path: Path,
) -> None:  # type: ignore[no-untyped-def]
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._scan_finished(window.scan_generation, (record,))
    assert window.warning_diagnostics.reasons
    assert window.statusBar().toolTip()

    window._selected_folder = tmp_path
    window._schedule_scan(delay_ms=60_000)
    try:
        assert window.warning_diagnostics.reasons == ()
        assert window.statusBar().toolTip() == ""
    finally:
        window.scan_debounce_timer.stop()


def _settings(tmp_path: Path) -> QSettings:
    settings = QSettings(
        str(tmp_path / "main-window-qc-diagnostics.ini"),
        QSettings.Format.IniFormat,
    )
    settings.clear()
    return settings
