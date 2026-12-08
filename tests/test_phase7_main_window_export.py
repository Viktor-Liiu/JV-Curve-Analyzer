from __future__ import annotations

import codecs
import csv
from dataclasses import replace
from pathlib import Path
from threading import Event, current_thread
from time import perf_counter

from PySide6.QtCore import QSettings, QThread
from PySide6.QtWidgets import QApplication, QFileDialog, QWidget

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.services.csv_export_service import (
    DEFAULT_CSV_FILENAME,
    CsvTargetSnapshot,
    export_analysis_records_csv,
)
from jv_curve_analyzer.services.plot_export import prepare_plot_export_target
from jv_curve_analyzer.ui.dialogs.csv_export_dialog import choose_csv_export_target
from jv_curve_analyzer.ui.main_window import MainWindow

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_main_window_csv_export_uses_all_records_and_natural_order(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    records = _records(tmp_path)
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._selected_folder = tmp_path
    window._scan_finished(window.scan_generation, records)
    window.results_panel.table.selectRow(0)
    target = tmp_path / DEFAULT_CSV_FILENAME
    suggested: list[Path] = []

    def choose(_parent: QWidget, path: Path) -> Path:
        suggested.append(Path(path))
        return target

    monkeypatch.setattr("jv_curve_analyzer.ui.main_window.choose_csv_export_target", choose)

    window._export_csv()

    assert suggested == [target]
    qtbot.waitUntil(target.is_file, timeout=5_000)
    assert target.read_bytes().startswith(codecs.BOM_UTF8)
    with target.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["Relative Path"] for row in rows] == [
        "Pixel 1.csv",
        "Pixel 2.csv",
        "Pixel 10.csv",
    ]
    assert len(rows) == len(records)
    assert len(window.results_panel.selected_records()) == 1


def test_declined_csv_overwrite_preserves_existing_file(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    target = tmp_path / DEFAULT_CSV_FILENAME
    target.write_bytes(b"keep")
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._selected_folder = tmp_path
    window._scan_finished(window.scan_generation, _records(tmp_path))
    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.choose_csv_export_target",
        lambda *_args: target,
    )
    confirmations_on_gui_thread: list[bool] = []

    def decline_overwrite(*_args) -> bool:  # type: ignore[no-untyped-def]
        application = QApplication.instance()
        confirmations_on_gui_thread.append(
            application is not None and application.thread() == QThread.currentThread()
        )
        return False

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.confirm_file_overwrite",
        decline_overwrite,
    )

    window._export_csv()

    qtbot.waitUntil(
        lambda: "cancelled" in window.statusBar().currentMessage().lower(),
        timeout=5_000,
    )
    assert target.read_bytes() == b"keep"
    assert "cancelled" in window.statusBar().currentMessage().lower()
    assert confirmations_on_gui_thread == [True]


def test_csv_export_is_off_thread_and_reentry_is_bounded(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._selected_folder = tmp_path
    window._scan_finished(window.scan_generation, _records(tmp_path))
    target = tmp_path / DEFAULT_CSV_FILENAME
    started = Event()
    release = Event()
    calls: list[tuple[str, bool]] = []

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.choose_csv_export_target",
        lambda *_args: target,
    )

    def blocked_export(  # type: ignore[no-untyped-def]
        _records,
        _target,
        *,
        overwrite=False,
        expected_target=None,
        cancel_requested=None,
    ):
        assert cancel_requested is not None
        assert expected_target is None
        calls.append((current_thread().name, overwrite))
        started.set()
        assert release.wait(3.0)
        return target

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.export_analysis_records_csv",
        blocked_export,
    )
    try:
        started_at = perf_counter()
        window._export_csv()
        assert perf_counter() - started_at < 0.25
        assert started.wait(timeout=1.0)
        assert not window.toolbar.export_csv_action.isEnabled()

        window._export_csv()
        assert calls == [(calls[0][0], False)]
        assert "already in progress" in window.statusBar().currentMessage().lower()
    finally:
        release.set()

    qtbot.waitUntil(lambda: window._active_csv_export is None, timeout=3_000)
    assert calls[0][0].startswith("jv-csv-export-")
    assert calls[0][0] != current_thread().name
    assert window.toolbar.export_csv_action.isEnabled()


