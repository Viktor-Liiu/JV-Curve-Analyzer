"""Reusable publication-style Matplotlib preview for one analyzed J-V curve."""

from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Any

from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.plotting.plot_limits import (
    DEFAULT_PLOT_LIMITS,
    EffectivePlotLimits,
    PlotLimits,
)
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS, PlotOptions
from jv_curve_analyzer.plotting.plot_renderer import (
    CURVE_COLOR,
    IDEAL_EDGE_COLOR,
    JSC_COLOR,
    MPP_COLOR,
    PMAX_EDGE_COLOR,
    PMAX_FACE_COLOR,
    VOC_COLOR,
    ZERO_AXIS_COLOR,
    SingleCurveArtists,
    calculate_plot_limits,
    fit_preview_layout,
    render_single_curve,
)
from jv_curve_analyzer.plotting.plot_theme import (
    PUBLICATION_LIGHT_THEME,
    PlotTheme,
    apply_plot_theme,
)
from jv_curve_analyzer.services.performance_monitor import measure_performance
from jv_curve_analyzer.translations.measurements import localized_message, preview_font
from jv_curve_analyzer.ui.widgets.matplotlib_canvas import TeardownSafeFigureCanvas

__all__ = [
    "CURVE_COLOR",
    "IDEAL_EDGE_COLOR",
    "JSC_COLOR",
    "MPP_COLOR",
    "PMAX_EDGE_COLOR",
    "PMAX_FACE_COLOR",
    "VOC_COLOR",
    "ZERO_AXIS_COLOR",
    "EffectivePlotLimits",
    "PlotLimits",
    "PlotState",
    "SingleCurvePlotWidget",
    "calculate_plot_limits",
]


class PlotState(StrEnum):
    """Externally visible state of a single-curve plot."""

    EMPTY = "empty"
    CURVE = "curve"
    ERROR = "error"


