from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from jv_curve_analyzer.core.analysis import analyze_file
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.core.overlay import (
    OverlayMode,
    build_overlay_plan,
    build_overlay_summary,
    overlay_policy_for_count,
)

FIXTURE = Path(__file__).parent / "fixtures" / "Synthetic Cell 1.csv"


@pytest.mark.parametrize(
    ("count", "expected"),
    (
        (0, OverlayMode.NORMAL),
        (50, OverlayMode.NORMAL),
        (51, OverlayMode.SIMPLIFIED),
        (100, OverlayMode.SIMPLIFIED),
        (101, OverlayMode.CONFIRMATION_REQUIRED),
    ),
)
def test_overlay_policy_uses_fixed_plottable_thresholds(count: int, expected: OverlayMode) -> None:
    assert overlay_policy_for_count(count).mode is expected


def test_overlay_policy_rejects_negative_count() -> None:
    with pytest.raises(ValueError, match="cannot be negative"):
        overlay_policy_for_count(-1)


def test_invalid_records_do_not_count_toward_overlay_threshold() -> None:
    records = tuple(_record(index, float(index)) for index in range(100)) + tuple(
        _record(index + 100, None, status=AnalysisStatus.INVALID) for index in range(2)
    )

    plan = build_overlay_plan(records)
    summary = build_overlay_summary(plan)

    assert plan.policy.mode is OverlayMode.SIMPLIFIED
    assert not plan.confirmation_required
    assert len(plan.plottable_records) == 100
    assert len(plan.preview_records) == 100
    assert summary.selected_count == 102
    assert summary.invalid_count == 2


def test_large_overlay_waits_for_confirmation_without_mutating_selection() -> None:
    records = tuple(_record(index, float(index)) for index in range(101))

    plan = build_overlay_plan(records)

    assert plan.selected_records == records
    assert plan.policy.mode is OverlayMode.CONFIRMATION_REQUIRED
    assert plan.confirmation_required
    assert plan.render_mode is None
    assert plan.preview_records == ()


def test_approved_large_overlay_uses_stable_highest_pce_100() -> None:
    records = tuple(_record(index, float(index % 101)) for index in range(105))

    plan = build_overlay_plan(records, approve_large_preview=True)

    assert plan.selected_records == records
    assert len(plan.preview_records) == 100
    assert max(record.pce_percent or 0.0 for record in plan.preview_records) == 100.0
    assert {record.pce_percent for record in plan.preview_records}.isdisjoint({0.0, 1.0})
    original_positions = {record.absolute_path: index for index, record in enumerate(records)}
    preview_positions = [
        original_positions[record.absolute_path] for record in plan.preview_records
    ]
    assert preview_positions == sorted(preview_positions)
    assert plan.render_mode is OverlayMode.SIMPLIFIED
    assert plan.preview_limited
    assert plan.preview_notice == "Previewing 100 of 105 selected curves."


def test_large_preview_notice_counts_invalid_rows_in_unchanged_selection() -> None:
    plottable = tuple(_record(index, float(index)) for index in range(105))
    invalid = tuple(_record(index + 105, None, status=AnalysisStatus.INVALID) for index in range(3))

    plan = build_overlay_plan((*plottable, *invalid), approve_large_preview=True)
    summary = build_overlay_summary(plan)

    assert len(plan.preview_records) == 100
    assert len(plan.selected_records) == 108
    assert len(plan.plottable_records) == 105
    assert plan.preview_notice == "Previewing 100 of 108 selected curves."
    assert summary.selected_count == 108
    assert summary.plottable_count == 105
    assert summary.invalid_count == 3
    assert summary.preview_notice == plan.preview_notice


def test_overlay_summary_uses_all_plottable_selected_pce_values() -> None:
    records = (
        _record(0, 20.0),
        _record(1, 10.0, status=AnalysisStatus.WARNING),
        _record(2, None),
        _record(3, None, status=AnalysisStatus.INVALID),
    )
    plan = build_overlay_plan(records)

    summary = build_overlay_summary(plan)

    assert summary.selected_count == 4
    assert summary.valid_count == 2
    assert summary.warning_count == 1
    assert summary.invalid_count == 1
    assert summary.plottable_count == 3
    assert summary.previewed_count == 3
    assert summary.best_pce_percent == 20.0
    assert summary.mean_pce_percent == 15.0
    assert summary.median_pce_percent == 15.0
    assert summary.minimum_pce_percent == 10.0
    assert summary.pce_range_percent == 10.0


def _record(
    index: int,
    pce: float | None,
    *,
    status: AnalysisStatus = AnalysisStatus.VALID,
) -> AnalysisRecord:
    base = analyze_file(FIXTURE, pixel_area_cm2=0.049)
    path = Path(f"C:/measurements/curve-{index}.csv")
    if status is AnalysisStatus.INVALID:
        return AnalysisRecord(
            absolute_path=path,
            relative_path=Path(path.name),
            display_name=path.name,
            pixel_area_cm2=0.049,
            status=status,
            errors=("Invalid fixture for overlay policy test.",),
        )
    assert base.metrics is not None
    return replace(
        base,
        absolute_path=path,
        relative_path=Path(path.name),
        display_name=path.name,
        status=status,
        metrics=replace(base.metrics, pce_percent=pce),
    )
