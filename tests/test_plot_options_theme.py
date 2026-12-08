"""Typed plot options and explicit figure-local theme tests."""

from __future__ import annotations

from dataclasses import FrozenInstanceError, replace

import matplotlib
import pytest
from matplotlib.colors import to_rgba
from matplotlib.figure import Figure

from jv_curve_analyzer.plotting import (
    DEFAULT_PLOT_OPTIONS,
    PLOT_OPTION_NAMES,
    PUBLICATION_LIGHT_THEME,
    TRANSPARENT_PUBLICATION_THEME,
    PlotOptions,
    PlotTheme,
    apply_plot_theme,
    color_contrast_ratio,
)


def test_plot_options_have_all_safe_immutable_defaults() -> None:
    options = DEFAULT_PLOT_OPTIONS

    assert isinstance(options, PlotOptions)
    assert len(PLOT_OPTION_NAMES) == 13
    for name in PLOT_OPTION_NAMES[:-1]:
        assert getattr(options, name) is True
    assert options.transparent_background is False

    with pytest.raises(FrozenInstanceError):
        options.show_grid = False  # type: ignore[misc]
    with pytest.raises(TypeError, match="must be a bool"):
        PlotOptions(show_grid=1)  # type: ignore[arg-type]


def test_publication_theme_uses_readable_explicit_light_colors() -> None:
    theme = PUBLICATION_LIGHT_THEME

    assert isinstance(theme, PlotTheme)
    assert to_rgba(theme.figure_facecolor) == pytest.approx((1.0, 1.0, 1.0, 1.0))
    assert to_rgba(theme.axes_facecolor) == pytest.approx((1.0, 1.0, 1.0, 1.0))
    assert color_contrast_ratio(theme.text_color, theme.axes_facecolor) >= 7.0
    assert color_contrast_ratio(theme.legend_text_color, theme.legend_facecolor) >= 7.0
    assert color_contrast_ratio(theme.metrics_text_color, theme.metrics_facecolor) >= 7.0


def test_apply_theme_styles_existing_legend_locally() -> None:
    figure = Figure()
    axes = figure.add_subplot(111)
    axes.plot([0.0, 1.0], [1.0, 0.0], label="J-V curve")
    axes.grid(True)
    legend = axes.legend()

    apply_plot_theme(figure)

    assert figure.patch.get_facecolor() == pytest.approx(
        to_rgba(PUBLICATION_LIGHT_THEME.figure_facecolor)
    )
    assert axes.patch.get_facecolor() == pytest.approx(
        to_rgba(PUBLICATION_LIGHT_THEME.axes_facecolor)
    )
    assert legend.get_frame().get_facecolor() == pytest.approx(
        to_rgba(
            PUBLICATION_LIGHT_THEME.legend_facecolor,
            alpha=PUBLICATION_LIGHT_THEME.legend_alpha,
        )
    )
    assert legend.get_texts()[0].get_color() == PUBLICATION_LIGHT_THEME.legend_text_color
    assert all(
        line.get_color() == PUBLICATION_LIGHT_THEME.grid_color
        for line in (*axes.get_xgridlines(), *axes.get_ygridlines())
    )


def test_transparent_theme_clears_background_alphas_but_retains_dark_text() -> None:
    transparent = PUBLICATION_LIGHT_THEME.with_transparent_background()
    assert transparent == TRANSPARENT_PUBLICATION_THEME
    assert PUBLICATION_LIGHT_THEME.figure_alpha == 1.0

    figure = Figure()
    axes = figure.add_subplot(111)
    axes.plot([0.0, 1.0], [0.0, 1.0], label="curve")
    legend = axes.legend()
    apply_plot_theme(figure, transparent)

    assert figure.patch.get_alpha() == 0.0
    assert axes.patch.get_alpha() == 0.0
    assert legend.get_frame().get_alpha() == 0.0
    assert legend.get_texts()[0].get_color() == transparent.legend_text_color
    assert transparent.metrics_alpha == 0.0


def test_theme_application_does_not_mutate_rcparams_or_other_figures() -> None:
    rc_keys = (
        "figure.facecolor",
        "axes.facecolor",
        "axes.edgecolor",
        "axes.labelcolor",
        "grid.color",
        "legend.facecolor",
        "legend.edgecolor",
        "text.color",
    )
    before = {key: matplotlib.rcParams[key] for key in rc_keys}
    custom_theme = replace(
        PUBLICATION_LIGHT_THEME,
        figure_facecolor="#123456",
        axes_facecolor="#654321",
    )
    themed = Figure()
    themed_axes = themed.add_subplot(111)
    untouched = Figure()
    untouched_axes = untouched.add_subplot(111)

    apply_plot_theme(themed, custom_theme)

    assert themed.patch.get_facecolor() == pytest.approx(to_rgba("#123456"))
    assert themed_axes.patch.get_facecolor() == pytest.approx(to_rgba("#654321"))
    assert untouched.patch.get_facecolor() != pytest.approx(to_rgba("#123456"))
    assert untouched_axes.patch.get_facecolor() != pytest.approx(to_rgba("#654321"))
    assert {key: matplotlib.rcParams[key] for key in rc_keys} == before


def test_plot_theme_rejects_invalid_colors_alphas_and_dimensions() -> None:
    with pytest.raises(ValueError, match="color"):
        PlotTheme(legend_text_color="not-a-color")
    with pytest.raises(ValueError, match="alpha"):
        PlotTheme(figure_alpha=-0.01)
    with pytest.raises(ValueError, match="positive"):
        PlotTheme(curve_linewidth=0.0)
