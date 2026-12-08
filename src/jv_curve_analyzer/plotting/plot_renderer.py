"""Stateless scientific and visual construction for single J-V curve figures."""

from __future__ import annotations

import colorsys
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, Literal

from matplotlib.colors import to_hex
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.offsetbox import AnchoredOffsetbox, DrawingArea, HPacker, TextArea, VPacker
from matplotlib.patches import Patch, Rectangle
from matplotlib.text import Text
from matplotlib.transforms import Affine2D

from jv_curve_analyzer.core.formatting import format_pce
from jv_curve_analyzer.core.models import (
    AnalysisRecord,
    AnalysisStatus,
    MetricResults,
    ProcessedCurve,
)
from jv_curve_analyzer.core.overlay import OverlayMode
from jv_curve_analyzer.plotting.plot_limits import EffectivePlotLimits
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS, PlotOptions
from jv_curve_analyzer.plotting.plot_theme import (
    PUBLICATION_LIGHT_THEME,
    PlotTheme,
    apply_plot_theme,
)
from jv_curve_analyzer.services.performance_monitor import measure_performance

type PlotLayoutProfile = Literal["preview", "export"]

CURVE_COLOR = PUBLICATION_LIGHT_THEME.curve_color
ZERO_AXIS_COLOR = PUBLICATION_LIGHT_THEME.zero_axis_color
VOC_COLOR = PUBLICATION_LIGHT_THEME.voc_color
JSC_COLOR = PUBLICATION_LIGHT_THEME.jsc_color
MPP_COLOR = PUBLICATION_LIGHT_THEME.mpp_color
PMAX_FACE_COLOR = PUBLICATION_LIGHT_THEME.pmax_facecolor
PMAX_EDGE_COLOR = PUBLICATION_LIGHT_THEME.pmax_edgecolor
IDEAL_EDGE_COLOR = PUBLICATION_LIGHT_THEME.ideal_edgecolor
NORMAL_OVERLAY_LINE_WIDTH = PUBLICATION_LIGHT_THEME.overlay_linewidth
SIMPLIFIED_OVERLAY_LINE_WIDTH = PUBLICATION_LIGHT_THEME.simplified_overlay_linewidth


@dataclass(frozen=True, slots=True)
class SingleCurveArtists:
    """Artist handles created by one stateless single-curve render."""

    axes: Any
    curve_line: Any
    voc_marker: Any | None = None
    voc_annotation: Any | None = None
    jsc_marker: Any | None = None
    jsc_annotation: Any | None = None
    mpp_marker: Any | None = None
    mpp_annotation: Any | None = None
    mpp_rectangle: Rectangle | None = None
    ideal_rectangle: Rectangle | None = None
    information_box: AnchoredOffsetbox | None = None
    information_legend_labels: tuple[str, ...] = ()
    information_metric_lines: tuple[str, ...] = ()
    effective_limits: EffectivePlotLimits | None = None


@dataclass(frozen=True, slots=True)
class OverlayArtists:
    """Artist handles and stable labels created by one overlay render."""

    axes: Any
    curve_lines: tuple[Any, ...]
    legend: Any | None
    plotted_records: tuple[AnalysisRecord, ...]
    concise_names: tuple[str, ...]
    colors: tuple[str, ...]
    effective_limits: EffectivePlotLimits


