from __future__ import annotations

import pytest

from jv_curve_analyzer.core.formatting import (
    MISSING_VALUE,
    format_ff,
    format_jsc,
    format_pce,
    format_voc,
)


@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), float("-inf")])
def test_nonfinite_metrics_display_as_em_dash(value: float | None) -> None:
    assert format_voc(value) == MISSING_VALUE
    assert format_jsc(value) == MISSING_VALUE
    assert format_ff(value) == MISSING_VALUE
    assert format_pce(value) == MISSING_VALUE
