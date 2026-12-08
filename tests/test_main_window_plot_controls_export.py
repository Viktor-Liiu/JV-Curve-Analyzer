"""Main-window integration for persistent plot controls and clean export actions."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from threading import Event, current_thread
from time import perf_counter

import pytest
from PySide6.QtCore import QMimeData, QSettings, Qt, QThread
from PySide6.QtWidgets import QApplication

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.plotting.plot_options import PlotOptions
from jv_curve_analyzer.services.plot_export import (
    EncodedPng,
    PlotExportCancelled,
    PlotExportExistsError,
    PlotExportFormat,
    PlotExportRequest,
    PngRaster,
    build_plot_mime_data,
    encode_png,
    prepare_plot_export_target,
    snapshot_plot_export_target,
)
from jv_curve_analyzer.services.settings_service import SettingsService
from jv_curve_analyzer.ui.main_window import MainWindow

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_main_window_restores_and_persists_visual_options_without_reanalysis(
    qtbot,
    tmp_path: Path,
) -> None:  # type: ignore[no-untyped-def]
    settings = _settings(tmp_path)
    restored = replace(
        PlotOptions(),
        show_voc_marker=False,
        show_pmax_area=False,
        show_metric_ff=False,
        transparent_background=True,
    )
    service = SettingsService(settings)
    service.set_plot_options(restored)
    service.sync()

    window = MainWindow(settings=settings)
    qtbot.addWidget(window)

    assert window.detail_panel.plot_controls.options == restored
    assert window.detail_panel.plot_widget.options == restored
    assert window.detail_panel.overlay_plot_widget.options == restored

    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    original_metrics = record.metrics
    window._scan_finished(window.scan_generation, (record,))
    window.results_panel.table.selectRow(0)
    qtbot.waitUntil(lambda: window.detail_panel.current_records == (record,))

    window.detail_panel.plot_controls.grid_checkbox.setChecked(False)
    window._save_settings()

    persisted = SettingsService(settings).plot_options()
    assert not persisted.show_grid
    assert persisted.transparent_background
    assert window.detail_panel.plot_widget.current_record is record
    assert window.detail_panel.plot_widget.current_record.metrics is original_metrics
    assert window.records[0].metrics is original_metrics


def test_plot_export_controls_track_authoritative_selection_state(
    qtbot,
    tmp_path: Path,
) -> None:  # type: ignore[no-untyped-def]
    window, record = _window_with_selected_record(qtbot, tmp_path)
    controls = window.detail_panel.plot_controls

    assert window.toolbar.export_plot_action.isEnabled()
    assert all(button.isEnabled() for button in controls.export_buttons)
    assert window.detail_panel.current_records == (record,)

    window._selected_folder = tmp_path
    window._schedule_scan(delay_ms=60_000)
    try:
        assert not window.toolbar.export_plot_action.isEnabled()
        assert all(not button.isEnabled() for button in controls.export_buttons)
    finally:
        window.scan_debounce_timer.stop()


def test_copy_buttons_publish_native_png_and_svg_mime_data(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    window, _record = _window_with_selected_record(qtbot, tmp_path)
    copied: list[tuple[PlotExportRequest, PlotExportFormat, QMimeData]] = []

    def copy(
        request: PlotExportRequest, image_format: PlotExportFormat, *, png: EncodedPng | None
    ) -> None:
        assert QThread.currentThread() == QApplication.instance().thread()
        assert (png is not None) == (image_format is PlotExportFormat.PNG)
        copied.append((request, image_format, build_plot_mime_data(request, image_format, png=png)))

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.copy_plot_to_clipboard",
        copy,
    )

    qtbot.mouseClick(
        window.detail_panel.plot_controls.copy_png_button,
        Qt.MouseButton.LeftButton,
    )
    qtbot.waitUntil(lambda: len(copied) == 1)
    assert copied[0][1] is PlotExportFormat.PNG
    png_mime = copied[0][2]
    assert png_mime.hasFormat("image/png")
    assert png_mime.hasImage()
    assert bytes(png_mime.data("image/png")).startswith(b"\x89PNG\r\n\x1a\n")

    qtbot.mouseClick(
        window.detail_panel.plot_controls.copy_svg_button,
        Qt.MouseButton.LeftButton,
    )
    assert copied[1][1] is PlotExportFormat.SVG
    assert copied[0][0] == copied[1][0]
    svg_mime = copied[1][2]
    assert svg_mime.hasFormat("image/svg+xml")
    assert svg_mime.hasText()
    assert "<svg" in svg_mime.text()


@pytest.mark.parametrize(
    ("button_name", "image_format"),
    (
        ("save_png_button", PlotExportFormat.PNG),
        ("save_svg_button", PlotExportFormat.SVG),
    ),
)
def test_explicit_save_buttons_use_clean_fixed_format_export_without_live_mutation(
    qtbot,
    tmp_path: Path,
    monkeypatch,
    button_name: str,
    image_format: PlotExportFormat,
) -> None:  # type: ignore[no-untyped-def]
    window, _record = _window_with_selected_record(qtbot, tmp_path)
    before = _live_figure_state(window)
    target = tmp_path / f"button-export{image_format.suffix}"
    dialog_calls: list[tuple[Path, PlotExportFormat, str, bool]] = []

    def choose(
        _parent,
        suggested: Path,
        *,
        default_format: PlotExportFormat,
        title: str,
        fixed_format: bool,
    ):  # type: ignore[no-untyped-def]
        dialog_calls.append((Path(suggested), default_format, title, fixed_format))
        return prepare_plot_export_target(target)

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.choose_plot_export_target",
        choose,
    )

    button = getattr(window.detail_panel.plot_controls, button_name)
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)

    qtbot.waitUntil(target.is_file, timeout=5_000)
    qtbot.waitUntil(lambda: window._active_plot_export is None, timeout=5_000)
    assert target.is_file()
    if image_format is PlotExportFormat.PNG:
        assert target.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    else:
        assert "<svg" in target.read_text(encoding="utf-8")
    assert dialog_calls == [
        (
            tmp_path / f"Synthetic Cell 1_jv_plot{image_format.suffix}",
            image_format,
            f"Save {image_format.value.upper()} Plot",
            True,
        )
    ]
    assert _live_figure_state(window) == before


def test_plot_publish_is_off_thread_and_reentry_is_bounded(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # type: ignore[no-untyped-def]
    window, record = _window_with_selected_record(qtbot, tmp_path)
    target = prepare_plot_export_target(tmp_path / "bounded.svg")
    started = Event()
    release = Event()
    calls: list[tuple[str, bytes, bool]] = []
    dialog_calls = 0

    def choose(*_args: object, **_kwargs: object):  # type: ignore[no-untyped-def]
        nonlocal dialog_calls
        dialog_calls += 1
        return target

    def render(request: PlotExportRequest, image_format: PlotExportFormat) -> bytes:
        assert request.records == (record,)
        assert image_format is PlotExportFormat.SVG
        return b"immutable rendered SVG"

    def blocked_publish(
        payload: bytes,
        prepared,
        *,
        overwrite: bool = False,
        expected_target=None,
        cancel_requested=None,
    ):  # type: ignore[no-untyped-def]
        calls.append((current_thread().name, payload, overwrite))
        assert prepared == target
        assert expected_target is None
        assert cancel_requested is not None and not cancel_requested()
        started.set()
        assert release.wait(3.0)
        return target.target

    monkeypatch.setattr("jv_curve_analyzer.ui.main_window.choose_plot_export_target", choose)
    monkeypatch.setattr("jv_curve_analyzer.ui.main_window.render_plot_bytes", render)
    monkeypatch.setattr("jv_curve_analyzer.ui.main_window.publish_plot_bytes", blocked_publish)

    try:
        started_at = perf_counter()
        window._save_plot(PlotExportFormat.SVG)
        assert perf_counter() - started_at < 0.25
        assert started.wait(timeout=1.0)
        assert window._active_plot_export is not None
        assert not window.toolbar.export_plot_action.isEnabled()
        assert all(
            not button.isEnabled() for button in window.detail_panel.plot_controls.export_buttons
        )

        window._save_plot(PlotExportFormat.SVG)
        assert dialog_calls == 1
        assert len(calls) == 1
        assert "already in progress" in window.statusBar().currentMessage().lower()
    finally:
        release.set()

    qtbot.waitUntil(lambda: window._active_plot_export is None, timeout=3_000)
    assert calls == [(calls[0][0], b"immutable rendered SVG", False)]
    assert calls[0][0].startswith("jv-plot-export-")
    assert calls[0][0] != current_thread().name
    assert window.toolbar.export_plot_action.isEnabled()


def test_plot_overwrite_probe_and_publish_run_off_thread_but_confirm_on_gui(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # type: ignore[no-untyped-def]
    window, _record = _window_with_selected_record(qtbot, tmp_path)
    target = prepare_plot_export_target(tmp_path / "existing.png")
    target.target.write_bytes(b"existing")
    existing_snapshot = snapshot_plot_export_target(target.target)
    attempts: list[tuple[str, bool]] = []
    confirmations_on_gui_thread: list[bool] = []

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.choose_plot_export_target",
        lambda *_args, **_kwargs: target,
    )
    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.render_plot_bytes",
        lambda *_args: b"captured PNG",
    )

    def publish(
        _payload: bytes,
        _prepared,
        *,
        overwrite: bool = False,
        expected_target=None,
        cancel_requested=None,
    ):  # type: ignore[no-untyped-def]
        attempts.append((current_thread().name, overwrite))
        if not overwrite:
            assert expected_target is None
            raise PlotExportExistsError(target.target, existing_snapshot)
        assert expected_target == existing_snapshot
        assert cancel_requested is not None and not cancel_requested()
        return target.target

    def confirm(*_args: object) -> bool:
        application = QApplication.instance()
        confirmations_on_gui_thread.append(
            application is not None and application.thread() == QThread.currentThread()
        )
        return True

    monkeypatch.setattr("jv_curve_analyzer.ui.main_window.publish_plot_bytes", publish)
    monkeypatch.setattr("jv_curve_analyzer.ui.main_window.confirm_file_overwrite", confirm)

    window._save_plot(PlotExportFormat.PNG)

    qtbot.waitUntil(lambda: window._active_plot_export is None, timeout=3_000)
    assert [overwrite for _name, overwrite in attempts] == [False, True]
    assert all(name.startswith("jv-plot-export-") for name, _overwrite in attempts)
    assert all(name != current_thread().name for name, _overwrite in attempts)
    assert confirmations_on_gui_thread == [True]
    assert "Exported plot" in window.statusBar().currentMessage()


def test_close_invalidates_blocked_plot_publish_without_waiting(
    qtbot,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # type: ignore[no-untyped-def]
    window, _record = _window_with_selected_record(qtbot, tmp_path)
    target = prepare_plot_export_target(tmp_path / "slow.svg")
    started = Event()
    release = Event()

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.choose_plot_export_target",
        lambda *_args, **_kwargs: target,
    )
    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.render_plot_bytes",
        lambda *_args: b"captured SVG",
    )

    def blocked_publish(
        *_args: object,
        cancel_requested=None,
        **_kwargs: object,
    ) -> Path:  # type: ignore[no-untyped-def]
        started.set()
        assert release.wait(3.0)
        if cancel_requested is not None and cancel_requested():
            raise PlotExportCancelled("cancelled")
        return target.target

    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.publish_plot_bytes",
        blocked_publish,
    )

    window._save_plot(PlotExportFormat.SVG)
    assert started.wait(timeout=1.0)
    export_thread = window._plot_export_thread
    assert export_thread is not None

    close_started = perf_counter()
    assert window.close() is True
    assert perf_counter() - close_started < 0.25
    assert window._active_plot_export is None

    release.set()
    export_thread.join(timeout=2.0)
    assert not export_thread.is_alive()


@pytest.mark.parametrize("destination", ["copy", "save"])
def test_close_invalidates_blocked_png_encoder(
    qtbot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, destination: str
) -> None:  # type: ignore[no-untyped-def]
    window, _record = _window_with_selected_record(qtbot, tmp_path)
    target = prepare_plot_export_target(tmp_path / "pending.png")
    entered, release = Event(), Event()
    copied: list[object] = []

    def blocked(raster: PngRaster) -> EncodedPng:
        assert current_thread().name.startswith("jv-png-encode-")
        assert isinstance(raster.rgba, bytes)
        entered.set()
        assert release.wait(3.0)
        return encode_png(raster)

    monkeypatch.setattr("jv_curve_analyzer.ui.main_window.encode_png", blocked)
    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.choose_plot_export_target", lambda *_a, **_k: target
    )
    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.copy_plot_to_clipboard",
        lambda *_a, **_k: copied.append(True),
    )
    try:
        getattr(window.detail_panel.plot_controls, f"{destination}_png_button").click()
        assert entered.wait(1.0)
        thread = window._plot_export_thread
        assert thread is not None
        assert not window.toolbar.export_plot_action.isEnabled()
        assert not any(b.isEnabled() for b in window.detail_panel.plot_controls.export_buttons)
        window._copy_plot(PlotExportFormat.SVG)
        window._save_plot(PlotExportFormat.PNG)
        assert window._plot_export_thread is thread
        assert window.close()
        assert window._active_plot_export is None
    finally:
        release.set()
    thread.join(3.0)
    assert not thread.is_alive()
    QApplication.processEvents()
    assert not copied
    assert not target.target.exists()


def test_png_encoder_failure_restores_export_actions(
    qtbot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    window, _record = _window_with_selected_record(qtbot, tmp_path)
    errors: list[str] = []

    def fail(_raster: PngRaster) -> EncodedPng:
        raise OSError("encoder error")

    monkeypatch.setattr("jv_curve_analyzer.ui.main_window.encode_png", fail)
    monkeypatch.setattr(
        "jv_curve_analyzer.ui.main_window.QMessageBox.critical",
        lambda _parent, _title, message: errors.append(message),
    )
    window._copy_plot(PlotExportFormat.PNG)
    qtbot.waitUntil(lambda: window._active_plot_export is None)
    assert errors == ["PNG encoding failed: encoder error"]
    assert window.toolbar.export_plot_action.isEnabled()
    assert all(b.isEnabled() for b in window.detail_panel.plot_controls.export_buttons)


@pytest.mark.parametrize("extension", ["csv", "png"])
@pytest.mark.parametrize("dialog", ["choose", "overwrite"])
def test_close_during_modal_dialog_does_not_revive_an_export(
    qtbot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extension: str, dialog: str
) -> None:  # type: ignore[no-untyped-def]
    window, _record = _window_with_selected_record(qtbot, tmp_path)
    target = tmp_path / f"unrelated.{extension}"
    target.write_bytes(b"keep")

    def choose(*_args: object, **_kwargs: object) -> object:
        if dialog == "choose":
            window.close()
        return target if extension == "csv" else prepare_plot_export_target(target)

    def confirm(*_args: object) -> bool:
        window.close()
        return True

    kind = "csv" if extension == "csv" else "plot"
    monkeypatch.setattr(f"jv_curve_analyzer.ui.main_window.choose_{kind}_export_target", choose)
    monkeypatch.setattr("jv_curve_analyzer.ui.main_window.confirm_file_overwrite", confirm)
    getattr(window, f"_export_{kind}")()
    qtbot.waitUntil(lambda: window._closing_after_workers)
    assert window._active_plot_export is None and window._active_csv_export is None
    assert target.read_bytes() == b"keep"


def _window_with_selected_record(
    qtbot,
    tmp_path: Path,
):  # type: ignore[no-untyped-def]
    window = MainWindow(settings=_settings(tmp_path))
    qtbot.addWidget(window)
    record = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    window._selected_folder = tmp_path
    window._scan_finished(window.scan_generation, (record,))
    window.results_panel.table.selectRow(0)
    qtbot.waitUntil(lambda: window.detail_panel.current_records == (record,))
    return window, record


def _live_figure_state(window: MainWindow) -> tuple[object, ...]:
    figure = window.detail_panel.plot_widget.figure
    axes = figure.axes[0]
    legend = axes.get_legend()
    subplot = figure.subplotpars
    return (
        tuple(float(value) for value in figure.get_size_inches()),
        float(figure.dpi),
        tuple(id(item) for item in figure.axes),
        tuple(float(value) for value in axes.get_position().bounds),
        tuple(float(value) for value in axes.get_xlim()),
        tuple(float(value) for value in axes.get_ylim()),
        (subplot.left, subplot.right, subplot.bottom, subplot.top),
        (len(axes.lines), len(axes.patches), len(axes.collections), len(axes.texts)),
        None if legend is None else tuple(text.get_text() for text in legend.get_texts()),
        window.detail_panel.plot_widget.options,
    )


def _settings(tmp_path: Path) -> QSettings:
    settings = QSettings(
        str(tmp_path / "main-window-plot-controls.ini"),
        QSettings.Format.IniFormat,
    )
    settings.clear()
    return settings
