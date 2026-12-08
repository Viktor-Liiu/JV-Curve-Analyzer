"""Focused tests for stateless, option-driven single-curve rendering."""

from __future__ import annotations

from dataclasses import fields, replace
from pathlib import Path

import matplotlib as mpl
import numpy as np
import pytest
from matplotlib.colors import to_hex
from matplotlib.figure import Figure

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, MetricResults, ProcessedCurve
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS, PlotOptions
from jv_curve_analyzer.plotting.plot_renderer import render_single_curve
from jv_curve_analyzer.plotting.plot_theme import (
    PUBLICATION_LIGHT_THEME,
    PlotTheme,
    color_contrast_ratio,
)

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_default_render_builds_every_enabled_artist_and_readable_legend() -> None:
    _record, figure, artists = _render()

    assert figure.get_layout_engine() is None
    assert artists.voc_marker is not None
    assert artists.voc_annotation is not None
    assert artists.jsc_marker is not None
    assert artists.jsc_annotation is not None
    assert artists.mpp_marker is not None
    assert artists.mpp_annotation is not None
    assert artists.mpp_rectangle is not None
    assert artists.ideal_rectangle is not None
    assert artists.information_box is not None
    assert any(line.get_visible() for line in artists.axes.get_xgridlines())

    assert artists.information_legend_labels == (
        "J-V curve",
        "Pmax rectangle",
        "Ideal Voc x Jsc",
    )
    assert artists.information_metric_lines == (
        "Voc = 0.7869 V",
        "Jsc = 32.98 mA cm$^{-2}$",
        "FF = 0.7790",
        "PCE = 20.22%",
    )
    frame = artists.information_box.patch
    assert to_hex(frame.get_facecolor(), keep_alpha=False) == "#ffffff"
    assert frame.get_alpha() == pytest.approx(PUBLICATION_LIGHT_THEME.legend_alpha)
    assert artists.information_box.loc == 3
    assert not artists.information_box.get_in_layout()
    assert artists.axes.get_legend() is None
    assert "metrics-annotation" not in {artist.get_gid() for artist in artists.axes.get_children()}
    assert (
        color_contrast_ratio(
            PUBLICATION_LIGHT_THEME.legend_text_color,
            PUBLICATION_LIGHT_THEME.legend_facecolor,
        )
        >= 4.5
    )


@pytest.mark.parametrize(
    ("option_name", "artist_names", "gids"),
    [
        ("show_voc_marker", ("voc_marker", "voc_annotation"), {"voc-marker", "voc-annotation"}),
        ("show_jsc_marker", ("jsc_marker", "jsc_annotation"), {"jsc-marker", "jsc-annotation"}),
        ("show_mpp_marker", ("mpp_marker", "mpp_annotation"), {"mpp-marker", "mpp-annotation"}),
        ("show_pmax_area", ("mpp_rectangle",), {"pmax-rectangle"}),
        ("show_ideal_rectangle", ("ideal_rectangle",), {"ideal-rectangle"}),
    ],
)
def test_each_plot_element_can_be_disabled_without_a_stale_artist(
    option_name: str,
    artist_names: tuple[str, ...],
    gids: set[str],
) -> None:
    options = replace(DEFAULT_PLOT_OPTIONS, **{option_name: False})
    _record, _figure, artists = _render(options)

    assert all(getattr(artists, name) is None for name in artist_names)
    child_gids = {artist.get_gid() for artist in artists.axes.get_children()}
    assert child_gids.isdisjoint(gids)


def test_grid_and_metrics_box_can_each_be_disabled() -> None:
    options = replace(DEFAULT_PLOT_OPTIONS, show_grid=False, show_metrics_box=False)
    _record, _figure, artists = _render(options)

    assert not any(line.get_visible() for line in artists.axes.get_xgridlines())
    assert not any(line.get_visible() for line in artists.axes.get_ygridlines())
    assert artists.information_box is not None
    assert artists.information_legend_labels
    assert artists.information_metric_lines == ()
    assert artists.voc_marker is not None


