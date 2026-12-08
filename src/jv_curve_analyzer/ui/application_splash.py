"""Small non-blocking startup splash for the standalone application."""

from __future__ import annotations

import weakref
from collections.abc import Callable

from PySide6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QCloseEvent,
    QCursor,
    QFont,
    QPaintEvent,
    QResizeEvent,
    QScreen,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.services.performance_monitor import trace_idle_callback
from jv_curve_analyzer.ui.branding import application_icon
from jv_curve_analyzer.version import AUTHOR_NAME, __release_date__, __version__

PREFERRED_SPLASH_SIZE = QSize(680, 382)
MINIMUM_VISIBLE_MS = 400
FADE_IN_DURATION_MS = 140
FADE_OUT_DURATION_MS = 170


def splash_size_for_available(available_size: QSize) -> QSize:
    """Return a 16:9-ish splash size that fits on the active screen."""
    width_scale = (available_size.width() * 0.90) / PREFERRED_SPLASH_SIZE.width()
    height_scale = (available_size.height() * 0.86) / PREFERRED_SPLASH_SIZE.height()
    scale = min(1.0, width_scale, height_scale)
    return QSize(
        max(1, round(PREFERRED_SPLASH_SIZE.width() * scale)),
        max(1, round(PREFERRED_SPLASH_SIZE.height() * scale)),
    )


