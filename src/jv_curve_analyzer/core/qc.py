"""Deterministic, read-only quality control for processed J-V curves."""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import datetime
from enum import StrEnum
from typing import TypeGuard

from jv_curve_analyzer.core.models import MetricResults, ProcessedCurve
from jv_curve_analyzer.core.qc_policy import (
    GENERIC_JV_POLICY,
    QC_POLICY_REGISTRY,
    JVQCBlockingLevel,
    JVQCPolicy,
    JVQualitySeverity,
    issue_definition,
)

QC_VERSION = "2"
QC_ALGORITHM_VERSION = "jv_qc_discontinuity_v2"


class JVQualityStatus(StrEnum):
    VALID = "VALID"
    VALID_WITH_WARNINGS = "VALID_WITH_WARNINGS"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    INVALID = "INVALID"


@dataclass(frozen=True)
class JVQualityIssue:
    code: str
    severity: JVQualitySeverity
    blocking_level: JVQCBlockingLevel
    score_penalty: int
    override_allowed: bool
    message: str
    description: str
    recommended_action: str
    value: float | int | str | None = None


@dataclass(frozen=True)
class JVQualityMetrics:
    total_rows: int
    numeric_points: int
    nonfinite_rows: int
    duplicate_voltages: int
    repeated_rows: int
    voltage_order_reversals: int
    generating_points: int
    voc_crossings: int
    nearest_voltage_to_zero_v: float | None
    nearest_current_to_zero_ma_cm2: float | None
    sign_confidence: str
    scan_order: str = "UNKNOWN"
    median_voltage_step_v: float | None = None
    isolated_spike_count: int = 0
    endpoint_transient_count: int = 0


