"""Shared immutable options and local visual themes for J-V plotting."""

from jv_curve_analyzer.plotting.overlay_legend_model import (
    COLOR_ROLE,
    ENTRY_ROLE,
    PCE_VALUE_ROLE,
    OverlayLegendColumn,
    OverlayLegendEntry,
    OverlayLegendRole,
    OverlayLegendTableModel,
    build_overlay_legend_entries,
)
from jv_curve_analyzer.plotting.plot_limits import (
    DEFAULT_PLOT_LIMITS,
    EffectivePlotLimits,
    PlotLimits,
)
from jv_curve_analyzer.plotting.plot_options import (
    DEFAULT_PLOT_OPTIONS,
    PLOT_OPTION_NAMES,
    PlotOptions,
)
from jv_curve_analyzer.plotting.plot_theme import (
    PUBLICATION_LIGHT_THEME,
    TRANSPARENT_PUBLICATION_THEME,
    PlotTheme,
    apply_plot_theme,
    color_contrast_ratio,
)

__all__ = [
    "COLOR_ROLE",
    "DEFAULT_PLOT_OPTIONS",
    "DEFAULT_PLOT_LIMITS",
    "ENTRY_ROLE",
    "PLOT_OPTION_NAMES",
    "PCE_VALUE_ROLE",
    "PUBLICATION_LIGHT_THEME",
    "TRANSPARENT_PUBLICATION_THEME",
    "OverlayLegendColumn",
    "OverlayLegendEntry",
    "OverlayLegendRole",
    "OverlayLegendTableModel",
    "EffectivePlotLimits",
    "PlotLimits",
    "PlotOptions",
    "PlotTheme",
    "apply_plot_theme",
    "build_overlay_legend_entries",
    "color_contrast_ratio",
]
