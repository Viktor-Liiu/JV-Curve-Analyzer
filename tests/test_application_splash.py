"""Lifecycle checks for the non-blocking branded startup splash."""

from __future__ import annotations

import inspect

import shiboken6
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QWidget

import jv_curve_analyzer.app as application_module
from jv_curve_analyzer.ui.application_splash import (
    ApplicationSplashScreen,
    splash_size_for_available,
)
from jv_curve_analyzer.version import AUTHOR_NAME, __release_date__, __version__


def test_splash_is_small_branded_and_frameless(qtbot) -> None:  # type: ignore[no-untyped-def]
    splash = ApplicationSplashScreen()
    qtbot.addWidget(splash)

    assert splash.objectName() == "application_splash"
    assert splash.windowFlags() & Qt.WindowType.SplashScreen
    assert splash.windowFlags() & Qt.WindowType.FramelessWindowHint
    assert splash.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert splash.name_label.text() == "J-V Curve Analyzer"
    assert splash.version_label.text() == f"Version {__version__}"
    assert splash.author_label.text() == f"Created by {AUTHOR_NAME}  •  {__release_date__}"
    assert splash.status_label.text() == "Starting J-V Curve Analyzer…"
    assert splash.progress_bar.minimum() == 0
    assert splash.progress_bar.maximum() == 0
    assert not splash._source_icon.isNull()


def test_splash_size_is_screen_aware() -> None:
    preferred = splash_size_for_available(QSize(1920, 1080))
    constrained = splash_size_for_available(QSize(640, 480))

    assert preferred == QSize(680, 382)
    assert constrained.width() <= round(640 * 0.90)
    assert constrained.height() <= round(480 * 0.86)
    assert constrained.width() > 0
    assert constrained.height() > 0


def test_splash_finish_shows_window_and_closes_safely(qtbot) -> None:  # type: ignore[no-untyped-def]
    splash = ApplicationSplashScreen(
        minimum_visible_ms=20,
        fade_in_duration_ms=0,
        fade_out_duration_ms=0,
    )
    window = QWidget()
    ignored_window = QWidget()
    qtbot.addWidget(splash)
    qtbot.addWidget(window)
    qtbot.addWidget(ignored_window)
    splash.show_centered()

    splash.set_status("Preparing interface…")
    assert splash.status_label.text() == "Preparing interface…"
    splash.finish(window)
    splash.finish(ignored_window)

    qtbot.waitUntil(window.isVisible, timeout=1_000)
    qtbot.waitUntil(lambda: not shiboken6.isValid(splash) or not splash.isVisible())
    assert not ignored_window.isVisible()


def test_splash_dismiss_before_finish_is_idempotent(qtbot) -> None:  # type: ignore[no-untyped-def]
    splash = ApplicationSplashScreen(
        minimum_visible_ms=0,
        fade_in_duration_ms=0,
        fade_out_duration_ms=0,
    )
    window = QWidget()
    qtbot.addWidget(splash)
    qtbot.addWidget(window)
    splash.show_centered()

    splash.dismiss(animated=False)
    splash.finish(window)
    splash.dismiss(animated=False)

    assert not window.isVisible()


def test_gui_startup_path_contains_no_blocking_sleep() -> None:
    application_source = inspect.getsource(application_module)
    splash_source = inspect.getsource(ApplicationSplashScreen)

    assert "time.sleep" not in application_source
    assert "time.sleep" not in splash_source
    assert "--no-splash" in application_source
