"""Qt Matplotlib canvas that is safe during asynchronous widget teardown."""

from __future__ import annotations

import logging

from matplotlib.backend_bases import ResizeEvent
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QTimer
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QWidget
from shiboken6 import isValid

from jv_curve_analyzer.services.performance_monitor import (
    measure_performance,
    record_idle_event,
    trace_idle_callback,
)

RESIZE_DRAW_DEBOUNCE_MS = 125


class TeardownSafeFigureCanvas(FigureCanvasQTAgg):
    """Coalesce resize draws and suppress queued work during widget teardown."""

    def __init__(self, figure: Figure) -> None:
        self._teardown_started = False
        self._resize_generation = 0
        self._flushed_resize_generation = 0
        self._resize_flush_count = 0
        super().__init__(figure)  # type: ignore[no-untyped-call]
        self._resize_draw_timer = QTimer(self)
        self._resize_draw_timer.setObjectName("matplotlib_resize_draw_timer")
        self._resize_draw_timer.setSingleShot(True)
        self._resize_draw_timer.setInterval(RESIZE_DRAW_DEBOUNCE_MS)
        self._resize_draw_timer.timeout.connect(self._flush_resize_draw)
        self.destroyed.connect(self.begin_teardown)

    @property
    def resize_flush_count(self) -> int:
        """Return the number of settled resize requests sent to ``draw_idle``."""
        return self._resize_flush_count

    @property
    def resize_draw_timer(self) -> QTimer:
        return self._resize_draw_timer

    def begin_teardown(self) -> None:
        """Prevent later queued draws from touching a deleted Qt canvas."""
        self._teardown_started = True
        self._resize_draw_timer.stop()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        """Resize figure geometry immediately and defer expensive Agg rendering."""
        if self._teardown_started or not isValid(self):
            return
        if self._in_resize_event or self.figure is None:
            QWidget.resizeEvent(self, event)
            return

        self._in_resize_event = True
        try:
            with measure_performance(
                "canvas_resize",
                log_level=logging.DEBUG,
                height_px=event.size().height(),
                width_px=event.size().width(),
            ):
                width_px = event.size().width() * self.device_pixel_ratio
                height_px = event.size().height() * self.device_pixel_ratio
                self.figure.set_size_inches(
                    width_px / self.figure.dpi,
                    height_px / self.figure.dpi,
                    forward=False,
                )
                QWidget.resizeEvent(self, event)
                ResizeEvent("resize_event", self)._process()  # type: ignore[attr-defined]
                self._resize_generation += 1
                self._resize_draw_timer.start()
        finally:
            self._in_resize_event = False

    @trace_idle_callback("matplotlib_resize_draw_timer")
    def _flush_resize_draw(self) -> None:
        if self._teardown_started or self._resize_generation == self._flushed_resize_generation:
            return
        self._flushed_resize_generation = self._resize_generation
        self._resize_flush_count += 1
        self.draw_idle()

    def draw(self) -> None:
        """Render synchronously while recording the main-thread draw cost."""
        if self._teardown_started or not isValid(self):
            return
        try:
            with measure_performance(
                "canvas_draw",
                axes=len(self.figure.axes),
                height_px=self.height(),
                width_px=self.width(),
            ):
                super().draw()  # type: ignore[no-untyped-call]
        except RuntimeError as error:
            message = str(error)
            if "Internal C++ object" not in message or "already deleted" not in message:
                raise

    def draw_idle(self) -> None:
        if not self._teardown_started:
            record_idle_event("plot_draw_requested")
            super().draw_idle()  # type: ignore[no-untyped-call]

    def _draw_idle(self) -> None:
        if self._teardown_started:
            return
        try:
            super()._draw_idle()  # type: ignore[no-untyped-call]
        except RuntimeError as error:
            message = str(error)
            if "Internal C++ object" not in message or "already deleted" not in message:
                raise
