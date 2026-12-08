"""Reusable multi-record J-V overlay plot built from cached analysis records."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSizePolicy,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.core.overlay import OverlayMode
from jv_curve_analyzer.i18n import tr
from jv_curve_analyzer.plotting.overlay_legend_model import (
    OverlayLegendColumn,
    OverlayLegendTableModel,
    build_overlay_legend_entries,
)
from jv_curve_analyzer.plotting.plot_limits import (
    DEFAULT_PLOT_LIMITS,
    EffectivePlotLimits,
    PlotLimits,
)
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS, PlotOptions
from jv_curve_analyzer.plotting.plot_renderer import (
    NORMAL_OVERLAY_LINE_WIDTH,
    SIMPLIFIED_OVERLAY_LINE_WIDTH,
    OverlayArtists,
    distinct_curve_colors,
    fit_preview_layout,
    overlay_legend_label,
    render_overlay,
    unique_concise_record_names,
)
from jv_curve_analyzer.plotting.plot_renderer import (
    is_overlay_plottable as _is_overlay_plottable,
)
from jv_curve_analyzer.plotting.plot_theme import (
    PUBLICATION_LIGHT_THEME,
    PlotTheme,
    apply_plot_theme,
)
from jv_curve_analyzer.services.performance_monitor import measure_performance
from jv_curve_analyzer.translations.measurements import preview_font
from jv_curve_analyzer.ui.widgets.matplotlib_canvas import TeardownSafeFigureCanvas

NORMAL_OVERLAY_MAX = 50
SIMPLIFIED_OVERLAY_MAX = 100
NORMAL_LINE_WIDTH = NORMAL_OVERLAY_LINE_WIDTH
SIMPLIFIED_LINE_WIDTH = SIMPLIFIED_OVERLAY_LINE_WIDTH
OVERLAY_LEGEND_MINIMUM_WIDTH = 140
OVERLAY_LEGEND_MAXIMUM_WIDTH = 180

__all__ = [
    "NORMAL_LINE_WIDTH",
    "NORMAL_OVERLAY_MAX",
    "OVERLAY_LEGEND_MAXIMUM_WIDTH",
    "OVERLAY_LEGEND_MINIMUM_WIDTH",
    "SIMPLIFIED_LINE_WIDTH",
    "SIMPLIFIED_OVERLAY_MAX",
    "OverlayMode",
    "OverlayPlotState",
    "OverlayPlotWidget",
    "OverlayRenderSummary",
    "distinct_curve_colors",
    "overlay_legend_label",
    "unique_concise_record_names",
]


class OverlayPlotState(StrEnum):
    """Externally visible state of an overlay plot."""

    EMPTY = "empty"
    CURVES = "curves"
    ERROR = "error"


@dataclass(frozen=True)
class OverlayRenderSummary:
    """Counts describing the current selected set and rendered preview."""

    selected_count: int
    preview_count: int
    plotted_count: int
    valid_count: int
    warning_count: int
    excluded_invalid_count: int
    omitted_count: int
    mode: OverlayMode


class OverlayPlotWidget(QWidget):
    """Draw common-axis overlays directly from already analyzed records.

    A caller may pass a separately confirmed ``preview_records`` subset for a
    selection above 100 rows. The widget never chooses or reparses that subset.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        options: PlotOptions = DEFAULT_PLOT_OPTIONS,
        theme: PlotTheme = PUBLICATION_LIGHT_THEME,
        plot_limits: PlotLimits = DEFAULT_PLOT_LIMITS,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("overlay_plot")
        self.setMinimumSize(460, 320)

        self.figure = Figure(figsize=(7.0, 7.0), dpi=120, layout=None)
        self.canvas = TeardownSafeFigureCanvas(self.figure)
        self.canvas.setObjectName("overlay_plot_canvas")
        self.canvas.mpl_connect("resize_event", self._fit_preview)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.status_label = QLabel(self)
        self.status_label.setObjectName("overlay_plot_status")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(False)
        self.status_label.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Fixed,
        )
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.legend_model = OverlayLegendTableModel(parent=self)
        self.legend_view = self._create_legend_view()
        self.legend_toggle = QToolButton(self)
        self.legend_toggle.setObjectName("overlay_legend_toggle")
        self.legend_toggle.setCheckable(True)
        self.legend_toggle.setAccessibleName(tr("Toggle overlay curve legend"))
        self.legend_toggle.setToolTip(tr("Show or hide the scrollable overlay curve legend"))
        self.legend_toggle.toggled.connect(self._set_legend_expanded)

        self.axes: Any | None = None
        self.curve_lines: list[Any] = []
        self.legend: Any | None = None
        self.effective_limits: EffectivePlotLimits | None = None
        self.selected_records: tuple[AnalysisRecord, ...] = ()
        self.preview_records: tuple[AnalysisRecord, ...] = ()
        self.plotted_records: tuple[AnalysisRecord, ...] = ()
        self.render_summary: OverlayRenderSummary | None = None
        self.options = options
        self.theme = theme
        self.plot_limits = plot_limits
        self.mode = OverlayMode.NORMAL
        self.state = OverlayPlotState.EMPTY
        self._legend_expanded = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        plot_layout = QHBoxLayout()
        plot_layout.setContentsMargins(0, 0, 0, 0)
        plot_layout.setSpacing(6)
        plot_layout.addWidget(self.canvas, 1)
        plot_layout.addWidget(self.legend_view)
        layout.addLayout(plot_layout, 1)

        footer_layout = QHBoxLayout()
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.setSpacing(6)
        footer_layout.addWidget(self.status_label, 1)
        footer_layout.addWidget(self.legend_toggle, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(footer_layout)
        self.show_empty()

    @property
    def can_export(self) -> bool:
        """Whether the current figure contains at least one analyzed curve."""
        return self.state is OverlayPlotState.CURVES

    def set_records(
        self,
        selected_records: Sequence[AnalysisRecord],
        *,
        preview_records: Sequence[AnalysisRecord] | None = None,
        mode: OverlayMode | str | None = None,
    ) -> OverlayRenderSummary | None:
        """Render a selected set or an explicit, caller-approved preview subset.

        The mode is derived from preview size when omitted. If provided, it is
        validated so 2--50 previews cannot accidentally use the simplified view
        and 51--100 previews cannot render a full legend.
        """
        selected = tuple(selected_records)
        if not selected:
            self.show_empty()
            return None

        preview = self._resolve_preview(selected, preview_records)
        plotted = tuple(record for record in preview if _is_overlay_plottable(record))
        expected_mode = _mode_for_count(len(plotted))
        resolved_mode = expected_mode if mode is None else OverlayMode(mode)
        if resolved_mode is OverlayMode.CONFIRMATION_REQUIRED:
            raise ValueError("Confirmation-required is not a drawable overlay mode")
        if resolved_mode is not expected_mode:
            raise ValueError(
                f"{len(plotted)} preview curves require {expected_mode.value!r} overlay mode"
            )

        valid_count = sum(record.status is AnalysisStatus.VALID for record in plotted)
        warning_count = sum(record.status is AnalysisStatus.WARNING for record in plotted)
        selected_plottable_count = sum(_is_overlay_plottable(record) for record in selected)
        summary = OverlayRenderSummary(
            selected_count=len(selected),
            preview_count=len(plotted),
            plotted_count=len(plotted),
            valid_count=valid_count,
            warning_count=warning_count,
            excluded_invalid_count=len(selected) - selected_plottable_count,
            omitted_count=selected_plottable_count - len(plotted),
            mode=resolved_mode,
        )

        self.selected_records = selected
        self.preview_records = preview
        self.plotted_records = plotted
        self.render_summary = summary
        self.mode = resolved_mode
        self._legend_expanded = resolved_mode is OverlayMode.NORMAL
        if not plotted:
            self._show_message(tr("No valid or warning curves are available to plot."))
            self.status_label.setText(_status_text(summary))
            self.status_label.setToolTip(_status_tooltip(summary))
            return summary

        self._draw_overlay(summary)
        return summary

    def set_options(self, options: PlotOptions) -> None:
        """Apply visual-only options and rerender cached curves without reanalysis."""
        if options == self.options:
            return
        self.options = options
        summary = self.render_summary
        if summary is not None and self.plotted_records and self.state is OverlayPlotState.CURVES:
            self._draw_overlay(summary)

    def set_plot_limits(self, plot_limits: PlotLimits) -> None:
        """Apply display-only axis limits and rerender the cached preview."""
        if not isinstance(plot_limits, PlotLimits):
            raise TypeError("plot_limits must be a PlotLimits instance")
        if plot_limits == self.plot_limits:
            return
        self.plot_limits = plot_limits
        summary = self.render_summary
        if summary is not None and self.plotted_records and self.state is OverlayPlotState.CURVES:
            self._draw_overlay(summary)

    def show_empty(self, message: str = "Select two or more analyzed files to compare.") -> None:
        """Show a neutral no-selection state and discard any earlier overlay."""
        self.clear()
        self._show_message(tr(message), state=OverlayPlotState.EMPTY)

    def clear(self) -> None:
        """Release cached records and artists without rendering a hidden message."""
        self.selected_records = ()
        self.preview_records = ()
        self.plotted_records = ()
        self.render_summary = None
        self.mode = OverlayMode.NORMAL
        self._legend_expanded = True
        self.status_label.clear()
        self.status_label.setToolTip("")
        self.state = OverlayPlotState.EMPTY
        self._reset_artists()

    def save_figure(self, target: str | Path, *, dpi: int = 300) -> None:
        """Save the current normal or simplified overlay figure."""
        if not self.can_export:
            raise RuntimeError("No J-V curve overlay is available to export")
        if dpi <= 0:
            raise ValueError("Export DPI must be positive")
        self.figure.savefig(Path(target), dpi=dpi, bbox_inches=self.figure.bbox_inches.frozen())

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API name
        self.canvas.begin_teardown()
        self.selected_records = ()
        self.preview_records = ()
        self.plotted_records = ()
        self.render_summary = None
        self._reset_artists()
        super().closeEvent(event)

    @staticmethod
    def _resolve_preview(
        selected: tuple[AnalysisRecord, ...],
        supplied_preview: Sequence[AnalysisRecord] | None,
    ) -> tuple[AnalysisRecord, ...]:
        if supplied_preview is None:
            if sum(_is_overlay_plottable(record) for record in selected) > SIMPLIFIED_OVERLAY_MAX:
                raise ValueError(
                    "Selections above 100 records require an explicit confirmed preview subset"
                )
            return selected

        preview = tuple(supplied_preview)
        if sum(_is_overlay_plottable(record) for record in preview) > SIMPLIFIED_OVERLAY_MAX:
            raise ValueError("An overlay preview cannot contain more than 100 records")
        selected_keys = {_record_key(record) for record in selected}
        preview_keys = [_record_key(record) for record in preview]
        if len(set(preview_keys)) != len(preview_keys):
            raise ValueError("Overlay preview records must not contain duplicates")
        if any(key not in selected_keys for key in preview_keys):
            raise ValueError("Every overlay preview record must belong to the selection")
        return preview

    def _fit_preview(self, _event: object) -> None:
        if self.can_export:
            fit_preview_layout(self.figure, overlay=True)

    def _draw_overlay(self, summary: OverlayRenderSummary) -> None:
        with measure_performance(
            "overlay_plot_render",
            curves=len(self.plotted_records),
        ):
            artists = render_overlay(
                self.figure,
                self.plotted_records,
                mode=summary.mode,
                options=self.options,
                theme=self.theme,
                include_matplotlib_legend=False,
                limits=self.plot_limits.to_effective(),
                layout_profile="preview",
            )
            self._assign_artists(artists)
            self.status_label.setText(_status_text(summary))
            self.status_label.setToolTip(_status_tooltip(summary))
            self.state = OverlayPlotState.CURVES
            self.canvas.draw_idle()

    def _assign_artists(self, artists: OverlayArtists) -> None:
        self.axes = artists.axes
        self.effective_limits = artists.effective_limits
        self.curve_lines = list(artists.curve_lines)
        self.legend = None
        with measure_performance(
            "legend_population",
            backend="qt",
            curves=len(artists.plotted_records),
        ):
            self.legend_model.set_entries(
                build_overlay_legend_entries(
                    artists.plotted_records,
                    artists.concise_names,
                    artists.colors,
                )
            )
        self._update_legend_visibility()

    def _create_legend_view(self) -> QTableView:
        view = QTableView(self)
        view.setObjectName("overlay_legend_view")
        view.setAccessibleName(tr("Overlay curve legend"))
        view.setModel(self.legend_model)
        view.setMinimumWidth(OVERLAY_LEGEND_MINIMUM_WIDTH)
        view.setMaximumWidth(OVERLAY_LEGEND_MAXIMUM_WIDTH)
        view.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        view.setAlternatingRowColors(False)
        view.setWordWrap(False)
        view.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.verticalHeader().setVisible(False)
        view.verticalHeader().setDefaultSectionSize(22)

        header = view.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(
            int(OverlayLegendColumn.COLOR),
            QHeaderView.ResizeMode.Fixed,
        )
        header.resizeSection(int(OverlayLegendColumn.COLOR), 22)
        header.setSectionResizeMode(
            int(OverlayLegendColumn.CURVE),
            QHeaderView.ResizeMode.Stretch,
        )
        header.setSectionResizeMode(
            int(OverlayLegendColumn.PCE),
            QHeaderView.ResizeMode.ResizeToContents,
        )
        return view

    def _set_legend_expanded(self, expanded: bool) -> None:
        self._legend_expanded = expanded
        self._update_legend_visibility()

    def _update_legend_visibility(self) -> None:
        available = bool(self.legend_model.entries)
        controls_visible = self.options.show_legend and available
        view_visible = controls_visible and self._legend_expanded
        self.legend_view.setVisible(view_visible)
        self.legend_toggle.setVisible(controls_visible)
        if not controls_visible:
            return

        previous = self.legend_toggle.blockSignals(True)
        self.legend_toggle.setChecked(view_visible)
        self.legend_toggle.blockSignals(previous)
        if view_visible:
            self.legend_toggle.setText(tr("Hide legend"))
            self.legend_toggle.setAccessibleDescription(
                tr("The curve legend is expanded. Activate to collapse it.")
            )
        else:
            self.legend_toggle.setText(
                tr("Show legend ({count})").format(count=len(self.legend_model.entries))
            )
            self.legend_toggle.setAccessibleDescription(
                tr("The curve legend is collapsed. Activate to expand it.")
            )

    def _show_message(
        self,
        message: str,
        *,
        state: OverlayPlotState = OverlayPlotState.ERROR,
    ) -> None:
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
        text.set_gid(f"overlay-{state.value}-message")
        apply_plot_theme(self.figure, effective_theme)
        self.state = state
        self.canvas.draw_idle()

    def _reset_artists(self) -> None:
        self.figure.clear()
        self.axes = None
        self.effective_limits = None
        self.curve_lines.clear()
        self.legend = None
        self.legend_model.set_entries(())
        self._update_legend_visibility()


def _mode_for_count(preview_count: int) -> OverlayMode:
    if preview_count > SIMPLIFIED_OVERLAY_MAX:
        raise ValueError("An overlay preview cannot contain more than 100 records")
    return OverlayMode.NORMAL if preview_count <= NORMAL_OVERLAY_MAX else OverlayMode.SIMPLIFIED


def _status_text(summary: OverlayRenderSummary) -> str:
    mode_suffix = tr(" (simplified)") if summary.mode is OverlayMode.SIMPLIFIED else ""
    status = tr("{count} curves{mode}: {valid} valid, {warning} warning").format(
        count=summary.plotted_count,
        mode=mode_suffix,
        valid=summary.valid_count,
        warning=summary.warning_count,
    )
    if summary.omitted_count:
        status += tr("; preview {preview}/{selected}").format(
            preview=summary.preview_count, selected=summary.selected_count
        )
    if summary.excluded_invalid_count:
        status += tr("; {count} invalid excluded").format(count=summary.excluded_invalid_count)
    return status


def _status_tooltip(summary: OverlayRenderSummary) -> str:
    mode_prefix = (
        tr("Simplified overlay") if summary.mode is OverlayMode.SIMPLIFIED else tr("Overlay")
    )
    status = tr("{mode}: {count} curve(s) shown ({valid} valid, {warning} warning)").format(
        mode=mode_prefix,
        count=summary.plotted_count,
        valid=summary.valid_count,
        warning=summary.warning_count,
    )
    if summary.omitted_count:
        status += tr(" from a {preview}-of-{selected} confirmed preview").format(
            preview=summary.preview_count, selected=summary.selected_count
        )
    if summary.excluded_invalid_count:
        status += tr("; {count} invalid/unplottable excluded").format(
            count=summary.excluded_invalid_count
        )
    return tr("{status}.").format(status=status)


def _record_key(record: AnalysisRecord) -> str:
    try:
        path = record.absolute_path.resolve(strict=False)
    except OSError, RuntimeError:
        path = record.absolute_path.absolute()
    return str(path).casefold()