@dataclass(frozen=True)
class JVQualityReport:
    status: JVQualityStatus
    score: int
    issues: tuple[JVQualityIssue, ...]
    metrics: JVQualityMetrics
    policy_key: str = GENERIC_JV_POLICY.key
    policy_name: str = GENERIC_JV_POLICY.name
    policy_version: str = GENERIC_JV_POLICY.version
    algorithm_version: str = QC_ALGORITHM_VERSION
    version: str = QC_VERSION

    @property
    def importable_without_override(self) -> bool:
        return self.status in {JVQualityStatus.VALID, JVQualityStatus.VALID_WITH_WARNINGS}

    @property
    def issue_codes(self) -> tuple[str, ...]:
        return tuple(issue.code for issue in self.issues)

    def unresolved_review_issue_codes(
        self,
        overridden_issue_codes: frozenset[str] | set[str] | tuple[str, ...] = (),
    ) -> tuple[str, ...]:
        overridden = frozenset(overridden_issue_codes)
        return tuple(
            issue.code
            for issue in self.issues
            if issue.blocking_level is JVQCBlockingLevel.REVIEW_REQUIRED
            and issue.code not in overridden
        )

    def has_invalid_or_critical_issue(self) -> bool:
        return any(
            issue.blocking_level in {JVQCBlockingLevel.INVALID, JVQCBlockingLevel.CRITICAL}
            for issue in self.issues
        )

    def to_payload(
        self,
        *,
        checked_at: datetime | None = None,
        override: Mapping[str, object] | None = None,
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "version": self.version,
            "algorithm_version": self.algorithm_version,
            "policy": {
                "key": self.policy_key,
                "name": self.policy_name,
                "version": self.policy_version,
            },
            "status": self.status.value,
            "score": self.score,
            "issues": [
                {
                    **asdict(issue),
                    "severity": issue.severity.value,
                    "blocking_level": issue.blocking_level.value,
                }
                for issue in self.issues
            ],
            "metrics": asdict(self.metrics),
        }
        if checked_at is not None:
            payload["checked_at"] = checked_at.isoformat()
        if override is not None:
            payload["override"] = dict(override)
        return payload

    @classmethod
    def from_payload(cls, payload: Mapping[str, object]) -> JVQualityReport:
        """Read current and legacy version-1 payloads without rewriting either."""
        issue_rows = payload.get("issues")
        issues: list[JVQualityIssue] = []
        if isinstance(issue_rows, list):
            for row in issue_rows:
                if not isinstance(row, Mapping):
                    continue
                code = str(row.get("code") or "QC_UNKNOWN_LEGACY_ISSUE")
                definition = issue_definition(code)
                severity = _enum_or_default(
                    JVQualitySeverity,
                    row.get("severity"),
                    definition.default_severity,
                )
                blocking = _enum_or_default(
                    JVQCBlockingLevel,
                    row.get("blocking_level"),
                    definition.blocking_level,
                )
                issues.append(
                    JVQualityIssue(
                        code=code,
                        severity=severity,
                        blocking_level=blocking,
                        score_penalty=_int_or_default(
                            row.get("score_penalty"), definition.score_penalty
                        ),
                        override_allowed=bool(
                            row.get("override_allowed", definition.override_allowed)
                        ),
                        message=str(row.get("message") or definition.description),
                        description=str(row.get("description") or definition.description),
                        recommended_action=str(
                            row.get("recommended_action") or definition.recommended_action
                        ),
                        value=_payload_issue_value(row.get("value")),
                    )
                )

        metrics_row = payload.get("metrics")
        metrics_data = metrics_row if isinstance(metrics_row, Mapping) else {}
        quality_metrics = JVQualityMetrics(
            total_rows=_int_or_default(metrics_data.get("total_rows"), 0),
            numeric_points=_int_or_default(metrics_data.get("numeric_points"), 0),
            nonfinite_rows=_int_or_default(metrics_data.get("nonfinite_rows"), 0),
            duplicate_voltages=_int_or_default(metrics_data.get("duplicate_voltages"), 0),
            repeated_rows=_int_or_default(metrics_data.get("repeated_rows"), 0),
            voltage_order_reversals=_int_or_default(metrics_data.get("voltage_order_reversals"), 0),
            generating_points=_int_or_default(metrics_data.get("generating_points"), 0),
            voc_crossings=_int_or_default(metrics_data.get("voc_crossings"), 0),
            nearest_voltage_to_zero_v=_optional_float(
                metrics_data.get("nearest_voltage_to_zero_v")
            ),
            nearest_current_to_zero_ma_cm2=_optional_float(
                metrics_data.get("nearest_current_to_zero_ma_cm2")
            ),
            sign_confidence=str(metrics_data.get("sign_confidence") or "Unknown"),
            scan_order=str(metrics_data.get("scan_order") or "UNKNOWN"),
            median_voltage_step_v=_optional_float(metrics_data.get("median_voltage_step_v")),
            isolated_spike_count=_int_or_default(metrics_data.get("isolated_spike_count"), 0),
            endpoint_transient_count=_int_or_default(
                metrics_data.get("endpoint_transient_count"), 0
            ),
        )
        policy_row = payload.get("policy")
        policy_data = policy_row if isinstance(policy_row, Mapping) else {}
        version = str(payload.get("version") or "1")
        legacy = version == "1"
        fallback_status = _status_for_issues(tuple(issues))
        status = _enum_or_default(
            JVQualityStatus,
            payload.get("status"),
            fallback_status,
        )
        return cls(
            status=status,
            score=_int_or_default(payload.get("score"), _score_for_issues(tuple(issues))),
            issues=tuple(issues),
            metrics=quality_metrics,
            policy_key=str(policy_data.get("key") or ("legacy_jv_v1" if legacy else "unknown")),
            policy_name=str(policy_data.get("name") or ("Legacy J-V QC" if legacy else "Unknown")),
            policy_version=str(policy_data.get("version") or version),
            algorithm_version=str(
                payload.get("algorithm_version")
                or ("legacy_derivative_v1" if legacy else "unknown")
            ),
            version=version,
        )


@dataclass(frozen=True)
class _ScanOrderAnalysis:
    classification: str
    reversals: int
    reset_count: int
    median_step_v: float | None


