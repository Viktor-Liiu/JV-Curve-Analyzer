from __future__ import annotations

from pathlib import Path
from threading import Event, Lock
from time import perf_counter
from typing import cast

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QMessageBox

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.services.analysis_service import AnalysisService
from jv_curve_analyzer.services.settings_service import (
    LAST_FOLDER_KEY,
    MAIN_WINDOW_GEOMETRY_KEY,
    RESULTS_TABLE_COLUMN_WIDTH_MAXIMUM,
    TABLE_COLUMN_WIDTHS_KEY,
)
from jv_curve_analyzer.ui.main_window import MAX_CONCURRENT_SCAN_THREADS, MainWindow


def test_main_window_builds_three_panel_shell_and_launch_defaults(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    settings = _settings(tmp_path)
    settings.setValue("include_subfolders", True)
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)

    assert window.main_splitter.orientation() == Qt.Orientation.Horizontal
    assert window.main_splitter.count() == 3
    assert window.detail_panel.splitter.orientation() == Qt.Orientation.Vertical
    assert window.toolbar.include_subfolders_action.isChecked() is False
    assert window.toolbar.pixel_area_spin.value() == 0.049
    assert window.results_panel.source_model.columnCount() == 5


def test_corrupt_oversized_table_widths_do_not_prevent_startup(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    settings = _settings(tmp_path)
    settings.setValue(
        TABLE_COLUMN_WIDTHS_KEY,
        ["999999999999999999999999", 100, 100, 100, 100],
    )

    window = MainWindow(settings=settings)
    qtbot.addWidget(window)

    assert all(
        0 < window.results_panel.table.columnWidth(column) <= RESULTS_TABLE_COLUMN_WIDTH_MAXIMUM
        for column in range(window.results_panel.source_model.columnCount())
    )


def test_folder_selection_debounces_background_scan_and_populates_table(
    qtbot, tmp_path: Path
) -> None:  # type: ignore[no-untyped-def]
    measurements = tmp_path / "measurements"
    _write_curve(measurements / "Pixel 2.csv")
    _write_curve(measurements / "Pixel 10.csv")
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window.show()

    assert window.select_folder(measurements)
    assert window.scan_debounce_timer.isActive()
    _complete_pending_scan(window)

    assert window.selected_folder == measurements.resolve()
    assert len(window.records) == 2
    assert "Processed: 2" in window.statusBar().currentMessage()
    assert window.toolbar.refresh_action.isEnabled()


def test_refresh_resynchronizes_current_folder_visibility(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._selected_folder = tmp_path.resolve()
    visibility_refreshes: list[bool] = []
    scan_delays: list[int] = []
    monkeypatch.setattr(
        window.folder_explorer,
        "refresh_current_folder_visibility",
        lambda: visibility_refreshes.append(True) or True,
    )
    monkeypatch.setattr(
        window,
        "_schedule_scan",
        lambda *, delay_ms: scan_delays.append(delay_ms),
    )

    window.refresh()

    assert visibility_refreshes == [True]
    assert scan_delays == [0]


def test_recursive_toggle_rescans_but_resets_on_next_launch(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    measurements = tmp_path / "measurements"
    _write_curve(measurements / "Pixel 1.csv")
    _write_curve(measurements / "nested" / "Pixel 2.csv")
    settings_path = tmp_path / "ui.ini"
    settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    settings.clear()
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)
    window.show()
    assert window.select_folder(measurements)
    _complete_pending_scan(window)
    assert len(window.records) == 1

    window.toolbar.include_subfolders_action.setChecked(True)
    _complete_pending_scan(window)
    assert len(window.records) == 2
    window.close()

    reopened_settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    reopened = MainWindow(settings=reopened_settings)
    qtbot.addWidget(reopened)
    assert reopened.toolbar.include_subfolders_action.isChecked() is False


def test_pixel_area_and_splitter_states_persist(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    settings_path = tmp_path / "ui.ini"
    settings = QSettings(str(settings_path), QSettings.Format.IniFormat)
    settings.clear()
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)
    window.resize(1400, 850)
    window.show()
    qtbot.wait(20)
    window.toolbar.pixel_area_spin.setValue(0.123456)
    window.main_splitter.setSizes([250, 450, 700])
    window.detail_panel.set_last_expanded_body_height(220)
    window.detail_panel.set_default_splitter_sizes()
    qtbot.wait(10)
    qtbot.mouseClick(window.detail_panel.details_toggle, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(window.detail_panel.details_toggle, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: window.detail_panel.details_stack.height() == 220)
    horizontal_state = bytes(window.main_splitter.saveState())
    detail_state = bytes(window.detail_panel.splitter.saveState())
    detail_body_height = window.detail_panel.details_stack.height()
    window.close()

    reopened = MainWindow(settings=QSettings(str(settings_path), QSettings.Format.IniFormat))
    qtbot.addWidget(reopened)
    assert reopened.detail_panel._splitter_restore_pending_validation
    assert reopened.detail_panel._pending_splitter_state is not None
    assert reopened.toolbar.pixel_area_spin.value() == 0.123456
    assert bytes(reopened.main_splitter.saveState()) == horizontal_state

    reopened.resize(1400, 850)
    reopened.show()
    qtbot.waitUntil(lambda: not reopened.detail_panel._splitter_restore_pending_validation)

    assert bytes(reopened.detail_panel.splitter.saveState()) == detail_state
    assert reopened.detail_panel.details_stack.height() == detail_body_height
    assert reopened.detail_panel.last_expanded_body_height == 220


def test_stale_worker_results_cannot_overwrite_new_generation(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    old_path = _write_curve(tmp_path / "old.csv")
    new_path = _write_curve(tmp_path / "new.csv")
    old_record = analyze_file(old_path, pixel_area_cm2=0.049, root_folder=tmp_path)
    new_record = analyze_file(new_path, pixel_area_cm2=0.049, root_folder=tmp_path)
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._scan_generation = 2

    window._scan_finished(1, (old_record,))
    assert window.records == ()

    window._scan_finished(2, (new_record,))
    assert [record.absolute_path for record in window.records] == [new_path.resolve()]


def test_folder_switch_marks_records_stale_and_failure_clears_them(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    record = analyze_file(
        Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv",
        pixel_area_cm2=0.049,
    )
    window._scan_finished(window.scan_generation, (record,))
    window.results_panel.table.selectRow(0)
    assert window.toolbar.export_csv_action.isEnabled()
    qtbot.waitUntil(window.toolbar.export_plot_action.isEnabled, timeout=1_000)

    replacement_folder = tmp_path / "replacement"
    replacement_folder.mkdir()
    window._folder_selected(str(replacement_folder))

    assert window.records == (record,)
    assert not window.toolbar.export_csv_action.isEnabled()
    assert not window.toolbar.export_plot_action.isEnabled()

    window.scan_debounce_timer.stop()
    monkeypatch.setattr(QMessageBox, "critical", lambda *_args: QMessageBox.StandardButton.Ok)
    window._scan_failed(window.scan_generation, "Synthetic folder failure", "traceback")

    assert window.records == ()
    assert window.detail_panel.current_records == ()
    assert not window.toolbar.export_csv_action.isEnabled()
    assert not window.toolbar.export_plot_action.isEnabled()


def test_pixel_area_refresh_failure_clears_old_area_results(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    window._selected_folder = tmp_path
    record = analyze_file(
        Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv",
        pixel_area_cm2=0.049,
    )
    window._scan_finished(window.scan_generation, (record,))
    assert window.toolbar.export_csv_action.isEnabled()

    window._pixel_area_changed(0.1)

    assert not window.toolbar.export_csv_action.isEnabled()
    window.scan_debounce_timer.stop()
    monkeypatch.setattr(QMessageBox, "critical", lambda *_args: QMessageBox.StandardButton.Ok)
    window._scan_failed(window.scan_generation, "Synthetic area failure", "traceback")

    assert window.records == ()
    assert window.detail_panel.current_records == ()
    assert not window.toolbar.export_csv_action.isEnabled()
    assert not window.toolbar.export_plot_action.isEnabled()


def test_close_cancels_without_waiting_for_active_scan(
    qtbot, tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    started = Event()
    release = Event()

    class SlowAnalysisService:
        def analyze_folder(self, *_args, progress_callback=None, **_kwargs):  # type: ignore[no-untyped-def]
            started.set()
            assert release.wait(3.0)
            if progress_callback is not None:
                progress_callback(1, 1, None)
            return ()

    settings = _settings(tmp_path)
    window = MainWindow(
        settings=settings,
        analysis_service=cast(AnalysisService, SlowAnalysisService()),
    )
    qtbot.addWidget(window)
    window.show()
    window._selected_folder = tmp_path
    window._schedule_scan(delay_ms=0)
    window.scan_debounce_timer.stop()
    window._start_pending_scan()
    qtbot.waitUntil(started.is_set, timeout=3_000)

    close_started = perf_counter()
    assert window.close() is True
    assert perf_counter() - close_started < 0.25
    assert window._closing_after_workers
    assert not window.isVisible()
    assert window._scan_workers
    assert all(worker.cancel_requested for worker in window._scan_workers.values())
    release.set()

    qtbot.waitUntil(lambda: not window._scan_workers, timeout=3_000)
    qtbot.waitUntil(lambda: settings.contains(MAIN_WINDOW_GEOMETRY_KEY), timeout=3_000)
    assert "Signal source has been deleted" not in capsys.readouterr().err


def test_close_without_workers_ignores_late_folder_model_selection(
    qtbot,
    tmp_path: Path,
) -> None:  # type: ignore[no-untyped-def]
    settings = _settings(tmp_path)
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)
    late_folder = tmp_path / "late model selection"
    late_folder.mkdir()

    assert window.close() is True
    generation_after_close = window.scan_generation
    window.folder_explorer.selected_folder.emit(str(late_folder))

    assert window._closing_after_workers
    assert window.selected_folder is None
    assert window.scan_generation == generation_after_close
    assert not window.scan_debounce_timer.isActive()
    assert not settings.contains(LAST_FOLDER_KEY)


def test_rapid_refresh_bounds_threads_and_starts_only_the_latest_waiting_scan(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    started = tuple(Event() for _index in range(MAX_CONCURRENT_SCAN_THREADS + 1))
    releases = tuple(Event() for _index in range(MAX_CONCURRENT_SCAN_THREADS + 1))
    duplicate_started = Event()
    critical_messages: list[str] = []

    class BlockingAnalysisService:
        def __init__(self) -> None:
            self._lock = Lock()
            self._calls = 0

        @property
        def calls(self) -> int:
            with self._lock:
                return self._calls

        def analyze_folder(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
            with self._lock:
                call_index = self._calls
                self._calls += 1
            if call_index >= len(started):
                duplicate_started.set()
                raise AssertionError("A completed scan generation was started again")
            started[call_index].set()
            assert releases[call_index].wait(5.0)
            return ()

    analysis_service = BlockingAnalysisService()
    monkeypatch.setattr(
        QMessageBox,
        "critical",
        lambda _parent, _title, message: critical_messages.append(message),
    )
    window = MainWindow(
        settings=_settings(tmp_path),
        analysis_service=cast(AnalysisService, analysis_service),
    )
    qtbot.addWidget(window)
    window.show()
    window._selected_folder = tmp_path

    try:
        for index in range(MAX_CONCURRENT_SCAN_THREADS):
            window._schedule_scan(delay_ms=0)
            window.scan_debounce_timer.stop()
            window._start_pending_scan()
            qtbot.waitUntil(started[index].is_set, timeout=3_000)

        window._schedule_scan(delay_ms=0)
        window.scan_debounce_timer.stop()
        waiting_request_id = window._pending_request_id
        window._start_pending_scan()

        assert len(window._scan_threads) == MAX_CONCURRENT_SCAN_THREADS
        assert waiting_request_id not in window._scan_workers
        assert not started[-1].is_set()
        assert "Waiting for an older scan" in window.statusBar().currentMessage()

        releases[0].set()
        qtbot.waitUntil(started[-1].is_set, timeout=3_000)
        assert len(window._scan_threads) <= MAX_CONCURRENT_SCAN_THREADS
        assert waiting_request_id in window._scan_workers

        # Finish the current generation before the stale second worker. Its
        # later completion must not start the already-completed current scan
        # generation a second time.
        releases[-1].set()
        qtbot.waitUntil(
            lambda: waiting_request_id not in window._scan_workers,
            timeout=3_000,
        )
        assert not duplicate_started.is_set()

        releases[1].set()
        qtbot.waitUntil(lambda: not window._scan_workers, timeout=3_000)
        qtbot.wait(50)
        assert analysis_service.calls == MAX_CONCURRENT_SCAN_THREADS + 1
        assert not duplicate_started.is_set()
        assert critical_messages == []
    finally:
        for release in releases:
            release.set()

    window.close()


def _settings(tmp_path: Path) -> QSettings:
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.clear()
    return settings


def _write_curve(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "V (V),I (A)\n0,0.001\n-0.2,0.0009\n-0.5,0.0006\n-0.8,0\n-0.9,-0.0001\n",
        encoding="utf-8",
    )
    return path


def _complete_pending_scan(window: MainWindow) -> None:
    window.scan_debounce_timer.stop()
    assert window.selected_folder is not None
    records = window.analysis_service.analyze_folder(
        window.selected_folder,
        pixel_area_cm2=window.toolbar.pixel_area_spin.value(),
        include_subfolders=window.toolbar.include_subfolders_action.isChecked(),
    )
    window._scan_finished(window.scan_generation, records)
