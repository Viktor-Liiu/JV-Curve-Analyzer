"""Authoritative end-to-end mapping from one file to one analysis record."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from jv_curve_analyzer.core.csv_parser import parse_csv
from jv_curve_analyzer.core.exceptions import CSVParseError, ProcessingError
from jv_curve_analyzer.core.measurement_profile import FIXED_PROFILE
from jv_curve_analyzer.core.metrics import calculate_metrics
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus, ParseWarning, RawCurve
from jv_curve_analyzer.core.processing import process_curve
from jv_curve_analyzer.core.qc import JVQualityStatus, evaluate_jv_quality
from jv_curve_analyzer.core.qc_policy import JVQCBlockingLevel
from jv_curve_analyzer.services.performance_monitor import measure_performance

logger = logging.getLogger(__name__)


def analyze_file(
    file_path: str | Path,
    *,
    pixel_area_cm2: float,
    root_folder: str | Path | None = None,
) -> AnalysisRecord:
    """Analyze one file without mutating it and always return a typed record."""
    path = Path(file_path).resolve(strict=False)
    relative_path = _relative_path(path, root_folder)
    try:
        stat = path.stat()
    except OSError as error:
        logger.warning("Could not stat J-V file %s: %s", path, error)
        return _invalid_record(
            path,
            relative_path,
            pixel_area_cm2,
            str(error),
        )

    try:
        with measure_performance("csv_parsing", file=path.name):
            raw = parse_csv(path)
    except CSVParseError as error:
        logger.warning("J-V parse failure for %s: %s", path, error.message)
        return _invalid_record(
            path,
            relative_path,
            pixel_area_cm2,
            error.message,
            warnings=error.warnings,
            file_size=stat.st_size,
            modification_time_ns=stat.st_mtime_ns,
        )
    try:
        final_stat = path.stat()
    except OSError as error:
        logger.warning("J-V source became unavailable during analysis for %s: %s", path, error)
        return _invalid_record(
            path,
            relative_path,
            pixel_area_cm2,
            "Source file became unavailable during analysis; retry after writing is complete.",
            warnings=tuple(warning.message for warning in raw.warnings),
            parse_warnings=raw.warnings,
            file_size=stat.st_size,
            modification_time_ns=stat.st_mtime_ns,
            source_sha256=raw.source_sha256,
        )
    if _source_signature(final_stat) != _source_signature(stat):
        logger.warning("J-V source changed during analysis for %s", path)
        return _invalid_record(
            path,
            relative_path,
            pixel_area_cm2,
            "Source file changed during analysis; retry after writing is complete.",
            warnings=tuple(warning.message for warning in raw.warnings),
            parse_warnings=raw.warnings,
            file_size=final_stat.st_size,
            modification_time_ns=final_stat.st_mtime_ns,
            source_sha256=raw.source_sha256,
        )
    return analyze_parsed_curve(
        path,
        raw,
        pixel_area_cm2=pixel_area_cm2,
        root_folder=root_folder,
        file_size=stat.st_size,
        modification_time_ns=stat.st_mtime_ns,
    )


def analyze_parsed_curve(
    file_path: str | Path,
    raw: RawCurve,
    *,
    pixel_area_cm2: float,
    root_folder: str | Path | None = None,
    file_size: int,
    modification_time_ns: int,
) -> AnalysisRecord:
    """Recalculate one already parsed source without re-reading the measurement file.

    ``file_size`` and ``modification_time_ns`` identify the exact source version from which
    ``raw`` was parsed. Keeping that fingerprint avoids combining cached arrays with newer file
    metadata if the source changes during recalculation.
    """
    path = Path(file_path).resolve(strict=False)
    relative_path = _relative_path(path, root_folder)
    try:
        with measure_performance(
            "curve_processing",
            file=path.name,
            points=int(raw.voltage_v.size),
        ):
            curve = process_curve(raw, pixel_area_cm2=pixel_area_cm2)
        with measure_performance(
            "metric_calculation",
            file=path.name,
            points=curve.point_count,
        ):
            metrics = calculate_metrics(curve)
    except ProcessingError as error:
        logger.warning("J-V processing failure for %s: %s", path, error.message)
        return _invalid_record(
            path,
            relative_path,
            pixel_area_cm2,
            error.message,
            warnings=tuple(warning.message for warning in raw.warnings),
            parse_warnings=raw.warnings,
            file_size=file_size,
            modification_time_ns=modification_time_ns,
            source_sha256=raw.source_sha256,
        )

    with measure_performance(
        "qc_processing",
        file=path.name,
        points=curve.point_count,
    ):
        report = evaluate_jv_quality(curve, metrics, pixel_area_cm2=pixel_area_cm2)
    parser_warnings = tuple(warning.message for warning in raw.warnings)
    qc_errors = tuple(
        issue.message
        for issue in report.issues
        if issue.blocking_level in {JVQCBlockingLevel.INVALID, JVQCBlockingLevel.CRITICAL}
    )
    qc_warnings = tuple(
        issue.message
        for issue in report.issues
        if issue.blocking_level not in {JVQCBlockingLevel.INVALID, JVQCBlockingLevel.CRITICAL}
    )
    warnings = _unique((*parser_warnings, *metrics.warnings, *qc_warnings))
    errors = _unique(qc_errors)

    if report.status is JVQualityStatus.INVALID:
        status = AnalysisStatus.INVALID
    elif report.status is not JVQualityStatus.VALID or parser_warnings or metrics.warnings:
        status = AnalysisStatus.WARNING
    else:
        status = AnalysisStatus.VALID

    return AnalysisRecord(
        absolute_path=path,
        relative_path=relative_path,
        display_name=path.name,
        pixel_area_cm2=pixel_area_cm2,
        status=status,
        curve=curve,
        metrics=metrics,
        semantic_scan_direction=FIXED_PROFILE.semantic_scan_direction,
        scan_order=report.metrics.scan_order,
        parse_warnings=raw.warnings,
        warnings=warnings,
        errors=errors,
        file_size=file_size,
        modification_time_ns=modification_time_ns,
        source_sha256=raw.source_sha256,
        qc_report=report,
    )


def _invalid_record(
    path: Path,
    relative_path: Path,
    pixel_area_cm2: float,
    error: str,
    *,
    warnings: tuple[str, ...] = (),
    parse_warnings: tuple[ParseWarning, ...] = (),
    file_size: int = 0,
    modification_time_ns: int = 0,
    source_sha256: str = "",
) -> AnalysisRecord:
    return AnalysisRecord(
        absolute_path=path,
        relative_path=relative_path,
        display_name=path.name,
        pixel_area_cm2=pixel_area_cm2,
        status=AnalysisStatus.INVALID,
        parse_warnings=parse_warnings,
        warnings=_unique(warnings),
        errors=(error,),
        file_size=file_size,
        modification_time_ns=modification_time_ns,
        source_sha256=source_sha256,
    )


def _relative_path(path: Path, root_folder: str | Path | None) -> Path:
    if root_folder is None:
        return Path(path.name)
    root = Path(root_folder).resolve(strict=False)
    try:
        return path.relative_to(root)
    except ValueError:
        return Path(path.name)


def _unique(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(value for value in values if value))


def _source_signature(value: os.stat_result) -> tuple[int, int, int, int]:
    """Return cheap identity/version fields available from one filesystem stat."""
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)
