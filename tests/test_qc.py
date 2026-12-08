from __future__ import annotations

import numpy as np
import pytest

from jv_curve_analyzer.core.metrics import calculate_metrics
from jv_curve_analyzer.core.models import MetricResults, ProcessedCurve, readonly_float64
from jv_curve_analyzer.core.qc import (
    QC_ALGORITHM_VERSION,
    QC_VERSION,
    JVQualityReport,
    JVQualityStatus,
    evaluate_jv_quality,
)
from jv_curve_analyzer.core.qc_policy import GENERIC_JV_POLICY_KEY, TANDEM_POLICY_KEY

PIXEL_AREA_CM2 = 0.049


def test_clean_decreasing_acquisition_is_valid_and_preserved() -> None:
    acquisition_voltage = [0.85, 0.75, 0.65, 0.55, 0.4, 0.2, 0.0]
    acquisition_current = [-2.0, 0.0, 8.0, 15.0, 18.0, 19.5, 20.0]
    curve = _curve(acquisition_voltage, acquisition_current)
    metrics = calculate_metrics(curve)

    report = evaluate_jv_quality(curve, metrics, pixel_area_cm2=PIXEL_AREA_CM2)

    assert report.status is JVQualityStatus.VALID
    assert report.score == 100
    assert report.version == QC_VERSION == "2"
    assert report.algorithm_version == QC_ALGORITHM_VERSION == "jv_qc_discontinuity_v2"
    assert report.policy_key == GENERIC_JV_POLICY_KEY
    assert report.metrics.scan_order == "DECREASING"
    assert report.metrics.voltage_order_reversals == 0
    assert report.metrics.sign_confidence == "High"
    assert list(curve.acquisition_voltage_v) == acquisition_voltage
    assert list(curve.voltage_v) == sorted(acquisition_voltage)


def test_quality_evaluation_and_payload_are_deterministic() -> None:
    curve = _curve(
        [0.0, 0.2, 0.4, 0.55, 0.65, 0.75, 0.85],
        [20.0, 19.5, 18.0, 15.0, 8.0, 0.0, -2.0],
    )
    metrics = calculate_metrics(curve)

    first = evaluate_jv_quality(curve, metrics, pixel_area_cm2=PIXEL_AREA_CM2)
    second = evaluate_jv_quality(curve, metrics, pixel_area_cm2=PIXEL_AREA_CM2)

    assert first == second
    assert JVQualityReport.from_payload(first.to_payload()) == first
    assert first.metrics.scan_order == "INCREASING"


def test_nonmonotonic_acquisition_is_distinct_from_a_voltage_reset() -> None:
    curve = _curve(
        [0.0, 0.2, 0.4, 0.65, 0.55, 0.75, 0.85],
        [20.0, 19.5, 18.0, 8.0, 15.0, 0.0, -2.0],
    )

    report = evaluate_jv_quality(
        curve,
        calculate_metrics(curve),
        pixel_area_cm2=PIXEL_AREA_CM2,
    )

    assert report.metrics.scan_order == "NONMONOTONIC"
    assert report.metrics.voltage_order_reversals == 2
    assert "QC_NONMONOTONIC_VOLTAGE" in report.issue_codes
    assert "QC_VOLTAGE_RESET" not in report.issue_codes


def test_large_acquisition_reset_is_invalid_multiple_scan_segments() -> None:
    points = _tandem_reverse_points()
    reset_points = [*points[:100], *points[20:]]
    curve = _curve_from_points(reset_points)

    report = evaluate_jv_quality(
        curve,
        calculate_metrics(curve),
        pixel_area_cm2=PIXEL_AREA_CM2,
        policy=TANDEM_POLICY_KEY,
    )

    assert report.status is JVQualityStatus.INVALID
    assert report.metrics.scan_order == "VOLTAGE_RESET"
    assert {"QC_VOLTAGE_RESET", "QC_MULTIPLE_SCAN_SEGMENTS"} <= set(report.issue_codes)