def calculate_plot_limits(
    voltage_values: Iterable[float],
    current_values: Iterable[float],
    metrics: MetricResults | None = None,
) -> EffectivePlotLimits:
    """Calculate padded limits that include every point, zero, and metric marker."""
    x_values = _finite_values(voltage_values)
    y_values = _finite_values(current_values)
    if metrics is not None:
        x_values.extend(_finite_values((metrics.voc_v, metrics.vmpp_v)))
        y_values.extend(_finite_values((metrics.jsc_ma_cm2, metrics.jmpp_ma_cm2)))
    x_values.append(0.0)
    y_values.append(0.0)

    x_min_data = min(x_values) if x_values else -0.1
    x_max_data = max(x_values) if x_values else 0.1
    x_span = max(x_max_data - x_min_data, 0.1)
    voc_value = _finite_float(metrics.voc_v) if metrics is not None else None
    voc_margin = abs(voc_value) if voc_value is not None else 0.0
    x_left_pad = max(x_span * 0.08, voc_margin * 0.05, 0.02)
    x_right_pad = max(x_span * 0.12, voc_margin * 0.08, 0.02)
    x_min = min(x_min_data, 0.0) - x_left_pad
    x_max = max(x_max_data, 0.0) + x_right_pad

    y_min_data = min(y_values) if y_values else -0.5
    y_max_data = max(y_values) if y_values else 0.5
    y_span = max(y_max_data - y_min_data, 1.0)
    positive_reference = max((value for value in y_values if value >= 0.0), default=1.0)
    upper_pad = max(y_span * 0.08, positive_reference * 0.03, 0.2)
    if y_min_data >= 0.0:
        y_min = -max(positive_reference * 0.05, 0.5)
    else:
        negative_depth = abs(y_min_data)
        if negative_depth < positive_reference * 0.15:
            y_min = -max(positive_reference * 0.08, negative_depth * 1.1, 0.5)
        else:
            y_min = y_min_data - max(y_span * 0.05, 0.2)
    y_max = max(y_max_data, 0.0) + upper_pad
    if y_min >= y_max:
        y_min = y_max - 1.0
    return EffectivePlotLimits(x_min=x_min, x_max=x_max, y_min=y_min, y_max=y_max)


def render_single_curve(
    figure: Figure,
    curve: ProcessedCurve,
    metrics: MetricResults,
    *,
    options: PlotOptions = DEFAULT_PLOT_OPTIONS,
    theme: PlotTheme = PUBLICATION_LIGHT_THEME,
    limits: EffectivePlotLimits | None = None,
    layout_profile: PlotLayoutProfile = "export",
) -> SingleCurveArtists:
    """Clear *figure* and construct one complete J-V plot without retaining state."""
    if layout_profile not in {"preview", "export"}:
        raise ValueError(f"Unsupported plot layout profile: {layout_profile!r}")
    effective_theme = (
        theme.with_transparent_background() if options.transparent_background else theme
    )
    figure.clear()
    axes = figure.add_subplot(111)

    curve_line = axes.plot(
        curve.voltage_v,
        curve.current_density_ma_cm2,
        color=effective_theme.curve_color,
        linewidth=effective_theme.curve_linewidth,
        label="J-V curve",
        zorder=3,
    )[0]
    curve_line.set_gid("jv-curve")

    zero_current = axes.axhline(
        0.0,
        color=effective_theme.zero_axis_color,
        linewidth=effective_theme.zero_axis_linewidth,
        zorder=1,
    )
    zero_current.set_gid("zero-current-axis")
    zero_voltage = axes.axvline(
        0.0,
        color=effective_theme.zero_axis_color,
        linewidth=effective_theme.zero_axis_linewidth,
        zorder=1,
    )
    zero_voltage.set_gid("zero-voltage-axis")
    if options.show_grid:
        axes.grid(
            True,
            color=effective_theme.grid_color,
            alpha=effective_theme.grid_alpha,
            linewidth=effective_theme.grid_linewidth,
        )
    else:
        axes.grid(False)

    effective_limits = limits or calculate_plot_limits(
        curve.voltage_v,
        curve.current_density_ma_cm2,
        metrics,
    )
    axes.set_xlim(effective_limits.x_min, effective_limits.x_max)
    axes.set_ylim(effective_limits.y_min, effective_limits.y_max)
    overlays = _draw_metric_overlays(
        axes,
        metrics,
        effective_limits,
        options,
        effective_theme,
    )

    axes.set_xlabel("Voltage / V")
    axes.set_ylabel("Current density / mA cm$^{-2}$")
    axes.set_box_aspect(0.82)
    with measure_performance(
        "legend_population",
        backend="matplotlib_offsetbox",
        curves=1,
        enabled=options.show_legend or options.show_metrics_box,
    ):
        information_box, legend_labels, metric_lines = _build_information_box(
            axes,
            metrics,
            options,
            effective_theme,
        )
    with measure_performance(
        "matplotlib_layout",
        curves=1,
        engine="fixed_margins",
        profile=layout_profile,
    ):
        if layout_profile == "preview":
            fit_preview_layout(figure, overlay=False, information_box=information_box, theme=theme)
        else:
            figure.subplots_adjust(left=0.10, right=0.97, top=0.98, bottom=0.13)
    apply_plot_theme(figure, effective_theme)

    return SingleCurveArtists(
        axes=axes,
        curve_line=curve_line,
        voc_marker=overlays.voc_marker,
        voc_annotation=overlays.voc_annotation,
        jsc_marker=overlays.jsc_marker,
        jsc_annotation=overlays.jsc_annotation,
        mpp_marker=overlays.mpp_marker,
        mpp_annotation=overlays.mpp_annotation,
        mpp_rectangle=overlays.mpp_rectangle,
        ideal_rectangle=overlays.ideal_rectangle,
        information_box=information_box,
        information_legend_labels=legend_labels,
        information_metric_lines=metric_lines,
        effective_limits=effective_limits,
    )


