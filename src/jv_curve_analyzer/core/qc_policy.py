"""Versioned J-V quality-control policies and issue behavior metadata."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

AUTO_QC_POLICY_KEY = "auto"
GENERIC_JV_POLICY_KEY = "generic_jv_v2"
SINGLE_JUNCTION_POLICY_KEY = "perovskite_single_junction_v1"
TANDEM_POLICY_KEY = "perovskite_tandem_v1"


class JVQualitySeverity(StrEnum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class JVQCBlockingLevel(StrEnum):
    NONE = "NONE"
    WARNING = "WARNING"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    INVALID = "INVALID"
    CRITICAL = "CRITICAL"


@dataclass(frozen=True)
class JVQCIssueDefinition:
    code: str
    default_severity: JVQualitySeverity
    blocking_level: JVQCBlockingLevel
    score_penalty: int
    override_allowed: bool
    description: str
    recommended_action: str


@dataclass(frozen=True)
class JVQCPolicy:
    """Pure heuristic configuration for one J-V device/application class."""

    key: str
    name: str
    version: str
    minimum_points: int = 5
    minimum_generating_points: int = 3
    endpoint_guard_points: int = 2
    derivative_mad_multiplier: float = 8.0
    isolated_spike_mad_multiplier: float = 8.0
    severe_spike_mad_multiplier: float = 18.0
    moderate_relative_current_span_fraction: float = 0.08
    severe_relative_current_span_fraction: float = 0.25
    maximum_review_spike_count: int = 1
    voltage_reset_tolerance_v: float = 0.10
    repeated_voltage_epsilon_v: float = 1e-9
    current_scale_floor_ma_cm2: float = 1e-6
    expected_voltage_min_v: float = -5.0
    expected_voltage_max_v: float = 5.0
    plausible_voc_min_v: float = 0.0
    plausible_voc_max_v: float = 2.5
    plausible_pce_min_percent: float = 0.0
    plausible_pce_max_percent: float = 40.0


class JVQCPolicyRegistry:
    """Immutable-key lookup for built-in QC policies."""

    def __init__(self, policies: tuple[JVQCPolicy, ...]) -> None:
        self._policies = {policy.key: policy for policy in policies}
        if len(self._policies) != len(policies):
            raise ValueError("QC policy keys must be unique")

    def get(self, key: str) -> JVQCPolicy:
        try:
            return self._policies[key]
        except KeyError as error:
            raise ValueError(f"Unsupported J-V QC policy: {key}") from error

    def list_policies(self) -> tuple[JVQCPolicy, ...]:
        return tuple(self._policies.values())

    def contains(self, key: str) -> bool:
        return key in self._policies


GENERIC_JV_POLICY = JVQCPolicy(
    key=GENERIC_JV_POLICY_KEY,
    name="Generic J-V",
    version="2",
)

SINGLE_JUNCTION_POLICY = JVQCPolicy(
    key=SINGLE_JUNCTION_POLICY_KEY,
    name="Perovskite Single-Junction",
    version="1",
    expected_voltage_min_v=-0.5,
    expected_voltage_max_v=1.8,
    plausible_voc_min_v=0.1,
    plausible_voc_max_v=1.5,
    plausible_pce_max_percent=35.0,
)

TANDEM_POLICY = JVQCPolicy(
    key=TANDEM_POLICY_KEY,
    name="Perovskite Tandem",
    version="1",
    expected_voltage_min_v=-0.2,
    expected_voltage_max_v=2.5,
    plausible_voc_min_v=1.0,
    plausible_voc_max_v=2.4,
    plausible_pce_max_percent=40.0,
)

QC_POLICY_REGISTRY = JVQCPolicyRegistry((GENERIC_JV_POLICY, SINGLE_JUNCTION_POLICY, TANDEM_POLICY))


def resolve_qc_policy_key(
    selection: str | None,
    preferred_policy_key: str | None = None,
) -> str:
    """Resolve an Auto/profile selection to one concrete built-in policy key."""
    selected = selection or AUTO_QC_POLICY_KEY
    if selected == AUTO_QC_POLICY_KEY:
        preferred = preferred_policy_key or GENERIC_JV_POLICY_KEY
        return preferred if QC_POLICY_REGISTRY.contains(preferred) else GENERIC_JV_POLICY_KEY
    if not QC_POLICY_REGISTRY.contains(selected):
        raise ValueError(f"Unsupported J-V QC policy selection: {selected}")
    return selected


def _issue(
    code: str,
    severity: JVQualitySeverity,
    blocking: JVQCBlockingLevel,
    penalty: int,
    override_allowed: bool,
    description: str,
    action: str,
) -> JVQCIssueDefinition:
    return JVQCIssueDefinition(
        code,
        severity,
        blocking,
        penalty,
        override_allowed,
        description,
        action,
    )


ISSUE_DEFINITIONS = {
    definition.code: definition
    for definition in (
        _issue(
            "QC_AREA_NONPOSITIVE",
            JVQualitySeverity.CRITICAL,
            JVQCBlockingLevel.CRITICAL,
            60,
            False,
            "The device area is zero or negative.",
            "Enter a verified positive device area and parse the file again.",
        ),
        _issue(
            "QC_TOO_FEW_POINTS",
            JVQualitySeverity.ERROR,
            JVQCBlockingLevel.INVALID,
            30,
            False,
            "Too few numeric points are available for a reliable curve.",
            "Verify the file, delimiter, header, and selected columns.",
        ),
        _issue(
            "QC_NONFINITE_ROWS",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.WARNING,
            8,
            False,
            "One or more source rows contain non-finite values.",
            "Inspect the raw file and confirm that ignored rows are expected.",
        ),
        _issue(
            "QC_DUPLICATE_VOLTAGES",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.WARNING,
            8,
            True,
            "Repeated voltage values occur in the acquisition sequence.",
            "Inspect repeated-voltage points and the raw acquisition sequence.",
        ),
        _issue(
            "QC_REPEATED_IDENTICAL_ROWS",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.WARNING,
            8,
            True,
            "Identical source rows are repeated.",
            "Confirm whether the instrument intentionally repeated those points.",
        ),
        _issue(
            "QC_NONMONOTONIC_VOLTAGE",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.REVIEW_REQUIRED,
            8,
            True,
            "The voltage sequence changes direction without a clear scan reset.",
            "Review the acquisition order and confirm that the curve is one scan.",
        ),
        _issue(
            "QC_VOLTAGE_RESET",
            JVQualitySeverity.ERROR,
            JVQCBlockingLevel.INVALID,
            30,
            False,
            "A large voltage reset occurs within the acquired curve.",
            "Split or reacquire concatenated scan segments before import.",
        ),
        _issue(
            "QC_MULTIPLE_SCAN_SEGMENTS",
            JVQualitySeverity.ERROR,
            JVQCBlockingLevel.INVALID,
            30,
            False,
            "The file appears to contain more than one voltage scan segment.",
            "Import a file containing one unambiguous scan per curve.",
        ),
        _issue(
            "QC_VOLTAGE_RANGE_MISSING_ZERO",
            JVQualitySeverity.ERROR,
            JVQCBlockingLevel.INVALID,
            30,
            False,
            "The voltage range does not include zero.",
            "Verify the selected voltage column and acquisition range.",
        ),
        _issue(
            "QC_VOLTAGE_RANGE_OUTSIDE_POLICY",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.WARNING,
            4,
            True,
            "The scan extends outside the selected policy's broad support range.",
            "Confirm the selected QC policy and intended scan range.",
        ),
        _issue(
            "QC_NO_JSC_INTERPOLATION",
            JVQualitySeverity.ERROR,
            JVQCBlockingLevel.INVALID,
            30,
            False,
            "Jsc cannot be interpolated at zero volts.",
            "Verify that the scan includes zero volts and the correct columns.",
        ),
        _issue(
            "QC_NO_VOC_CROSSING",
            JVQualitySeverity.ERROR,
            JVQCBlockingLevel.INVALID,
            30,
            False,
            "No usable current zero crossing was found.",
            "Inspect sign conventions, scan range, and the raw curve.",
        ),
        _issue(
            "QC_AMBIGUOUS_VOC_CROSSING",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.WARNING,
            8,
            True,
            "Multiple current zero crossings are present.",
            "Inspect the raw and processed curves before accepting the result.",
        ),
        _issue(
            "QC_AMBIGUOUS_VOLTAGE_SIGN",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.REVIEW_REQUIRED,
            8,
            True,
            "Voltage/current sign orientation is ambiguous.",
            "Choose and verify the correct sign convention.",
        ),
        _issue(
            "QC_AMBIGUOUS_CURRENT_SIGN",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.REVIEW_REQUIRED,
            8,
            True,
            "Voltage/current sign orientation is ambiguous.",
            "Choose and verify the correct sign convention.",
        ),
        _issue(
            "QC_TOO_FEW_GENERATING_POINTS",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.REVIEW_REQUIRED,
            8,
            True,
            "Too few points lie in the generating quadrant.",
            "Review the curve density, signs, and MPP region.",
        ),
        _issue(
            "QC_MPP_MISSING",
            JVQualitySeverity.ERROR,
            JVQCBlockingLevel.INVALID,
            30,
            False,
            "A valid maximum-power point is unavailable.",
            "Verify the generating quadrant and input columns.",
        ),
        _issue(
            "QC_MPP_AT_SCAN_BOUNDARY",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.REVIEW_REQUIRED,
            8,
            True,
            "MPP occurs at a generating-range boundary.",
            "Confirm that the scan covers the complete power-producing region.",
        ),
        _issue(
            "QC_FF_MISSING",
            JVQualitySeverity.ERROR,
            JVQCBlockingLevel.INVALID,
            30,
            False,
            "Fill factor is unavailable.",
            "Resolve missing Voc, Jsc, or MPP before import.",
        ),
        _issue(
            "QC_FF_OUT_OF_RANGE",
            JVQualitySeverity.ERROR,
            JVQCBlockingLevel.INVALID,
            30,
            False,
            "Fill factor is outside the physical 0 to 1 interval.",
            "Verify signs, units, and selected source columns.",
        ),
        _issue(
            "QC_PCE_MISSING",
            JVQualitySeverity.ERROR,
            JVQCBlockingLevel.INVALID,
            30,
            False,
            "Power-conversion efficiency is unavailable.",
            "Resolve missing MPP or incident-power information.",
        ),
        _issue(
            "QC_PCE_OUT_OF_RANGE",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.WARNING,
            8,
            True,
            "PCE lies outside the selected policy's broad warning range.",
            "Verify units, incident power, and the selected QC policy.",
        ),
        _issue(
            "QC_VOC_SUSPICIOUS",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.WARNING,
            8,
            True,
            "Voc lies outside the selected policy's broad warning range.",
            "Confirm the device class, sign convention, and selected QC policy.",
        ),
        _issue(
            "QC_JSC_SUSPICIOUS",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.WARNING,
            8,
            True,
            "Absolute Jsc exceeds the broad configured warning threshold.",
            "Verify current units, device area, and source columns.",
        ),
        _issue(
            "QC_SUSTAINED_STEEP_SLOPE",
            JVQualitySeverity.INFO,
            JVQCBlockingLevel.NONE,
            0,
            False,
            "A sustained steep but locally continuous curve region was detected.",
            "No action is required unless the region is unexpected for this device.",
        ),
        _issue(
            "QC_ENDPOINT_TRANSIENT",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.WARNING,
            3,
            True,
            "A discontinuity is limited to guarded acquisition endpoint points.",
            "Inspect the endpoint in Raw view; the point is preserved.",
        ),
        _issue(
            "QC_ISOLATED_CURRENT_SPIKE",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.REVIEW_REQUIRED,
            8,
            True,
            "An interior point deviates sharply and immediately recovers.",
            "Inspect Raw and Processed views before accepting this issue.",
        ),
        _issue(
            "QC_MULTIPLE_CURRENT_DISCONTINUITIES",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.REVIEW_REQUIRED,
            16,
            True,
            "Multiple recovered interior current discontinuities were detected.",
            "Inspect the complete acquisition for noise, corruption, or scan concatenation.",
        ),
        _issue(
            "QC_HIGH_NOISE",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.REVIEW_REQUIRED,
            8,
            True,
            "Local curve residuals are broadly variable.",
            "Inspect the raw curve and acquisition stability.",
        ),
        _issue(
            "QC_ABRUPT_CURRENT_JUMP",
            JVQualitySeverity.WARNING,
            JVQCBlockingLevel.REVIEW_REQUIRED,
            8,
            True,
            "Legacy QC detected a derivative outlier.",
            "Review the preserved legacy result or explicitly re-run current QC.",
        ),
    )
}


def issue_definition(code: str) -> JVQCIssueDefinition:
    """Return metadata for a known or safely conservative legacy issue code."""
    definition = ISSUE_DEFINITIONS.get(code)
    if definition is not None:
        return definition
    return JVQCIssueDefinition(
        code=code,
        default_severity=JVQualitySeverity.WARNING,
        blocking_level=JVQCBlockingLevel.REVIEW_REQUIRED,
        score_penalty=8,
        override_allowed=False,
        description="An issue produced by another QC version is not recognized by this build.",
        recommended_action="Review the record with its originating application version.",
    )
