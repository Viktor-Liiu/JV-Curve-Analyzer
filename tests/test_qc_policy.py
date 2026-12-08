from __future__ import annotations

import pytest

from jv_curve_analyzer.core.qc_policy import (
    AUTO_QC_POLICY_KEY,
    GENERIC_JV_POLICY,
    GENERIC_JV_POLICY_KEY,
    QC_POLICY_REGISTRY,
    SINGLE_JUNCTION_POLICY,
    SINGLE_JUNCTION_POLICY_KEY,
    TANDEM_POLICY,
    TANDEM_POLICY_KEY,
    JVQCBlockingLevel,
    JVQCIssueDefinition,
    JVQCPolicy,
    JVQCPolicyRegistry,
    JVQualitySeverity,
    issue_definition,
    resolve_qc_policy_key,
)


def test_policy_registry_exposes_versioned_builtin_policies() -> None:
    assert QC_POLICY_REGISTRY.list_policies() == (
        GENERIC_JV_POLICY,
        SINGLE_JUNCTION_POLICY,
        TANDEM_POLICY,
    )
    assert {policy.key for policy in QC_POLICY_REGISTRY.list_policies()} == {
        GENERIC_JV_POLICY_KEY,
        SINGLE_JUNCTION_POLICY_KEY,
        TANDEM_POLICY_KEY,
    }
    assert QC_POLICY_REGISTRY.get(GENERIC_JV_POLICY_KEY).version == "2"
    assert QC_POLICY_REGISTRY.contains(TANDEM_POLICY_KEY)
    assert not QC_POLICY_REGISTRY.contains(AUTO_QC_POLICY_KEY)


def test_builtin_policy_ranges_match_lab_tracker() -> None:
    assert GENERIC_JV_POLICY == JVQCPolicy(
        key="generic_jv_v2",
        name="Generic J-V",
        version="2",
    )
    assert (
        SINGLE_JUNCTION_POLICY.expected_voltage_min_v,
        SINGLE_JUNCTION_POLICY.expected_voltage_max_v,
        SINGLE_JUNCTION_POLICY.plausible_voc_min_v,
        SINGLE_JUNCTION_POLICY.plausible_voc_max_v,
        SINGLE_JUNCTION_POLICY.plausible_pce_max_percent,
    ) == (-0.5, 1.8, 0.1, 1.5, 35.0)
    assert (
        TANDEM_POLICY.expected_voltage_min_v,
        TANDEM_POLICY.expected_voltage_max_v,
        TANDEM_POLICY.plausible_voc_min_v,
        TANDEM_POLICY.plausible_voc_max_v,
        TANDEM_POLICY.plausible_pce_max_percent,
    ) == (-0.2, 2.5, 1.0, 2.4, 40.0)


def test_policy_registry_rejects_duplicate_and_unknown_keys() -> None:
    duplicate = JVQCPolicy("duplicate", "First", "1")
    with pytest.raises(ValueError, match="keys must be unique"):
        JVQCPolicyRegistry((duplicate, duplicate))
    with pytest.raises(ValueError, match="Unsupported J-V QC policy"):
        QC_POLICY_REGISTRY.get("missing")


def test_auto_policy_resolution_uses_preference_or_generic_fallback() -> None:
    assert resolve_qc_policy_key(None) == GENERIC_JV_POLICY_KEY
    assert resolve_qc_policy_key(AUTO_QC_POLICY_KEY, TANDEM_POLICY_KEY) == TANDEM_POLICY_KEY
    assert resolve_qc_policy_key(AUTO_QC_POLICY_KEY, "missing") == GENERIC_JV_POLICY_KEY
    assert resolve_qc_policy_key(SINGLE_JUNCTION_POLICY_KEY) == SINGLE_JUNCTION_POLICY_KEY
    with pytest.raises(ValueError, match="Unsupported J-V QC policy selection"):
        resolve_qc_policy_key("missing")


def test_issue_metadata_preserves_blocking_penalty_and_wording() -> None:
    area = issue_definition("QC_AREA_NONPOSITIVE")
    assert area == JVQCIssueDefinition(
        code="QC_AREA_NONPOSITIVE",
        default_severity=JVQualitySeverity.CRITICAL,
        blocking_level=JVQCBlockingLevel.CRITICAL,
        score_penalty=60,
        override_allowed=False,
        description="The device area is zero or negative.",
        recommended_action="Enter a verified positive device area and parse the file again.",
    )

    spike = issue_definition("QC_ISOLATED_CURRENT_SPIKE")
    assert spike.blocking_level is JVQCBlockingLevel.REVIEW_REQUIRED
    assert spike.override_allowed
    assert spike.score_penalty == 8

    sustained_slope = issue_definition("QC_SUSTAINED_STEEP_SLOPE")
    assert sustained_slope.blocking_level is JVQCBlockingLevel.NONE
    assert not sustained_slope.override_allowed
    assert sustained_slope.score_penalty == 0


def test_unknown_issue_metadata_is_conservative() -> None:
    unknown = issue_definition("QC_FUTURE_ISSUE")
    assert unknown.default_severity is JVQualitySeverity.WARNING
    assert unknown.blocking_level is JVQCBlockingLevel.REVIEW_REQUIRED
    assert unknown.score_penalty == 8
    assert not unknown.override_allowed