def render_overlay(
    figure: Figure,
    records: Sequence[AnalysisRecord],
    *,
    mode: OverlayMode,
    options: PlotOptions = DEFAULT_PLOT_OPTIONS,
    theme: PlotTheme = PUBLICATION_LIGHT_THEME,
    include_matplotlib_legend: bool = True,
    limits: EffectivePlotLimits | None = None,
    layout_profile: PlotLayoutProfile = "export",
) -> OverlayArtists:
    """Clear *figure* and construct a deterministic cached-record overlay."""
    if layout_profile not in {"preview", "export"}:
        raise ValueError(f"Unsupported plot layout profile: {layout_profile!r}")
    if mode not in {OverlayMode.NORMAL, OverlayMode.SIMPLIFIED}:
        raise ValueError("Only normal and simplified modes can be rendered")
    plotted_records = tuple(record for record in records if is_overlay_plottable(record))
    if not plotted_records:
        raise ValueError("An overlay render requires at least one plottable record")

    effective_theme = (
        theme.with_transparent_background() if options.transparent_background else theme
    )
    figure.clear()
    axes = figure.add_subplot(111)
    colors = distinct_curve_colors(len(plotted_records))
    concise_names = unique_concise_record_names(plotted_records)
    line_width = (
        effective_theme.overlay_linewidth
        if mode is OverlayMode.NORMAL
        else effective_theme.simplified_overlay_linewidth
    )
    line_alpha = 1.0 if mode is OverlayMode.NORMAL else 0.72
    build_legend = mode is OverlayMode.NORMAL and include_matplotlib_legend and options.show_legend
    curve_lines: list[Any] = []
    all_voltage: list[float] = []
    all_current: list[float] = []

    for index, (record, color, concise_name) in enumerate(
        zip(plotted_records, colors, concise_names, strict=True)
    ):
        curve = record.curve
        if curve is None:  # guarded by is_overlay_plottable
            continue
        label = overlay_legend_label(record, concise_name)
        if mode is OverlayMode.SIMPLIFIED and not build_legend:
            label = "_nolegend_"
        line = axes.plot(
            curve.voltage_v,
            curve.current_density_ma_cm2,
            color=color,
            linewidth=line_width,
            marker="None",
            alpha=line_alpha,
            label=label,
            zorder=3,
        )[0]
        line.set_gid(f"overlay-curve-{index}")
        curve_lines.append(line)
        all_voltage.extend(float(value) for value in curve.voltage_v)
        all_current.extend(float(value) for value in curve.current_density_ma_cm2)

    zero_current = axes.axhline(
        0.0,
        color=effective_theme.zero_axis_color,
        linewidth=effective_theme.zero_axis_linewidth,
        zorder=1,
    )
    zero_current.set_gid("zero-current-axis")
    zero_voltage = axes.axvline(
        0.0,
        color=effective_theme.zero_axis_color,
        linewidth=effective_theme.zero_axis_linewidth,
        zorder=1,
    )
    zero_voltage.set_gid("zero-voltage-axis")
    if options.show_grid:
        axes.grid(
            True,
            color=effective_theme.grid_color,
            alpha=effective_theme.grid_alpha,
            linewidth=effective_theme.grid_linewidth,
        )
    else:
        axes.grid(False)

    effective_limits = limits or calculate_plot_limits(all_voltage, all_current)
    axes.set_xlim(effective_limits.x_min, effective_limits.x_max)
    axes.set_ylim(effective_limits.y_min, effective_limits.y_max)
    axes.set_xlabel("Voltage / V")
    axes.set_ylabel("Current density / mA cm$^{-2}$")
    title = "J-V Curve Overlay"
    if mode is OverlayMode.SIMPLIFIED:
        title += " (simplified)"
    axes.set_title(title, fontsize=11, pad=8)
    axes.set_box_aspect(0.82)

    legend = None
    with measure_performance(
        "legend_population",
        backend="matplotlib",
        curves=len(plotted_records),
        enabled=build_legend,
    ):
        if build_legend:
            columns, font_size = overlay_legend_layout(len(plotted_records))
            legend = axes.legend(
                loc="upper left",
                bbox_to_anchor=(1.01, 1.0),
                borderaxespad=0.0,
                frameon=True,
                fontsize=font_size,
                framealpha=effective_theme.legend_alpha,
                facecolor=effective_theme.legend_facecolor,
                edgecolor=effective_theme.legend_edgecolor,
                labelcolor=effective_theme.legend_text_color,
                ncols=columns,
                handlelength=1.8,
            )
            legend.set_gid("overlay-legend")
            frame = legend.get_frame()
            frame.set_facecolor(effective_theme.legend_facecolor)
            frame.set_edgecolor(effective_theme.legend_edgecolor)
            frame.set_alpha(effective_theme.legend_alpha)
            for legend_text in legend.get_texts():
                legend_text.set_color(effective_theme.legend_text_color)

    with measure_performance(
        "matplotlib_layout",
        curves=len(plotted_records),
        engine="fixed_margins",
        profile=layout_profile,
    ):
        if layout_profile == "preview":
            fit_preview_layout(figure, overlay=True)
        else:
            figure.subplots_adjust(
                left=0.10,
                right=0.68 if legend is not None else 0.97,
                top=0.92,
                bottom=0.14,
            )
    apply_plot_theme(figure, effective_theme)
    return OverlayArtists(
        axes=axes,
        curve_lines=tuple(curve_lines),
        legend=legend,
        plotted_records=plotted_records,
        concise_names=concise_names,
        colors=colors,
        effective_limits=effective_limits,
    )


