"""Pure selection policy and aggregate data for multi-curve overlays."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus

NORMAL_OVERLAY_MAX_CURVES = 50
SIMPLIFIED_OVERLAY_MAX_CURVES = 100
LARGE_OVERLAY_PREVIEW_LIMIT = 100


class OverlayMode(StrEnum):
    """The behavior selected for a count of plottable curves."""

    NORMAL = "normal"
    SIMPLIFIED = "simplified"
    CONFIRMATION_REQUIRED = "confirmation_required"


@dataclass(frozen=True)
class OverlayPolicy:
    """Threshold decision made before any overlay is rendered."""

    mode: OverlayMode
    plottable_count: int
    preview_limit: int | None = None

    @property
    def requires_confirmation(self) -> bool:
        return self.mode is OverlayMode.CONFIRMATION_REQUIRED


@dataclass(frozen=True)
class OverlayPlan:
    """Immutable overlay scope; source selection is always retained in full."""

    selected_records: tuple[AnalysisRecord, ...]
    plottable_records: tuple[AnalysisRecord, ...]
    preview_records: tuple[AnalysisRecord, ...]
    policy: OverlayPolicy
    large_preview_approved: bool = False

    @property
    def confirmation_required(self) -> bool:
        """Whether rendering must wait for the large-selection confirmation."""
        return self.policy.requires_confirmation and not self.large_preview_approved

    @property
    def render_mode(self) -> OverlayMode | None:
        """Return the effective drawing mode, or ``None`` while awaiting approval."""
        if self.confirmation_required:
            return None
        if self.policy.mode is OverlayMode.CONFIRMATION_REQUIRED:
            return OverlayMode.SIMPLIFIED
        return self.policy.mode

    @property
    def preview_limited(self) -> bool:
        """Whether an approved preview intentionally omits plottable curves."""
        return bool(self.preview_records) and len(self.preview_records) < len(
            self.plottable_records
        )

    @property
    def preview_notice(self) -> str:
        """Explicit user-facing state for a limited top-PCE preview."""
        if not self.preview_limited:
            return ""
        return (
            f"Previewing {len(self.preview_records)} of "
            f"{len(self.selected_records)} selected curves."
        )


@dataclass(frozen=True)
class OverlaySummary:
    """Counts and PCE statistics for the complete selected overlay scope."""

    selected_count: int
    valid_count: int
    warning_count: int
    invalid_count: int
    plottable_count: int
    previewed_count: int
    best_pce_percent: float | None
    mean_pce_percent: float | None
    median_pce_percent: float | None
    minimum_pce_percent: float | None
    pce_range_percent: float | None
    preview_limited: bool
    preview_notice: str


def overlay_policy_for_count(plottable_count: int) -> OverlayPolicy:
    """Choose the fixed overlay mode for a non-negative plottable-curve count."""
    if plottable_count < 0:
        raise ValueError("Plottable curve count cannot be negative")
    if plottable_count <= NORMAL_OVERLAY_MAX_CURVES:
        return OverlayPolicy(OverlayMode.NORMAL, plottable_count)
    if plottable_count <= SIMPLIFIED_OVERLAY_MAX_CURVES:
        return OverlayPolicy(OverlayMode.SIMPLIFIED, plottable_count)
    return OverlayPolicy(
        OverlayMode.CONFIRMATION_REQUIRED,
        plottable_count,
        LARGE_OVERLAY_PREVIEW_LIMIT,
    )


def build_overlay_plan(
    records: Sequence[AnalysisRecord],
    *,
    approve_large_preview: bool = False,
) -> OverlayPlan:
    """Build a preview plan from existing records without changing or reanalyzing them."""
    selected_records = tuple(records)
    plottable_records = tuple(record for record in selected_records if record.is_plottable)
    policy = overlay_policy_for_count(len(plottable_records))

    if not policy.requires_confirmation:
        preview_records = plottable_records
    elif approve_large_preview:
        preview_records = _highest_pce_records(
            plottable_records,
            policy.preview_limit or LARGE_OVERLAY_PREVIEW_LIMIT,
        )
    else:
        preview_records = ()

    return OverlayPlan(
        selected_records=selected_records,
        plottable_records=plottable_records,
        preview_records=preview_records,
        policy=policy,
        large_preview_approved=policy.requires_confirmation and approve_large_preview,
    )


def build_overlay_summary(plan: OverlayPlan) -> OverlaySummary:
    """Summarize all selected records while reporting the current preview scope."""
    selected = plan.selected_records
    pce_values = tuple(
        float(record.pce_percent)
        for record in plan.plottable_records
        if record.pce_percent is not None and math.isfinite(record.pce_percent)
    )
    best = max(pce_values, default=None)
    minimum = min(pce_values, default=None)

    return OverlaySummary(
        selected_count=len(selected),
        valid_count=sum(record.status is AnalysisStatus.VALID for record in selected),
        warning_count=sum(record.status is AnalysisStatus.WARNING for record in selected),
        invalid_count=sum(record.status is AnalysisStatus.INVALID for record in selected),
        plottable_count=len(plan.plottable_records),
        previewed_count=len(plan.preview_records),
        best_pce_percent=best,
        mean_pce_percent=statistics.fmean(pce_values) if pce_values else None,
        median_pce_percent=statistics.median(pce_values) if pce_values else None,
        minimum_pce_percent=minimum,
        pce_range_percent=(best - minimum) if best is not None and minimum is not None else None,
        preview_limited=plan.preview_limited,
        preview_notice=plan.preview_notice,
    )


def _highest_pce_records(
    records: tuple[AnalysisRecord, ...], limit: int
) -> tuple[AnalysisRecord, ...]:
    """Choose top PCE membership while retaining the supplied display order."""

    def sort_key(indexed_record: tuple[int, AnalysisRecord]) -> tuple[int, float, int]:
        index, record = indexed_record
        pce = record.pce_percent
        if pce is None or not math.isfinite(pce):
            return (1, 0.0, index)
        return (0, -float(pce), index)

    ranked = sorted(enumerate(records), key=sort_key)
    included_indexes = {index for index, _record in ranked[:limit]}
    return tuple(record for index, record in enumerate(records) if index in included_indexes)
