"""Explicit figure-local publication styling without global Matplotlib mutation."""

from __future__ import annotations

from dataclasses import dataclass, replace

from matplotlib.colors import is_color_like, to_rgb
from matplotlib.figure import Figure


@dataclass(frozen=True, slots=True)
class PlotTheme:
    """All stable colors and dimensions used by J-V renderers."""

    figure_facecolor: str = "#ffffff"
    axes_facecolor: str = "#ffffff"
    text_color: str = "#202124"
    axis_color: str = "#4a4f55"
    grid_color: str = "#c9cdd2"
    legend_facecolor: str = "#ffffff"
    legend_edgecolor: str = "#c7cbd1"
    legend_text_color: str = "#202124"
    metrics_facecolor: str = "#ffffff"
    metrics_edgecolor: str = "#c7cbd1"
    metrics_text_color: str = "#202124"
    curve_color: str = "#1f77b4"
    zero_axis_color: str = "#707070"
    voc_color: str = "#d62728"
    jsc_color: str = "#2ca02c"
    mpp_color: str = "#e67e22"
    marker_edgecolor: str = "#ffffff"
    pmax_facecolor: str = "#ffb347"
    pmax_edgecolor: str = "#d2691e"
    ideal_edgecolor: str = "#515862"
    figure_alpha: float = 1.0
    axes_alpha: float = 1.0
    legend_alpha: float = 0.95
    metrics_alpha: float = 0.92
    grid_alpha: float = 0.30
    pmax_alpha: float = 0.18
    curve_linewidth: float = 1.8
    zero_axis_linewidth: float = 0.8
    grid_linewidth: float = 0.7
    overlay_linewidth: float = 1.7
    simplified_overlay_linewidth: float = 0.8
    legend_fontsize: float = 8.0
    annotation_fontsize: float = 9.0
    metrics_fontsize: float = 9.0

    def __post_init__(self) -> None:
        colors = (
            self.figure_facecolor,
            self.axes_facecolor,
            self.text_color,
            self.axis_color,
            self.grid_color,
            self.legend_facecolor,
            self.legend_edgecolor,
            self.legend_text_color,
            self.metrics_facecolor,
            self.metrics_edgecolor,
            self.metrics_text_color,
            self.curve_color,
            self.zero_axis_color,
            self.voc_color,
            self.jsc_color,
            self.mpp_color,
            self.marker_edgecolor,
            self.pmax_facecolor,
            self.pmax_edgecolor,
            self.ideal_edgecolor,
        )
        if any(not is_color_like(color) for color in colors):
            raise ValueError("Every plot-theme color must be Matplotlib-compatible")

        alphas = (
            self.figure_alpha,
            self.axes_alpha,
            self.legend_alpha,
            self.metrics_alpha,
            self.grid_alpha,
            self.pmax_alpha,
        )
        if any(not 0.0 <= alpha <= 1.0 for alpha in alphas):
            raise ValueError("Plot-theme alpha values must be between 0 and 1")

        dimensions = (
            self.curve_linewidth,
            self.zero_axis_linewidth,
            self.grid_linewidth,
            self.overlay_linewidth,
            self.simplified_overlay_linewidth,
            self.legend_fontsize,
            self.annotation_fontsize,
            self.metrics_fontsize,
        )
        if any(value <= 0.0 for value in dimensions):
            raise ValueError("Plot-theme widths and font sizes must be positive")

    def with_transparent_background(self) -> PlotTheme:
        """Return a transparent-background variant while preserving readable text."""
        return replace(
            self,
            figure_alpha=0.0,
            axes_alpha=0.0,
            legend_alpha=0.0,
            metrics_alpha=0.0,
        )


PUBLICATION_LIGHT_THEME = PlotTheme()
TRANSPARENT_PUBLICATION_THEME = PUBLICATION_LIGHT_THEME.with_transparent_background()


def apply_plot_theme(figure: Figure, theme: PlotTheme = PUBLICATION_LIGHT_THEME) -> None:
    """Apply *theme* only to *figure* and its existing axes and legends."""
    figure.patch.set_facecolor(theme.figure_facecolor)
    figure.patch.set_alpha(theme.figure_alpha)
    for text in figure.texts:
        text.set_color(theme.text_color)

    for axes in figure.axes:
        axes.set_facecolor(theme.axes_facecolor)
        axes.patch.set_alpha(theme.axes_alpha)
        axes.title.set_color(theme.text_color)
        axes.xaxis.label.set_color(theme.text_color)
        axes.yaxis.label.set_color(theme.text_color)
        axes.xaxis.offsetText.set_color(theme.text_color)
        axes.yaxis.offsetText.set_color(theme.text_color)
        axes.tick_params(axis="both", colors=theme.text_color)
        for spine in axes.spines.values():
            spine.set_color(theme.axis_color)
        for gridline in (*axes.get_xgridlines(), *axes.get_ygridlines()):
            gridline.set_color(theme.grid_color)
            gridline.set_alpha(theme.grid_alpha)
            gridline.set_linewidth(theme.grid_linewidth)

        legend = axes.get_legend()
        if legend is not None:
            frame = legend.get_frame()
            frame.set_facecolor(theme.legend_facecolor)
            frame.set_edgecolor(theme.legend_edgecolor)
            frame.set_alpha(theme.legend_alpha)
            for legend_text in legend.get_texts():
                legend_text.set_color(theme.legend_text_color)


def color_contrast_ratio(foreground: str, background: str) -> float:
    """Return the WCAG contrast ratio for two opaque Matplotlib colors."""
    foreground_luminance = _relative_luminance(to_rgb(foreground))
    background_luminance = _relative_luminance(to_rgb(background))
    lighter = max(foreground_luminance, background_luminance)
    darker = min(foreground_luminance, background_luminance)
    return (lighter + 0.05) / (darker + 0.05)


def _relative_luminance(rgb: tuple[float, float, float]) -> float:
    red, green, blue = (_linear_color_component(component) for component in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _linear_color_component(component: float) -> float:
    if component <= 0.04045:
        return component / 12.92
    return float(((component + 0.055) / 1.055) ** 2.4)