def fit_preview_layout(
    figure: Figure,
    *,
    overlay: bool,
    information_box: Any | None = None,
    theme: PlotTheme = PUBLICATION_LIGHT_THEME,
) -> None:
    """Lay out both the current canvas and its exports in physical points.

    A short Windows canvas can leave less room inside the axes than the
    seven-line information box itself. Use the space alongside the axes
    instead. This only adjusts existing artists, without redrawing or
    recomputing curves during splitter drags.
    """
    axes = figure.axes[0]
    width = max(1.0, figure.get_figwidth() * 72)
    height = max(1.0, figure.get_figheight() * 72)
    label_size = min(10.0, max(2.0, height / (21 if height < 75 else 19)))
    if axes.xaxis.label.get_fontsize() != label_size:
        axes.xaxis.label.set_fontsize(label_size)
        axes.yaxis.label.set_fontsize(label_size)
        axes.tick_params(labelsize=label_size)
    left, right = (0.30 if overlay else max(0.16, min(0.25, 48 / width))), 0.97
    top = 0.98
    bottom = min(0.36, max(0.20, (2 * label_size + 14) / height))
    if overlay:
        title_size = min(11.0, label_size + 1, width / 17)
        axes.title.set_fontsize(title_size)
        top = 1 - min(0.32, max(0.08, (title_size + 11) / height))
    elif information_box is not None:
        # Match the preview's nominal 120-DPI logical canvas. A 100% to
        # 200% monitor transition changes device pixels, not these lengths.
        compact = height < 207 and width >= 220
        scale = min(1.0, max(0.35, height / 130))
        if compact:
            right = 1 - (114 * scale + 12) / width
            left = 40 / width
            information_box.set_bbox_to_anchor(
                (right, max(0, (1 - 122 * scale / height) / 2)), transform=figure.transFigure
            )
        else:
            information_box.set_bbox_to_anchor(axes.bbox)
        if information_box.pad != 0.45 * scale:
            _size_information_box(information_box, theme, scale)
    if not overlay:
        for annotation in axes.texts:
            annotation.set_fontsize(theme.annotation_fontsize * min(1, height / 148))
    figure.subplots_adjust(left=left, right=right, top=top, bottom=bottom)


