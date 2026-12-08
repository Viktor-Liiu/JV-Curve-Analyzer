"""Fixed-sign and current-density transformation."""

from __future__ import annotations

import numpy as np

from jv_curve_analyzer.core.exceptions import ProcessingError
from jv_curve_analyzer.core.models import ProcessedCurve, RawCurve, readonly_float64


def process_curve(raw: RawCurve, *, pixel_area_cm2: float) -> ProcessedCurve:
    """Apply the validated fixed profile and sort processed points by voltage."""
    if not np.isfinite(pixel_area_cm2) or pixel_area_cm2 <= 0:
        raise ProcessingError(
            "invalid_area", "Pixel area must be a finite value greater than zero."
        )

    # NumPy reports floating-point overflow as a warning by default.  Treat it as a
    # structured processing failure instead: finite source values and a finite positive
    # area can still overflow during the A -> mA cm^-2 conversion.
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        acquisition_voltage = -raw.voltage_v
        acquisition_density = raw.current_a * 1000.0 / pixel_area_cm2
    if not np.isfinite(acquisition_voltage).all() or not np.isfinite(acquisition_density).all():
        raise ProcessingError(
            "nonfinite_processed_values",
            (
                "Current-density conversion produced non-finite values; "
                "check the source magnitudes and pixel area."
            ),
        )
    order = np.argsort(acquisition_voltage, kind="stable")

    return ProcessedCurve(
        raw_voltage_v=readonly_float64(raw.voltage_v),
        raw_current_a=readonly_float64(raw.current_a),
        acquisition_voltage_v=readonly_float64(acquisition_voltage),
        acquisition_current_density_ma_cm2=readonly_float64(acquisition_density),
        voltage_v=readonly_float64(acquisition_voltage[order]),
        current_density_ma_cm2=readonly_float64(acquisition_density[order]),
        total_rows=raw.total_rows,
        invalid_rows=raw.invalid_rows,
    )
