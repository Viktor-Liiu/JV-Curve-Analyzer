"""Validated photovoltaic metric calculations from Perovskite Lab Tracker."""

from __future__ import annotations

import math

from jv_curve_analyzer.core.exceptions import ProcessingError
from jv_curve_analyzer.core.measurement_profile import ILLUMINATION_MW_CM2
from jv_curve_analyzer.core.models import MetricResults, ProcessedCurve


def interpolate_y_at_x(
    values_x: list[float],
    values_y: list[float],
    target_x: float,
) -> float | None:
    """Linearly interpolate Y at X without extrapolation."""
    if not values_x or target_x < min(values_x) or target_x > max(values_x):
        return None
    for index, value_x in enumerate(values_x):
        if math.isclose(value_x, target_x, abs_tol=1e-12):
            return values_y[index]
    for index in range(len(values_x) - 1):
        x0 = values_x[index]
        x1 = values_x[index + 1]
        if x0 <= target_x <= x1 and not math.isclose(x0, x1):
            y0 = values_y[index]
            y1 = values_y[index + 1]
            return y0 + ((target_x - x0) * (y1 - y0) / (x1 - x0))
    return None


def interpolate_voc(
    voltages: list[float],
    currents: list[float],
    jsc_ma_cm2: float | None,
) -> float | None:
    """Return the Lab Tracker-selected linearly interpolated current-zero crossing."""
    candidates: list[float] = []
    for index in range(len(voltages) - 1):
        v0 = voltages[index]
        v1 = voltages[index + 1]
        j0 = currents[index]
        j1 = currents[index + 1]
        if math.isclose(j0, 0.0, abs_tol=1e-12):
            candidates.append(v0)
        if math.isclose(j1, 0.0, abs_tol=1e-12):
            candidates.append(v1)
        if j0 * j1 < 0 and not math.isclose(j0, j1):
            candidates.append(v0 + ((0.0 - j0) * (v1 - v0) / (j1 - j0)))

    unique_candidates = sorted({round(candidate, 12) for candidate in candidates})
    if not unique_candidates:
        return None
    positive_candidates = [candidate for candidate in unique_candidates if candidate >= 0]
    if positive_candidates and (jsc_ma_cm2 is None or jsc_ma_cm2 >= 0):
        return min(positive_candidates)
    return min(unique_candidates, key=abs)


def measured_mpp(
    voltages: list[float],
    currents: list[float],
    voc_v: float | None,
) -> tuple[float | None, float | None, float | None]:
    """Return the highest-power eligible measured point; no fit or interpolation."""
    points: list[tuple[float, float, float]] = []
    for voltage, current in zip(voltages, currents, strict=True):
        if voltage < 0 or current <= 0:
            continue
        if voc_v is not None and voltage > voc_v:
            continue
        points.append((voltage, current, voltage * current))
    if not points:
        return None, None, None
    return max(points, key=lambda point: point[2])


def calculate_metrics(
    curve: ProcessedCurve,
    *,
    illumination_mw_cm2: float = ILLUMINATION_MW_CM2,
) -> MetricResults:
    """Calculate Voc, Jsc, MPP, FF, and PCE without premature rounding."""
    if not math.isfinite(illumination_mw_cm2) or illumination_mw_cm2 <= 0:
        raise ProcessingError(
            "invalid_illumination",
            "Illumination must be a finite value greater than zero.",
        )
    voltages = [float(value) for value in curve.voltage_v]
    currents = [float(value) for value in curve.current_density_ma_cm2]
    warnings: list[str] = []

    jsc = interpolate_y_at_x(voltages, currents, 0.0)
    if jsc is None:
        warnings.append("V=0 is outside the scanned voltage range; Jsc unavailable")
    voc = interpolate_voc(voltages, currents, jsc)
    if voc is None:
        warnings.append("No J=0 crossing found; Voc unavailable")

    vmpp, jmpp, pmax = measured_mpp(voltages, currents, voc)
    if pmax is None:
        warnings.append("No generating-quadrant point found for Pmax")

    ff = None
    if pmax is not None and voc is not None and jsc is not None and voc * jsc != 0:
        ff = pmax / (voc * jsc)
    if ff is not None and (ff <= 0 or ff > 1):
        warnings.append("FF is outside the expected 0 to 1 range")

    pce = None
    if pmax is not None and illumination_mw_cm2 > 0:
        pce = pmax / illumination_mw_cm2 * 100.0
    if pce is not None and (pce < 0 or pce > 40):
        warnings.append("PCE is outside the expected 0 to 40% range")

    results = MetricResults(
        voc_v=voc,
        jsc_ma_cm2=jsc,
        ff=ff,
        pce_percent=pce,
        vmpp_v=vmpp,
        jmpp_ma_cm2=jmpp,
        pmax_mw_cm2=pmax,
        warnings=tuple(dict.fromkeys(warnings)),
    )
    nonfinite_names = tuple(
        name
        for name in (
            "voc_v",
            "jsc_ma_cm2",
            "ff",
            "pce_percent",
            "vmpp_v",
            "jmpp_ma_cm2",
            "pmax_mw_cm2",
        )
        if (value := getattr(results, name)) is not None and not math.isfinite(value)
    )
    if nonfinite_names:
        raise ProcessingError(
            "nonfinite_metrics",
            (
                "Metric calculation produced non-finite values "
                f"({', '.join(nonfinite_names)}); check the source magnitudes and pixel area."
            ),
        )
    return results