def _size_information_box(box: Any, theme: PlotTheme, scale: float) -> None:
    """Scale the same rows and keys when expanded Details leaves very little height."""
    box.pad = 0.45 * scale
    box.borderpad = 0.55 * scale
    box.get_child().sep = 2 * scale
    for row in box.get_child().get_children():
        size = theme.metrics_fontsize if isinstance(row, TextArea) else theme.legend_fontsize
        for text in row.findobj(Text):
            text.set_fontsize(size * scale)
        if isinstance(row, HPacker):
            row.sep = 5 * scale
    for key in box.findobj(DrawingArea):
        samples = key.get_children()
        key.width = (27 if samples else 1) * scale
        key.height = (11 if samples else 4) * scale
        for sample in samples:
            sample.set_transform(Affine2D().scale(scale) + key.get_transform())


def metric_annotation_lines(
    metrics: MetricResults,
    options: PlotOptions = DEFAULT_PLOT_OPTIONS,
) -> tuple[str, ...]:
    """Return the independently selected, presentation-only metric rows."""
    lines: list[str] = []
    if options.show_metric_voc:
        lines.append(f"Voc = {_format_metric(metrics.voc_v, 4, 'V')}")
    if options.show_metric_jsc:
        lines.append(f"Jsc = {_format_metric(metrics.jsc_ma_cm2, 2, 'mA cm$^{-2}$')}")
    if options.show_metric_ff:
        lines.append(f"FF = {_format_metric(metrics.ff, 4)}")
    if options.show_metric_pce:
        lines.append(f"PCE = {_format_metric(metrics.pce_percent, 2, '%')}")
    return tuple(lines)


@dataclass(frozen=True, slots=True)
class _MetricOverlayArtists:
    voc_marker: Any | None = None
    voc_annotation: Any | None = None
    jsc_marker: Any | None = None
    jsc_annotation: Any | None = None
    mpp_marker: Any | None = None
    mpp_annotation: Any | None = None
    mpp_rectangle: Rectangle | None = None
    ideal_rectangle: Rectangle | None = None