def test_malformed_rows_and_nonpositive_area_produce_stable_invalid_issues() -> None:
    curve = _curve(
        [0.1, 0.2, 0.2, 0.3],
        [20.0, 20.0, 20.0, 19.0],
        total_rows=6,
        invalid_rows=2,
    )
    missing = _missing_metrics()

    report = evaluate_jv_quality(curve, missing, pixel_area_cm2=0.0)

    assert report.status is JVQualityStatus.INVALID
    assert report.metrics.total_rows == 6
    assert report.metrics.numeric_points == 4
    assert report.metrics.nonfinite_rows == 2
    assert report.metrics.duplicate_voltages == 1
    assert report.metrics.repeated_rows == 1
    assert {
        "QC_AREA_NONPOSITIVE",
        "QC_TOO_FEW_POINTS",
        "QC_NONFINITE_ROWS",
        "QC_DUPLICATE_VOLTAGES",
        "QC_REPEATED_IDENTICAL_ROWS",
        "QC_VOLTAGE_RANGE_MISSING_ZERO",
        "QC_NO_JSC_INTERPOLATION",
        "QC_NO_VOC_CROSSING",
        "QC_MPP_MISSING",
        "QC_FF_MISSING",
        "QC_PCE_MISSING",
    } <= set(report.issue_codes)
    assert report.has_invalid_or_critical_issue()
    assert report.score == 0


def test_missing_metric_results_invalidate_otherwise_complete_curve() -> None:
    curve = _curve(
        [0.0, 0.2, 0.4, 0.55, 0.65, 0.75, 0.85],
        [20.0, 19.5, 18.0, 15.0, 8.0, 0.0, -2.0],
    )

    report = evaluate_jv_quality(curve, _missing_metrics(), pixel_area_cm2=PIXEL_AREA_CM2)

    assert report.status is JVQualityStatus.INVALID
    assert {
        "QC_NO_JSC_INTERPOLATION",
        "QC_NO_VOC_CROSSING",
        "QC_MPP_MISSING",
        "QC_FF_MISSING",
        "QC_PCE_MISSING",
    } <= set(report.issue_codes)
    assert report.metrics.generating_points == 5
    assert report.metrics.sign_confidence == "Moderate"


def test_nonfinite_metric_results_are_never_treated_as_available() -> None:
    curve = _curve(
        [0.0, 0.2, 0.4, 0.55, 0.65, 0.75, 0.85],
        [20.0, 19.5, 18.0, 15.0, 8.0, 0.0, -2.0],
    )
    nonfinite = MetricResults(
        voc_v=float("nan"),
        jsc_ma_cm2=float("inf"),
        ff=float("nan"),
        pce_percent=float("inf"),
        vmpp_v=float("nan"),
        jmpp_ma_cm2=8.0,
        pmax_mw_cm2=float("inf"),
    )

    report = evaluate_jv_quality(curve, nonfinite, pixel_area_cm2=PIXEL_AREA_CM2)

    assert report.status is JVQualityStatus.INVALID
    assert {
        "QC_NO_JSC_INTERPOLATION",
        "QC_NO_VOC_CROSSING",
        "QC_MPP_MISSING",
        "QC_FF_OUT_OF_RANGE",
        "QC_PCE_MISSING",
    } <= set(report.issue_codes)
    assert report.metrics.sign_confidence == "Moderate"


def test_tandem_endpoint_transient_is_nonblocking() -> None:
    points = _with_offsets(_tandem_reverse_points(), {0: -1.5})
    curve = _curve_from_points(points)

    report = evaluate_jv_quality(
        curve,
        calculate_metrics(curve),
        pixel_area_cm2=PIXEL_AREA_CM2,
        policy=TANDEM_POLICY_KEY,
    )

    assert report.status is JVQualityStatus.VALID_WITH_WARNINGS
    assert report.metrics.endpoint_transient_count == 1
    assert "QC_ENDPOINT_TRANSIENT" in report.issue_codes
    assert "QC_ISOLATED_CURRENT_SPIKE" not in report.issue_codes


@pytest.mark.parametrize("offset", [8.0, 20.0])
def test_tandem_isolated_interior_spike_requires_review(offset: float) -> None:
    points = _with_offsets(_tandem_reverse_points(), {160: offset})
    curve = _curve_from_points(points)

    report = evaluate_jv_quality(
        curve,
        calculate_metrics(curve),
        pixel_area_cm2=PIXEL_AREA_CM2,
        policy=TANDEM_POLICY_KEY,
    )

    assert report.status is JVQualityStatus.NEEDS_REVIEW
    assert report.metrics.isolated_spike_count == 1
    assert "QC_ISOLATED_CURRENT_SPIKE" in report.issue_codes