@dataclass(frozen=True)
class _ResidualPoint:
    index: int
    residual: float
    normalized_residual: float
    relative_span_fraction: float
    severe: bool


@dataclass(frozen=True)
class _DiscontinuityAnalysis:
    spikes: tuple[_ResidualPoint, ...]
    endpoint_transients: tuple[_ResidualPoint, ...]
    sustained_slope_runs: int


def evaluate_jv_quality(
    curve: ProcessedCurve,
    metrics: MetricResults,
    *,
    pixel_area_cm2: float,
    policy: JVQCPolicy | str | None = None,
) -> JVQualityReport:
    """Evaluate one curve without altering its points, order, or calculated metrics."""
    selected_policy = _resolve_policy(policy)
    voltages = [float(value) for value in curve.voltage_v]
    currents = [float(value) for value in curve.current_density_ma_cm2]
    acquisition_voltages = [float(value) for value in curve.acquisition_voltage_v]
    acquisition_currents = [float(value) for value in curve.acquisition_current_density_ma_cm2]
    duplicate_voltages = len(acquisition_voltages) - len(
        {_rounded(value) for value in acquisition_voltages}
    )
    raw_points = zip(curve.raw_voltage_v, curve.raw_current_a, strict=True)
    repeated_rows = curve.point_count - len(
        {(_rounded(float(voltage)), _rounded(float(current))) for voltage, current in raw_points}
    )
    scan_order = _analyze_scan_order(acquisition_voltages, selected_policy)
    discontinuities = _analyze_discontinuities(
        acquisition_voltages,
        acquisition_currents,
        selected_policy,
    )
    generating_points = sum(
        voltage >= 0 and current > 0 for voltage, current in zip(voltages, currents, strict=True)
    )
    crossings = _zero_crossings(currents)
    quality_metrics = JVQualityMetrics(
        total_rows=curve.total_rows,
        numeric_points=curve.point_count,
        nonfinite_rows=curve.invalid_rows,
        duplicate_voltages=duplicate_voltages,
        repeated_rows=repeated_rows,
        voltage_order_reversals=scan_order.reversals,
        generating_points=generating_points,
        voc_crossings=crossings,
        nearest_voltage_to_zero_v=_nearest_abs(voltages),
        nearest_current_to_zero_ma_cm2=_nearest_abs(currents),
        sign_confidence=_sign_confidence(metrics, curve.point_count),
        scan_order=scan_order.classification,
        median_voltage_step_v=scan_order.median_step_v,
        isolated_spike_count=len(discontinuities.spikes),
        endpoint_transient_count=len(discontinuities.endpoint_transients),
    )
    issues: list[JVQualityIssue] = []

    if pixel_area_cm2 <= 0 or not math.isfinite(pixel_area_cm2):
        _add(issues, "QC_AREA_NONPOSITIVE", "Area must be positive")
    if curve.point_count < selected_policy.minimum_points:
        _add(
            issues,
            "QC_TOO_FEW_POINTS",
            "Too few numeric points for a reliable curve",
            curve.point_count,
        )
    if curve.invalid_rows:
        _add(
            issues,
            "QC_NONFINITE_ROWS",
            "Rows with non-finite voltage or current were ignored",
            curve.invalid_rows,
        )
    if duplicate_voltages:
        _add(
            issues,
            "QC_DUPLICATE_VOLTAGES",
            "Duplicate voltage values are present",
            duplicate_voltages,
        )
    if repeated_rows:
        _add(
            issues,
            "QC_REPEATED_IDENTICAL_ROWS",
            "Repeated identical rows are present",
            repeated_rows,
        )
    if scan_order.reset_count:
        _add(
            issues,
            "QC_VOLTAGE_RESET",
            "A large voltage reset occurs in acquisition order",
            scan_order.reset_count,
        )
        _add(
            issues,
            "QC_MULTIPLE_SCAN_SEGMENTS",
            "The acquired points contain multiple voltage scan segments",
            scan_order.reset_count + 1,
        )
    elif scan_order.reversals:
        _add(
            issues,
            "QC_NONMONOTONIC_VOLTAGE",
            "Source voltage order changes direction",
            scan_order.reversals,
        )
    if voltages and not (min(voltages) <= 0 <= max(voltages)):
        _add(
            issues,
            "QC_VOLTAGE_RANGE_MISSING_ZERO",
            "Voltage range does not include zero",
        )
    if voltages and (
        min(voltages) < selected_policy.expected_voltage_min_v
        or max(voltages) > selected_policy.expected_voltage_max_v
    ):
        _add(
            issues,
            "QC_VOLTAGE_RANGE_OUTSIDE_POLICY",
            "Voltage range extends outside the selected policy warning range",
            f"{min(voltages):.6g} to {max(voltages):.6g} V",
        )
    if not _is_finite_metric(metrics.jsc_ma_cm2):
        _add(
            issues,
            "QC_NO_JSC_INTERPOLATION",
            "Jsc could not be interpolated at V=0",
        )
    if not _is_finite_metric(metrics.voc_v):
        _add(
            issues,
            "QC_NO_VOC_CROSSING",
            "No usable current zero crossing was found",
        )
    if crossings > 1:
        _add(
            issues,
            "QC_AMBIGUOUS_VOC_CROSSING",
            "Multiple current zero crossings are present",
            crossings,
        )
    if generating_points < selected_policy.minimum_generating_points:
        _add(
            issues,
            "QC_TOO_FEW_GENERATING_POINTS",
            "Too few points lie in the generating quadrant",
            generating_points,
        )
    if not all(
        _is_finite_metric(value)
        for value in (metrics.vmpp_v, metrics.jmpp_ma_cm2, metrics.pmax_mw_cm2)
    ):
        _add(issues, "QC_MPP_MISSING", "MPP is unavailable")
    elif _mpp_at_boundary(curve, metrics):
        _add(
            issues,
            "QC_MPP_AT_SCAN_BOUNDARY",
            "MPP occurs at a generating-range boundary",
        )
    if metrics.ff is None:
        _add(issues, "QC_FF_MISSING", "FF is unavailable")
    elif not math.isfinite(metrics.ff):
        _add(
            issues,
            "QC_FF_OUT_OF_RANGE",
            "FF is non-finite",
            str(metrics.ff),
            severity=JVQualitySeverity.CRITICAL,
            blocking_level=JVQCBlockingLevel.CRITICAL,
            score_penalty=60,
            override_allowed=False,
        )
    elif metrics.ff < 0 or metrics.ff > 1:
        if metrics.ff > 1.05:
            _add(
                issues,
                "QC_FF_OUT_OF_RANGE",
                "FF is outside 0 to 1",
                metrics.ff,
                severity=JVQualitySeverity.CRITICAL,
                blocking_level=JVQCBlockingLevel.CRITICAL,
                score_penalty=60,
            )
        else:
            _add(issues, "QC_FF_OUT_OF_RANGE", "FF is outside 0 to 1", metrics.ff)
    if not _is_finite_metric(metrics.pce_percent):
        _add(issues, "QC_PCE_MISSING", "PCE is unavailable")
    elif metrics.pce_percent < selected_policy.plausible_pce_min_percent:
        _add(
            issues,
            "QC_PCE_OUT_OF_RANGE",
            "PCE is negative",
            metrics.pce_percent,
            severity=JVQualitySeverity.ERROR,
            blocking_level=JVQCBlockingLevel.INVALID,
            score_penalty=30,
            override_allowed=False,
        )
    elif metrics.pce_percent > selected_policy.plausible_pce_max_percent:
        _add(
            issues,
            "QC_PCE_OUT_OF_RANGE",
            "PCE exceeds the selected policy warning range",
            metrics.pce_percent,
        )
    if _is_finite_metric(metrics.voc_v) and not (
        selected_policy.plausible_voc_min_v <= metrics.voc_v <= selected_policy.plausible_voc_max_v
    ):
        _add(
            issues,
            "QC_VOC_SUSPICIOUS",
            "Voc is outside the selected policy warning range",
            metrics.voc_v,
        )
    if _is_finite_metric(metrics.jsc_ma_cm2) and abs(metrics.jsc_ma_cm2) > 100.0:
        _add(
            issues,
            "QC_JSC_SUSPICIOUS",
            "Absolute Jsc exceeds the broad review threshold",
            metrics.jsc_ma_cm2,
        )
    _add_discontinuity_issues(issues, discontinuities, selected_policy)

    ordered_issues = tuple(sorted(issues, key=lambda issue: (issue.code, issue.message)))
    status = _status_for_issues(ordered_issues)
    score = _score_for_issues(ordered_issues)
    return JVQualityReport(
        status=status,
        score=score,
        issues=ordered_issues,
        metrics=quality_metrics,
        policy_key=selected_policy.key,
        policy_name=selected_policy.name,
        policy_version=selected_policy.version,
    )