def _draw_metric_overlays(
    axes: Any,
    metrics: MetricResults,
    limits: EffectivePlotLimits,
    options: PlotOptions,
    theme: PlotTheme,
) -> _MetricOverlayArtists:
    x_span = max(limits.x_max - limits.x_min, 0.1)
    y_span = max(limits.y_max - limits.y_min, 1.0)
    voc = _finite_float(metrics.voc_v)
    jsc = _finite_float(metrics.jsc_ma_cm2)
    vmpp = _finite_float(metrics.vmpp_v)
    jmpp = _finite_float(metrics.jmpp_ma_cm2)

    voc_marker = None
    voc_annotation = None
    if options.show_voc_marker and voc is not None:
        voc_marker = axes.scatter(
            [voc],
            [0.0],
            s=48,
            color=theme.voc_color,
            edgecolors=theme.marker_edgecolor,
            linewidths=0.8,
            zorder=5,
            label="_nolegend_",
        )
        voc_marker.set_gid("voc-marker")
        x_offset = -36 if voc > limits.x_max - x_span * 0.18 else 8
        voc_annotation = axes.annotate(
            "Voc",
            (voc, 0.0),
            textcoords="offset fontsize",
            xytext=(x_offset / theme.annotation_fontsize, 10 / theme.annotation_fontsize),
            ha="right" if x_offset < 0 else "left",
            va="bottom",
            annotation_clip=True,
            color=theme.voc_color,
            fontsize=theme.annotation_fontsize,
            fontweight="bold",
        )
        voc_annotation.set_gid("voc-annotation")

    jsc_marker = None
    jsc_annotation = None
    if options.show_jsc_marker and jsc is not None:
        jsc_marker = axes.scatter(
            [0.0],
            [jsc],
            s=48,
            color=theme.jsc_color,
            edgecolors=theme.marker_edgecolor,
            linewidths=0.8,
            zorder=5,
            label="_nolegend_",
        )
        jsc_marker.set_gid("jsc-marker")
        y_offset = -18 if jsc > limits.y_max - y_span * 0.16 else 8
        jsc_annotation = axes.annotate(
            "Jsc",
            (0.0, jsc),
            textcoords="offset fontsize",
            xytext=(8 / theme.annotation_fontsize, y_offset / theme.annotation_fontsize),
            ha="left",
            va="top" if y_offset < 0 else "bottom",
            annotation_clip=True,
            color=theme.jsc_color,
            fontsize=theme.annotation_fontsize,
            fontweight="bold",
        )
        jsc_annotation.set_gid("jsc-annotation")

    mpp_rectangle = None
    if options.show_pmax_area and vmpp is not None and jmpp is not None:
        mpp_rectangle = Rectangle(
            (min(0.0, vmpp), min(0.0, jmpp)),
            abs(vmpp),
            abs(jmpp),
            facecolor=theme.pmax_facecolor,
            edgecolor=theme.pmax_edgecolor,
            alpha=theme.pmax_alpha,
            linewidth=1.2,
            label="Pmax rectangle",
            zorder=2,
        )
        mpp_rectangle.set_gid("pmax-rectangle")
        axes.add_patch(mpp_rectangle)

    mpp_marker = None
    mpp_annotation = None
    if options.show_mpp_marker and vmpp is not None and jmpp is not None:
        mpp_marker = axes.scatter(
            [vmpp],
            [jmpp],
            s=52,
            color=theme.mpp_color,
            edgecolors=theme.marker_edgecolor,
            linewidths=0.8,
            zorder=6,
            label="_nolegend_",
        )
        mpp_marker.set_gid("mpp-marker")
        x_offset = -8 if vmpp > limits.x_min + x_span * 0.55 else 8
        y_offset = -16 if jmpp > limits.y_min + y_span * 0.72 else 9
        mpp_annotation = axes.annotate(
            "MPP",
            (vmpp, jmpp),
            textcoords="offset fontsize",
            xytext=(x_offset / theme.annotation_fontsize, y_offset / theme.annotation_fontsize),
            ha="right" if x_offset < 0 else "left",
            va="top" if y_offset < 0 else "bottom",
            annotation_clip=True,
            color=theme.mpp_color,
            fontsize=theme.annotation_fontsize,
            fontweight="bold",
        )
        mpp_annotation.set_gid("mpp-annotation")

    ideal_rectangle = None
    if options.show_ideal_rectangle and voc is not None and jsc is not None:
        ideal_rectangle = Rectangle(
            (min(0.0, voc), min(0.0, jsc)),
            abs(voc),
            abs(jsc),
            fill=False,
            edgecolor=theme.ideal_edgecolor,
            linestyle="--",
            linewidth=1.1,
            label="Ideal Voc x Jsc",
            zorder=2,
        )
        ideal_rectangle.set_gid("ideal-rectangle")
        axes.add_patch(ideal_rectangle)

    return _MetricOverlayArtists(
        voc_marker=voc_marker,
        voc_annotation=voc_annotation,
        jsc_marker=jsc_marker,
        jsc_annotation=jsc_annotation,
        mpp_marker=mpp_marker,
        mpp_annotation=mpp_annotation,
        mpp_rectangle=mpp_rectangle,
        ideal_rectangle=ideal_rectangle,
    )