class SingleCurvePlotWidget(QWidget):
    """Render a processed J-V curve without changing its scientific data."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        options: PlotOptions = DEFAULT_PLOT_OPTIONS,
        theme: PlotTheme = PUBLICATION_LIGHT_THEME,
        plot_limits: PlotLimits = DEFAULT_PLOT_LIMITS,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("single_curve_plot")
        self.setMinimumHeight(240)

        self.title_label = QLabel(self)
        self.title_label.setObjectName("single_curve_plot_title")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title_font = self.title_label.font()
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        self.title_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.figure = Figure(figsize=(7.0, 7.0), dpi=120, layout=None)
        self.canvas = TeardownSafeFigureCanvas(self.figure)
        self.canvas.setObjectName("single_curve_plot_canvas")
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.axes: Any | None = None
        self.curve_line: Any | None = None
        self.voc_marker: Any | None = None
        self.voc_annotation: Any | None = None
        self.jsc_marker: Any | None = None
        self.jsc_annotation: Any | None = None
        self.mpp_marker: Any | None = None
        self.mpp_annotation: Any | None = None
        self.mpp_rectangle: Rectangle | None = None
        self.ideal_rectangle: Rectangle | None = None
        self.information_box: Any | None = None
        self.information_legend_labels: tuple[str, ...] = ()
        self.information_metric_lines: tuple[str, ...] = ()
        self.effective_limits: EffectivePlotLimits | None = None
        self.current_record: AnalysisRecord | None = None
        self.options = options
        self.theme = theme
        self.plot_limits = plot_limits
        self.state = PlotState.EMPTY

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.title_label)
        layout.addWidget(self.canvas)
        self.canvas.mpl_connect("resize_event", self._fit_preview)
        self.show_empty()

    def _fit_preview(self, _event: object) -> None:
        if self.can_export:
            fit_preview_layout(
                self.figure, overlay=False, information_box=self.information_box, theme=self.theme
            )

    @property
    def can_export(self) -> bool:
        """Whether the figure currently contains a valid scientific plot."""
        return self.state is PlotState.CURVE

    def set_record(self, record: AnalysisRecord | None) -> bool:
        """Render *record*, returning whether it produced a plottable curve."""
        if record is None:
            self.show_empty()
            return False
        if not record.is_plottable or record.curve is None or record.metrics is None:
            message = "; ".join(localized_message(error) for error in record.errors) or tr(
                "The selected analysis record is not plottable."
            )
            self.show_error(message, title=record.display_name)
            self.title_label.setToolTip(str(record.absolute_path))
            return False
        self._draw_record(record)
        return True

    def set_options(self, options: PlotOptions) -> None:
        """Apply visual-only options and rerender the cached record without recalculation."""
        if options == self.options:
            return
        record = self.current_record
        self.options = options
        if record is not None and self.state is PlotState.CURVE:
            self._draw_record(record)

    def set_plot_limits(self, plot_limits: PlotLimits) -> None:
        """Apply display-only axis limits and rerender the cached curve."""
        if not isinstance(plot_limits, PlotLimits):
            raise TypeError("plot_limits must be a PlotLimits instance")
        if plot_limits == self.plot_limits:
            return
        self.plot_limits = plot_limits
        record = self.current_record
        if record is not None and self.state is PlotState.CURVE:
            self._draw_record(record)

    def show_empty(self, message: str = "Select one analyzed file to preview.") -> None:
        """Show the neutral no-selection state."""
        self.title_label.clear()
        self.title_label.setToolTip("")
        self._show_message(tr(message), PlotState.EMPTY)

    def show_error(self, message: str, *, title: str | None = None) -> None:
        """Show an error state without retaining an earlier curve."""
        self.title_label.setText(tr("Preview unavailable") if title is None else title)
        self.title_label.setToolTip("")
        self._show_message(message, PlotState.ERROR)

    def clear(self) -> None:
        """Release the cached record and artists without rendering a hidden message."""
        self.title_label.clear()
        self.title_label.setToolTip("")
        self.current_record = None
        self.state = PlotState.EMPTY
        self._reset_artists()

    def save_figure(self, target: str | Path, *, dpi: int = 300) -> None:
        """Save the current plot using an export-quality raster DPI."""
        if not self.can_export:
            raise RuntimeError("No valid J-V curve is available to export")
        if dpi <= 0:
            raise ValueError("Export DPI must be positive")
        self.figure.savefig(Path(target), dpi=dpi, bbox_inches=self.figure.bbox_inches.frozen())

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API name
        self.canvas.begin_teardown()
        self.current_record = None
        self._reset_artists()
        super().closeEvent(event)

    def _draw_record(self, record: AnalysisRecord) -> None:
        curve = record.curve
        metrics = record.metrics
        if curve is None or metrics is None:  # guarded by set_record; keeps typing explicit
            self.show_error(tr("The selected analysis record has no processed curve."))
            return

        with measure_performance("single_plot_render", curves=1):
            artists = render_single_curve(
                self.figure,
                curve,
                metrics,
                options=self.options,
                theme=self.theme,
                limits=self.plot_limits.to_effective(),
                layout_profile="preview",
            )
            self._assign_artists(artists)
            self.title_label.setText(record.display_name)
            self.title_label.setToolTip(str(record.absolute_path))
            self.current_record = record
            self.state = PlotState.CURVE
            self.canvas.draw_idle()

    def _assign_artists(self, artists: SingleCurveArtists) -> None:
        self.axes = artists.axes
        self.curve_line = artists.curve_line
        self.voc_marker = artists.voc_marker
        self.voc_annotation = artists.voc_annotation
        self.jsc_marker = artists.jsc_marker
        self.jsc_annotation = artists.jsc_annotation
        self.mpp_marker = artists.mpp_marker
        self.mpp_annotation = artists.mpp_annotation
        self.mpp_rectangle = artists.mpp_rectangle
        self.ideal_rectangle = artists.ideal_rectangle
        self.information_box = artists.information_box
        self.information_legend_labels = artists.information_legend_labels
        self.information_metric_lines = artists.information_metric_lines
        self.effective_limits = artists.effective_limits

    def _show_message(self, message: str, state: PlotState) -> None:
        self._reset_artists()
        self.axes = self.figure.add_subplot(111)
        self.axes.axis("off")
        effective_theme = (
            self.theme.with_transparent_background()
            if self.options.transparent_background
            else self.theme
        )
        text = self.axes.text(
            0.5,
            0.5,
            message,
            ha="center",
            va="center",
            wrap=True,
            fontfamily=preview_font(),
            parse_math=False,
            color=effective_theme.text_color,
            transform=self.axes.transAxes,
        )
        text.set_gid(f"{state.value}-message")
        apply_plot_theme(self.figure, effective_theme)
        self.current_record = None
        self.state = state
        self.canvas.draw_idle()

    def _reset_artists(self) -> None:
        self.figure.clear()
        self.axes = None
        self.curve_line = None
        self.voc_marker = None
        self.voc_annotation = None
        self.jsc_marker = None
        self.jsc_annotation = None
        self.mpp_marker = None
        self.mpp_annotation = None
        self.mpp_rectangle = None
        self.ideal_rectangle = None
        self.information_box = None
        self.information_legend_labels = ()
        self.information_metric_lines = ()
        self.effective_limits = None