def validate_qc_override(status: JVQualityStatus | str, reason: str | None) -> str:
    """Allow an override only for a Needs Review report with a reason."""
    normalized_status = JVQualityStatus(status)
    if normalized_status is not JVQualityStatus.NEEDS_REVIEW:
        raise ValueError("Only Needs Review QC results can be overridden")
    normalized_reason = (reason or "").strip()
    if not normalized_reason:
        raise ValueError("QC override reason is required")
    return normalized_reason


def _resolve_policy(policy: JVQCPolicy | str | None) -> JVQCPolicy:
    if policy is None:
        return GENERIC_JV_POLICY
    if isinstance(policy, JVQCPolicy):
        return policy
    return QC_POLICY_REGISTRY.get(policy)


def _add(
    issues: list[JVQualityIssue],
    code: str,
    message: str,
    value: float | int | str | None = None,
    *,
    severity: JVQualitySeverity | None = None,
    blocking_level: JVQCBlockingLevel | None = None,
    score_penalty: int | None = None,
    override_allowed: bool | None = None,
) -> None:
    definition = issue_definition(code)
    issues.append(
        JVQualityIssue(
            code=code,
            severity=severity or definition.default_severity,
            blocking_level=blocking_level or definition.blocking_level,
            score_penalty=(definition.score_penalty if score_penalty is None else score_penalty),
            override_allowed=(
                definition.override_allowed if override_allowed is None else override_allowed
            ),
            message=message,
            description=definition.description,
            recommended_action=definition.recommended_action,
            value=value,
        )
    )


