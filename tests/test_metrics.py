from __future__ import annotations

import pytest

from jv_curve_analyzer.core.exceptions import ProcessingError
from jv_curve_analyzer.core.metrics import (
    calculate_metrics,
    interpolate_voc,
    interpolate_y_at_x,
    measured_mpp,
)
from jv_curve_analyzer.core.models import ProcessedCurve, readonly_float64


def _processed_curve() -> ProcessedCurve:
    voltage = readonly_float64([0.0, 0.2, 0.5, 0.8, 0.9])
    current = readonly_float64([20.0, 19.0, 16.0, 0.0, -2.0])
    return ProcessedCurve(
        raw_voltage_v=-voltage,
        raw_current_a=readonly_float64([0.001, 0.00095, 0.0008, 0.0, -0.0001]),
        acquisition_voltage_v=voltage,
        acquisition_current_density_ma_cm2=current,
        voltage_v=voltage,
        current_density_ma_cm2=current,
        total_rows=5,
    )


def test_jsc_interpolation_is_linear_and_does_not_extrapolate() -> None:
    assert interpolate_y_at_x([-0.1, 0.1], [22.0, 18.0], 0.0) == pytest.approx(20.0)
    assert interpolate_y_at_x([0.1, 0.2], [18.0, 16.0], 0.0) is None


def test_voc_uses_smallest_nonnegative_crossing_for_positive_jsc() -> None:
    voc = interpolate_voc(
        [0.0, 0.5, 0.8, 1.0, 1.2],
        [20.0, 10.0, -2.0, 1.0, -1.0],
        20.0,
    )

    assert voc == pytest.approx(0.75)


def test_mpp_uses_measured_generating_point_only() -> None:
    vmpp, jmpp, pmax = measured_mpp([0.0, 0.5, 0.8], [20.0, 16.0, 0.0], 0.8)

    assert vmpp == 0.5
    assert jmpp == 16.0
    assert pmax == 8.0


def test_ff_and_pce_use_full_precision_formulas() -> None:
    metrics = calculate_metrics(_processed_curve())

    assert metrics.voc_v == pytest.approx(0.8)
    assert metrics.jsc_ma_cm2 == pytest.approx(20.0)
    assert metrics.vmpp_v == pytest.approx(0.5)
    assert metrics.jmpp_ma_cm2 == pytest.approx(16.0)
    assert metrics.pmax_mw_cm2 == pytest.approx(8.0)
    assert metrics.ff == pytest.approx(0.5)
    assert metrics.pce_percent == pytest.approx(8.0)


def test_nonfinite_derived_metrics_from_finite_extremes_are_rejected() -> None:
    voltage = readonly_float64([-1.0, -0.5, 0.0, 0.25, 0.5, 1e308])
    current = readonly_float64([1e308, 1e308, 1e308, 1e308, 1e308, -1e308])
    curve = ProcessedCurve(
        raw_voltage_v=readonly_float64(-voltage),
        raw_current_a=readonly_float64(current / 1000.0),
        acquisition_voltage_v=voltage,
        acquisition_current_density_ma_cm2=current,
        voltage_v=voltage,
        current_density_ma_cm2=current,
        total_rows=voltage.size,
    )

    with pytest.raises(ProcessingError) as captured:
        calculate_metrics(curve)

    assert captured.value.code == "nonfinite_metrics"
    assert "voc_v" in captured.value.message
    assert "ff" in captured.value.message
