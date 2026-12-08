"""The immutable first-release measurement profile."""

from __future__ import annotations

from dataclasses import dataclass

DEFAULT_PIXEL_AREA_CM2 = 0.049
ILLUMINATION_MW_CM2 = 100.0
MINIMUM_VALID_POINTS = 3
REQUIRED_VOLTAGE_COLUMN = "V (V)"
REQUIRED_CURRENT_COLUMN = "I (A)"
ANALYSIS_ALGORITHM_VERSION = "lab_tracker_jv_v1_qc_v2"


@dataclass(frozen=True)
class MeasurementProfile:
    """Fixed scientific assumptions for version 0.1.0."""

    voltage_column: str = REQUIRED_VOLTAGE_COLUMN
    current_column: str = REQUIRED_CURRENT_COLUMN
    voltage_sign: str = "invert"
    current_sign: str = "normal"
    current_input_unit: str = "A"
    current_density_output_unit: str = "mA cm^-2"
    default_pixel_area_cm2: float = DEFAULT_PIXEL_AREA_CM2
    illumination_mw_cm2: float = ILLUMINATION_MW_CM2
    semantic_scan_direction: str = "reverse"


FIXED_PROFILE = MeasurementProfile()