def _status_for_issues(issues: tuple[JVQualityIssue, ...]) -> JVQualityStatus:
    if any(
        issue.blocking_level in {JVQCBlockingLevel.INVALID, JVQCBlockingLevel.CRITICAL}
        for issue in issues
    ):
        return JVQualityStatus.INVALID
    if any(issue.blocking_level is JVQCBlockingLevel.REVIEW_REQUIRED for issue in issues):
        return JVQualityStatus.NEEDS_REVIEW
    if issues:
        return JVQualityStatus.VALID_WITH_WARNINGS
    return JVQualityStatus.VALID


def _score_for_issues(issues: tuple[JVQualityIssue, ...]) -> int:
    return max(0, 100 - sum(issue.score_penalty for issue in issues))


def _sign_confidence(metrics: MetricResults, point_count: int) -> str:
    """Match the Lab Tracker confidence levels for the fixed explicit signs."""
    if (
        _is_finite_metric(metrics.voc_v)
        and _is_finite_metric(metrics.jsc_ma_cm2)
        and _is_finite_metric(metrics.pmax_mw_cm2)
    ):
        return "High"
    if point_count >= 5:
        return "Moderate"
    return "Low"


def _mpp_at_boundary(curve: ProcessedCurve, metrics: MetricResults) -> bool:
    if not _is_finite_metric(metrics.vmpp_v):
        return False
    generating = [
        (float(voltage), float(current))
        for voltage, current in zip(
            curve.voltage_v,
            curve.current_density_ma_cm2,
            strict=True,
        )
        if voltage >= 0 and current > 0 and (metrics.voc_v is None or voltage <= metrics.voc_v)
    ]
    if len(generating) < 2:
        return True
    return math.isclose(metrics.vmpp_v, generating[0][0]) or math.isclose(
        metrics.vmpp_v, generating[-1][0]
    )