def _build_information_box(
    axes: Any,
    metrics: MetricResults,
    options: PlotOptions,
    theme: PlotTheme,
) -> tuple[AnchoredOffsetbox | None, tuple[str, ...], tuple[str, ...]]:
    """Build one lower-left artist containing the requested legend and metric rows."""
    handles, labels = axes.get_legend_handles_labels()
    legend_entries = (
        tuple(
            (handle, label)
            for handle, label in zip(handles, labels, strict=True)
            if label and not label.startswith("_")
        )
        if options.show_legend
        else ()
    )
    metric_lines = metric_annotation_lines(metrics, options) if options.show_metrics_box else ()
    if not legend_entries and not metric_lines:
        return None, (), ()

    children: list[Any] = [
        _legend_information_row(handle, label, theme) for handle, label in legend_entries
    ]
    if legend_entries and metric_lines:
        children.append(DrawingArea(1, 4, 0, 0))
    children.extend(
        TextArea(
            line,
            textprops={
                "color": theme.metrics_text_color,
                "fontsize": theme.metrics_fontsize,
            },
        )
        for line in metric_lines
    )
    content = VPacker(children=children, align="left", pad=0.0, sep=2.0)
    information_box = AnchoredOffsetbox(
        loc="lower left",
        child=content,
        pad=0.45,
        borderpad=0.55,
        frameon=True,
    )
    information_box.set_gid("plot-information-box")
    information_box.set_zorder(10)
    information_box.set_in_layout(False)
    facecolor = theme.legend_facecolor if legend_entries else theme.metrics_facecolor
    edgecolor = theme.legend_edgecolor if legend_entries else theme.metrics_edgecolor
    alpha = theme.legend_alpha if legend_entries else theme.metrics_alpha
    information_box.patch.set_facecolor(facecolor)
    information_box.patch.set_edgecolor(edgecolor)
    information_box.patch.set_alpha(alpha)
    information_box.patch.set_boxstyle("round,pad=0.25")
    axes.add_artist(information_box)
    return (
        information_box,
        tuple(label for _handle, label in legend_entries),
        metric_lines,
    )


def _legend_information_row(handle: Any, label: str, theme: PlotTheme) -> HPacker:
    """Create one compact visual-key and text row without reusing axes artists."""
    drawing = DrawingArea(27, 11, 0, 0)
    sample: Any
    if isinstance(handle, Line2D):
        sample = Line2D(
            (1, 26),
            (5.5, 5.5),
            color=handle.get_color(),
            linewidth=handle.get_linewidth(),
            linestyle=handle.get_linestyle(),
            alpha=handle.get_alpha(),
        )
    elif isinstance(handle, Patch):
        sample = Rectangle(
            (1, 1),
            25,
            9,
            facecolor=handle.get_facecolor(),
            edgecolor=handle.get_edgecolor(),
            linewidth=handle.get_linewidth(),
            linestyle=handle.get_linestyle(),
            fill=handle.get_fill(),
            alpha=handle.get_alpha(),
        )
    else:
        sample = Line2D((1, 26), (5.5, 5.5), color=theme.legend_text_color)
    drawing.add_artist(sample)
    text = TextArea(
        label,
        textprops={
            "color": theme.legend_text_color,
            "fontsize": theme.legend_fontsize,
        },
    )
    return HPacker(children=[drawing, text], align="center", pad=0.0, sep=5.0)