@pytest.mark.parametrize(
    ("show_legend", "show_metrics", "has_box", "legend_count", "metric_count"),
    [
        (True, True, True, 3, 4),
        (True, False, True, 3, 0),
        (False, True, True, 0, 4),
        (False, False, False, 0, 0),
    ],
)
def test_information_box_supports_every_legend_and_metrics_combination(
    show_legend: bool,
    show_metrics: bool,
    has_box: bool,
    legend_count: int,
    metric_count: int,
) -> None:
    options = replace(
        DEFAULT_PLOT_OPTIONS,
        show_legend=show_legend,
        show_metrics_box=show_metrics,
    )
    _record, _figure, artists = _render(options)

    assert (artists.information_box is not None) is has_box
    assert len(artists.information_legend_labels) == legend_count
    assert len(artists.information_metric_lines) == metric_count
    assert artists.axes.get_legend() is None
    assert not any(
        artist.get_gid() == "metrics-annotation" for artist in artists.axes.get_children()
    )


@pytest.mark.parametrize(
    ("option_name", "omitted_label"),
    [
        ("show_metric_voc", "Voc ="),
        ("show_metric_jsc", "Jsc ="),
        ("show_metric_ff", "FF ="),
        ("show_metric_pce", "PCE ="),
    ],
)
def test_metric_rows_are_independently_selectable(
    option_name: str,
    omitted_label: str,
) -> None:
    options = replace(DEFAULT_PLOT_OPTIONS, **{option_name: False})
    _record, _figure, artists = _render(options)

    assert artists.information_box is not None
    assert all(omitted_label not in line for line in artists.information_metric_lines)
    assert len(artists.information_metric_lines) == 3


def test_metric_text_and_geometry_controls_are_independent_and_empty_is_no_box() -> None:
    hide_voc_marker = replace(DEFAULT_PLOT_OPTIONS, show_voc_marker=False)
    _record, _figure, artists = _render(hide_voc_marker)
    assert artists.voc_marker is None
    assert "Voc = 0.7869 V" in artists.information_metric_lines

    hide_voc_text = replace(DEFAULT_PLOT_OPTIONS, show_metric_voc=False)
    _record, _figure, artists = _render(hide_voc_text)
    assert artists.voc_marker is not None
    assert all("Voc =" not in line for line in artists.information_metric_lines)

    no_metric_rows = replace(
        DEFAULT_PLOT_OPTIONS,
        show_metric_voc=False,
        show_metric_jsc=False,
        show_metric_ff=False,
        show_metric_pce=False,
    )
    _record, _figure, artists = _render(no_metric_rows)
    assert artists.information_box is not None
    assert artists.information_metric_lines == ()
    no_information = replace(no_metric_rows, show_legend=False)
    _record, _figure, artists = _render(no_information)
    assert artists.information_box is None
    assert "metrics-annotation" not in {artist.get_gid() for artist in artists.axes.get_children()}


def test_missing_and_nonfinite_metrics_never_create_invalid_geometry() -> None:
    record = _reference_record()
    assert record.curve is not None
    assert record.metrics is not None
    metrics = replace(
        record.metrics,
        voc_v=None,
        ff=float("inf"),
        jmpp_ma_cm2=float("nan"),
    )
    figure = Figure(layout=None)
    artists = render_single_curve(figure, record.curve, metrics)

    assert artists.voc_marker is None
    assert artists.ideal_rectangle is None
    assert artists.mpp_marker is None
    assert artists.mpp_rectangle is None
    assert artists.jsc_marker is not None
    assert "Voc = \N{EM DASH}" in artists.information_metric_lines
    assert "FF = \N{EM DASH}" in artists.information_metric_lines


def test_transparency_and_custom_theme_are_figure_local() -> None:
    custom_theme = replace(
        PUBLICATION_LIGHT_THEME,
        figure_facecolor="#f7f1e3",
        axes_facecolor="#fefefe",
        curve_color="#663399",
    )
    _record, opaque_figure, opaque = _render(theme=custom_theme)
    _record, transparent_figure, transparent = _render(
        replace(DEFAULT_PLOT_OPTIONS, transparent_background=True),
        theme=custom_theme,
    )

    assert opaque_figure.patch.get_alpha() == pytest.approx(1.0)
    assert opaque.axes.patch.get_alpha() == pytest.approx(1.0)
    assert to_hex(opaque.curve_line.get_color()) == "#663399"
    assert transparent_figure.patch.get_alpha() == pytest.approx(0.0)
    assert transparent.axes.patch.get_alpha() == pytest.approx(0.0)
    assert opaque.information_box is not None
    assert opaque.information_box.patch.get_alpha() == pytest.approx(
        PUBLICATION_LIGHT_THEME.legend_alpha
    )
    assert transparent.information_box is not None
    assert transparent.information_box.patch.get_alpha() == pytest.approx(0.0)
    assert to_hex(opaque_figure.patch.get_facecolor(), keep_alpha=False) == "#f7f1e3"


