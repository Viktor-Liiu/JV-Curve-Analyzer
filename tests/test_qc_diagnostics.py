from __future__ import annotations

from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus, ParseWarning
from jv_curve_analyzer.core.qc import (
    JVQualityIssue,
    JVQualityMetrics,
    JVQualityReport,
    JVQualityStatus,
)
from jv_curve_analyzer.core.qc_policy import JVQCBlockingLevel, JVQualitySeverity
from jv_curve_analyzer.services.qc_diagnostics import (
    WarningReasonAggregation,
    WarningReasonCount,
    WarningReasonSource,
    aggregate_warning_reasons,
)

REFERENCE_FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


def test_reference_fixture_aggregation_matches_lab_tracker_qc_expectation() -> None:
    record = analyze_file(
        REFERENCE_FIXTURE,
        pixel_area_cm2=0.049,
        root_folder=REFERENCE_FIXTURE.parent,
    )
    report = record.qc_report
    assert report is not None
    scientific_state = (
        record.status,
        report.status,
        report.score,
        report.issue_codes,
        report.metrics.scan_order,
        record.semantic_scan_direction,
    )

    aggregation = aggregate_warning_reasons((record,))

    assert aggregation == WarningReasonAggregation(
        total_records=1,
        warning_records=1,
        records_with_reasons=1,
        reasons=(
            WarningReasonCount(
                source=WarningReasonSource.QC_ISSUE,
                code="QC_SUSTAINED_STEEP_SLOPE",
                message=(
                    "A sustained steep region is locally continuous rather than "
                    "an isolated spike"
                ),
                record_count=1,
            ),
        ),
    )
    assert aggregation.analysis_warnings == ()
    assert (
        (
            record.status,
            report.status,
            report.score,
            report.issue_codes,
            report.metrics.scan_order,
            record.semantic_scan_direction,
        )
        == scientific_state
        == (
            AnalysisStatus.WARNING,
            JVQualityStatus.VALID_WITH_WARNINGS,
            100,
            ("QC_SUSTAINED_STEEP_SLOPE",),
            "DECREASING",
            "reverse",
        )
    )


def test_reasons_are_deduplicated_per_record_and_sorted_deterministically() -> None:
    alpha = _issue(" QC_ALPHA ", " Alpha issue ")
    beta = _issue("QC_BETA", "Beta issue")
    first = _record(
        "first.csv",
        issues=(alpha, alpha, beta),
        parse_warnings=(
            ParseWarning(" rows ", " Ignored rows ", 3),
            ParseWarning("rows", "Ignored rows", 7),
            ParseWarning("other", "Other parse", -3),
        ),
        warnings=(
            " Alpha issue ",
            "Ignored rows",
            " residual ",
            "residual",
            "Residual different case",
            "   ",
        ),
    )
    second = _record(
        "second.csv",
        issues=(_issue("QC_ALPHA", "Alpha issue"),),
        parse_warnings=(ParseWarning("rows", "Ignored rows", 2),),
        warnings=("residual", "residual", "unexplained"),
    )

    aggregation = aggregate_warning_reasons(record for record in (second, first))

    assert aggregation.total_records == 2
    assert aggregation.warning_records == 2
    assert aggregation.records_with_reasons == 2
    assert aggregation.reasons == (
        WarningReasonCount(
            WarningReasonSource.QC_ISSUE,
            "QC_ALPHA",
            "Alpha issue",
            record_count=2,
        ),
        WarningReasonCount(
            WarningReasonSource.QC_ISSUE,
            "QC_BETA",
            "Beta issue",
            record_count=1,
        ),
        WarningReasonCount(
            WarningReasonSource.PARSE_WARNING,
            "rows",
            "Ignored rows",
            record_count=2,
            affected_rows=9,
        ),
        WarningReasonCount(
            WarningReasonSource.PARSE_WARNING,
            "other",
            "Other parse",
            record_count=1,
        ),
        WarningReasonCount(
            WarningReasonSource.ANALYSIS_WARNING,
            None,
            "residual",
            record_count=2,
        ),
        WarningReasonCount(
            WarningReasonSource.ANALYSIS_WARNING,
            None,
            "Residual different case",
            record_count=1,
        ),
        WarningReasonCount(
            WarningReasonSource.ANALYSIS_WARNING,
            None,
            "unexplained",
            record_count=1,
        ),
    )
    assert aggregation.qc_issues == aggregation.reasons[:2]
    assert aggregation.parse_warnings == aggregation.reasons[2:4]
    assert aggregation.analysis_warnings == aggregation.reasons[4:]
    assert [reason.count for reason in aggregation.reasons] == [2, 1, 2, 1, 2, 1, 1]


