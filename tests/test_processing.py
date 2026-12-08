from __future__ import annotations

import numpy as np
import pytest

from jv_curve_analyzer.core.exceptions import ProcessingError
from jv_curve_analyzer.core.models import RawCurve, readonly_float64
from jv_curve_analyzer.core.processing import process_curve


def _raw_curve() -> RawCurve:
    return RawCurve(
        voltage_v=readonly_float64([-0.2, 0.1, -0.1]),
        current_a=readonly_float64([0.001, -0.0001, 0.0008]),
        total_rows=3,
    )


def test_fixed_processing_inverts_voltage_and_converts_current_density() -> None:
    processed = process_curve(_raw_curve(), pixel_area_cm2=0.05)

    assert processed.acquisition_voltage_v.tolist() == pytest.approx([0.2, -0.1, 0.1])
    assert processed.acquisition_current_density_ma_cm2.tolist() == pytest.approx(
        [20.0, -2.0, 16.0]
    )
    assert processed.voltage_v.tolist() == pytest.approx([-0.1, 0.1, 0.2])
    assert processed.current_density_ma_cm2.tolist() == pytest.approx([-2.0, 16.0, 20.0])
    assert processed.voltage_v.dtype == np.float64
    assert not processed.voltage_v.flags.writeable


@pytest.mark.parametrize("area", [0.0, -1.0, float("nan"), float("inf")])
def test_invalid_pixel_area_is_rejected(area: float) -> None:
    with pytest.raises(ProcessingError, match="Pixel area"):
        process_curve(_raw_curve(), pixel_area_cm2=area)


def test_finite_inputs_that_overflow_current_density_are_rejected() -> None:
    smallest_positive_float = float(np.nextafter(0.0, 1.0))

    with pytest.raises(ProcessingError) as captured:
        process_curve(_raw_curve(), pixel_area_cm2=smallest_positive_float)

    assert captured.value.code == "nonfinite_processed_values"
    assert "non-finite" in captured.value.message


def test_curve_models_reject_misaligned_or_nonfinite_arrays() -> None:
    with pytest.raises(ValueError, match="aligned"):
        RawCurve(
            voltage_v=readonly_float64([0.0, 0.1, 0.2]),
            current_a=readonly_float64([0.001, 0.0005]),
            total_rows=3,
        )

    with pytest.raises(ValueError, match="finite"):
        RawCurve(
            voltage_v=readonly_float64([0.0, 0.1, float("nan")]),
            current_a=readonly_float64([0.001, 0.0005, 0.0]),
            total_rows=3,
        )
