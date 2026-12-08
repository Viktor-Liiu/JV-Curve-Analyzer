"""In-memory caches for parsed source data and complete analysis records."""

from __future__ import annotations

import hashlib
import logging
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from threading import RLock

from jv_curve_analyzer.core.measurement_profile import ANALYSIS_ALGORITHM_VERSION
from jv_curve_analyzer.core.models import AnalysisRecord, RawCurve

logger = logging.getLogger(__name__)

DEFAULT_CACHE_MAX_ENTRIES = 2_048


@dataclass(frozen=True, slots=True)
class CacheKey:
    """Every input that can change a calculated analysis record."""

    resolved_path: Path
    file_size: int
    modification_time_ns: int
    source_sha256: str
    pixel_area_cm2: float
    algorithm_version: str


@dataclass(frozen=True, slots=True)
class _CacheEntry:
    key: CacheKey
    record: AnalysisRecord


@dataclass(frozen=True, slots=True)
class RawCacheKey:
    """Inputs that identify one parsed version of a source file."""

    resolved_path: Path
    file_size: int
    modification_time_ns: int
    source_sha256: str
    algorithm_version: str


@dataclass(frozen=True, slots=True)
class CachedRawCurve:
    """A parsed curve paired with the exact source fingerprint it came from."""

    key: RawCacheKey
    curve: RawCurve


@dataclass(frozen=True, slots=True)
class _ObservedSource:
    file_size: int
    modification_time_ns: int
    source_sha256: str


