"""Source-aware Qt interactions for the box-plot workspace."""

from __future__ import annotations

import math
from html import escape
from typing import Any

from matplotlib.axes import Axes
from matplotlib.backend_bases import MouseButton, MouseEvent
from matplotlib.figure import Figure
from PySide6.QtCore import QPoint, Signal
from PySide6.QtGui import QCloseEvent, QResizeEvent
from PySide6.QtWidgets import QToolTip, QWidget

from jv_curve_analyzer.core.box import BoxProject
from jv_curve_analyzer.core.box_style import normalize_style
from jv_curve_analyzer.core.formatting import (
    format_ff,
    format_jmpp,
    format_jsc,
    format_pce,
    format_pmax,
    format_vmpp,
    format_voc,
)
from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.plotting.box_plot import Distribution, Dot, Panel, fit_box_layout, render_box
from jv_curve_analyzer.ui.widgets.matplotlib_canvas import TeardownSafeFigureCanvas


def _number(value: float | None) -> str:
    return "—" if value is None else f"{value:.6g}"


def _summary(group: Distribution, metric: str, percent: bool) -> str:
    s = group.stats
    if s is None:
        return group.name + "\n" + tr("No included values")
    units = {
        "voc": "Voc (V)",
        "jsc": "Jsc (mA cm⁻²)",
        "ff": "FF (%)" if percent else "FF",
        "pce": "PCE (%)",
    }
    return "\n".join(
        (
            f"{group.name} · {units[metric]} · n = {s.n}",
            f"{tr('Mean')} {_number(s.mean)}   {tr('Median')} {_number(s.median)}",
            f"{tr('Q1')} {_number(s.q1)}   {tr('Q3')} {_number(s.q3)}   "
            f"{tr('IQR')} {_number(s.iqr)}",
            f"{tr('Minimum')} {_number(s.minimum)}   {tr('Maximum')} {_number(s.maximum)}",
            f"{tr('SD')} {_number(s.sd)}   {tr('SE')} {_number(s.se)}",
            tr("Whiskers {low} to {high}   Outliers {count}").format(
                low=_number(s.low), high=_number(s.high), count=len(s.outliers)
            ),
        )
    )


def _sample(record: AnalysisRecord, group: str, percent: bool) -> str:
    ff = format_ff(record.ff)
    if percent and record.ff is not None and math.isfinite(record.ff * 100):
        ff = f"{record.ff * 100:.2f}%"
    return "\n".join(
        (
            record.display_name,
            str(record.absolute_path),
            f"{group} · {tr(record.status.value.title())}",
            f"Voc {format_voc(record.voc_v)}   Jsc {format_jsc(record.jsc_ma_cm2)}",
            f"FF {ff}   PCE {format_pce(record.pce_percent)}",
            f"Vmpp {format_vmpp(record.vmpp_v)}   Jmpp {format_jmpp(record.jmpp_ma_cm2)}",
            f"Pmax {format_pmax(record.pmax_mw_cm2)}",
        )
    )