def _analyze_scan_order(values: list[float], policy: JVQCPolicy) -> _ScanOrderAnalysis:
    deltas = [
        second - first
        for first, second in zip(values, values[1:], strict=False)
        if abs(second - first) > policy.repeated_voltage_epsilon_v
    ]
    if not deltas:
        return _ScanOrderAnalysis("REPEATED_OR_UNKNOWN", 0, 0, None)
    signs = [1 if delta > 0 else -1 for delta in deltas]
    reversals = sum(first != second for first, second in zip(signs, signs[1:], strict=False))
    median_step = statistics.median(abs(delta) for delta in deltas)
    if all(sign > 0 for sign in signs):
        return _ScanOrderAnalysis("INCREASING", 0, 0, median_step)
    if all(sign < 0 for sign in signs):
        return _ScanOrderAnalysis("DECREASING", 0, 0, median_step)
    dominant_sign = 1 if sum(signs) >= 0 else -1
    reset_threshold = max(policy.voltage_reset_tolerance_v, median_step * 5.0)
    reset_count = sum(
        1
        for delta in deltas
        if (1 if delta > 0 else -1) != dominant_sign and abs(delta) >= reset_threshold
    )
    classification = "VOLTAGE_RESET" if reset_count else "NONMONOTONIC"
    return _ScanOrderAnalysis(classification, reversals, reset_count, median_step)


def _analyze_discontinuities(
    voltages: list[float],
    currents: list[float],
    policy: JVQCPolicy,
) -> _DiscontinuityAnalysis:
    if len(voltages) < max(5, policy.minimum_points):
        return _DiscontinuityAnalysis((), (), 0)
    current_span = max(currents) - min(currents)
    if not math.isfinite(current_span) or current_span <= policy.current_scale_floor_ma_cm2:
        return _DiscontinuityAnalysis((), (), 0)

    residuals: dict[int, float] = {}
    for index in range(1, len(voltages) - 1):
        before_v = voltages[index - 1]
        value_v = voltages[index]
        after_v = voltages[index + 1]
        span_v = after_v - before_v
        if abs(span_v) <= policy.repeated_voltage_epsilon_v:
            continue
        position = (value_v - before_v) / span_v
        if position < -0.05 or position > 1.05:
            continue
        predicted = currents[index - 1] + position * (currents[index + 1] - currents[index - 1])
        residuals[index] = abs(currents[index] - predicted)
    if not residuals:
        return _DiscontinuityAnalysis((), (), 0)
    center = statistics.median(residuals.values())
    mad = statistics.median(abs(value - center) for value in residuals.values())
    residual_scale = max(
        center,
        1.4826 * mad,
        current_span * 0.002,
        policy.current_scale_floor_ma_cm2,
    )

    endpoint_indexes = set(range(min(policy.endpoint_guard_points, len(voltages))))
    endpoint_indexes.update(
        range(max(0, len(voltages) - policy.endpoint_guard_points), len(voltages))
    )
    candidates: list[_ResidualPoint] = []
    for index, residual in residuals.items():
        before_dv = voltages[index] - voltages[index - 1]
        after_dv = voltages[index + 1] - voltages[index]
        if (
            abs(before_dv) <= policy.repeated_voltage_epsilon_v
            or abs(after_dv) <= policy.repeated_voltage_epsilon_v
        ):
            continue
        slope_before = (currents[index] - currents[index - 1]) / before_dv
        slope_after = (currents[index + 1] - currents[index]) / after_dv
        if slope_before * slope_after >= 0:
            continue
        normalized = residual / residual_scale
        relative = residual / current_span
        if (
            normalized < policy.isolated_spike_mad_multiplier
            or relative < policy.moderate_relative_current_span_fraction
        ):
            continue
        candidates.append(
            _ResidualPoint(
                index=index,
                residual=residual,
                normalized_residual=normalized,
                relative_span_fraction=relative,
                severe=(
                    normalized >= policy.severe_spike_mad_multiplier
                    and relative >= policy.severe_relative_current_span_fraction
                ),
            )
        )

    endpoint_candidates = [
        candidate for candidate in candidates if candidate.index in endpoint_indexes
    ]
    interior_candidates = [
        candidate for candidate in candidates if candidate.index not in endpoint_indexes
    ]
    for index in (0, len(voltages) - 1):
        endpoint_residual = _endpoint_extrapolation_residual(
            index,
            voltages,
            currents,
            policy,
        )
        if endpoint_residual is None:
            continue
        normalized = endpoint_residual / residual_scale
        relative = endpoint_residual / current_span
        if (
            normalized >= policy.isolated_spike_mad_multiplier
            and relative >= policy.moderate_relative_current_span_fraction
        ):
            endpoint_candidates.append(
                _ResidualPoint(
                    index=index,
                    residual=endpoint_residual,
                    normalized_residual=normalized,
                    relative_span_fraction=relative,
                    severe=(
                        normalized >= policy.severe_spike_mad_multiplier
                        and relative >= policy.severe_relative_current_span_fraction
                    ),
                )
            )
    endpoint_candidates = _cluster_residual_points(endpoint_candidates)
    interior_candidates = _cluster_residual_points(interior_candidates)
    sustained_runs = _sustained_slope_run_count(voltages, currents, current_span, policy)
    return _DiscontinuityAnalysis(
        tuple(interior_candidates),
        tuple(endpoint_candidates),
        sustained_runs,
    )