class ResultCache:
    """Keep a bounded LRU of parsed curves and calculated records by source path."""

    def __init__(
        self,
        *,
        algorithm_version: str = ANALYSIS_ALGORITHM_VERSION,
        max_entries: int = DEFAULT_CACHE_MAX_ENTRIES,
    ) -> None:
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries <= 0:
            raise ValueError("Cache capacity must be a positive integer")
        self._algorithm_version = algorithm_version
        self._max_entries = max_entries
        self._entries: dict[Path, _CacheEntry] = {}
        self._raw_entries: dict[Path, CachedRawCurve] = {}
        self._access_order: OrderedDict[Path, None] = OrderedDict()
        self._lock = RLock()

    @property
    def algorithm_version(self) -> str:
        return self._algorithm_version

    @property
    def max_entries(self) -> int:
        return self._max_entries

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def get(self, file_path: str | Path, *, pixel_area_cm2: float) -> AnalysisRecord | None:
        """Return the exact cached record when all key inputs still match."""
        path = Path(file_path).resolve(strict=False)
        with self._lock:
            if path not in self._entries:
                return None
        observed = _observe_source(path)
        if observed is None:
            logger.debug("Cache lookup could not obtain a stable fingerprint for %s", path)
            self.invalidate(path)
            return None

        current_key = CacheKey(
            resolved_path=path,
            file_size=observed.file_size,
            modification_time_ns=observed.modification_time_ns,
            source_sha256=observed.source_sha256,
            pixel_area_cm2=pixel_area_cm2,
            algorithm_version=self._algorithm_version,
        )
        with self._lock:
            entry = self._entries.get(path)
            if entry is None:
                return None
            if entry.key != current_key:
                del self._entries[path]
                if _raw_key_for_complete(entry.key) != _raw_key_for_complete(current_key):
                    self._raw_entries.pop(path, None)
                self._forget_if_empty_locked(path)
                return None
            self._touch_locked(path)
            return entry.record

    def get_raw(self, file_path: str | Path) -> CachedRawCurve | None:
        """Return parsed arrays when the source fingerprint still matches exactly."""
        path = Path(file_path).resolve(strict=False)
        with self._lock:
            if path not in self._raw_entries:
                return None
        observed = _observe_source(path)
        if observed is None:
            logger.debug("Raw-cache lookup could not obtain a stable fingerprint for %s", path)
            self.invalidate(path)
            return None

        current_key = RawCacheKey(
            resolved_path=path,
            file_size=observed.file_size,
            modification_time_ns=observed.modification_time_ns,
            source_sha256=observed.source_sha256,
            algorithm_version=self._algorithm_version,
        )
        with self._lock:
            entry = self._raw_entries.get(path)
            if entry is None:
                return None
            if entry.key != current_key:
                self._raw_entries.pop(path, None)
                self._entries.pop(path, None)
                self._access_order.pop(path, None)
                return None
            self._touch_locked(path)
            return entry

    def put(self, record: AnalysisRecord) -> CacheKey | None:
        """Store a parsed record, but leave parser/transient failures retryable."""
        path = record.absolute_path.resolve(strict=False)
        if record.curve is None:
            self.invalidate(path)
            return None
        source_sha256 = record.source_sha256
        if not source_sha256:
            observed = _observe_source(path)
            if (
                observed is None
                or observed.file_size != record.file_size
                or observed.modification_time_ns != record.modification_time_ns
            ):
                self.invalidate(path)
                return None
            source_sha256 = observed.source_sha256
        key = CacheKey(
            resolved_path=path,
            file_size=record.file_size,
            modification_time_ns=record.modification_time_ns,
            source_sha256=source_sha256,
            pixel_area_cm2=record.pixel_area_cm2,
            algorithm_version=self._algorithm_version,
        )
        with self._lock:
            self._entries[path] = _CacheEntry(key=key, record=record)
            self._touch_locked(path)
            self._evict_locked()
        return key

    def put_raw(self, record: AnalysisRecord) -> RawCacheKey | None:
        """Retain source-order raw arrays and structured parser warnings for recalculation."""
        curve = record.curve
        if curve is None:
            return None
        if not record.source_sha256:
            return None
        path = record.absolute_path.resolve(strict=False)
        key = RawCacheKey(
            resolved_path=path,
            file_size=record.file_size,
            modification_time_ns=record.modification_time_ns,
            source_sha256=record.source_sha256,
            algorithm_version=self._algorithm_version,
        )
        raw = RawCurve(
            voltage_v=curve.raw_voltage_v,
            current_a=curve.raw_current_a,
            total_rows=curve.total_rows,
            invalid_rows=curve.invalid_rows,
            warnings=record.parse_warnings,
            source_sha256=record.source_sha256,
        )
        with self._lock:
            self._raw_entries[path] = CachedRawCurve(key=key, curve=raw)
            self._touch_locked(path)
            self._evict_locked()
        return key

    def invalidate(self, file_path: str | Path) -> bool:
        """Remove one source path and report whether either representation was cached."""
        path = Path(file_path).resolve(strict=False)
        with self._lock:
            complete_removed = self._entries.pop(path, None) is not None
            raw_removed = self._raw_entries.pop(path, None) is not None
            self._access_order.pop(path, None)
            return complete_removed or raw_removed

    def invalidate_missing(self) -> int:
        """Remove entries whose source files no longer exist."""
        with self._lock:
            paths = tuple(self._entries.keys() | self._raw_entries.keys())
        removed = 0
        for path in paths:
            try:
                path.stat()
            except FileNotFoundError, NotADirectoryError:
                removed += int(self.invalidate(path))
            except OSError as error:
                logger.debug("Could not verify cached path %s: %s", path, error)
        return removed

    def keys(self) -> tuple[CacheKey, ...]:
        """Return a stable snapshot for diagnostics and tests."""
        with self._lock:
            return tuple(entry.key for entry in self._entries.values())

    def raw_keys(self) -> tuple[RawCacheKey, ...]:
        """Return a stable parsed-source key snapshot for diagnostics and tests."""
        with self._lock:
            return tuple(entry.key for entry in self._raw_entries.values())

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._raw_entries.clear()
            self._access_order.clear()

    def _touch_locked(self, path: Path) -> None:
        self._access_order.pop(path, None)
        self._access_order[path] = None

    def _forget_if_empty_locked(self, path: Path) -> None:
        if path not in self._entries and path not in self._raw_entries:
            self._access_order.pop(path, None)

    def _evict_locked(self) -> None:
        while len(self._access_order) > self._max_entries:
            oldest, _ = self._access_order.popitem(last=False)
            self._entries.pop(oldest, None)
            self._raw_entries.pop(oldest, None)


def _raw_key_for_complete(key: CacheKey) -> RawCacheKey:
    return RawCacheKey(
        resolved_path=key.resolved_path,
        file_size=key.file_size,
        modification_time_ns=key.modification_time_ns,
        source_sha256=key.source_sha256,
        algorithm_version=key.algorithm_version,
    )


def _observe_source(path: Path) -> _ObservedSource | None:
    try:
        before = path.stat()
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        after = path.stat()
    except OSError:
        return None
    before_signature = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
    after_signature = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    if before_signature != after_signature:
        return None
    return _ObservedSource(
        file_size=after.st_size,
        modification_time_ns=after.st_mtime_ns,
        source_sha256=digest.hexdigest(),
    )
