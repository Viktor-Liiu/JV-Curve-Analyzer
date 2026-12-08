"""Phase 3 contracts for typed plot limits and stateless rendering."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from matplotlib.figure import Figure

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord
from jv_curve_analyzer.core.overlay import OverlayMode
from jv_curve_analyzer.plotting.plot_limits import PlotLimits
from jv_curve_analyzer.plotting.plot_renderer import (
    EffectivePlotLimits,
    render_overlay,
    render_single_curve,
)

REFERENCE_CURVE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"
MANUAL_BOUNDS = (-0.25, 1.25, -45.0, 40.0)


def test_plot_limits_factories_expose_unambiguous_auto_and_manual_states() -> None:
    automatic = PlotLimits.auto_limits()
    manual = PlotLimits.manual(*MANUAL_BOUNDS)

    assert automatic.auto is True
    assert (
        automatic.x_min,
        automatic.x_max,
        automatic.y_min,
        automatic.y_max,
    ) == (None, None, None, None)
    assert manual.auto is False
    assert (manual.x_min, manual.x_max, manual.y_min, manual.y_max) == MANUAL_BOUNDS


@pytest.mark.parametrize(
    "bounds",
    [
        pytest.param((0.5, 0.5, -1.0, 1.0), id="equal-x"),
        pytest.param((1.0, -1.0, -1.0, 1.0), id="reversed-x"),
        pytest.param((-1.0, 1.0, 2.0, 2.0), id="equal-y"),
        pytest.param((-1.0, 1.0, 3.0, -3.0), id="reversed-y"),
        pytest.param((float("nan"), 1.0, -1.0, 1.0), id="nan"),
        pytest.param((-1.0, float("inf"), -1.0, 1.0), id="positive-infinity"),
        pytest.param((-1.0, 1.0, float("-inf"), 1.0), id="negative-infinity"),
    ],
)
def test_manual_plot_limits_reject_nonfinite_or_unordered_bounds(
    bounds: tuple[float, float, float, float],
) -> None:
    with pytest.raises(ValueError):
        PlotLimits.manual(*bounds)


def test_single_renderer_reports_automatic_limits_and_honors_exact_manual_limits() -> None:
    record = _reference_record()
    assert record.curve is not None
    assert record.metrics is not None

    automatic = render_single_curve(Figure(layout=None), record.curve, record.metrics)
    requested = EffectivePlotLimits(*MANUAL_BOUNDS)
    manual = render_single_curve(
        Figure(layout=None),
        record.curve,
        record.metrics,
        limits=requested,
    )

    assert automatic.effective_limits == EffectivePlotLimits(
        *automatic.axes.get_xlim(),
        *automatic.axes.get_ylim(),
    )
    assert automatic.effective_limits != requested
    assert manual.effective_limits == requested
    assert manual.axes.get_xlim() == pytest.approx(MANUAL_BOUNDS[:2])
    assert manual.axes.get_ylim() == pytest.approx(MANUAL_BOUNDS[2:])


def test_overlay_renderer_reports_automatic_limits_and_honors_exact_manual_limits() -> None:
    reference = _reference_record()
    records = (
        _clone(reference, 1),
        _clone(reference, 2),
    )

    automatic = render_overlay(
        Figure(layout=None),
        records,
        mode=OverlayMode.NORMAL,
    )
    requested = EffectivePlotLimits(*MANUAL_BOUNDS)
    manual = render_overlay(
        Figure(layout=None),
        records,
        mode=OverlayMode.NORMAL,
        limits=requested,
    )

    assert automatic.effective_limits == EffectivePlotLimits(
        *automatic.axes.get_xlim(),
        *automatic.axes.get_ylim(),
    )
    assert automatic.effective_limits != requested
    assert manual.effective_limits == requested
    assert manual.axes.get_xlim() == pytest.approx(MANUAL_BOUNDS[:2])
    assert manual.axes.get_ylim() == pytest.approx(MANUAL_BOUNDS[2:])


def _reference_record() -> AnalysisRecord:
    return analyze_file(REFERENCE_CURVE, pixel_area_cm2=0.049)


def _clone(reference: AnalysisRecord, index: int) -> AnalysisRecord:
    relative_path = Path(f"Pixel {index}.csv")
    return replace(
        reference,
        absolute_path=Path("C:/data") / relative_path,
        relative_path=relative_path,
        display_name=relative_path.name,
    )
