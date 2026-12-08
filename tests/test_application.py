from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QEventLoop, QSettings, QTimer
from PySide6.QtWidgets import QApplication, QWidget

from jv_curve_analyzer import __version__
from jv_curve_analyzer.app import (
    APPLICATION_NAME,
    FATAL_ERROR_TEXT,
    LOG_FILE_NAME,
    ORGANIZATION_NAME,
    configure_logging,
    create_application,
    install_gui_exception_hook,
    main,
)
from jv_curve_analyzer.services.performance_monitor import DIAGNOSTICS_ENV
from jv_curve_analyzer.ui.application_splash import ApplicationSplashScreen
from jv_curve_analyzer.ui.main_window import MainWindow


def test_package_import_and_version() -> None:
    assert __version__ == "1.1.1"


def test_application_identity() -> None:
    app = create_application([])

    assert isinstance(app, QApplication)
    assert app.applicationName() == APPLICATION_NAME
    assert app.organizationName() == ORGANIZATION_NAME


def test_main_window_smoke(qtbot, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    settings = QSettings(str(tmp_path / "main-window-smoke.ini"), QSettings.Format.IniFormat)
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)

    assert window.windowTitle() == "J-V Curve Analyzer"
    assert window.centralWidget() is not None
    assert window.statusBar().currentMessage() == "Select a folder containing J-V CSV files"


def test_main_window_diagnostics_start_after_show_and_stop_on_close(
    qtbot,  # type: ignore[no-untyped-def]
    tmp_path: Path,
) -> None:
    settings = QSettings(
        str(tmp_path / "diagnostics-lifecycle.ini"),
        QSettings.Format.IniFormat,
    )
    window = MainWindow(settings=settings, diagnostics=True)
    qtbot.addWidget(window)

    assert not window.ui_stall_watchdog.is_active
    assert not window.ui_stall_watchdog.monitor_is_alive

    window.show()
    qtbot.waitUntil(lambda: window.ui_stall_watchdog.monitor_is_alive)
    assert window.ui_stall_watchdog.is_active

    window.close()
    assert not window.ui_stall_watchdog.is_active
    qtbot.waitUntil(lambda: not window.ui_stall_watchdog.monitor_is_alive)
    assert not window.ui_stall_watchdog.monitor_is_alive


def test_logging_writes_rotating_development_log(tmp_path) -> None:  # type: ignore[no-untyped-def]
    try:
        log_path = configure_logging(tmp_path)
        logging.getLogger("jv_curve_analyzer.test").info("release log test")

        assert log_path == tmp_path / LOG_FILE_NAME
        assert "release log test" in log_path.read_text(encoding="utf-8")
    finally:
        logging.shutdown()
        logging.getLogger().handlers.clear()


