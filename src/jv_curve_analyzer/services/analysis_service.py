"""Cached, failure-isolated batch analysis services."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from jv_curve_analyzer.core.analysis import analyze_file, analyze_parsed_curve
from jv_curve_analyzer.core.models import AnalysisRecord, AnalysisStatus
from jv_curve_analyzer.services.folder_scanner import scan_folder
from jv_curve_analyzer.services.performance_monitor import measure_performance
from jv_curve_analyzer.services.result_cache import ResultCache

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int, int, AnalysisRecord], None]
CancelRequested = Callable[[], bool]


class AnalysisCancelled(RuntimeError):
    """Cooperative cancellation reached a safe discovery or per-file boundary."""


class FileAnalyzer(Protocol):
    def __call__(
        self,
        file_path: str | Path,
        *,
        pixel_area_cm2: float,
        root_folder: str | Path | None = None,
    ) -> AnalysisRecord: ...


@dataclass(frozen=True)
class AnalysisSummary:
    """Status counts for a completed active dataset."""

    processed: int
    valid: int
    warnings: int
    invalid: int


class AnalysisService:
    """Analyze paths in order while reusing unchanged complete records."""

    def __init__(
        self,
        *,
        cache: ResultCache | None = None,
        analyzer: FileAnalyzer = analyze_file,
    ) -> None:
        self.cache = cache if cache is not None else ResultCache()
        self._analyzer = analyzer
        self._reuse_default_parser = analyzer is analyze_file

    def analyze_path(
        self,
        file_path: str | Path,
        *,
        pixel_area_cm2: float,
        root_folder: str | Path | None = None,
    ) -> AnalysisRecord:
        cached = self.cache.get(file_path, pixel_area_cm2=pixel_area_cm2)
        if cached is not None:
            return cached
        cached_raw = self.cache.get_raw(file_path) if self._reuse_default_parser else None
        if cached_raw is None:
            record = self._analyzer(
                file_path,
                pixel_area_cm2=pixel_area_cm2,
                root_folder=root_folder,
            )
        else:
            cached_record = analyze_parsed_curve(
                file_path,
                cached_raw.curve,
                pixel_area_cm2=pixel_area_cm2,
                root_folder=root_folder,
                file_size=cached_raw.key.file_size,
                modification_time_ns=cached_raw.key.modification_time_ns,
            )
            # Processing can be long enough for an instrument or copy operation to replace
            # the source after ``get_raw`` validates it.  Never return that stale
            # recalculation: revalidate the fingerprint and fall back to a fresh parse.
            current_raw = self.cache.get_raw(file_path)
            if current_raw is None or current_raw.key != cached_raw.key:
                record = self._analyzer(
                    file_path,
                    pixel_area_cm2=pixel_area_cm2,
                    root_folder=root_folder,
                )
            else:
                record = cached_record
        self.cache.put(record)
        if self._reuse_default_parser:
            self.cache.put_raw(record)
        return record

    def analyze_paths(
        self,
        file_paths: Iterable[str | Path],
        *,
        pixel_area_cm2: float,
        root_folder: str | Path | None = None,
        progress_callback: ProgressCallback | None = None,
        cancel_requested: CancelRequested | None = None,
    ) -> tuple[AnalysisRecord, ...]:
        """Analyze every path independently and preserve the supplied order."""
        paths = tuple(Path(path) for path in file_paths)
        total = len(paths)
        records: list[AnalysisRecord] = []
        with measure_performance("analyze_batch", files=total) as measurement:
            for completed, path in enumerate(paths, start=1):
                _raise_if_cancelled(cancel_requested)
                try:
                    record = self.analyze_path(
                        path,
                        pixel_area_cm2=pixel_area_cm2,
                        root_folder=root_folder,
                    )
                except AnalysisCancelled:
                    raise
                except Exception as error:
                    logger.exception("Unexpected analysis failure for %s", path)
                    record = _unexpected_failure_record(
                        path,
                        pixel_area_cm2=pixel_area_cm2,
                        root_folder=root_folder,
                        error=error,
                    )
                _raise_if_cancelled(cancel_requested)
                records.append(record)
                if progress_callback is not None:
                    progress_callback(completed, total, record)
            measurement.add_fields(records=len(records))
        return tuple(records)

    def analyze_folder(
        self,
        folder: str | Path,
        *,
        pixel_area_cm2: float,
        include_subfolders: bool = False,
        progress_callback: ProgressCallback | None = None,
        cancel_requested: CancelRequested | None = None,
    ) -> tuple[AnalysisRecord, ...]:
        """Discover supported CSV inputs in one folder and analyze them as a batch."""
        root = Path(folder).resolve(strict=False)
        with measure_performance(
            "folder_discovery",
            include_subfolders=include_subfolders,
        ) as measurement:
            cancellation_check = (
                None if cancel_requested is None else lambda: _raise_if_cancelled(cancel_requested)
            )
            discovered = scan_folder(
                root,
                include_subfolders=include_subfolders,
                cancellation_check=cancellation_check,
            )
            measurement.add_fields(files=len(discovered))
        logger.info(
            "Folder discovery: root=%s include_subfolders=%s discovered_csv=%s",
            root,
            include_subfolders,
            len(discovered),
        )
        _raise_if_cancelled(cancel_requested)
        records = self.analyze_paths(
            (item.absolute_path for item in discovered),
            pixel_area_cm2=pixel_area_cm2,
            root_folder=root,
            progress_callback=progress_callback,
            cancel_requested=cancel_requested,
        )
        return tuple(
            replace(
                record,
                relative_path=item.relative_path,
                display_name=item.display_name,
            )
            for item, record in zip(discovered, records, strict=True)
        )


def analyze_paths(
    file_paths: Iterable[str | Path],
    *,
    pixel_area_cm2: float,
    root_folder: str | Path | None = None,
    cache: ResultCache | None = None,
    progress_callback: ProgressCallback | None = None,
    cancel_requested: CancelRequested | None = None,
) -> tuple[AnalysisRecord, ...]:
    """Convenience entry point for one cached batch."""
    return AnalysisService(cache=cache).analyze_paths(
        file_paths,
        pixel_area_cm2=pixel_area_cm2,
        root_folder=root_folder,
        progress_callback=progress_callback,
        cancel_requested=cancel_requested,
    )


def _unexpected_failure_record(
    file_path: str | Path,
    *,
    pixel_area_cm2: float,
    root_folder: str | Path | None,
    error: Exception,
) -> AnalysisRecord:
    path = Path(file_path).resolve(strict=False)
    try:
        stat = path.stat()
        file_size = stat.st_size
        modification_time_ns = stat.st_mtime_ns
    except OSError:
        file_size = 0
        modification_time_ns = 0
    relative_path = Path(path.name)
    if root_folder is not None:
        try:
            relative_path = path.relative_to(Path(root_folder).resolve(strict=False))
        except ValueError:
            pass
    message = f"Unexpected analysis failure ({type(error).__name__}): {error}"
    return AnalysisRecord(
        absolute_path=path,
        relative_path=relative_path,
        display_name=path.name,
        pixel_area_cm2=pixel_area_cm2,
        status=AnalysisStatus.INVALID,
        errors=(message,),
        file_size=file_size,
        modification_time_ns=modification_time_ns,
    )


def summarize_records(records: Iterable[AnalysisRecord]) -> AnalysisSummary:
    """Count row statuses without depending on visible proxy order."""
    rows = tuple(records)
    return AnalysisSummary(
        processed=len(rows),
        valid=sum(record.status is AnalysisStatus.VALID for record in rows),
        warnings=sum(record.status is AnalysisStatus.WARNING for record in rows),
        invalid=sum(record.status is AnalysisStatus.INVALID for record in rows),
    )


def _raise_if_cancelled(cancel_requested: CancelRequested | None) -> None:
    if cancel_requested is not None and cancel_requested():
        raise AnalysisCancelled("Folder analysis was cancelled")