def test_renderer_does_not_draw_change_layout_or_leak_global_style(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = _reference_record()
    assert record.curve is not None
    assert record.metrics is not None
    figure = Figure(layout=None)
    global_colors = {
        name: mpl.rcParams[name]
        for name in (
            "figure.facecolor",
            "axes.facecolor",
            "text.color",
            "grid.color",
            "legend.facecolor",
        )
    }

    def unexpected_draw(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("The stateless renderer must not draw a canvas")

    monkeypatch.setattr(figure.canvas, "draw", unexpected_draw)
    monkeypatch.setattr(figure.canvas, "draw_idle", unexpected_draw)
    first = render_single_curve(figure, record.curve, record.metrics)
    second = render_single_curve(
        figure,
        record.curve,
        record.metrics,
        options=replace(DEFAULT_PLOT_OPTIONS, show_voc_marker=False),
    )

    assert figure.get_layout_engine() is None
    assert len(figure.axes) == 1
    assert first.axes is not second.axes
    assert second.voc_marker is None
    assert mpl.rcParams["figure.facecolor"] == global_colors["figure.facecolor"]
    assert mpl.rcParams["axes.facecolor"] == global_colors["axes.facecolor"]
    assert mpl.rcParams["text.color"] == global_colors["text.color"]
    assert mpl.rcParams["grid.color"] == global_colors["grid.color"]
    assert mpl.rcParams["legend.facecolor"] == global_colors["legend.facecolor"]


def test_rendering_options_do_not_mutate_analysis_results_or_axis_limits() -> None:
    record = _reference_record()
    curve = record.curve
    metrics = record.metrics
    assert curve is not None
    assert metrics is not None
    metric_values = tuple(getattr(metrics, field.name) for field in fields(MetricResults))
    curve_arrays = {
        field.name: getattr(curve, field.name).copy()
        for field in fields(ProcessedCurve)
        if isinstance(getattr(curve, field.name), np.ndarray)
    }
    writeable_flags = {name: getattr(curve, name).flags.writeable for name in curve_arrays}
    record_state = (record.status, record.warnings, record.errors)

    limits: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for options in (
        DEFAULT_PLOT_OPTIONS,
        replace(
            DEFAULT_PLOT_OPTIONS,
            show_voc_marker=False,
            show_jsc_marker=False,
            show_mpp_marker=False,
            show_pmax_area=False,
            show_ideal_rectangle=False,
            show_legend=False,
            show_grid=False,
            show_metrics_box=False,
        ),
    ):
        figure = Figure(layout=None)
        artists = render_single_curve(figure, curve, metrics, options=options)
        limits.append((artists.axes.get_xlim(), artists.axes.get_ylim()))

    assert limits[0][0] == pytest.approx(limits[1][0])
    assert limits[0][1] == pytest.approx(limits[1][1])
    assert record.curve is curve
    assert record.metrics is metrics
    assert tuple(getattr(metrics, field.name) for field in fields(MetricResults)) == metric_values
    assert (record.status, record.warnings, record.errors) == record_state
    for name, before in curve_arrays.items():
        np.testing.assert_array_equal(getattr(curve, name), before)
        assert getattr(curve, name).flags.writeable is writeable_flags[name]


def _render(
    options: PlotOptions = DEFAULT_PLOT_OPTIONS,
    *,
    theme: PlotTheme = PUBLICATION_LIGHT_THEME,
) -> tuple[AnalysisRecord, Figure, object]:
    record = _reference_record()
    assert record.curve is not None
    assert record.metrics is not None
    figure = Figure(figsize=(7.0, 7.0), dpi=120, layout=None)
    artists = render_single_curve(
        figure,
        record.curve,
        record.metrics,
        options=options,
        theme=theme,
    )
    return record, figure, artists


def _reference_record() -> AnalysisRecord:
    return analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)