def _endpoint_extrapolation_residual(
    index: int,
    voltages: list[float],
    currents: list[float],
    policy: JVQCPolicy,
) -> float | None:
    if len(voltages) < 3:
        return None
    if index == 0:
        source_a, source_b = 1, 2
    else:
        source_a, source_b = len(voltages) - 2, len(voltages) - 3
    delta_v = voltages[source_b] - voltages[source_a]
    if abs(delta_v) <= policy.repeated_voltage_epsilon_v:
        return None
    slope = (currents[source_b] - currents[source_a]) / delta_v
    predicted = currents[source_a] + slope * (voltages[index] - voltages[source_a])
    return abs(currents[index] - predicted)


def _sustained_slope_run_count(
    voltages: list[float],
    currents: list[float],
    current_span: float,
    policy: JVQCPolicy,
) -> int:
    if len(voltages) < 12:
        return 0
    slopes: list[tuple[int, float]] = []
    for index, (first_v, second_v, first_j, second_j) in enumerate(
        zip(voltages, voltages[1:], currents, currents[1:], strict=False)
    ):
        delta_v = second_v - first_v
        if abs(delta_v) <= policy.repeated_voltage_epsilon_v:
            continue
        slopes.append((index, abs((second_j - first_j) / delta_v)))
    if len(slopes) < 6:
        return 0
    values = [value for _index, value in slopes]
    center = statistics.median(values)
    mad = statistics.median(abs(value - center) for value in values)
    voltage_span = max(voltages) - min(voltages)
    numeric_floor = current_span / max(abs(voltage_span), 1e-9) * 0.005
    scale = max(1.4826 * mad, center * 0.05, numeric_floor, 1e-9)
    threshold = center + policy.derivative_mad_multiplier * scale
    indexes = [index for index, value in slopes if value > threshold]
    runs = _consecutive_runs(indexes)
    return sum(len(run) >= 2 for run in runs)