def test_confirmed_csv_overwrite_runs_both_attempts_off_thread(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    records = _records(tmp_path)
    target = export_analysis_records_csv(records, tmp_path / DEFAULT_CSV_FILENAME)
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._selected_folder = tmp_path
    window._scan_finished(window.scan_generation, records)
    attempts: list[tuple[str, bool, object]] = []
    confirmations_on_gui_thread: list[bool] = []

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.choose_csv_export_target",
        lambda *_args: target,
    )

    def recorded_export(  # type: ignore[no-untyped-def]
        records_arg,
        target_arg,
        *,
        overwrite=False,
        expected_target=None,
        cancel_requested=None,
    ):
        attempts.append((current_thread().name, overwrite, expected_target))
        return export_analysis_records_csv(
            records_arg,
            target_arg,
            overwrite=overwrite,
            expected_target=expected_target,
            cancel_requested=cancel_requested,
        )

    def confirm_overwrite(*_args) -> bool:  # type: ignore[no-untyped-def]
        application = QApplication.instance()
        confirmations_on_gui_thread.append(
            application is not None and application.thread() == QThread.currentThread()
        )
        return True

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.export_analysis_records_csv",
        recorded_export,
    )
    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.confirm_file_overwrite",
        confirm_overwrite,
    )

    window._export_csv()

    qtbot.waitUntil(lambda: window._active_csv_export is None, timeout=5_000)
    assert [overwrite for _name, overwrite, _snapshot in attempts] == [False, True]
    assert attempts[0][2] is None
    assert isinstance(attempts[1][2], CsvTargetSnapshot)
    assert all(name.startswith("jv-csv-export-") for name, _overwrite, _snapshot in attempts)
    assert all(name != current_thread().name for name, _overwrite, _snapshot in attempts)
    assert confirmations_on_gui_thread == [True]
    assert "Exported" in window.statusBar().currentMessage()


def test_close_does_not_wait_for_blocked_csv_export(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._selected_folder = tmp_path
    window._scan_finished(window.scan_generation, _records(tmp_path))
    target = tmp_path / DEFAULT_CSV_FILENAME
    started = Event()
    release = Event()
    cancellation_seen: list[bool] = []

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.choose_csv_export_target",
        lambda *_args: target,
    )

    def blocked_export(  # type: ignore[no-untyped-def]
        *_args,
        cancel_requested=None,
        **_kwargs,
    ):
        assert cancel_requested is not None
        started.set()
        assert release.wait(3.0)
        cancellation_seen.append(cancel_requested())
        return target

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.export_analysis_records_csv",
        blocked_export,
    )
    window._export_csv()
    assert started.wait(timeout=1.0)
    export_thread = window._csv_export_thread
    assert export_thread is not None

    close_started = perf_counter()
    assert window.close() is True
    assert perf_counter() - close_started < 0.25
    assert window._active_csv_export is None

    release.set()
    export_thread.join(timeout=2.0)
    assert not export_thread.is_alive()
    assert cancellation_seen == [True]


def test_main_window_exports_current_single_plot_as_svg(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    window._scan_finished(window.scan_generation, (record,))
    window.results_panel.table.selectRow(0)
    qtbot.waitUntil(lambda: window.detail_panel.current_records == (record,))
    prepared = prepare_plot_export_target(tmp_path / "selected.svg")
    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.choose_plot_export_target",
        lambda *_args: prepared,
    )

    window._export_plot()

    qtbot.waitUntil(prepared.target.is_file, timeout=5_000)
    qtbot.waitUntil(lambda: window._active_plot_export is None, timeout=5_000)
    assert prepared.target.is_file()
    assert "<svg" in prepared.target.read_text(encoding="utf-8")
    assert window.settings_service.plot_export_directory() == tmp_path.resolve()
    assert "Exported plot" in window.statusBar().currentMessage()


def test_csv_dialog_normalizes_suffix_and_disables_native_overwrite_prompt(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    parent = QWidget()
    qtbot.addWidget(parent)
    captured_options: list[QFileDialog.Option] = []

    def choose(
        _parent: QWidget,
        _title: str,
        _suggested: str,
        _filters: str,
        _selected_filter: str,
        options: QFileDialog.Option,
    ) -> tuple[str, str]:
        captured_options.append(options)
        return (str(tmp_path / "summary"), "CSV Files (*.csv)")

    monkeypatch.setattr(QFileDialog, "getSaveFileName", choose)

    target = choose_csv_export_target(parent, tmp_path / "initial.csv")

    assert target == tmp_path / "summary.csv"
    assert captured_options == [QFileDialog.Option.DontConfirmOverwrite]


def _records(root: Path):  # type: ignore[no-untyped-def]
    base = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    assert base.metrics is not None
    specifications = (("Pixel 10.csv", 30.0), ("Pixel 2.csv", 20.0), ("Pixel 1.csv", 10.0))
    return tuple(
        replace(
            base,
            absolute_path=root / name,
            relative_path=Path(name),
            display_name=name,
            metrics=replace(base.metrics, pce_percent=pce),
        )
        for name, pce in specifications
    )


def _settings(tmp_path: Path) -> QSettings:
    settings = QSettings(str(tmp_path / "exports.ini"), QSettings.Format.IniFormat)
    settings.clear()
    return settings