class ApplicationSplashScreen(QWidget):
    """Show lightweight startup stages without blocking the Qt event loop."""

    first_painted = Signal()

    def __init__(
        self,
        *,
        minimum_visible_ms: int = MINIMUM_VISIBLE_MS,
        fade_in_duration_ms: int = FADE_IN_DURATION_MS,
        fade_out_duration_ms: int = FADE_OUT_DURATION_MS,
    ) -> None:
        flags = Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint
        super().__init__(None, flags)
        self.setObjectName("application_splash")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        self.minimum_visible_ms = max(0, minimum_visible_ms)
        self.fade_in_duration_ms = max(0, fade_in_duration_ms)
        self.fade_out_duration_ms = max(0, fade_out_duration_ms)
        self._elapsed = QElapsedTimer()
        self._finish_timer = QTimer(self)
        self._finish_timer.setObjectName("splash_finish_timer")
        self._finish_timer.setSingleShot(True)
        self._finish_timer.timeout.connect(self._begin_finish)
        self._animation: QPropertyAnimation | None = None
        self._main_window_ref: weakref.ReferenceType[QWidget] | None = None
        self._completion_started = False
        self._closed = False
        self._paint_announced = False
        self._source_icon = application_icon().pixmap(QSize(180, 180))
        self._build_ui()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        self.card = QFrame(self)
        self.card.setObjectName("splash_card")
        outer.addWidget(self.card)

        layout = QHBoxLayout(self.card)
        layout.setContentsMargins(38, 34, 42, 30)
        layout.setSpacing(30)

        self.icon_label = QLabel(self.card)
        self.icon_label.setObjectName("splash_icon")
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setAccessibleName(tr("J-V Curve Analyzer application icon"))
        layout.addWidget(self.icon_label, 38)

        information = QVBoxLayout()
        information.setSpacing(7)
        information.addStretch(1)

        self.name_label = QLabel("J-V Curve Analyzer", self.card)
        self.name_label.setObjectName("splash_application_name")
        self.name_label.setAccessibleName(tr("Application name"))
        title_font = QFont(self.name_label.font())
        title_font.setPointSize(25)
        title_font.setBold(True)
        self.name_label.setFont(title_font)
        information.addWidget(self.name_label)

        tagline = QLabel(tr("Photovoltaic current-voltage analysis"), self.card)
        tagline.setObjectName("splash_tagline")
        tagline.setWordWrap(True)
        information.addWidget(tagline)

        self.version_label = QLabel(tr("Version {version}").format(version=__version__), self.card)
        self.version_label.setObjectName("splash_version")
        information.addWidget(self.version_label)
        information.addSpacing(16)

        self.status_label = QLabel(tr("Starting J-V Curve Analyzer…"), self.card)
        self.status_label.setObjectName("splash_status")
        self.status_label.setAccessibleName(tr("Startup status"))
        self.status_label.setWordWrap(True)
        status_font = QFont(self.status_label.font())
        status_font.setBold(True)
        self.status_label.setFont(status_font)
        information.addWidget(self.status_label)

        self.progress_bar = QProgressBar(self.card)
        self.progress_bar.setObjectName("splash_progress")
        self.progress_bar.setAccessibleName(tr("Startup activity"))
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(4)
        information.addWidget(self.progress_bar)
        information.addStretch(2)

        self.author_label = QLabel(
            tr("Created by {author}  •  {date}").format(author=AUTHOR_NAME, date=__release_date__),
            self.card,
        )
        self.author_label.setObjectName("splash_author")
        information.addWidget(self.author_label)
        information.addStretch(1)
        layout.addLayout(information, 62)

        self.setStyleSheet("""
            QFrame#splash_card {
                background: #ffffff;
                border: 1px solid #cbd5e1;
                border-radius: 14px;
            }
            QLabel#splash_application_name,
            QLabel#splash_status {
                color: #172033;
            }
            QLabel#splash_tagline,
            QLabel#splash_version,
            QLabel#splash_author {
                color: #536176;
            }
            QProgressBar#splash_progress {
                border: 0;
                border-radius: 2px;
                background: #e5eaf0;
            }
            QProgressBar#splash_progress::chunk {
                border-radius: 2px;
                background: #2878b5;
            }
            """)

    def show_centered(self, screen: QScreen | None = None) -> None:
        """Show promptly on the cursor screen and begin a subtle fade in."""
        target_screen = screen if screen is not None else _screen_for_cursor()
        if target_screen is not None:
            available = target_screen.availableGeometry()
            self.setFixedSize(splash_size_for_available(available.size()))
            self.move(available.center() - self.rect().center())
        else:
            self.setFixedSize(PREFERRED_SPLASH_SIZE)
        self.setWindowOpacity(0.15 if self.fade_in_duration_ms else 1.0)
        self._elapsed.start()
        self.show()
        if self.fade_in_duration_ms:
            self._start_opacity_animation(
                end_value=1.0,
                duration_ms=self.fade_in_duration_ms,
                on_finished=None,
            )

    def set_status(self, text: str) -> None:
        """Display a real startup stage while the event loop remains available."""
        if not self._closed:
            self.status_label.setText(text)

    def finish(self, main_window: QWidget) -> None:
        """Show the main window after a short non-blocking minimum display period."""
        if self._closed or self._completion_started or self._main_window_ref is not None:
            return
        self.set_status(tr("Ready"))
        self._main_window_ref = weakref.ref(main_window)
        if not self._elapsed.isValid():
            self._elapsed.start()
        remaining = max(0, self.minimum_visible_ms - self._elapsed.elapsed())
        if remaining:
            self._finish_timer.start(remaining)
        else:
            self._begin_finish()

    def dismiss(self, *, animated: bool = True) -> None:
        """Safely close the splash without showing a main window."""
        if self._closed or self._completion_started:
            return
        self._finish_timer.stop()
        self._main_window_ref = None
        self._completion_started = True
        if animated:
            self._start_fade_out()
        else:
            self._close_and_delete()

    @trace_idle_callback("splash_finish_timer")
    def _begin_finish(self) -> None:
        if self._closed or self._completion_started:
            return
        self._completion_started = True
        main_window = self._main_window_ref() if self._main_window_ref is not None else None
        if main_window is not None:
            main_window.show()
            main_window.raise_()
        self._start_fade_out()

    def _start_fade_out(self) -> None:
        if self.fade_out_duration_ms == 0:
            self._close_and_delete()
            return
        self._start_opacity_animation(
            end_value=0.0,
            duration_ms=self.fade_out_duration_ms,
            on_finished=self._close_and_delete,
        )

    def _start_opacity_animation(
        self,
        *,
        end_value: float,
        duration_ms: int,
        on_finished: Callable[[], None] | None,
    ) -> None:
        if self._animation is not None:
            self._animation.stop()
        animation = QPropertyAnimation(self, b"windowOpacity", self)
        animation.setObjectName("splash_opacity_animation")
        animation.setDuration(duration_ms)
        animation.setStartValue(self.windowOpacity())
        animation.setEndValue(end_value)
        animation.setEasingCurve(QEasingCurve.Type.InOutQuad)
        if on_finished is not None:
            animation.finished.connect(on_finished)
        self._animation = animation
        animation.start(QPropertyAnimation.DeletionPolicy.KeepWhenStopped)

    def _close_and_delete(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._finish_timer.stop()
        self.hide()
        self.deleteLater()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        side = max(56, min(160, round(self.width() * 0.24), round(self.height() * 0.45)))
        self.icon_label.setPixmap(
            self._source_icon.scaled(
                QSize(side, side),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        if not self._elapsed.isValid():
            self._elapsed.start()
        super().showEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if not self._paint_announced:
            self._paint_announced = True
            QTimer.singleShot(0, self, self.first_painted.emit)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self._closed = True
        self._finish_timer.stop()
        if self._animation is not None:
            self._animation.stop()
        super().closeEvent(event)


def _screen_for_cursor() -> QScreen | None:
    """Return the best available screen, retaining a safe headless fallback."""
    screen_at_cursor: QScreen | None = QApplication.screenAt(QCursor.pos())
    if screen_at_cursor is not None:
        return screen_at_cursor
    primary_screen: QScreen | None = QApplication.primaryScreen()
    return primary_screen
