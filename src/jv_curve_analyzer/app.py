"""PySide6 application bootstrap."""

from __future__ import annotations

import argparse
import ctypes
import logging
import os
import stat
import sys
import tempfile
from collections.abc import Callable, Sequence
from logging.handlers import RotatingFileHandler
from pathlib import Path
from time import monotonic
from types import TracebackType

from PySide6.QtCore import QEventLoop, QSettings, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from jv_curve_analyzer.i18n import install_language, preferred_language, tr
from jv_curve_analyzer.services.performance_monitor import (
    configure_idle_diagnostics,
    log_idle_trace_summary,
    performance_debug_enabled,
    record_idle_event,
)
from jv_curve_analyzer.ui.application_splash import ApplicationSplashScreen
from jv_curve_analyzer.ui.branding import application_icon
from jv_curve_analyzer.ui.style import apply_application_style
from jv_curve_analyzer.version import __version__

ORGANIZATION_NAME = "Viktor Liu"
APPLICATION_NAME = "J-V Curve Analyzer"
LOG_FILE_NAME = "jv_curve_analyzer.log"
FATAL_ERROR_TEXT = (
    "J-V Curve Analyzer encountered an unexpected error and must close. "
    "Details were written to the application log."
)
STARTUP_ERROR_TEXT = (
    "J-V Curve Analyzer could not start. Details were written to the application log."
)

type ExceptionHook = Callable[
    [type[BaseException], BaseException, TracebackType | None],
    None,
]