def test_same_structured_code_with_distinct_messages_remains_separate() -> None:
    record = _record(
        "range.csv",
        issues=(
            _issue("QC_RANGE", "Value is below range"),
            _issue("QC_RANGE", "Value is above range"),
            _issue("QC_RANGE", "Value is above range"),
        ),
        warnings=(
            "Value is below range",
            "Value is above range",
            "Additional analysis context",
        ),
    )

    aggregation = aggregate_warning_reasons((record,))

    assert [
        (reason.code, reason.message, reason.record_count) for reason in aggregation.reasons
    ] == [
        ("QC_RANGE", "Value is above range", 1),
        ("QC_RANGE", "Value is below range", 1),
        (None, "Additional analysis context", 1),
    ]


def test_empty_and_blank_reasons_do_not_invent_diagnostics() -> None:
    records = (
        _record("valid.csv", status=AnalysisStatus.VALID),
        _record(
            "warning.csv",
            issues=(_issue(" ", " "),),
            parse_warnings=(ParseWarning(" ", " ", 12),),
            warnings=("", "   "),
        ),
    )

    aggregation = aggregate_warning_reasons(records)

    assert aggregation == WarningReasonAggregation(
        total_records=2,
        warning_records=1,
        records_with_reasons=0,
        reasons=(),
    )


def test_aggregation_result_is_immutable() -> None:
    aggregation = aggregate_warning_reasons(
        (_record("warning.csv", warnings=("Unstructured warning",)),)
    )

    assert isinstance(aggregation.reasons, tuple)
    assert isinstance(aggregation.reasons[0], WarningReasonCount)
    with pytest.raises(FrozenInstanceError):
        aggregation.total_records = 2  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        aggregation.reasons[0].record_count = 5  # type: ignore[misc]


def _record(
    name: str,
    *,
    status: AnalysisStatus = AnalysisStatus.WARNING,
    issues: tuple[JVQualityIssue, ...] = (),
    parse_warnings: tuple[ParseWarning, ...] = (),
    warnings: tuple[str, ...] = (),
) -> AnalysisRecord:
    return AnalysisRecord(
        absolute_path=Path("C:/diagnostics") / name,
        relative_path=Path(name),
        display_name=name,
        pixel_area_cm2=0.049,
        status=status,
        parse_warnings=parse_warnings,
        warnings=warnings,
        qc_report=_report(issues) if issues else None,
    )


def _report(issues: tuple[JVQualityIssue, ...]) -> JVQualityReport:
    return JVQualityReport(
        status=JVQualityStatus.VALID_WITH_WARNINGS,
        score=100,
        issues=issues,
        metrics=JVQualityMetrics(
            total_rows=91,
            numeric_points=91,
            nonfinite_rows=0,
            duplicate_voltages=0,
            repeated_rows=0,
            voltage_order_reversals=0,
            generating_points=75,
            voc_crossings=1,
            nearest_voltage_to_zero_v=0.0,
            nearest_current_to_zero_ma_cm2=0.0,
            sign_confidence="High",
        ),
    )


def _issue(code: str, message: str) -> JVQualityIssue:
    return JVQualityIssue(
        code=code,
        severity=JVQualitySeverity.INFO,
        blocking_level=JVQCBlockingLevel.NONE,
        score_penalty=0,
        override_allowed=False,
        message=message,
        description=message,
        recommended_action="Review the source curve.",
    )