class BoxCanvas(QWidget):
    """A resizable Matplotlib canvas with one connection per mouse gesture."""

    point_clicked = Signal(object)
    point_menu = Signal(object, object)
    metric_changed = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.figure = Figure(figsize=(8, 6), dpi=100, layout=None)
        self.canvas = TeardownSafeFigureCanvas(self.figure)
        self.canvas.setParent(self)
        self.canvas.setObjectName("box_plot_canvas")
        self.canvas.setMouseTracking(True)
        self.canvas.setAccessibleName(tr("Photovoltaic parameter distributions"))
        self.project: BoxProject | None = None
        self.settings = normalize_style({})
        self.current_metric: str | None = None
        self.panels: dict[Axes, Panel] = {}
        self._tooltip = ""
        self.canvas.mpl_connect("button_press_event", self._press)
        self.canvas.mpl_connect("motion_notify_event", self._hover)
        self.canvas.mpl_connect("figure_leave_event", self._hide_tooltip)
        self.canvas.resize_draw_timer.timeout.connect(self._layout)
        self.setMinimumSize(280, 220)

    def refresh(
        self, project: BoxProject, settings: dict[str, Any], metric: str | None = None
    ) -> None:
        self._hide_tooltip()
        self.project = project
        self.settings = normalize_style(settings)
        self.current_metric = metric
        self._fit()
        self.panels = render_box(self.figure, project, self.settings, metric)
        self.canvas.draw_idle()

    def _fit(self) -> None:
        width, height = self.width(), self.height()
        aspect = self.settings["aspect"]
        if aspect:
            width = min(width, round(height * aspect))
            height = min(height, round(width / aspect))
        self.canvas.setGeometry(
            (self.width() - width) // 2, (self.height() - height) // 2, width, height
        )

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _layout(self) -> None:
        fit_box_layout(self.figure, self.panels, self.settings)

    def _hit(self, event: MouseEvent) -> tuple[Distribution | None, Dot | None]:
        """Pick by displayed distance, never by value equality or a mutable table index."""
        ax = event.inaxes
        if ax is None or ax not in self.panels or event.xdata is None or event.ydata is None:
            return None, None
        index = math.floor(event.xdata - 0.5)
        groups = self.panels[ax].groups
        if not 0 <= index < len(groups):
            return None, None
        group = groups[index]
        ymin, ymax = ax.get_ylim()
        sx = ax.bbox.width / len(groups)
        sy = ax.bbox.height / (ymax - ymin)
        nearest = None
        best = math.inf
        for dot in group.dots:
            if not ymin <= dot.y <= ymax:
                continue
            dx, dy = (dot.x - event.xdata) * sx, (dot.y - event.ydata) * sy
            size = self.settings["outlier_size" if dot.outlier else "point_size"]
            radius = max(4, size * 0.5 + 2) * self.figure.dpi / 72
            distance = dx * dx + dy * dy
            if distance <= radius * radius and distance < best:
                nearest, best = dot, distance
        return group, nearest

    def _global_position(self, event: MouseEvent) -> QPoint:
        if hasattr(event.guiEvent, "globalPosition"):
            return QPoint(event.guiEvent.globalPosition().toPoint())
        ratio = self.canvas.device_pixel_ratio
        point: QPoint = self.canvas.mapToGlobal(
            QPoint(round(event.x / ratio), round((self.figure.bbox.height - event.y) / ratio))
        )
        return point

    def _press(self, event: MouseEvent) -> None:
        self._hide_tooltip()
        if event.inaxes not in self.panels:
            return
        _, dot = self._hit(event)
        if dot is not None:
            if event.button == MouseButton.RIGHT:
                self.point_menu.emit(dot.path, self._global_position(event))
            elif event.button == MouseButton.LEFT and not event.dblclick:
                self.point_clicked.emit(dot.path)
        elif event.button == MouseButton.LEFT and event.dblclick:
            panel = self.panels[event.inaxes]
            self.metric_changed.emit(panel.metric if self.current_metric is None else None)

    def _hover(self, event: MouseEvent) -> None:
        group, dot = self._hit(event)
        if group is None or self.project is None or event.inaxes is None:
            self._hide_tooltip()
            return
        percent = self.settings["ff_percent"]
        if dot is not None and dot.path in self.project.items:
            text = _sample(self.project.items[dot.path].record, group.name, percent)
        elif (
            event.xdata is not None
            and abs(event.xdata - group.position) <= self.settings["box_width"] / 2
        ):
            text = _summary(group, self.panels[event.inaxes].metric, percent)
        else:
            self._hide_tooltip()
            return
        if text != self._tooltip or not QToolTip.isVisible():
            self._tooltip = text
            # An untrusted group or file name must never be interpreted as HTML.
            safe = "<qt>" + escape(text).replace("\n", "<br>") + "</qt>"
            QToolTip.showText(self._global_position(event), safe, self.canvas)

    def _hide_tooltip(self, _event: object = None) -> None:
        if self._tooltip:
            QToolTip.hideText()
            self._tooltip = ""

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        self._hide_tooltip()
        self.canvas.begin_teardown()
        self.panels.clear()
        self.project = None
        self.figure.clear()
        super().closeEvent(event)
