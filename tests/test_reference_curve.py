from __future__ import annotations

from pathlib import Path

import pytest

from jv_curve_analyzer.core.csv_parser import parse_csv
from jv_curve_analyzer.core.formatting import (
    format_ff,
    format_jmpp,
    format_jsc,
    format_pce,
    format_pmax,
    format_vmpp,
    format_voc,
)
from jv_curve_analyzer.core.metrics import calculate_metrics
from jv_curve_analyzer.core.processing import process_curve
from jv_curve_analyzer.core.qc import JVQualityStatus, evaluate_jv_quality

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_reference_curve_matches_lab_tracker() -> None:
    raw = parse_csv(FIXTURE)
    curve = process_curve(raw, pixel_area_cm2=0.049)
    metrics = calculate_metrics(curve)

    assert curve.point_count == 91
    assert metrics.voc_v == pytest.approx(0.786888898397, abs=1e-12)
    assert metrics.jsc_ma_cm2 == pytest.approx(32.97681915581352, abs=1e-12)
    assert metrics.vmpp_v == pytest.approx(0.65647, abs=1e-12)
    assert metrics.jmpp_ma_cm2 == pytest.approx(30.793877551020408, abs=1e-12)
    assert metrics.pmax_mw_cm2 == pytest.approx(20.215256795918368, abs=1e-12)
    assert metrics.ff == pytest.approx(0.7790352007778868, abs=1e-12)
    assert metrics.pce_percent == pytest.approx(20.215256795918368, abs=1e-12)

    assert format_voc(metrics.voc_v) == "0.7869 V"
    assert format_jsc(metrics.jsc_ma_cm2) == "32.98 mA cm⁻²"
    assert format_vmpp(metrics.vmpp_v) == "0.6565 V"
    assert format_jmpp(metrics.jmpp_ma_cm2) == "30.79 mA cm⁻²"
    assert format_pmax(metrics.pmax_mw_cm2) == "20.22 mW cm⁻²"
    assert format_ff(metrics.ff) == "0.7790"
    assert format_pce(metrics.pce_percent) == "20.22%"

    report = evaluate_jv_quality(curve, metrics, pixel_area_cm2=0.049)
    assert report.status is JVQualityStatus.VALID_WITH_WARNINGS
    assert report.score == 100
    assert report.metrics.scan_order == "DECREASING"
    assert report.issue_codes == ("QC_SUSTAINED_STEEP_SLOPE",)
