"""Typed data models shared by the core, services, and UI layers."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
from numpy.typing import NDArray

if TYPE_CHECKING:
    from jv_curve_analyzer.core.qc import JVQualityReport

FloatArray = NDArray[np.float64]


class AnalysisStatus(StrEnum):
    """Row-level status used throughout the application."""

    VALID = "valid"
    WARNING = "warning"
    INVALID = "invalid"


@dataclass(frozen=True)
class ParseWarning:
    """Non-fatal source-data problem detected by the fixed parser."""

    code: str
    message: str
    affected_rows: int = 0


@dataclass(frozen=True)
class RawCurve:
    """Valid numeric source points in acquisition order."""

    voltage_v: FloatArray
    current_a: FloatArray
    total_rows: int
    invalid_rows: int = 0
    warnings: tuple[ParseWarning, ...] = ()
    source_sha256: str = ""

    def __post_init__(self) -> None:
        _validate_aligned_finite_arrays((self.voltage_v, self.current_a), "raw curve")
        _validate_row_counts(self.voltage_v.size, self.total_rows, self.invalid_rows)


@dataclass(frozen=True)
class ProcessedCurve:
    """Raw and fixed-profile processed arrays for one curve."""

    raw_voltage_v: FloatArray
    raw_current_a: FloatArray
    acquisition_voltage_v: FloatArray
    acquisition_current_density_ma_cm2: FloatArray
    voltage_v: FloatArray
    current_density_ma_cm2: FloatArray
    total_rows: int
    invalid_rows: int = 0

    def __post_init__(self) -> None:
        _validate_aligned_finite_arrays(
            (
                self.raw_voltage_v,
                self.raw_current_a,
                self.acquisition_voltage_v,
                self.acquisition_current_density_ma_cm2,
                self.voltage_v,
                self.current_density_ma_cm2,
            ),
            "processed curve",
        )
        _validate_row_counts(self.voltage_v.size, self.total_rows, self.invalid_rows)

    @property
    def point_count(self) -> int:
        return int(self.voltage_v.size)


@dataclass(frozen=True)
class MetricResults:
    """Full-precision photovoltaic metrics from the Lab Tracker calculation path."""

    voc_v: float | None
    jsc_ma_cm2: float | None
    ff: float | None
    pce_percent: float | None
    vmpp_v: float | None
    jmpp_ma_cm2: float | None
    pmax_mw_cm2: float | None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class AnalysisRecord:
    """One source file and its complete analysis state."""

    absolute_path: Path
    relative_path: Path
    display_name: str
    pixel_area_cm2: float
    status: AnalysisStatus
    curve: ProcessedCurve | None = None
    metrics: MetricResults | None = None
    semantic_scan_direction: str = "reverse"
    scan_order: str = "UNKNOWN"
    parse_warnings: tuple[ParseWarning, ...] = ()
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    file_size: int = 0
    modification_time_ns: int = 0
    source_sha256: str = ""
    qc_report: JVQualityReport | None = None

    @property
    def point_count(self) -> int:
        return self.curve.point_count if self.curve is not None else 0

    @property
    def voc_v(self) -> float | None:
        return self.metrics.voc_v if self.metrics is not None else None

    @property
    def jsc_ma_cm2(self) -> float | None:
        return self.metrics.jsc_ma_cm2 if self.metrics is not None else None

    @property
    def ff(self) -> float | None:
        return self.metrics.ff if self.metrics is not None else None

    @property
    def pce_percent(self) -> float | None:
        return self.metrics.pce_percent if self.metrics is not None else None

    @property
    def vmpp_v(self) -> float | None:
        return self.metrics.vmpp_v if self.metrics is not None else None

    @property
    def jmpp_ma_cm2(self) -> float | None:
        return self.metrics.jmpp_ma_cm2 if self.metrics is not None else None

    @property
    def pmax_mw_cm2(self) -> float | None:
        return self.metrics.pmax_mw_cm2 if self.metrics is not None else None

    @property
    def is_plottable(self) -> bool:
        return self.curve is not None and self.status is not AnalysisStatus.INVALID


def readonly_float64(values: object) -> FloatArray:
    """Return a copied, immutable one-dimensional float64 array."""
    array = np.asarray(values, dtype=np.float64).reshape(-1).copy()
    array.setflags(write=False)
    return array


def _validate_aligned_finite_arrays(arrays: tuple[FloatArray, ...], label: str) -> None:
    lengths = {array.size for array in arrays if array.ndim == 1}
    if any(array.ndim != 1 for array in arrays) or len(lengths) != 1:
        raise ValueError(f"All {label} arrays must be aligned one-dimensional arrays")
    if any(not np.isfinite(array).all() for array in arrays):
        raise ValueError(f"All {label} arrays must contain only finite values")


def _validate_row_counts(point_count: int, total_rows: int, invalid_rows: int) -> None:
    if total_rows < 0 or invalid_rows < 0 or total_rows != point_count + invalid_rows:
        raise ValueError("Row counts must equal valid points plus invalid rows")