def distinct_curve_colors(count: int) -> tuple[str, ...]:
    """Return a deterministic set of visually separated, non-repeating colors."""
    if count < 0:
        raise ValueError("Color count cannot be negative")
    colors: list[str] = []
    golden_ratio = 0.6180339887498949
    for index in range(count):
        hue = (0.57 + index * golden_ratio) % 1.0
        saturation = 0.76 if index % 2 == 0 else 0.90
        value = 0.82 if index % 3 == 0 else 0.94
        colors.append(to_hex(colorsys.hsv_to_rgb(hue, saturation, value)))
    return tuple(colors)


def unique_concise_record_names(records: Sequence[AnalysisRecord]) -> tuple[str, ...]:
    """Return stable, case-insensitively unique labels for overlay legends."""
    records_tuple = tuple(records)
    names = [record.display_name.strip() or record.absolute_path.name for record in records_tuple]
    duplicate_groups: dict[str, list[int]] = {}
    for index, name in enumerate(names):
        duplicate_groups.setdefault(name.casefold(), []).append(index)

    for indexes in duplicate_groups.values():
        if len(indexes) < 2:
            continue
        paths = [records_tuple[index].relative_path for index in indexes]
        unique_suffixes = _shortest_unique_suffixes(paths)
        for index, suffix in zip(indexes, unique_suffixes, strict=True):
            names[index] = suffix

    used: dict[str, int] = {}
    for index, name in enumerate(names):
        folded = name.casefold()
        occurrence = used.get(folded, 0) + 1
        used[folded] = occurrence
        if occurrence > 1:
            names[index] = f"{name} [{occurrence}]"
    return tuple(names)


def overlay_legend_label(record: AnalysisRecord, concise_name: str | None = None) -> str:
    """Build a filename-and-PCE overlay legend label without recalculation."""
    name = concise_name or record.display_name.strip() or record.absolute_path.name
    return f"{name} | PCE {format_pce(record.pce_percent)}"


def is_overlay_plottable(record: AnalysisRecord) -> bool:
    """Return whether an analyzed record has overlay-safe status and cached curve data."""
    return (
        record.status in {AnalysisStatus.VALID, AnalysisStatus.WARNING} and record.curve is not None
    )


def overlay_legend_layout(plotted_count: int) -> tuple[int, float]:
    """Return deterministic column and font choices for an embedded legend."""
    if plotted_count <= 12:
        return (1, 8.0)
    if plotted_count <= 30:
        return (2, 7.0)
    return (3, 6.5)


def _shortest_unique_suffixes(paths: Sequence[Path]) -> tuple[str, ...]:
    labels: list[str] = []
    for path in paths:
        label = str(PureWindowsPath(path))
        for depth in range(1, len(path.parts) + 1):
            suffix = str(PureWindowsPath(*path.parts[-depth:]))
            if (
                sum(
                    str(PureWindowsPath(*other.parts[-min(depth, len(other.parts)) :])).casefold()
                    == suffix.casefold()
                    for other in paths
                )
                == 1
            ):
                label = suffix
                break
        labels.append(label)
    return tuple(labels)


def _format_metric(value: float | None, decimals: int, unit: str = "") -> str:
    number = _finite_float(value)
    if number is None:
        return "\N{EM DASH}"
    suffix = unit if unit == "%" else f" {unit}" if unit else ""
    return f"{number:.{decimals}f}{suffix}"


def _finite_values(values: Iterable[float | None]) -> list[float]:
    return [number for value in values if (number := _finite_float(value)) is not None]


def _finite_float(value: float | None) -> float | None:
    if value is None:
        return None
    number = float(value)
    return number if math.isfinite(number) else None
