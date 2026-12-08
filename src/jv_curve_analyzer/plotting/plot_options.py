"""Immutable user-facing controls for J-V preview and export rendering."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PlotOptions:
    """Visual-only plot choices that never alter calculated scientific values."""

    show_voc_marker: bool = True
    show_jsc_marker: bool = True
    show_mpp_marker: bool = True
    show_pmax_area: bool = True
    show_ideal_rectangle: bool = True
    show_legend: bool = True
    show_grid: bool = True
    show_metrics_box: bool = True
    show_metric_voc: bool = True
    show_metric_jsc: bool = True
    show_metric_ff: bool = True
    show_metric_pce: bool = True
    transparent_background: bool = False

    def __post_init__(self) -> None:
        values = (
            self.show_voc_marker,
            self.show_jsc_marker,
            self.show_mpp_marker,
            self.show_pmax_area,
            self.show_ideal_rectangle,
            self.show_legend,
            self.show_grid,
            self.show_metrics_box,
            self.show_metric_voc,
            self.show_metric_jsc,
            self.show_metric_ff,
            self.show_metric_pce,
            self.transparent_background,
        )
        if any(not isinstance(value, bool) for value in values):
            raise TypeError("Every plot option must be a bool")


PLOT_OPTION_NAMES = (
    "show_voc_marker",
    "show_jsc_marker",
    "show_mpp_marker",
    "show_pmax_area",
    "show_ideal_rectangle",
    "show_legend",
    "show_grid",
    "show_metrics_box",
    "show_metric_voc",
    "show_metric_jsc",
    "show_metric_ff",
    "show_metric_pce",
    "transparent_background",
)

DEFAULT_PLOT_OPTIONS = PlotOptions()