def configure_logging(log_directory: str | Path | None = None) -> Path | None:
    """Configure console and rotating per-user file logging."""
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    handlers: list[logging.Handler] = [stream_handler]
    log_path: Path | None = None
    try:
        directory = Path(log_directory) if log_directory is not None else _default_log_directory()
        directory.mkdir(parents=True, exist_ok=True)
        log_path = directory / LOG_FILE_NAME
        file_handler = RotatingFileHandler(
            log_path,
            maxBytes=1_000_000,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        handlers.append(file_handler)
    except OSError as error:
        stream_handler.handle(
            logging.LogRecord(
                __name__,
                logging.WARNING,
                __file__,
                0,
                f"Could not initialize file logging: {error}",
                (),
                None,
            )
        )
    logging.basicConfig(
        level=logging.INFO,
        handlers=handlers,
        force=True,
    )
    return log_path


def create_application(argv: Sequence[str] | None = None) -> QApplication:
    """Return the process QApplication with stable application identity."""
    existing = QApplication.instance()
    if existing is not None and not isinstance(existing, QApplication):
        raise RuntimeError("A non-GUI Qt application instance already exists")
    app = existing or QApplication(list(argv) if argv is not None else sys.argv)
    app.setApplicationName(APPLICATION_NAME)
    app.setApplicationDisplayName(APPLICATION_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(ORGANIZATION_NAME)
    app.setWindowIcon(application_icon())
    apply_application_style(app)
    return app


def main(argv: Sequence[str] | None = None) -> int:
    """Launch the desktop application."""
    arguments = list(argv) if argv is not None else sys.argv[1:]
    if arguments[:1] == ["--apply-update"]:
        from jv_curve_analyzer.services.update_install import run_update_helper

        return run_update_helper(arguments[1:])
    parser = _argument_parser()
    options = parser.parse_args(arguments)
    configure_logging()
    logger = logging.getLogger(__name__)
    if options.release_smoke is not None:
        try:
            from jv_curve_analyzer.release_smoke import validate_reference_release_fixture

            record = validate_reference_release_fixture(options.release_smoke)
        except Exception:  # release boundary must return a useful process exit code
            logger.exception("Release smoke failed: %s", options.release_smoke)
            return 1
        logger.info(
            "Release smoke passed: %s points=%s PCE=%s",
            record.absolute_path,
            record.point_count,
            record.pce_percent,
        )
        return 0

    logger.info("Starting %s %s", APPLICATION_NAME, __version__)
    previous_hook: ExceptionHook | None = None
    splash: ApplicationSplashScreen | None = None
    try:
        app = create_application([sys.argv[0]])
        previous_hook = install_gui_exception_hook(show_dialog=not options.gui_smoke)
        if options.gui_smoke:
            return _run_gui_smoke(app)

        settings = (
            _portable_settings(Path(sys.executable).parent)
            if getattr(sys, "frozen", False)
            else None
        )
        install_language(app, preferred_language(settings if settings is not None else QSettings()))

        if getattr(sys, "frozen", False):
            from jv_curve_analyzer.services.update_feed import UpdateError
            from jv_curve_analyzer.services.update_install import register_running_app

            try:
                register_running_app()
            except UpdateError:
                QMessageBox.information(
                    None,
                    APPLICATION_NAME,
                    tr("An update is in progress. Please try again shortly."),
                )
                return 1

        show_splash = not options.no_splash and not _environment_flag_enabled(
            "JV_CURVE_ANALYZER_NO_SPLASH"
        )
        if show_splash:
            splash = ApplicationSplashScreen()
            splash.show_centered()

        diagnostics_enabled = bool(
            options.diagnostics or options.trace_idle is not None or performance_debug_enabled()
        )
        if diagnostics_enabled:
            configure_idle_diagnostics(
                True,
                trace_callbacks=options.trace_idle is not None,
            )
            logger.info(
                "Diagnostics mode enabled: UI heartbeat and rate-limited stack dumps are active"
            )

        window: QWidget | None = None

        def initialize_window() -> None:
            nonlocal window
            from jv_curve_analyzer.ui.main_window import MainWindow

            if splash is not None:
                splash.set_status(tr("Preparing interface…"))
            if settings is not None:
                window = MainWindow(settings=settings, diagnostics=diagnostics_enabled)
            else:
                window = MainWindow(diagnostics=True) if diagnostics_enabled else MainWindow()
            if splash is None:
                window.show()
            else:
                splash.finish(window)
            if getattr(sys, "frozen", False):
                from jv_curve_analyzer.services.update_install import signal_update_ready

                _acknowledge_visible_window(window, signal_update_ready)
                if options.trace_idle is None:
                    window.updates.schedule()
            if options.trace_idle is not None:
                _start_idle_trace_timer(app, window, seconds=options.trace_idle)

        def initialize_after_paint() -> None:
            try:
                initialize_window()
            except Exception:
                logger.exception("Fatal application startup failure after splash paint")
                if splash is not None:
                    splash.dismiss(animated=False)
                _show_fatal_error_dialog(STARTUP_ERROR_TEXT)
                app.exit(1)

        if splash is not None:
            splash.first_painted.connect(initialize_after_paint)
        else:
            initialize_window()
        return _execute_application(app)
    except Exception:
        logger.exception("Fatal application startup or event-loop failure")
        if splash is not None:
            splash.dismiss(animated=False)
        if not options.gui_smoke:
            _show_fatal_error_dialog(STARTUP_ERROR_TEXT)
        return 1
    finally:
        if previous_hook is not None:
            sys.excepthook = previous_hook


def _portable_settings(root: Path) -> QSettings | None:
    """Opt in with an ordinary file beside the EXE. Never merge in registry defaults."""
    path = root / "JV Curve Analyzer.portable.ini"
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (
        not stat.S_ISREG(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & 0x400
        or info.st_nlink != 1
    ):
        raise OSError("Portable settings must be a regular, unlinked INI file.")
    settings = QSettings(str(path), QSettings.Format.IniFormat)
    settings.setFallbacksEnabled(False)
    return settings


def _acknowledge_visible_window(window: QWidget, ready: Callable[[], None]) -> None:
    """Splash.finish may defer showing the main window. Wait for a live event loop too."""

    def acknowledge() -> None:
        if window.isVisible():
            ready()
        else:
            QTimer.singleShot(100, window, acknowledge)

    QTimer.singleShot(100, window, acknowledge)


def _execute_application(app: QApplication) -> int:
    """Enter the production Qt event loop."""
    return app.exec()


def install_gui_exception_hook(
    *,
    show_dialog: bool = True,
    exit_application: bool = True,
) -> ExceptionHook:
    """Log unexpected GUI exceptions, show safe text, and request an orderly exit."""
    previous_hook = sys.excepthook
    handling_exception = False

    def handle_exception(
        exception_type: type[BaseException],
        exception: BaseException,
        traceback_object: TracebackType | None,
    ) -> None:
        nonlocal handling_exception
        if issubclass(exception_type, KeyboardInterrupt):
            previous_hook(exception_type, exception, traceback_object)
            return
        if handling_exception:
            logging.getLogger(__name__).critical(
                "Exception raised while handling another GUI exception",
                exc_info=(exception_type, exception, traceback_object),
            )
            return

        handling_exception = True
        try:
            logging.getLogger(__name__).critical(
                "Unhandled GUI exception",
                exc_info=(exception_type, exception, traceback_object),
            )
            if show_dialog:
                _show_fatal_error_dialog(FATAL_ERROR_TEXT)
            app = QApplication.instance()
            if exit_application and isinstance(app, QApplication):
                QTimer.singleShot(0, app, lambda: app.exit(1))
        except Exception:
            logging.getLogger(__name__).exception("Failed while reporting a GUI exception")
        finally:
            handling_exception = False

    sys.excepthook = handle_exception
    return previous_hook


def _run_gui_smoke(app: QApplication) -> int:
    """Exercise packaged splash, window, Details, folder model, and About resources."""
    from jv_curve_analyzer.release_smoke import (
        validate_clipboard_plot,
        validate_preview_exports,
        validate_settings_round_trip,
    )
    from jv_curve_analyzer.services.plot_export import PlotExportFormat
    from jv_curve_analyzer.ui.dialogs.about_dialog import AboutDialog
    from jv_curve_analyzer.ui.main_window import MainWindow
    from jv_curve_analyzer.ui.updates import LAST

    with tempfile.TemporaryDirectory(prefix="jv_curve_analyzer_gui_smoke_") as temporary:
        measurements = Path(temporary) / "measurements"
        measurements.mkdir()
        for index in range(18):
            (measurements / f"Pixel {index + 1}.csv").write_text(
                "V (V),I (A)\n0,0.001\n-0.2,0.0009\n-0.5,0.0006\n-0.8,0\n-0.9,-0.0001\n",
                encoding="utf-8",
            )
        smoke_loop = QEventLoop(app)
        settings = QSettings(
            str(Path(temporary) / "gui-smoke.ini"),
            QSettings.Format.IniFormat,
        )
        window = MainWindow(settings=settings)
        splash = ApplicationSplashScreen(
            minimum_visible_ms=0,
            fade_in_duration_ms=0,
            fade_out_duration_ms=0,
        )
        splash.show_centered()
        splash_started = splash.isVisible()
        splash.finish(window)
        splash_finished = not splash.isVisible()

        validation_timer = QTimer(window)
        validation_timer.setInterval(25)
        live_check = os.environ.get("JV_RELEASE_CHECK_LATEST") == "1"
        deadline = monotonic() + (50.0 if live_check else 20.0)
        validation_phase = "scan"

        def complete(exit_code: int) -> None:
            validation_timer.stop()
            window.close()
            smoke_loop.exit(exit_code)

        def verify_loaded_features() -> None:
            nonlocal validation_phase
            try:
                if monotonic() > deadline:
                    raise RuntimeError(f"GUI feature smoke timed out during {validation_phase}")
                if validation_phase == "update":
                    if window.updates.phase:
                        return
                    if not settings.contains(LAST):
                        raise RuntimeError("The packaged GitHub check did not succeed")
                    window.updates._automatic_check()
                    if window.updates.phase:
                        raise RuntimeError("Repeated update check within the 24-hour interval")
                    logging.getLogger(__name__).info("Packaged GitHub check and cooldown passed")
                    complete(0)
                    return
                if validation_phase == "scan":
                    if not window._dataset_is_fresh or window._scan_workers:
                        return
                    if len(window.records) != 18 or not all(r.is_plottable for r in window.records):
                        raise RuntimeError("The packaged folder scan did not analyze 18 curves")
                    window.results_panel.table.selectRow(0)
                    validation_phase = "single"
                    return
                if window.selection_preview_timer.isActive():
                    return
                single = validation_phase.startswith("single")
                expected_count = 1 if single else 18
                if len(window.detail_panel.current_records) != expected_count:
                    return
                if validation_phase.endswith("-copy"):
                    if window._active_plot_export is not None:
                        return
                    validate_clipboard_plot(app, PlotExportFormat.PNG)
                    window._copy_plot(PlotExportFormat.SVG)
                    validate_clipboard_plot(app, PlotExportFormat.SVG)
                    app.clipboard().clear()
                else:
                    validate_preview_exports(
                        window.detail_panel.current_export_request, Path(temporary)
                    )
                    # Native clipboard writes are reserved for an explicitly opted-in
                    # disposable CI runner. Normal local builds use a private clipboard.
                    if (
                        app.platformName() == "offscreen"
                        or os.environ.get("JV_RELEASE_TEST_CLIPBOARD") == "1"
                    ):
                        app.clipboard().clear()
                        window._copy_plot(PlotExportFormat.PNG)
                        validation_phase += "-copy"
                        return
                if single:
                    window.results_panel.select_all()
                    validation_phase = "overlay"
                    return
                from jv_curve_analyzer.services.csv_export_service import (
                    export_analysis_records_csv,
                )

                csv_path = export_analysis_records_csv(
                    window.records, Path(temporary) / "results.csv"
                )
                if not csv_path.read_bytes().startswith(b"\xef\xbb\xbf"):
                    raise RuntimeError("Packaged CSV export is missing its UTF-8 BOM")
                validate_settings_round_trip(Path(temporary), measurements)
                from jv_curve_analyzer.release_smoke import (
                    validate_box_workspace,
                    validate_languages,
                )

                validate_box_workspace(window, Path(temporary))
                validate_languages(app)
                logging.getLogger(__name__).info(
                    "GUI smoke passed: native startup, resources, 18-file scan, single/overlay, "
                    "PNG/SVG and CSV exports, settings, box plots, five languages "
                    "and project reload (platform=%s)",
                    app.platformName(),
                )
                if live_check:
                    validation_phase = "update"
                    window.updates._automatic_check()
                    return
                complete(0)
            except Exception:
                logging.getLogger(__name__).exception("Packaged GUI feature smoke failed")
                complete(1)

        validation_timer.timeout.connect(verify_loaded_features)

        def finish_smoke() -> None:
            exit_code = 0
            about: AboutDialog | None = None
            try:
                if not splash_started or not splash_finished:
                    raise RuntimeError("The packaged startup splash did not complete")
                if not window.isVisible() or window.centralWidget() is None:
                    raise RuntimeError("The main window did not become visible")
                if window.detail_panel.plot_widget.canvas is None:
                    raise RuntimeError("The QtAgg plot canvas was not constructed")
                if window.windowIcon().isNull():
                    raise RuntimeError("The packaged application icon did not load")
                if window.folder_explorer.file_system_model is None:
                    raise RuntimeError("The folder tree model was not constructed")
                initial_details_state = window.detail_panel.details_expanded
                window.detail_panel.details_toggle.click()
                if window.detail_panel.details_expanded == initial_details_state:
                    raise RuntimeError("The Details toggle did not change state")
                window.detail_panel.details_toggle.click()
                if window.detail_panel.details_expanded != initial_details_state:
                    raise RuntimeError("The Details toggle did not restore state")
                about = AboutDialog(window, settings=settings)
                about.show()
                portrait = about.author_portrait_label.pixmap()
                if (
                    about.portrait_source != "packaged local GitHub avatar"
                    or portrait is None
                    or portrait.isNull()
                ):
                    raise RuntimeError("The packaged About avatar did not load")
                if any(badge.minimumWidth() < 96 for badge in about.badges):
                    raise RuntimeError("An About header badge has no practical minimum width")
            except Exception:
                logging.getLogger(__name__).exception("Packaged GUI smoke failed")
                exit_code = 1
            finally:
                if about is not None:
                    about.close()
                if exit_code:
                    complete(exit_code)
                else:
                    window.folder_explorer.request_current_folder(measurements)
                    validation_timer.start()

        QTimer.singleShot(0, window, finish_smoke)
        return smoke_loop.exec()


def _start_idle_trace_timer(
    app: QApplication,
    window: QWidget,
    *,
    seconds: float,
) -> QTimer:
    """Start one finite diagnostic session and close the application once."""
    timer = QTimer(window)
    timer.setObjectName("idle_trace_completion_timer")
    timer.setSingleShot(True)
    timer.setInterval(max(1, round(seconds * 1_000.0)))

    def finish_trace() -> None:
        record_idle_event("idle_trace_complete", duration_s=seconds)
        log_idle_trace_summary(reason="timer_complete")
        window.close()
        if QApplication.instance() is not None:
            app.exit(0)

    timer.timeout.connect(finish_trace)
    timer.start()
    return timer


def _show_fatal_error_dialog(message: str) -> None:
    """Show a traceback-free Qt dialog, with a native Windows startup fallback."""
    message = tr(message)
    app = QApplication.instance()
    if isinstance(app, QApplication):
        QMessageBox.critical(app.activeWindow(), tr("J-V Curve Analyzer Error"), message)
        return
    if os.name != "nt":
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MessageBoxW(None, message, tr("J-V Curve Analyzer Error"), 0x10)
    except Exception:
        logging.getLogger(__name__).exception("Could not display the native startup error dialog")


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Analyze photovoltaic J-V curve folders.")
    verification = parser.add_mutually_exclusive_group()
    verification.add_argument(
        "--release-smoke",
        metavar="CSV_PATH",
        help="analyze the pinned reference CSV and exit for release verification",
    )
    verification.add_argument(
        "--gui-smoke",
        action="store_true",
        help="construct and briefly show the packaged GUI, then exit",
    )
    verification.add_argument(
        "--trace-idle",
        metavar="SECONDS",
        type=_positive_trace_seconds,
        help="run a finite diagnostic idle trace, print its summary, and exit",
    )
    parser.add_argument(
        "--no-splash",
        action="store_true",
        help="disable the startup splash for development or automation",
    )
    parser.add_argument(
        "--diagnostics",
        action="store_true",
        help="enable UI heartbeat monitoring and rate-limited Python stack dumps",
    )
    parser.add_argument("--version", action="version", version=__version__)
    return parser


def _positive_trace_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("idle trace duration must be a number") from error
    if not 0.0 < seconds <= 86_400.0:
        raise argparse.ArgumentTypeError(
            "idle trace duration must be greater than zero and no more than 86400 seconds"
        )
    return seconds


def _environment_flag_enabled(name: str) -> bool:
    value = os.environ.get(name, "")
    return value.strip().casefold() in {"1", "true", "yes", "on"}


def _default_log_directory() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / ORGANIZATION_NAME / APPLICATION_NAME / "logs"
    return Path.home() / ".jv_curve_analyzer" / "logs"