def test_multiple_severe_tandem_discontinuities_are_invalid() -> None:
    points = _with_offsets(
        _tandem_reverse_points(),
        {120: 10.0, 155: 12.0, 190: 14.0},
    )
    curve = _curve_from_points(points)

    report = evaluate_jv_quality(
        curve,
        calculate_metrics(curve),
        pixel_area_cm2=PIXEL_AREA_CM2,
        policy=TANDEM_POLICY_KEY,
    )

    assert report.status is JVQualityStatus.INVALID
    assert report.metrics.isolated_spike_count == 3
    assert "QC_MULTIPLE_CURRENT_DISCONTINUITIES" in report.issue_codes


def test_mpp_at_last_generating_point_requires_review() -> None:
    curve = _curve(
        [0.0, 0.2, 0.4, 0.55, 0.65, 0.75, 0.85],
        [20.0, 19.5, 18.0, 15.0, 14.0, 0.0, -2.0],
    )
    metrics = calculate_metrics(curve)

    report = evaluate_jv_quality(curve, metrics, pixel_area_cm2=PIXEL_AREA_CM2)

    assert metrics.vmpp_v == pytest.approx(0.65)
    assert report.status is JVQualityStatus.NEEDS_REVIEW
    assert "QC_MPP_AT_SCAN_BOUNDARY" in report.issue_codes


def test_quality_evaluation_does_not_mutate_any_curve_array() -> None:
    curve = _curve_from_points(_tandem_reverse_points())
    arrays = (
        curve.raw_voltage_v,
        curve.raw_current_a,
        curve.acquisition_voltage_v,
        curve.acquisition_current_density_ma_cm2,
        curve.voltage_v,
        curve.current_density_ma_cm2,
    )
    before = tuple(array.copy() for array in arrays)

    evaluate_jv_quality(
        curve,
        calculate_metrics(curve),
        pixel_area_cm2=PIXEL_AREA_CM2,
        policy=TANDEM_POLICY_KEY,
    )

    assert all(not array.flags.writeable for array in arrays)
    assert all(
        np.array_equal(array, expected) for array, expected in zip(arrays, before, strict=True)
    )


def _curve(
    acquisition_voltage: list[float],
    acquisition_current_density: list[float],
    *,
    total_rows: int | None = None,
    invalid_rows: int = 0,
) -> ProcessedCurve:
    voltage = np.asarray(acquisition_voltage, dtype=np.float64)
    current = np.asarray(acquisition_current_density, dtype=np.float64)
    order = np.argsort(voltage, kind="stable")
    return ProcessedCurve(
        raw_voltage_v=readonly_float64(-voltage),
        raw_current_a=readonly_float64(current * PIXEL_AREA_CM2 / 1000.0),
        acquisition_voltage_v=readonly_float64(voltage),
        acquisition_current_density_ma_cm2=readonly_float64(current),
        voltage_v=readonly_float64(voltage[order]),
        current_density_ma_cm2=readonly_float64(current[order]),
        total_rows=total_rows if total_rows is not None else len(voltage),
        invalid_rows=invalid_rows,
    )


def _missing_metrics() -> MetricResults:
    return MetricResults(
        voc_v=None,
        jsc_ma_cm2=None,
        ff=None,
        pce_percent=None,
        vmpp_v=None,
        jmpp_ma_cm2=None,
        pmax_mw_cm2=None,
    )


def _curve_from_points(points: list[tuple[float, float]]) -> ProcessedCurve:
    return _curve(
        [voltage for voltage, _current in points],
        [current for _voltage, current in points],
    )


def _tandem_reverse_points() -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for index in range(216):
        voltage = round(2.10 - index * 0.01, 5)
        if voltage <= 1.60:
            current = 14.2 - 0.15 * voltage
        elif voltage <= 2.0:
            current = (14.2 - 0.15 * 1.6) * ((2.0 - voltage) / 0.4) ** 0.28
        else:
            current = -5.0 * (voltage - 2.0)
        points.append((voltage, current))
    return points


def _with_offsets(
    points: list[tuple[float, float]],
    offsets: dict[int, float],
) -> list[tuple[float, float]]:
    changed = list(points)
    for index, offset in offsets.items():
        voltage, current = changed[index]
        changed[index] = (voltage, current + offset)
    return changed
