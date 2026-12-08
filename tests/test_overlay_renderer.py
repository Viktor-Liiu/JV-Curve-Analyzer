"""Focused tests for stateless, cached-record overlay rendering."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import matplotlib as mpl
import numpy as np
import pytest
from matplotlib.colors import to_hex
from matplotlib.figure import Figure

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.core.overlay import OverlayMode
from jv_curve_analyzer.plotting.plot_options import DEFAULT_PLOT_OPTIONS
from jv_curve_analyzer.plotting.plot_renderer import (
    distinct_curve_colors,
    overlay_legend_label,
    render_overlay,
)
from jv_curve_analyzer.plotting.plot_theme import PUBLICATION_LIGHT_THEME

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_normal_overlay_is_deterministic_and_filters_only_cached_invalid_records() -> None:
    reference = _reference_record()
    valid = _clone(reference, 1, relative=Path("A/Pixel.csv"))
    warning = _clone(
        reference,
        2,
        status=AnalysisStatus.WARNING,
        relative=Path("B/Pixel.csv"),
    )
    invalid = _clone(reference, 3, status=AnalysisStatus.INVALID)
    figure = Figure(figsize=(7.0, 7.0), layout=None)

    artists = render_overlay(figure, (valid, invalid, warning), mode=OverlayMode.NORMAL)

    assert artists.plotted_records == (valid, warning)
    assert artists.concise_names == ("A\\Pixel.csv", "B\\Pixel.csv")
    assert artists.colors == distinct_curve_colors(2)
    assert [line.get_color() for line in artists.curve_lines] == list(artists.colors)
    assert [line.get_gid() for line in artists.curve_lines] == [
        "overlay-curve-0",
        "overlay-curve-1",
    ]
    assert all(
        line.get_linewidth() == pytest.approx(PUBLICATION_LIGHT_THEME.overlay_linewidth)
        for line in artists.curve_lines
    )
    assert all(line.get_alpha() == pytest.approx(1.0) for line in artists.curve_lines)
    assert [line.get_label() for line in artists.curve_lines] == [
        "A\\Pixel.csv | PCE 20.22%",
        "B\\Pixel.csv | PCE 20.22%",
    ]
    assert artists.legend is not None
    assert [text.get_text() for text in artists.legend.get_texts()] == [
        line.get_label() for line in artists.curve_lines
    ]
    assert figure.subplotpars.right == pytest.approx(0.68)
    assert artists.axes.get_title() == "J-V Curve Overlay"
    assert artists.axes.get_xlabel() == "Voltage / V"
    assert artists.axes.get_ylabel() == "Current density / mA cm$^{-2}$"
    assert any(line.get_visible() for line in artists.axes.get_xgridlines())
    gids = {artist.get_gid() for artist in artists.axes.get_children()}
    assert {"zero-current-axis", "zero-voltage-axis", "overlay-legend"} <= gids


def test_simplified_overlay_uses_thin_lines_and_never_embeds_full_legend() -> None:
    reference = _reference_record()
    records = tuple(_clone(reference, index) for index in range(1, 52))
    figure = Figure(layout=None)

    artists = render_overlay(
        figure,
        records,
        mode=OverlayMode.SIMPLIFIED,
        include_matplotlib_legend=True,
    )

    assert len(artists.curve_lines) == 51
    assert len(set(artists.colors)) == 51
    assert all(
        line.get_linewidth() == pytest.approx(PUBLICATION_LIGHT_THEME.simplified_overlay_linewidth)
        for line in artists.curve_lines
    )
    assert all(line.get_alpha() == pytest.approx(0.72) for line in artists.curve_lines)
    assert all(line.get_marker() == "None" for line in artists.curve_lines)
    assert all(line.get_label() == "_nolegend_" for line in artists.curve_lines)
    assert artists.legend is None
    assert artists.axes.get_legend() is None
    assert not artists.axes.patches
    assert not artists.axes.collections
    assert not artists.axes.texts
    assert artists.axes.get_title() == "J-V Curve Overlay (simplified)"
    assert figure.subplotpars.right == pytest.approx(0.97)


def test_embedded_legend_requires_both_renderer_flag_and_user_option() -> None:
    reference = _reference_record()
    records = (_clone(reference, 1), _clone(reference, 2))

    without_embedded = Figure(layout=None)
    no_embedded_artists = render_overlay(
        without_embedded,
        records,
        mode=OverlayMode.NORMAL,
        include_matplotlib_legend=False,
    )
    assert no_embedded_artists.legend is None
    assert without_embedded.subplotpars.right == pytest.approx(0.97)
    assert all(line.get_label() != "_nolegend_" for line in no_embedded_artists.curve_lines)

    user_hidden = Figure(layout=None)
    hidden_artists = render_overlay(
        user_hidden,
        records,
        mode=OverlayMode.NORMAL,
        options=replace(DEFAULT_PLOT_OPTIONS, show_legend=False),
        include_matplotlib_legend=True,
    )
    assert hidden_artists.legend is None
    assert user_hidden.subplotpars.right == pytest.approx(0.97)

    embedded = Figure(layout=None)
    embedded_artists = render_overlay(
        embedded,
        records,
        mode=OverlayMode.NORMAL,
        include_matplotlib_legend=True,
    )
    assert embedded_artists.legend is not None
    assert embedded.subplotpars.right == pytest.approx(0.68)
    frame = embedded_artists.legend.get_frame()
    assert to_hex(frame.get_facecolor(), keep_alpha=False) == "#ffffff"
    assert frame.get_alpha() == pytest.approx(PUBLICATION_LIGHT_THEME.legend_alpha)
    assert {
        to_hex(text.get_color(), keep_alpha=False) for text in embedded_artists.legend.get_texts()
    } == {PUBLICATION_LIGHT_THEME.legend_text_color}


def test_overlay_options_and_custom_theme_are_local_and_leave_geometry_fixed() -> None:
    reference = _reference_record()
    records = (_clone(reference, 1), _clone(reference, 2))
    theme = replace(
        PUBLICATION_LIGHT_THEME,
        figure_facecolor="#f7f1e3",
        axes_facecolor="#fefefe",
        zero_axis_color="#123456",
        overlay_linewidth=2.4,
        grid_color="#654321",
    )
    opaque = Figure(layout=None)
    opaque_artists = render_overlay(opaque, records, mode=OverlayMode.NORMAL, theme=theme)
    opaque_limits = (opaque_artists.axes.get_xlim(), opaque_artists.axes.get_ylim())

    transparent = Figure(layout=None)
    transparent_artists = render_overlay(
        transparent,
        records,
        mode=OverlayMode.NORMAL,
        options=replace(
            DEFAULT_PLOT_OPTIONS,
            show_grid=False,
            show_legend=False,
            transparent_background=True,
            show_voc_marker=False,
            show_metrics_box=False,
        ),
        theme=theme,
    )
    transparent_limits = (
        transparent_artists.axes.get_xlim(),
        transparent_artists.axes.get_ylim(),
    )

    assert all(line.get_linewidth() == pytest.approx(2.4) for line in opaque_artists.curve_lines)
    zero_axes = {
        line.get_gid(): line for line in opaque_artists.axes.lines if line.get_gid() is not None
    }
    assert to_hex(zero_axes["zero-current-axis"].get_color()) == "#123456"
    assert to_hex(zero_axes["zero-voltage-axis"].get_color()) == "#123456"
    assert opaque.patch.get_alpha() == pytest.approx(1.0)
    assert transparent.patch.get_alpha() == pytest.approx(0.0)
    assert transparent_artists.axes.patch.get_alpha() == pytest.approx(0.0)
    assert transparent_artists.legend is None
    assert not any(line.get_visible() for line in transparent_artists.axes.get_xgridlines())
    assert opaque_limits[0] == pytest.approx(transparent_limits[0])
    assert opaque_limits[1] == pytest.approx(transparent_limits[1])


def test_overlay_renderer_does_not_draw_install_layout_mutate_inputs_or_leak_style(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reference = _reference_record()
    records = (_clone(reference, 1), _clone(reference, 2))
    curves = tuple(record.curve for record in records)
    assert all(curve is not None for curve in curves)
    voltage_before = [curve.voltage_v.copy() for curve in curves if curve is not None]
    current_before = [curve.current_density_ma_cm2.copy() for curve in curves if curve is not None]
    metrics_before = tuple(record.metrics for record in records)
    statuses_before = tuple(record.status for record in records)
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
    figure = Figure(layout=None)

    def unexpected_draw(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("The stateless overlay renderer must not draw a canvas")

    monkeypatch.setattr(figure.canvas, "draw", unexpected_draw)
    monkeypatch.setattr(figure.canvas, "draw_idle", unexpected_draw)
    first = render_overlay(figure, records, mode=OverlayMode.NORMAL)
    second = render_overlay(
        figure,
        records,
        mode=OverlayMode.NORMAL,
        options=replace(DEFAULT_PLOT_OPTIONS, show_grid=False, show_legend=False),
    )

    assert figure.get_layout_engine() is None
    assert len(figure.axes) == 1
    assert first.axes is not second.axes
    assert first.legend is not None
    assert second.legend is None
    assert tuple(record.metrics for record in records) == metrics_before
    assert tuple(record.status for record in records) == statuses_before
    for index, curve in enumerate(curves):
        assert curve is not None
        np.testing.assert_array_equal(curve.voltage_v, voltage_before[index])
        np.testing.assert_array_equal(
            curve.current_density_ma_cm2,
            current_before[index],
        )
        assert not curve.voltage_v.flags.writeable
        assert not curve.current_density_ma_cm2.flags.writeable
    assert {name: mpl.rcParams[name] for name in global_colors} == global_colors


def test_overlay_helpers_and_invalid_input_are_deterministic() -> None:
    expected = ("#328ed1", "#d4f018", "#d23af0", "#15d17b", "#f0683a", "#1820f0")
    assert distinct_curve_colors(6) == expected
    assert distinct_curve_colors(6) == distinct_curve_colors(6)
    assert distinct_curve_colors(0) == ()
    with pytest.raises(ValueError, match="cannot be negative"):
        distinct_curve_colors(-1)

    reference = _reference_record()
    missing_pce = replace(
        reference,
        metrics=replace(reference.metrics, pce_percent=None) if reference.metrics else None,
    )
    assert overlay_legend_label(missing_pce).endswith("PCE \N{EM DASH}")
    invalid = _clone(reference, 1, status=AnalysisStatus.INVALID)
    with pytest.raises(ValueError, match="at least one plottable"):
        render_overlay(Figure(layout=None), (invalid,), mode=OverlayMode.NORMAL)
    with pytest.raises(ValueError, match="normal and simplified"):
        render_overlay(
            Figure(layout=None),
            (reference,),
            mode=OverlayMode.CONFIRMATION_REQUIRED,
        )


def _reference_record() -> AnalysisRecord:
    return analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)


def _clone(
    reference: AnalysisRecord,
    index: int,
    *,
    status: AnalysisStatus | None = None,
    relative: Path | None = None,
) -> AnalysisRecord:
    relative_path = relative or Path(f"Pixel {index}.csv")
    return replace(
        reference,
        absolute_path=Path("C:/data") / relative_path,
        relative_path=relative_path,
        display_name=relative_path.name,
        status=status or reference.status,
    )