def _consecutive_runs(indexes: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for index in indexes:
        if not runs or index != runs[-1][-1] + 1:
            runs.append([index])
        else:
            runs[-1].append(index)
    return runs


def _cluster_residual_points(values: list[_ResidualPoint]) -> list[_ResidualPoint]:
    by_index: dict[int, _ResidualPoint] = {}
    for value in values:
        previous = by_index.get(value.index)
        if previous is None or value.residual > previous.residual:
            by_index[value.index] = value
    ordered = [by_index[index] for index in sorted(by_index)]
    clusters: list[list[_ResidualPoint]] = []
    for value in ordered:
        if not clusters or value.index - clusters[-1][-1].index > 2:
            clusters.append([value])
        else:
            clusters[-1].append(value)
    return [max(cluster, key=lambda value: value.residual) for cluster in clusters]


def _add_discontinuity_issues(
    issues: list[JVQualityIssue],
    analysis: _DiscontinuityAnalysis,
    policy: JVQCPolicy,
) -> None:
    if analysis.sustained_slope_runs:
        _add(
            issues,
            "QC_SUSTAINED_STEEP_SLOPE",
            "A sustained steep region is locally continuous rather than an isolated spike",
            analysis.sustained_slope_runs,
        )
    if analysis.endpoint_transients:
        severe = any(point.severe for point in analysis.endpoint_transients)
        _add(
            issues,
            "QC_ENDPOINT_TRANSIENT",
            "A current transient is limited to guarded acquisition endpoint points",
            len(analysis.endpoint_transients),
            blocking_level=(
                JVQCBlockingLevel.REVIEW_REQUIRED if severe else JVQCBlockingLevel.WARNING
            ),
            score_penalty=8 if severe else 3,
        )
    if not analysis.spikes:
        return
    if len(analysis.spikes) <= policy.maximum_review_spike_count:
        spike = max(analysis.spikes, key=lambda point: point.residual)
        _add(
            issues,
            "QC_ISOLATED_CURRENT_SPIKE",
            "An interior current point deviates sharply and immediately recovers",
            (
                f"index={spike.index}; residual={spike.residual:.6g} mA/cm2; "
                f"relative={spike.relative_span_fraction:.3f}"
            ),
        )
        return
    severe_count = sum(point.severe for point in analysis.spikes)
    invalid = severe_count >= 2
    _add(
        issues,
        "QC_MULTIPLE_CURRENT_DISCONTINUITIES",
        "Multiple interior current discontinuities recover after isolated points",
        len(analysis.spikes),
        severity=JVQualitySeverity.ERROR if invalid else JVQualitySeverity.WARNING,
        blocking_level=(
            JVQCBlockingLevel.INVALID if invalid else JVQCBlockingLevel.REVIEW_REQUIRED
        ),
        score_penalty=30 if invalid else 16,
        override_allowed=not invalid,
    )


def _zero_crossings(values: list[float]) -> int:
    crossings = 0
    previous_nonzero: float | None = None
    in_zero_run = False
    for value in values:
        if math.isclose(value, 0.0, abs_tol=1e-12):
            if not in_zero_run:
                crossings += 1
            in_zero_run = True
            previous_nonzero = None
            continue
        if previous_nonzero is not None and previous_nonzero * value < 0:
            crossings += 1
        previous_nonzero = value
        in_zero_run = False
    return crossings


def _nearest_abs(values: list[float]) -> float | None:
    return min((abs(value) for value in values), default=None)


def _rounded(value: float) -> float:
    return round(value, 12)


def _enum_or_default[StrEnumT: StrEnum](
    enum_type: type[StrEnumT],
    value: object,
    default: StrEnumT,
) -> StrEnumT:
    try:
        return enum_type(str(value))
    except TypeError, ValueError:
        return default


def _int_or_default(value: object, default: int) -> int:
    if not isinstance(value, int | float | str | bytes | bytearray):
        return default
    try:
        return int(value)
    except TypeError, ValueError, OverflowError:
        return default


def _optional_float(value: object) -> float | None:
    if not isinstance(value, int | float | str | bytes | bytearray):
        return None
    try:
        parsed = float(value)
    except TypeError, ValueError, OverflowError:
        return None
    return parsed if math.isfinite(parsed) else None


def _payload_issue_value(value: object) -> float | int | str | None:
    if value is None or isinstance(value, float | int | str):
        return value
    return str(value)


def _is_finite_metric(value: float | None) -> TypeGuard[float]:
    return value is not None and math.isfinite(value)