def test_release_smoke_cli_analyzes_fixture_without_opening_window(
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    fixture = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"
    monkeypatch.setattr("jv_curve_analyzer.app.configure_logging", lambda: None)

    assert main(["--release-smoke", str(fixture)]) == 0


def test_gui_smoke_cli_constructs_splash_real_window_and_exits(
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    lifecycle: list[str] = []

    class TrackingSplash(ApplicationSplashScreen):
        def show_centered(self, screen=None) -> None:  # type: ignore[no-untyped-def]
            lifecycle.append("splash_started")
            super().show_centered(screen)

        def finish(self, main_window: QWidget) -> None:
            lifecycle.append("splash_finished")
            super().finish(main_window)

    monkeypatch.setattr("jv_curve_analyzer.app.configure_logging", lambda: None)
    monkeypatch.setattr("jv_curve_analyzer.app.ApplicationSplashScreen", TrackingSplash)

    assert main(["--gui-smoke"]) == 0
    assert lifecycle == ["splash_started", "splash_finished"]


def test_no_splash_cli_shows_main_window_without_constructing_splash(
    qapp, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    import jv_curve_analyzer.ui.main_window as main_window_module

    shown: list[bool] = []
    event_loop_calls: list[QApplication] = []

    class FakeMainWindow(QWidget):
        def show(self) -> None:
            shown.append(True)
            super().show()

    class ForbiddenSplash:
        def __init__(self) -> None:
            raise AssertionError("--no-splash must bypass splash construction")

    monkeypatch.setattr("jv_curve_analyzer.app.configure_logging", lambda: None)
    monkeypatch.setattr("jv_curve_analyzer.app.ApplicationSplashScreen", ForbiddenSplash)
    monkeypatch.setattr(main_window_module, "MainWindow", FakeMainWindow)
    monkeypatch.setattr(
        "jv_curve_analyzer.app._execute_application",
        lambda app: event_loop_calls.append(app) or 0,
    )

    assert main(["--no-splash"]) == 0
    assert shown == [True]
    assert event_loop_calls == [qapp]


def test_splash_paints_before_queued_window_initialization_without_event_pumping(
    qapp, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    import jv_curve_analyzer.ui.main_window as main_window_module

    events: list[str] = []
    windows: list[QWidget] = []
    loop = QEventLoop()

    class TrackingSplash(ApplicationSplashScreen):
        def __init__(self) -> None:
            super().__init__(minimum_visible_ms=0, fade_in_duration_ms=0, fade_out_duration_ms=0)

        def paintEvent(self, event) -> None:  # type: ignore[no-untyped-def]  # noqa: N802
            events.append("paint")
            super().paintEvent(event)

    class TrackingWindow(QWidget):
        def __init__(self) -> None:
            super().__init__()
            events.append("construct")
            windows.append(self)

        def show(self) -> None:
            super().show()
            events.append("visible")
            QTimer.singleShot(0, loop.quit)

    def execute(_app) -> int:  # type: ignore[no-untyped-def]
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(lambda: loop.exit(9))
        timeout.start(5_000)
        return loop.exec()

    def forbidden_pump(*_args) -> None:  # type: ignore[no-untyped-def]
        raise AssertionError("Startup must use the Qt event loop, not processEvents")

    monkeypatch.delenv("JV_CURVE_ANALYZER_NO_SPLASH", raising=False)
    monkeypatch.setattr("jv_curve_analyzer.app.configure_logging", lambda: None)
    monkeypatch.setattr("jv_curve_analyzer.app.performance_debug_enabled", lambda: False)
    monkeypatch.setattr("jv_curve_analyzer.app.ApplicationSplashScreen", TrackingSplash)
    monkeypatch.setattr(main_window_module, "MainWindow", TrackingWindow)
    monkeypatch.setattr("jv_curve_analyzer.app._execute_application", execute)
    try:
        with monkeypatch.context() as pump_patch:
            pump_patch.setattr(QApplication, "processEvents", forbidden_pump)
            result = main([])
        assert result == 0
        assert events.index("paint") < events.index("construct") < events.index("visible")
    finally:
        for window in windows:
            window.close()


@pytest.mark.parametrize(
    ("arguments", "diagnostics_environment"),
    (
        (("--diagnostics", "--no-splash"), None),
        (("--no-splash",), "true"),
    ),
    ids=("cli", "environment"),
)
def test_diagnostics_opt_in_is_passed_to_main_window(
    qapp,
    monkeypatch,
    arguments: tuple[str, ...],
    diagnostics_environment: str | None,
) -> None:  # type: ignore[no-untyped-def]
    import jv_curve_analyzer.ui.main_window as main_window_module

    diagnostics_arguments: list[bool | None] = []
    windows: list[QWidget] = []

    class FakeMainWindow(QWidget):
        def __init__(self, *, diagnostics: bool | None = None) -> None:
            super().__init__()
            diagnostics_arguments.append(diagnostics)
            windows.append(self)

    monkeypatch.delenv(DIAGNOSTICS_ENV, raising=False)
    if diagnostics_environment is not None:
        monkeypatch.setenv(DIAGNOSTICS_ENV, diagnostics_environment)
    monkeypatch.setattr("jv_curve_analyzer.app.configure_logging", lambda: None)
    monkeypatch.setattr(main_window_module, "MainWindow", FakeMainWindow)
    monkeypatch.setattr("jv_curve_analyzer.app._execute_application", lambda _app: 0)

    try:
        assert main(arguments) == 0
        assert diagnostics_arguments == [True]
        assert windows[0].isVisible()
        assert QApplication.instance() is qapp
    finally:
        for window in windows:
            window.close()


def test_remembered_folder_restore_runs_only_after_window_is_visible(
    qtbot, tmp_path: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    settings = QSettings(str(tmp_path / "startup.ini"), QSettings.Format.IniFormat)
    settings.setValue("folders/last_selected", str(tmp_path))
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)
    restored_while_visible: list[bool] = []

    def record_restore(_folder: str | Path) -> bool:
        restored_while_visible.append(window.isVisible())
        return True

    monkeypatch.setattr(window.folder_explorer, "request_current_folder", record_restore)
    QApplication.processEvents()
    assert restored_while_visible == []

    window.show()
    qtbot.waitUntil(lambda: bool(restored_while_visible))

    assert restored_while_visible == [True]


def test_remembered_folder_restore_uses_folder_visibility_route(
    qtbot,
    tmp_path: Path,
    monkeypatch,
) -> None:  # type: ignore[no-untyped-def]
    remembered = tmp_path / "Long restored experiment" / "Nested measurement export" / "20260619"
    remembered.mkdir(parents=True)
    settings = QSettings(str(tmp_path / "visibility-startup.ini"), QSettings.Format.IniFormat)
    settings.setValue("folders/last_selected", str(remembered))
    window = MainWindow(settings=settings)
    qtbot.addWidget(window)
    visibility_paths: list[Path] = []
    ensure_visible = window.folder_explorer.ensure_current_folder_name_visible

    def record_visibility(index) -> None:  # type: ignore[no-untyped-def]
        visibility_paths.append(
            Path(window.folder_explorer.file_system_model.filePath(index)).resolve(strict=False)
        )
        ensure_visible(index)

    monkeypatch.setattr(
        window.folder_explorer,
        "ensure_current_folder_name_visible",
        record_visibility,
    )
    window.show()
    qtbot.waitUntil(
        lambda: window.folder_explorer.current_folder == remembered.resolve(),
        timeout=5_000,
    )

    assert remembered.resolve() in visibility_paths
    window.scan_debounce_timer.stop()


def test_gui_exception_hook_logs_traceback_but_shows_only_safe_text(
    monkeypatch, caplog
) -> None:  # type: ignore[no-untyped-def]
    shown_messages: list[str] = []
    monkeypatch.setattr(
        "jv_curve_analyzer.app._show_fatal_error_dialog",
        shown_messages.append,
    )
    previous_hook = install_gui_exception_hook(exit_application=False)
    caplog.set_level(logging.CRITICAL)
    try:
        try:
            raise RuntimeError("technical traceback detail")
        except RuntimeError:
            exception_type, exception, traceback_object = sys.exc_info()
            assert exception_type is not None and exception is not None
            sys.excepthook(exception_type, exception, traceback_object)
    finally:
        sys.excepthook = previous_hook

    assert shown_messages == [FATAL_ERROR_TEXT]
    assert "technical traceback detail" not in shown_messages[0]
    assert "technical traceback detail" in caplog.text


def test_startup_failure_returns_error_and_shows_safe_dialog(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    shown_messages: list[str] = []
    monkeypatch.setattr("jv_curve_analyzer.app.configure_logging", lambda: None)
    monkeypatch.setattr(
        "jv_curve_analyzer.app.create_application",
        lambda _argv: (_ for _ in ()).throw(RuntimeError("startup internals")),
    )
    monkeypatch.setattr(
        "jv_curve_analyzer.app._show_fatal_error_dialog",
        shown_messages.append,
    )

    assert main([]) == 1
    assert shown_messages == [
        "J-V Curve Analyzer could not start. Details were written to the application log."
    ]
